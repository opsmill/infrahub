from __future__ import annotations

import re
from dataclasses import dataclass

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaChangeStatus
from infrahub.core.schema_change.models import SchemaChange
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.schema_change.staging.apply_gate import GatedStagedSchemaChange, StagedApplyGate
from infrahub.core.schema_change.staging.apply_lock_reader import StagedApplyLock, StagedApplyLockStatus
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    StagedSchemaChangeApplyUnfinishedError,
    StagedSchemaChangeNotFoundError,
    StagedSchemaChangeReplacedError,
)
from tests.unit.core.schema_change.staging.helpers import (
    ABSENT_APPLY_LOCK,
    FixedApplyLockReader,
    FixedBranchReader,
    FixedStagedSchemaChangeReader,
    build_running_application_lock_reader,
)

BRANCH_NAME = "device-serials"
SCHEMA_CHANGE_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
STAGED_AT = "2026-03-02T09:00:00.000000Z"
APPLY_STARTED_AT = Timestamp("2026-03-03T09:58:00.000000Z")
STOPPED_WORKER_ID = "task-worker-2"
APPLY_RUNNING = f"An apply of the schema change staged on branch '{BRANCH_NAME}' is running."
APPLY_ENDED = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' was running when this request ran, and has ended "
    "since. Retry the request."
)
APPLY_STOPPED_WITHOUT_LOCK = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' stopped before it ended, "
    f"and no worker holds its lock. Run 'infrahub recover apply {BRANCH_NAME} --force' to roll it back."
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


HELD_LOCK = StagedApplyLock(status=StagedApplyLockStatus.HELD, worker_id=STOPPED_WORKER_ID)
LEFT_LOCK = StagedApplyLock(status=StagedApplyLockStatus.LEFT, worker_id=STOPPED_WORKER_ID)


def build_gate(
    *,
    staged: StagedSchemaChangeState | None,
    lock_reader: FixedApplyLockReader,
    branch_status: BranchStatus = BranchStatus.OPEN,
) -> StagedApplyGate:
    return StagedApplyGate(
        schema_changes=FixedStagedSchemaChangeReader(staged={} if staged is None else {BRANCH_NAME: staged}),
        branch_reader=FixedBranchReader(branches=[Branch(name=BRANCH_NAME, status=branch_status)], journal=[]),
        lock_reader=lock_reader,
    )


@dataclass(frozen=True)
class GateReadCase:
    name: str
    staged: StagedSchemaChangeState | None
    expected_refusal: str | None
    lock: StagedApplyLock = ABSENT_APPLY_LOCK
    branch_status: BranchStatus = BranchStatus.OPEN
    is_held_by_current_task: bool = False
    is_in_grace_period: bool = False
    is_lock_read: bool = True


GATE_READ_CASES: list[GateReadCase] = [
    GateReadCase(
        name="branch_whose_apply_failed",
        staged=STAGED_WITH_A_RUNNING_APPLY,
        branch_status=BranchStatus.APPLY_FAILED,
        is_held_by_current_task=True,
        expected_refusal=APPLY_STOPPED,
        is_lock_read=False,
    ),
    GateReadCase(
        name="no_running_apply_read_by_the_holder_of_the_apply_lock",
        staged=STAGED,
        lock=LEFT_LOCK,
        is_held_by_current_task=True,
        expected_refusal=None,
        is_lock_read=False,
    ),
    GateReadCase(
        name="running_apply_read_by_the_holder_of_the_apply_lock",
        staged=STAGED_WITH_A_RUNNING_APPLY,
        is_held_by_current_task=True,
        is_in_grace_period=True,
        expected_refusal=APPLY_LEFT_RUNNING,
        is_lock_read=False,
    ),
    GateReadCase(
        name="running_apply_inside_the_grace_period",
        staged=STAGED_WITH_A_RUNNING_APPLY,
        lock=LEFT_LOCK,
        is_in_grace_period=True,
        expected_refusal=APPLY_RUNNING,
        is_lock_read=False,
    ),
    GateReadCase(
        name="running_apply_whose_lock_is_held",
        staged=STAGED_WITH_A_RUNNING_APPLY,
        lock=HELD_LOCK,
        expected_refusal=APPLY_RUNNING,
    ),
    GateReadCase(
        name="running_apply_whose_lock_a_stopped_worker_left",
        staged=STAGED_WITH_A_RUNNING_APPLY,
        lock=LEFT_LOCK,
        expected_refusal=APPLY_STOPPED,
    ),
    GateReadCase(
        name="running_apply_without_a_lock",
        staged=STAGED_WITH_A_RUNNING_APPLY,
        expected_refusal=APPLY_STOPPED_WITHOUT_LOCK,
    ),
    GateReadCase(
        name="no_running_apply_with_a_held_lock",
        staged=STAGED,
        lock=HELD_LOCK,
        expected_refusal=APPLY_RUNNING,
    ),
    GateReadCase(
        name="no_running_apply_with_a_lock_that_a_stopped_worker_left",
        staged=STAGED,
        lock=LEFT_LOCK,
        expected_refusal=APPLY_LOCK_LEFT,
    ),
    GateReadCase(
        name="no_running_apply_without_a_lock",
        staged=STAGED,
        expected_refusal=None,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in GATE_READ_CASES])
async def test_read_refuses_with_the_state_of_the_apply_that_the_branch_status_and_the_apply_lock_tell(
    case: GateReadCase,
) -> None:
    lock_reader = FixedApplyLockReader(
        lock=case.lock,
        is_held_by_current_task=case.is_held_by_current_task,
        is_in_grace_period=case.is_in_grace_period,
    )
    gate = build_gate(staged=case.staged, lock_reader=lock_reader, branch_status=case.branch_status)

    gated = await gate.read(branch_name=BRANCH_NAME)

    assert case.staged is not None
    assert gated == GatedStagedSchemaChange(staged=case.staged, refusal=case.expected_refusal)
    assert lock_reader.reads == ([BRANCH_NAME] if case.is_lock_read else [])


async def test_read_of_a_branch_without_a_staged_change_reads_no_lock() -> None:
    lock_reader = FixedApplyLockReader()
    gate = build_gate(staged=None, lock_reader=lock_reader)

    assert await gate.read(branch_name=BRANCH_NAME) is None
    assert lock_reader.reads == []


async def test_refuse_unfinished_apply_returns_the_staged_change_when_no_apply_refuses_it() -> None:
    gate = build_gate(staged=STAGED, lock_reader=FixedApplyLockReader())

    assert await gate.refuse_unfinished_apply(branch_name=BRANCH_NAME) == STAGED


async def test_refuse_unfinished_apply_raises_the_refusal_of_the_state_of_the_apply() -> None:
    gate = build_gate(staged=STAGED, lock_reader=FixedApplyLockReader(lock=LEFT_LOCK))

    with pytest.raises(StagedSchemaChangeApplyUnfinishedError, match=f"^{re.escape(APPLY_LOCK_LEFT)}$"):
        await gate.refuse_unfinished_apply(branch_name=BRANCH_NAME)


@dataclass(frozen=True)
class FoundRunningCase:
    name: str
    staged: StagedSchemaChangeState
    lock: StagedApplyLock
    expected_message: str


FOUND_RUNNING_CASES: list[FoundRunningCase] = [
    FoundRunningCase(
        name="apply_that_ended_before_the_read",
        staged=STAGED,
        lock=ABSENT_APPLY_LOCK,
        expected_message=APPLY_ENDED,
    ),
    FoundRunningCase(
        name="apply_that_the_read_finds_stopped",
        staged=STAGED_WITH_A_RUNNING_APPLY,
        lock=LEFT_LOCK,
        expected_message=APPLY_STOPPED,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FOUND_RUNNING_CASES])
async def test_refuse_apply_found_running_raises_the_state_that_the_read_finds_or_an_apply_that_ended(
    case: FoundRunningCase,
) -> None:
    gate = build_gate(staged=case.staged, lock_reader=FixedApplyLockReader(lock=case.lock))

    with pytest.raises(StagedSchemaChangeApplyUnfinishedError, match=f"^{re.escape(case.expected_message)}$"):
        await gate.refuse_apply_found_running(branch_name=BRANCH_NAME)


async def test_check_reviewed_returns_the_staged_change_that_the_user_reviewed() -> None:
    gate = build_gate(staged=STAGED, lock_reader=build_running_application_lock_reader())

    assert await gate.check_reviewed(branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID) == STAGED


@dataclass(frozen=True)
class CheckReviewedRefusalCase:
    name: str
    staged: StagedSchemaChangeState | None
    schema_change_id: str
    error: type[Exception]
    expected_message: str


CHECK_REVIEWED_REFUSAL_CASES: list[CheckReviewedRefusalCase] = [
    CheckReviewedRefusalCase(
        name="no_staged_change",
        staged=None,
        schema_change_id=SCHEMA_CHANGE_ID,
        error=StagedSchemaChangeNotFoundError,
        expected_message=NO_STAGED_CHANGE,
    ),
    CheckReviewedRefusalCase(
        name="running_apply_of_another_staged_change",
        staged=STAGED_WITH_A_RUNNING_APPLY,
        schema_change_id=NEW_SCHEMA_CHANGE_ID,
        error=StagedSchemaChangeApplyUnfinishedError,
        expected_message=APPLY_RUNNING,
    ),
    CheckReviewedRefusalCase(
        name="another_staged_change",
        staged=STAGED,
        schema_change_id=NEW_SCHEMA_CHANGE_ID,
        error=StagedSchemaChangeReplacedError,
        expected_message=REPLACED,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CHECK_REVIEWED_REFUSAL_CASES])
async def test_check_reviewed_returns_the_refusal_of_a_missing_change_then_of_an_unfinished_apply_then_of_another_change(
    case: CheckReviewedRefusalCase,
) -> None:
    gate = build_gate(staged=case.staged, lock_reader=build_running_application_lock_reader())

    refusal = await gate.check_reviewed(branch_name=BRANCH_NAME, schema_change_id=case.schema_change_id)

    assert isinstance(refusal, case.error)
    assert str(refusal) == case.expected_message
