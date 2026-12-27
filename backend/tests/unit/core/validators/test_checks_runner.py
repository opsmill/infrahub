"""Unit tests for the validator checks-runner's event emission.

These pin down which validator lifecycle events the checks-runner emits, and — importantly —
which it does not. See the test docstring for why the ``started``/terminal split matters.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import ValidatorConclusion, ValidatorState
from infrahub.core.validators.checks_runner import run_checks_and_update_validator, run_checks_until_drained
from infrahub.events.validator_action import ValidatorFailedEvent, ValidatorPassedEvent, ValidatorStartedEvent
from tests.adapters.event import MemoryInfrahubEvent

if TYPE_CHECKING:
    from collections.abc import Coroutine

    from infrahub_sdk.protocols import CoreValidator


@dataclass
class _Attr:
    """Mutable stand-in for an SDK node attribute, exposing a single ``value``."""

    value: object | None = None


class FakeValidator:
    """Minimal stand-in for an SDK ``CoreValidator``.

    Which events fire depends only on the check results, not on persistence, so a fake with a
    no-op ``save`` is enough — no real node or live API needed.
    """

    def __init__(self, *, validator_id: str, kind: str) -> None:
        self.id = validator_id
        self._kind = kind
        self.state = _Attr()
        self.conclusion = _Attr(ValidatorConclusion.UNKNOWN.value)
        self.started_at = _Attr()
        self.completed_at = _Attr()
        self.save_count = 0
        self.saved_conclusions: list[object | None] = []

    def get_kind(self) -> str:
        return self._kind

    async def save(self) -> None:
        self.save_count += 1
        self.saved_conclusions.append(self.conclusion.value)


async def _check(result: ValidatorConclusion | Exception) -> ValidatorConclusion:
    if isinstance(result, Exception):
        raise result
    return result


@dataclass
class CheckRunnerCase:
    name: str
    check_results: list[ValidatorConclusion | Exception]
    expected_events: list[type]
    expected_conclusion: str


CASES = [
    CheckRunnerCase(
        name="no_checks_concludes_success",
        check_results=[],
        expected_events=[ValidatorPassedEvent],
        expected_conclusion=ValidatorConclusion.SUCCESS.value,
    ),
    CheckRunnerCase(
        name="all_checks_pass",
        check_results=[ValidatorConclusion.SUCCESS, ValidatorConclusion.SUCCESS],
        expected_events=[ValidatorPassedEvent],
        expected_conclusion=ValidatorConclusion.SUCCESS.value,
    ),
    CheckRunnerCase(
        name="a_failing_check_fails_the_validator",
        check_results=[ValidatorConclusion.SUCCESS, ValidatorConclusion.FAILURE],
        expected_events=[ValidatorFailedEvent],
        expected_conclusion=ValidatorConclusion.FAILURE.value,
    ),
    CheckRunnerCase(
        name="a_check_that_raises_fails_the_validator",
        check_results=[ValidatorConclusion.SUCCESS, RuntimeError("The check flow run failed")],
        expected_events=[ValidatorFailedEvent],
        expected_conclusion=ValidatorConclusion.FAILURE.value,
    ),
    CheckRunnerCase(
        name="a_raising_check_and_a_failing_check_emit_one_failed_event",
        check_results=[RuntimeError("The check flow run failed"), ValidatorConclusion.FAILURE],
        expected_events=[ValidatorFailedEvent],
        expected_conclusion=ValidatorConclusion.FAILURE.value,
    ),
]


def _make_context() -> InfrahubContext:
    return InfrahubContext(
        branch=BranchContext(name="main", id="00000000-0000-0000-0000-000000000000"),
        account=AccountSession(account_id="00000000-0000-0000-0000-000000000001", auth_type=AuthType.API),
    )


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
async def test_run_checks_and_update_validator_emits_terminal_event_but_never_started(
    case: CheckRunnerCase,
) -> None:
    """The checks-runner emits a terminal (passed/failed) event but never a ``started`` event.

    ``started`` comes from a separate step, so a validator that concludes without going through
    this function emits ``started`` but no terminal event — which is why a successful validator
    can be counted in ``checks_started`` yet not ``checks_passed``.
    """
    event_service = MemoryInfrahubEvent()
    validator = FakeValidator(validator_id="18b00000-0000-0000-0000-0000000000aa", kind="CoreDataValidator")
    checks = cast(
        "list[Coroutine[Any, None, ValidatorConclusion]]",
        [_check(result) for result in case.check_results],
    )

    await run_checks_and_update_validator(
        checks=checks,
        validator=cast("CoreValidator", validator),
        context=_make_context(),
        event_service=event_service,
        proposed_change_id="18b00000-0000-0000-0000-0000000000bb",
    )

    emitted = [type(event) for event in event_service.events]
    assert emitted == case.expected_events
    # The crux: the checks-runner is the sole emitter of terminal events and never emits started.
    assert ValidatorStartedEvent not in emitted
    # The validator did complete — so a completed-successfully validator still emits no started.
    assert validator.state.value == ValidatorState.COMPLETED.value
    assert validator.conclusion.value == case.expected_conclusion


class FailingSaveValidator(FakeValidator):
    async def save(self) -> None:
        raise RuntimeError("The validator could not be saved")


async def test_run_checks_until_drained_starts_the_checks_once_the_validator_is_in_progress() -> None:
    validator = FakeValidator(validator_id="18b00000-0000-0000-0000-0000000000cc", kind="CoreUserValidator")
    states_at_check_start: list[object | None] = []

    async def check() -> ValidatorConclusion:
        states_at_check_start.append(validator.state.value)
        return ValidatorConclusion.SUCCESS

    await run_checks_until_drained(
        checks=[check(), check()],
        validator=cast("CoreValidator", validator),
        context=_make_context(),
        event_service=MemoryInfrahubEvent(),
        proposed_change_id="18b00000-0000-0000-0000-0000000000dd",
    )

    assert states_at_check_start == [ValidatorState.IN_PROGRESS.value, ValidatorState.IN_PROGRESS.value]
    assert validator.state.value == ValidatorState.COMPLETED.value


async def test_run_checks_until_drained_runs_no_check_when_the_validator_cannot_start() -> None:
    validator = FailingSaveValidator(validator_id="18b00000-0000-0000-0000-0000000000ee", kind="CoreUserValidator")
    started: list[str] = []

    async def check() -> ValidatorConclusion:
        started.append("check")
        return ValidatorConclusion.SUCCESS

    with pytest.raises(RuntimeError, match=r"^The validator could not be saved$"):
        await run_checks_until_drained(
            checks=[check()],
            validator=cast("CoreValidator", validator),
            context=_make_context(),
            event_service=MemoryInfrahubEvent(),
            proposed_change_id="18b00000-0000-0000-0000-0000000000ff",
        )

    assert started == []


@dataclass
class KeepsFailureCase:
    name: str
    check_results: list[ValidatorConclusion | Exception]
    keeps_failure: bool
    expected_conclusion: str
    expected_events: list[type]


KEEPS_FAILURE_CASES = [
    KeepsFailureCase(
        name="passing_checks_keep_a_failure_that_remains_outside_the_run",
        check_results=[ValidatorConclusion.SUCCESS, ValidatorConclusion.SUCCESS],
        keeps_failure=True,
        expected_conclusion=ValidatorConclusion.FAILURE.value,
        expected_events=[ValidatorFailedEvent],
    ),
    KeepsFailureCase(
        name="no_check_keeps_a_failure_that_remains_outside_the_run",
        check_results=[],
        keeps_failure=True,
        expected_conclusion=ValidatorConclusion.FAILURE.value,
        expected_events=[ValidatorFailedEvent],
    ),
    KeepsFailureCase(
        name="a_failing_check_and_a_kept_failure_emit_one_failed_event",
        check_results=[ValidatorConclusion.FAILURE],
        keeps_failure=True,
        expected_conclusion=ValidatorConclusion.FAILURE.value,
        expected_events=[ValidatorFailedEvent],
    ),
    KeepsFailureCase(
        name="passing_checks_conclude_success_without_a_kept_failure",
        check_results=[ValidatorConclusion.SUCCESS, ValidatorConclusion.SUCCESS],
        keeps_failure=False,
        expected_conclusion=ValidatorConclusion.SUCCESS.value,
        expected_events=[ValidatorPassedEvent],
    ),
]


@pytest.mark.parametrize("case", KEEPS_FAILURE_CASES, ids=lambda case: case.name)
async def test_run_checks_until_drained_keeps_the_validator_failed_while_a_failed_result_remains(
    case: KeepsFailureCase,
) -> None:
    event_service = MemoryInfrahubEvent()
    validator = FakeValidator(validator_id="18b00000-0000-0000-0000-0000000000a1", kind="CoreUserValidator")

    await run_checks_until_drained(
        checks=[_check(result) for result in case.check_results],
        validator=cast("CoreValidator", validator),
        context=_make_context(),
        event_service=event_service,
        proposed_change_id="18b00000-0000-0000-0000-0000000000a2",
        keeps_failure=case.keeps_failure,
    )

    assert [type(event) for event in event_service.events] == case.expected_events
    assert validator.state.value == ValidatorState.COMPLETED.value
    assert validator.conclusion.value == case.expected_conclusion
    if case.keeps_failure:
        # The validator already shows the kept failure while its checks run.
        assert validator.saved_conclusions[0] == ValidatorConclusion.FAILURE.value
