from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaChangeStatus
from infrahub.core.schema_change.models import SchemaChange
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.schema_change.staging.apply_gate import GatedStagedSchemaChange, StagedApplyGate
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    StagedSchemaChangeApplyUnfinishedError,
    StagedSchemaChangeNotFoundError,
    StagedSchemaChangeReplacedError,
)
from tests.unit.core.schema_change.staging.helpers import (
    ApplyStateReadCall,
    FixedApplyStateReader,
    FixedStagedSchemaChangeReader,
    RunningApplicationStateReader,
    SteppingClock,
)

if TYPE_CHECKING:
    from infrahub.core.schema_change.protocols import ApplyStateReader

BRANCH_NAME = "device-serials"
SCHEMA_CHANGE_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
STAGED_AT = "2026-03-02T09:00:00.000000Z"
APPLY_STARTED_AT = Timestamp("2026-03-03T09:58:00.000000Z")
NOW = Timestamp("2026-03-03T10:00:00.000000Z")
APPLY_RUNNING = f"An apply of the schema change staged on branch '{BRANCH_NAME}' is running."
APPLY_ENDED = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' was running when this request ran, and has ended "
    "since. Retry the request."
)
NEW_SCHEMA_CHANGE_ID = "5c7e9a11-3333-4b6c-8d2e-4f6a8b0c1d2e"
NO_STAGED_CHANGE = f"No schema change is staged on branch '{BRANCH_NAME}'."
REPLACED = (
    f"The schema change '{NEW_SCHEMA_CHANGE_ID}' is not the one staged on branch '{BRANCH_NAME}'. "
    "Read the staged schema change of the branch again, and review it before you apply or discard it."
)
APPLY_STOPPED = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' stopped before it ended. "
    f"Run 'infrahub recover apply {BRANCH_NAME}' to roll it back."
)
APPLY_LEFT_RUNNING = (
    f"An earlier apply of the schema change staged on branch '{BRANCH_NAME}' is still recorded as running, "
    f"but it no longer holds the lock of the apply. Run 'infrahub recover apply {BRANCH_NAME} --force' to roll it back."
)
APPLY_LOCK_LEFT = (
    f"A worker that stopped still holds the lock of the apply of the schema change staged on branch '{BRANCH_NAME}'. "
    f"Wait until the lock cleanup task deletes the lock, or run 'infrahub recover apply {BRANCH_NAME}' to clear it now."
)


def build_staged(running_apply_started_at: Timestamp | None) -> StagedSchemaChangeState:
    return StagedSchemaChangeState(
        schema_change=SchemaChange(
            uuid=SCHEMA_CHANGE_ID,
            branch=BRANCH_NAME,
            status=SchemaChangeStatus.STAGED,
            source=SchemaChangeSource.USER,
            summary="Add the serial of a device",
            format_version=1,
            created_at=STAGED_AT,
            created_by=USER_ID,
            updated_at=STAGED_AT,
            updated_by=USER_ID,
        ),
        operations=(),
        running_apply_started_at=running_apply_started_at,
    )


STAGED = build_staged(running_apply_started_at=None)
STAGED_WITH_A_RUNNING_APPLY = build_staged(running_apply_started_at=APPLY_STARTED_AT)


def build_gate(*, staged: StagedSchemaChangeState | None, state_reader: ApplyStateReader) -> StagedApplyGate:
    return StagedApplyGate(
        schema_changes=FixedStagedSchemaChangeReader(staged={} if staged is None else {BRANCH_NAME: staged}),
        apply_state_reader=state_reader,
        clock=SteppingClock(start=NOW, step_seconds=0),
    )


@dataclass(frozen=True)
class GateReadCase:
    name: str
    staged: StagedSchemaChangeState | None
    holds_apply_lock: bool
    expected: GatedStagedSchemaChange | None
    expected_state_reads: list[ApplyStateReadCall]


GATE_READ_CASES: list[GateReadCase] = [
    GateReadCase(
        name="no_staged_change",
        staged=None,
        holds_apply_lock=False,
        expected=None,
        expected_state_reads=[],
    ),
    GateReadCase(
        name="staged_change_without_a_running_apply_read_without_the_apply_lock",
        staged=STAGED,
        holds_apply_lock=False,
        expected=GatedStagedSchemaChange(staged=STAGED, refusal=APPLY_STOPPED),
        expected_state_reads=[ApplyStateReadCall(branch=BRANCH_NAME, running_apply_started_at=None, now=NOW)],
    ),
    GateReadCase(
        name="staged_change_without_a_running_apply_read_under_the_apply_lock",
        staged=STAGED,
        holds_apply_lock=True,
        expected=GatedStagedSchemaChange(staged=STAGED, refusal=None),
        expected_state_reads=[],
    ),
    GateReadCase(
        name="running_apply_read_without_the_apply_lock",
        staged=STAGED_WITH_A_RUNNING_APPLY,
        holds_apply_lock=False,
        expected=GatedStagedSchemaChange(staged=STAGED_WITH_A_RUNNING_APPLY, refusal=APPLY_STOPPED),
        expected_state_reads=[
            ApplyStateReadCall(branch=BRANCH_NAME, running_apply_started_at=APPLY_STARTED_AT, now=NOW)
        ],
    ),
    GateReadCase(
        name="running_apply_read_under_the_apply_lock",
        staged=STAGED_WITH_A_RUNNING_APPLY,
        holds_apply_lock=True,
        expected=GatedStagedSchemaChange(staged=STAGED_WITH_A_RUNNING_APPLY, refusal=APPLY_LEFT_RUNNING),
        expected_state_reads=[],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in GATE_READ_CASES])
async def test_read_refuses_with_the_state_of_the_running_apply_and_reads_it_only_without_the_apply_lock(
    case: GateReadCase,
) -> None:
    state_reader = FixedApplyStateReader(state=StagedApplyState.STOPPED)
    gate = build_gate(staged=case.staged, state_reader=state_reader)

    gated = await gate.read(branch_name=BRANCH_NAME, holds_apply_lock=case.holds_apply_lock)

    assert gated == case.expected
    assert state_reader.calls == case.expected_state_reads


async def test_refuse_unfinished_apply_returns_the_staged_change_when_no_apply_refuses_it() -> None:
    gate = build_gate(staged=STAGED, state_reader=FixedApplyStateReader(state=StagedApplyState.NONE))

    assert await gate.refuse_unfinished_apply(branch_name=BRANCH_NAME) == STAGED


async def test_refuse_unfinished_apply_raises_the_refusal_of_a_lock_left_by_a_stopped_worker() -> None:
    gate = build_gate(staged=STAGED, state_reader=FixedApplyStateReader(state=StagedApplyState.LOCK_LEFT))

    with pytest.raises(StagedSchemaChangeApplyUnfinishedError, match=f"^{re.escape(APPLY_LOCK_LEFT)}$"):
        await gate.refuse_unfinished_apply(branch_name=BRANCH_NAME)


async def test_refuse_unfinished_apply_raises_the_refusal_of_the_state_of_the_apply() -> None:
    gate = build_gate(
        staged=STAGED_WITH_A_RUNNING_APPLY, state_reader=FixedApplyStateReader(state=StagedApplyState.RUNNING)
    )

    with pytest.raises(StagedSchemaChangeApplyUnfinishedError, match=f"^{re.escape(APPLY_RUNNING)}$"):
        await gate.refuse_unfinished_apply(branch_name=BRANCH_NAME)


@dataclass(frozen=True)
class FoundRunningCase:
    name: str
    staged: StagedSchemaChangeState
    state: StagedApplyState
    expected_message: str


FOUND_RUNNING_CASES: list[FoundRunningCase] = [
    FoundRunningCase(
        name="apply_that_ended_before_the_read",
        staged=STAGED,
        state=StagedApplyState.NONE,
        expected_message=APPLY_ENDED,
    ),
    FoundRunningCase(
        name="apply_that_the_read_finds_stopped",
        staged=STAGED_WITH_A_RUNNING_APPLY,
        state=StagedApplyState.STOPPED,
        expected_message=APPLY_STOPPED,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FOUND_RUNNING_CASES])
async def test_refuse_apply_found_running_raises_the_state_that_the_read_finds_or_an_apply_that_ended(
    case: FoundRunningCase,
) -> None:
    gate = build_gate(staged=case.staged, state_reader=FixedApplyStateReader(state=case.state))

    with pytest.raises(StagedSchemaChangeApplyUnfinishedError, match=f"^{re.escape(case.expected_message)}$"):
        await gate.refuse_apply_found_running(branch_name=BRANCH_NAME)


async def test_read_reviewed_returns_the_staged_change_that_the_user_reviewed() -> None:
    gate = build_gate(staged=STAGED, state_reader=RunningApplicationStateReader())

    assert await gate.read_reviewed(branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID) == STAGED


@dataclass(frozen=True)
class ReadReviewedRefusalCase:
    name: str
    staged: StagedSchemaChangeState | None
    schema_change_id: str
    error: type[Exception]
    expected_message: str


READ_REVIEWED_REFUSAL_CASES: list[ReadReviewedRefusalCase] = [
    ReadReviewedRefusalCase(
        name="running_apply",
        staged=STAGED_WITH_A_RUNNING_APPLY,
        schema_change_id=SCHEMA_CHANGE_ID,
        error=StagedSchemaChangeApplyUnfinishedError,
        expected_message=APPLY_RUNNING,
    ),
    ReadReviewedRefusalCase(
        name="no_staged_change",
        staged=None,
        schema_change_id=SCHEMA_CHANGE_ID,
        error=StagedSchemaChangeNotFoundError,
        expected_message=NO_STAGED_CHANGE,
    ),
    ReadReviewedRefusalCase(
        name="another_staged_change",
        staged=STAGED,
        schema_change_id=NEW_SCHEMA_CHANGE_ID,
        error=StagedSchemaChangeReplacedError,
        expected_message=REPLACED,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in READ_REVIEWED_REFUSAL_CASES])
async def test_read_reviewed_refuses_an_unfinished_apply_a_missing_change_and_another_change(
    case: ReadReviewedRefusalCase,
) -> None:
    gate = build_gate(staged=case.staged, state_reader=RunningApplicationStateReader())

    with pytest.raises(case.error, match=f"^{re.escape(case.expected_message)}$"):
        await gate.read_reviewed(branch_name=BRANCH_NAME, schema_change_id=case.schema_change_id)
