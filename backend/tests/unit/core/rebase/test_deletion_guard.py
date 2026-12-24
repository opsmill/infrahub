from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE
from infrahub.core.rebase.deletion_guard import BranchDeletionGuard
from infrahub.core.rebase.gate import RebaseGate
from infrahub.core.rebase.rebase_locker import RebaseLocker
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import ValidationError
from infrahub.locks.cleaner import StaleLockCleaner
from tests.adapters.cache import MemoryCache
from tests.adapters.lock import RecordingLockRegistry
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.unit.core.rebase.helpers import (
    REFRESH_BRANCH,
    CallLog,
    RecordingRebaseStateStore,
    StoredBranchRead,
    read_sequence,
)
from tests.unit.core.schema_change.staging.helpers import FixedApplyStateReader, SteppingClock

BRANCH_NAME = "device-serials"
ACTIVE_WORKER_ID = "task-worker-1"
REBASE_STARTED_AT = "2026-03-02T09:00:00.000000Z"
REQUEST_AT = Timestamp("2026-03-02T09:10:00.000000Z")
REBASE_LOCK = f"{BRANCH_REBASE_LOCK_NAMESPACE}.{BRANCH_NAME}"
DELETE_BRANCH = "delete_branch"
"""The call that a test records in the block that the guard holds the lock for."""

SEQUENCE_OF_A_DELETION = [f"acquire:{REBASE_LOCK}", REFRESH_BRANCH, DELETE_BRANCH, f"release:{REBASE_LOCK}"]
STOPPED_REBASE_REFUSAL = (
    rf"^A rebase of branch '{BRANCH_NAME}' stopped before it ended\. The next rebase of the branch ends the stopped "
    r"rebase, and so does the merge watcher task, which runs each minute\. Then retry\.$"
)


@dataclass
class Deletion:
    """A guard built on doubles, with the branch object of the deletion and the calls that the doubles received."""

    guard: BranchDeletionGuard
    branch: Branch
    calls: CallLog

    async def run(self) -> None:
        """Record one call in the block that the guard holds the rebase lock for."""
        async with self.guard.hold(branch=self.branch):
            self.calls.record(DELETE_BRANCH)

    @property
    def sequence(self) -> list[str]:
        return read_sequence(timeline=self.calls.timeline)


def build_branch(*, status: BranchStatus, rebase_started_at: str | None) -> Branch:
    return Branch(name=BRANCH_NAME, status=status, rebase_started_at=rebase_started_at)


def build_deletion(*, branch: Branch, state: StagedApplyState, stored_branch: Branch | None = None) -> Deletion:
    """Build the guard of a deletion.

    Args:
        branch: The branch as the deletion read it before it called the guard.
        state: What the reader of the state of a rebase returns.
        stored_branch: The branch as the database holds it once the rebase lock is taken, when it differs from the
            branch object.

    """
    calls = CallLog()
    guard = BranchDeletionGuard(
        rebase_gate=RebaseGate(
            state_reader=FixedApplyStateReader(state=state), clock=SteppingClock(start=REQUEST_AT, step_seconds=1)
        ),
        rebase_locker=RebaseLocker(
            lock_cleaner=StaleLockCleaner(
                cache=MemoryCache(), worker_liveness=StaticWorkerLiveness(active_worker_ids={ACTIVE_WORKER_ID})
            ),
            lock_registry=RecordingLockRegistry(timeline=calls.timeline),
            branch_refresher=RecordingRebaseStateStore(calls=calls, refreshes=[StoredBranchRead(branch=stored_branch)]),
        ),
    )
    return Deletion(guard=guard, branch=branch, calls=calls)


async def test_hold_runs_the_block_under_the_rebase_lock_for_a_branch_that_holds_no_start_time() -> None:
    deletion = build_deletion(
        branch=build_branch(status=BranchStatus.OPEN, rebase_started_at=None), state=StagedApplyState.NONE
    )

    await deletion.run()

    assert deletion.sequence == SEQUENCE_OF_A_DELETION


async def test_hold_refuses_a_branch_whose_rebase_runs_and_takes_no_lock() -> None:
    deletion = build_deletion(
        branch=build_branch(status=BranchStatus.NEED_REBASE, rebase_started_at=REBASE_STARTED_AT),
        state=StagedApplyState.RUNNING,
    )

    with pytest.raises(
        ValidationError,
        match=rf"^A rebase of branch '{BRANCH_NAME}' is running\. Wait until the rebase task ends, then retry\.$",
    ):
        await deletion.run()

    assert deletion.sequence == []


async def test_hold_refuses_a_branch_whose_start_time_only_the_database_holds_once_the_rebase_lock_is_taken() -> None:
    deletion = build_deletion(
        branch=build_branch(status=BranchStatus.OPEN, rebase_started_at=None),
        state=StagedApplyState.NONE,
        stored_branch=build_branch(status=BranchStatus.NEED_REBASE, rebase_started_at=REBASE_STARTED_AT),
    )

    with pytest.raises(ValidationError, match=STOPPED_REBASE_REFUSAL):
        await deletion.run()

    assert deletion.sequence == [f"acquire:{REBASE_LOCK}", REFRESH_BRANCH, f"release:{REBASE_LOCK}"]
    assert deletion.branch.rebase_started_at == REBASE_STARTED_AT


async def test_hold_runs_the_block_for_a_branch_in_deletion_whose_rebase_stopped() -> None:
    deletion = build_deletion(
        branch=build_branch(status=BranchStatus.DELETING, rebase_started_at=REBASE_STARTED_AT),
        state=StagedApplyState.STOPPED,
    )

    await deletion.run()

    assert deletion.sequence == SEQUENCE_OF_A_DELETION
