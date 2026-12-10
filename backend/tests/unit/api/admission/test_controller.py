from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest

from infrahub.api.admission.codel import CoDelController
from infrahub.api.admission.constants import RejectionReason
from infrahub.api.admission.controller import (
    AdmissionController,
    AdmissionObserver,
    Admitted,
    Rejected,
    stress_shed_fraction,
    stress_tier,
)
from infrahub.api.admission.priority import Priority
from infrahub.api.admission.retry_policy import RetryAfterPolicy
from infrahub.api.admission.slot_pool import PrioritySlotPool
from tests.unit.api.admission.helpers import FailingAdmissionObserver, RecordingAdmissionObserver

# Per-class stress triggers (the ratio at which a class starts shedding).
_THRESHOLDS = {Priority.HIGH: 100.0, Priority.MEDIUM: 20.0, Priority.LOW: 5.0}


class _StepClock:
    """Clock that advances a fixed step on every read.

    Driving both the slot pool and the CoDel controllers with it forces an above-target
    sojourn and advances past the CoDel interval between samples, so a queued request is shed
    by CoDel by construction rather than by racing the wall clock.
    """

    def __init__(self, *, step: float) -> None:
        self._step = step
        self._now = 0.0

    def __call__(self) -> float:
        value = self._now
        self._now += self._step
        return value


class _FakeLoadSignal:
    """Hand-set database-stress signal."""

    def __init__(self, *, ratio: float, samples: int) -> None:
        self._ratio = ratio
        self._samples = samples

    def stress_ratio_median(self) -> float:
        return self._ratio

    def sample_count(self) -> int:
        return self._samples


def _build(  # noqa: PLR0913
    *,
    ratio: float,
    samples: int,
    rng_value: float = 0.0,
    max_concurrency: int = 1,
    min_samples: int = 1,
    observers: list[AdmissionObserver] | None = None,
    stress_exempt_priorities: frozenset[Priority] = frozenset(),
) -> tuple[AdmissionController, PrioritySlotPool]:
    slot_pool = PrioritySlotPool(max_concurrency=max_concurrency, observers=[], clock=_StepClock(step=1.0))
    # Neutralise the per-class CoDel target so nothing but the signal under test differs.
    codel_clock = _StepClock(step=1.0)
    controller = AdmissionController(
        slot_pool=slot_pool,
        codel_priority_map={
            priority: CoDelController(target=0.005, interval=1.0, clock=codel_clock) for priority in Priority
        },
        backstop_max_waiters=dict.fromkeys(Priority, 1000),
        stress_signal=_FakeLoadSignal(ratio=ratio, samples=samples),
        stress_thresholds=_THRESHOLDS,
        stress_exempt_priorities=stress_exempt_priorities,
        stress_min_samples=min_samples,
        retry_policy=RetryAfterPolicy(observers=[]),
        observers=observers if observers is not None else [],
        rng=lambda: rng_value,
    )
    return controller, slot_pool


@dataclass
class _TierCase:
    name: str
    ratio: float
    threshold: float
    expected: int


_TIER_CASES = [
    _TierCase(name="below_trigger_is_untiered", ratio=0.5, threshold=1.0, expected=0),
    _TierCase(name="at_trigger_is_mild", ratio=1.0, threshold=1.0, expected=1),
    _TierCase(name="just_under_2x_is_mild", ratio=1.9, threshold=1.0, expected=1),
    _TierCase(name="at_2x_is_moderate", ratio=2.0, threshold=1.0, expected=2),
    _TierCase(name="just_under_5x_is_moderate", ratio=4.9, threshold=1.0, expected=2),
    _TierCase(name="at_5x_is_severe", ratio=5.0, threshold=1.0, expected=3),
    _TierCase(name="far_past_trigger_is_severe", ratio=100.0, threshold=1.0, expected=3),
    _TierCase(name="scales_with_threshold", ratio=40.0, threshold=20.0, expected=2),
    _TierCase(name="non_positive_threshold_is_untiered", ratio=10.0, threshold=0.0, expected=0),
]


@pytest.mark.parametrize("case", _TIER_CASES, ids=[case.name for case in _TIER_CASES])
def test_stress_tier(case: _TierCase) -> None:
    assert stress_tier(ratio=case.ratio, threshold=case.threshold) == case.expected


def test_shed_fraction_escalates_by_tier() -> None:
    # The whole schedule, so an accidental edit to one entry fails rather than passing silently.
    assert {tier: stress_shed_fraction(tier=tier) for tier in (0, 1, 2, 3)} == {0: 0.0, 1: 0.20, 2: 0.50, 3: 0.80}


@dataclass
class _StressCase:
    name: str
    ratio: float
    priority: Priority
    rng_value: float
    expect_shed: bool
    samples: int = 100


_STRESS_CASES = [
    # LOW trigger is 5x. ratio 7 -> 1.4x -> mild 20%.
    _StressCase(
        name="low_mild_sheds_when_draw_below_fraction",
        ratio=7.0,
        priority=Priority.LOW,
        rng_value=0.1,
        expect_shed=True,
    ),
    _StressCase(
        name="low_mild_admits_when_draw_above_fraction",
        ratio=7.0,
        priority=Priority.LOW,
        rng_value=0.5,
        expect_shed=False,
    ),
    # ratio 12 -> 2.4x -> moderate 50%.
    _StressCase(name="low_moderate_sheds", ratio=12.0, priority=Priority.LOW, rng_value=0.4, expect_shed=True),
    _StressCase(name="low_moderate_admits", ratio=12.0, priority=Priority.LOW, rng_value=0.6, expect_shed=False),
    # ratio 30 -> 6x -> severe 80%.
    _StressCase(name="low_severe_sheds", ratio=30.0, priority=Priority.LOW, rng_value=0.7, expect_shed=True),
    _StressCase(
        name="low_severe_admits_above_80pct", ratio=30.0, priority=Priority.LOW, rng_value=0.85, expect_shed=False
    ),
    # Below the trigger nothing is shed, whatever the draw.
    _StressCase(name="low_below_trigger_admits", ratio=4.0, priority=Priority.LOW, rng_value=0.0, expect_shed=False),
    # Same ratio 30 is severe for LOW, only mild for MEDIUM (trigger 20x -> 1.5x), and below
    # HIGH's trigger (100x) entirely — the trigger is per class.
    _StressCase(name="medium_mild_sheds", ratio=30.0, priority=Priority.MEDIUM, rng_value=0.1, expect_shed=True),
    _StressCase(
        name="medium_mild_admits_above_fraction", ratio=30.0, priority=Priority.MEDIUM, rng_value=0.5, expect_shed=False
    ),
    _StressCase(name="high_below_trigger_admits", ratio=30.0, priority=Priority.HIGH, rng_value=0.0, expect_shed=False),
    # Extreme ratio but too few samples to trust the floor yet.
    _StressCase(
        name="cold_window_admits", ratio=1000.0, priority=Priority.LOW, rng_value=0.0, expect_shed=False, samples=0
    ),
]


@pytest.mark.parametrize("case", _STRESS_CASES, ids=[case.name for case in _STRESS_CASES])
async def test_stress_sheds_a_fraction_without_queueing(case: _StressCase) -> None:
    """Stress sheds a graduated fraction of a class on its own, with no slot contention.

    Ample capacity means requests never queue, so CoDel never fires: the stress schedule and the
    random draw decide the outcome, and the tiered triggers decide which classes are affected.
    """
    controller, _ = _build(ratio=case.ratio, samples=case.samples, rng_value=case.rng_value, max_concurrency=10)

    result = await controller.admit(priority=case.priority)
    if isinstance(result, Admitted):
        controller.release(acquisition=result.acquisition)
        assert case.expect_shed is False
    else:
        assert case.expect_shed is True
        assert result.reason == RejectionReason.STRESS


async def _second_follower(
    controller: AdmissionController, slot_pool: PrioritySlotPool, *, priority: Priority
) -> Admitted | Rejected:
    """Run holder + two queued followers of one class; return the second follower's decision.

    Draining the holder admits the first follower (it only arms the CoDel interval); draining
    that one pushes the second past the drop threshold, so CoDel wants to shed it.
    """
    holder = await controller.admit(priority=priority)
    assert isinstance(holder, Admitted)

    follower_a = asyncio.create_task(controller.admit(priority=priority))
    follower_b = asyncio.create_task(controller.admit(priority=priority))
    while slot_pool.waiters(priority=priority) < 2:  # noqa: ASYNC110
        await asyncio.sleep(0)

    controller.release(acquisition=holder.acquisition)
    result_a = await follower_a
    assert isinstance(result_a, Admitted)
    controller.release(acquisition=result_a.acquisition)

    result_b = await follower_b
    if isinstance(result_b, Admitted):
        controller.release(acquisition=result_b.acquisition)
    return result_b


async def test_codel_sheds_independent_of_stress() -> None:
    """With the stress signal quiet, a sojourn overrun still sheds — reported as CoDel."""
    controller, slot_pool = _build(ratio=1.0, samples=100)

    result = await _second_follower(controller, slot_pool, priority=Priority.LOW)

    assert isinstance(result, Rejected)
    assert result.reason == RejectionReason.CODEL


async def test_stress_never_sheds_an_exempt_priority() -> None:
    """An exempt class is admitted far past its trigger, while a class that is not exempt still sheds at that ratio."""
    # ratio 1000 is 10x HIGH's trigger and 200x LOW's: severe for both, with the draw forced below the 80% fraction.
    controller, _ = _build(
        ratio=1000.0,
        samples=100,
        rng_value=0.0,
        max_concurrency=10,
        stress_exempt_priorities=frozenset({Priority.HIGH}),
    )

    high = await controller.admit(priority=Priority.HIGH)
    assert isinstance(high, Admitted)
    controller.release(acquisition=high.acquisition)

    low = await controller.admit(priority=Priority.LOW)
    assert isinstance(low, Rejected)
    assert low.reason == RejectionReason.STRESS


async def test_codel_sheds_an_exempt_priority_with_the_retry_after_of_its_stress_tier() -> None:
    """CoDel still sheds an exempt class, and its Retry-After still follows the stress tier of that class."""
    # ratio 60 is 12x LOW's trigger, the severe tier with a 10s hint: without the exemption the holder itself is shed.
    controller, slot_pool = _build(ratio=60.0, samples=100, stress_exempt_priorities=frozenset({Priority.LOW}))

    result = await _second_follower(controller, slot_pool, priority=Priority.LOW)

    assert isinstance(result, Rejected)
    assert result.reason == RejectionReason.CODEL
    assert result.retry_after == 10


async def test_retry_after_reflects_per_priority_stress_tier() -> None:
    """The shed Retry-After uses the same per-priority tier as the drop fraction.

    The same ratio lands on a different tier per class because each class's trigger differs, so
    the advised wait tracks the class, not a single global level.
    """
    # LOW trigger is 5. ratio 60 -> 12x -> severe (tier 3) -> level-3 base (10s, default policy).
    low_controller, _ = _build(ratio=60.0, samples=100, rng_value=0.0, max_concurrency=10)
    low = await low_controller.admit(priority=Priority.LOW)
    assert isinstance(low, Rejected)
    assert low.reason == RejectionReason.STRESS
    assert low.retry_after == 10

    # MEDIUM trigger is 20. Same ratio 60 -> 3x -> moderate (tier 2) -> level-2 base (5s).
    medium_controller, _ = _build(ratio=60.0, samples=100, rng_value=0.0, max_concurrency=10)
    medium = await medium_controller.admit(priority=Priority.MEDIUM)
    assert isinstance(medium, Rejected)
    assert medium.reason == RejectionReason.STRESS
    assert medium.retry_after == 5


async def test_stress_sheds_before_queueing_for_a_slot() -> None:
    """A stressed request is shed before it waits for a slot, so a saturated pool never queues it.

    A single slot is held by an admitted HIGH request (below its 100x trigger at 30x). A LOW
    request is severely stressed at 30x (6x its 5x trigger, an 80% fraction) with the draw forced
    below it: were stress evaluated after acquisition it would block behind the held slot, but it
    is shed on the fast path instead — reported as stress, with the waiter queue left empty.
    """
    controller, slot_pool = _build(ratio=30.0, samples=100, rng_value=0.0, max_concurrency=1)

    holder = await controller.admit(priority=Priority.HIGH)
    assert isinstance(holder, Admitted)
    assert slot_pool.available == 0

    result = await controller.admit(priority=Priority.LOW)

    assert isinstance(result, Rejected)
    assert result.reason == RejectionReason.STRESS
    # The shed took the fast path: the request never enqueued behind the held slot.
    assert slot_pool.waiters(priority=Priority.LOW) == 0

    controller.release(acquisition=holder.acquisition)


async def test_admitted_request_emits_offered_sojourn_admitted() -> None:
    observer = RecordingAdmissionObserver()
    controller, _ = _build(ratio=1.0, samples=100, max_concurrency=1, observers=[observer])

    assert isinstance(await controller.admit(priority=Priority.MEDIUM), Admitted)

    assert observer.events == [
        ("offered", Priority.MEDIUM),
        ("sojourn", Priority.MEDIUM),
        ("admitted", Priority.MEDIUM),
    ]
    # The fast path acquires without waiting, so the reported sojourn is zero rather than absent.
    assert observer.sojourns == [0.0]


async def test_shed_request_emits_offered_then_rejected_only() -> None:
    observer = RecordingAdmissionObserver()
    # LOW's trigger is 5; at 10x that is tier 2 (a 50% fraction) and the draw is forced below it.
    controller, _ = _build(ratio=50.0, samples=100, rng_value=0.0, max_concurrency=1, observers=[observer])

    assert isinstance(await controller.admit(priority=Priority.LOW), Rejected)

    # A request shed before it reaches the pool has no sojourn to report and was never admitted.
    assert observer.events == [("offered", Priority.LOW), ("rejected:stress", Priority.LOW)]
    assert observer.sojourns == []


async def test_failing_observer_does_not_affect_the_decision() -> None:
    survivor = RecordingAdmissionObserver()
    # The failing sink is ordered first, so a shared guard would swallow the survivor too.
    controller, slot_pool = _build(
        ratio=1.0, samples=100, max_concurrency=1, observers=[FailingAdmissionObserver(), survivor]
    )

    result = await controller.admit(priority=Priority.HIGH)

    assert isinstance(result, Admitted)
    # Isolation is per observer: the sink behind the failing one saw every event.
    assert survivor.events == [
        ("offered", Priority.HIGH),
        ("sojourn", Priority.HIGH),
        ("admitted", Priority.HIGH),
    ]

    # A failing sink mid-decision must not strand the slot it was holding.
    controller.release(acquisition=result.acquisition)
    assert slot_pool.available == slot_pool.max_concurrency
