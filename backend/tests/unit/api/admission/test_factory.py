from __future__ import annotations

import pytest

from infrahub import config
from infrahub.api.admission.controller import Admitted
from infrahub.api.admission.factory import build_admission_controller
from infrahub.api.admission.priority import Priority
from infrahub.database import load_signal_registry
from infrahub.database.load_signal import ReferenceQueryLoadTracker
from infrahub.workflows.constants import WorkflowPriority

# At its top tier stress sheds 80% of the requests of a class, at random, so in this many admissions a class that
# stress gates is both admitted and shed, except with a probability below 1e-9.
_ADMISSIONS = 100


@pytest.fixture
def severely_stressed_tracker(monkeypatch: pytest.MonkeyPatch) -> ReferenceQueryLoadTracker:
    # A clock that never advances keeps every sample inside the window.
    tracker = ReferenceQueryLoadTracker(observers=[], clock=lambda: 0.0)
    # A 1 ms floor and a 1 s median give a ratio of 1000, at least 10x the default trigger of every class.
    tracker.record(0.001)
    for _ in range(10):
        tracker.record(1.0)
    monkeypatch.setattr(load_signal_registry, "_reference_query_load_tracker", tracker)
    return tracker


async def _outcomes(*, writer_read_priorities: list[WorkflowPriority], priority: Priority) -> set[str]:
    settings = config.SETTINGS.active_settings
    settings = settings.model_copy(
        update={"database": settings.database.model_copy(update={"writer_read_priorities": writer_read_priorities})}
    )
    controller = build_admission_controller(
        settings=settings, admission_observers=[], slot_pool_observers=[], retry_policy_observers=[]
    )

    outcomes: set[str] = set()
    for _ in range(_ADMISSIONS):
        decision = await controller.admit(priority=priority)
        if isinstance(decision, Admitted):
            controller.release(acquisition=decision.acquisition)
            outcomes.add("admitted")
        else:
            outcomes.add(decision.reason.value)
    return outcomes


@pytest.mark.usefixtures("severely_stressed_tracker")
async def test_writer_read_priority_is_not_shed_for_stress() -> None:
    assert await _outcomes(writer_read_priorities=[WorkflowPriority.HIGH], priority=Priority.HIGH) == {"admitted"}


@pytest.mark.usefixtures("severely_stressed_tracker")
async def test_priority_not_listed_is_shed_for_stress() -> None:
    assert await _outcomes(writer_read_priorities=[WorkflowPriority.HIGH], priority=Priority.MEDIUM) == {
        "admitted",
        "stress",
    }
