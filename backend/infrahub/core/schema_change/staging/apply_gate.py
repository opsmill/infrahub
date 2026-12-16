from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, NoReturn

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_ENDED_DURING_REQUEST_ERROR
from infrahub.core.schema_change.staging.apply_lock_reader import StagedApplyLockStatus
from infrahub.core.schema_change.staging.apply_state import StagedApplyState, describe_unfinished_apply
from infrahub.exceptions import (
    StagedSchemaChangeApplyUnfinishedError,
    StagedSchemaChangeNotFoundError,
    StagedSchemaChangeReplacedError,
)

if TYPE_CHECKING:
    from infrahub.core.schema_change.protocols import ApplyLockReader, BranchStateReader, StagedSchemaChangeReader
    from infrahub.core.schema_change.repository import StagedSchemaChangeState
    from infrahub.core.timestamp import Timestamp

type ReviewedChangeRefusal = (
    StagedSchemaChangeNotFoundError | StagedSchemaChangeApplyUnfinishedError | StagedSchemaChangeReplacedError
)
"""Why a request on the staged schema change that its user reviewed is refused."""

_STATE_OF_LOCK: dict[tuple[bool, StagedApplyLockStatus], StagedApplyState] = {
    (True, StagedApplyLockStatus.HELD): StagedApplyState.RUNNING,
    (True, StagedApplyLockStatus.LEFT): StagedApplyState.STOPPED,
    (True, StagedApplyLockStatus.ABSENT): StagedApplyState.STOPPED_WITHOUT_LOCK,
    (False, StagedApplyLockStatus.HELD): StagedApplyState.RUNNING,
    (False, StagedApplyLockStatus.LEFT): StagedApplyState.LOCK_LEFT,
    (False, StagedApplyLockStatus.ABSENT): StagedApplyState.NONE,
}
"""The state of an apply, by whether an application of it is running and by the status of the apply lock."""


@dataclass(frozen=True)
class GatedStagedSchemaChange:
    """The schema change staged on a branch, with why the state of its apply refuses a request."""

    staged: StagedSchemaChangeState
    refusal: str | None
    """Why an apply that runs or that stopped refuses the request; none when no apply refuses it."""


class StagedApplyGate:
    """Refuses a request on the staged schema change of a branch while an apply of it runs, and after one stopped with its worker.

    It also refuses while a worker that stopped holds the apply lock of the branch with no application running, because
    an apply would wait for that lock. It never waits for the apply lock, so a request is refused at once.
    """

    def __init__(
        self,
        *,
        schema_changes: StagedSchemaChangeReader,
        branch_reader: BranchStateReader,
        lock_reader: ApplyLockReader,
    ) -> None:
        self.schema_changes = schema_changes
        self.branch_reader = branch_reader
        self.lock_reader = lock_reader

    async def read(self, *, branch_name: str) -> GatedStagedSchemaChange | None:
        """Return the schema change staged on a branch, with the refusal of an apply of it that did not end.

        Returns:
            The staged schema change and its refusal; none when the branch holds no staged schema change.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        staged = await self.schema_changes.get_staged_schema_change(branch=branch_name)
        if staged is None:
            return None
        state = await self._read_state(
            branch_name=branch_name, running_apply_started_at=staged.running_apply_started_at
        )
        return GatedStagedSchemaChange(
            staged=staged, refusal=describe_unfinished_apply(branch_name=branch_name, state=state)
        )

    async def _read_state(self, branch_name: str, running_apply_started_at: Timestamp | None) -> StagedApplyState:
        branch = await self.branch_reader.get_branch(name=branch_name)
        if branch.status == BranchStatus.APPLY_FAILED:
            return StagedApplyState.STOPPED
        # No other apply runs while this task holds the apply lock, so a running application was left by an earlier one.
        if self.lock_reader.is_held_by_current_task(branch=branch_name):
            return StagedApplyState.NONE if running_apply_started_at is None else StagedApplyState.LEFT_RUNNING
        if running_apply_started_at is not None and self.lock_reader.is_in_grace_period(since=running_apply_started_at):
            return StagedApplyState.RUNNING
        # The lock is read even with no running application, because a worker that stopped before it started one, or
        # after it ended one, leaves the lock held.
        lock = await self.lock_reader.read(branch=branch_name)
        return _STATE_OF_LOCK[running_apply_started_at is not None, lock.status]

    async def refuse_unfinished_apply(self, *, branch_name: str) -> StagedSchemaChangeState | None:
        """Return the schema change staged on a branch, once no apply of it runs or stopped.

        Returns:
            The staged schema change; none when the branch holds none.

        Raises:
            StagedSchemaChangeApplyUnfinishedError: When an apply of the staged schema change runs, or stopped with
                its worker; the message of a stopped apply names the command that recovers it.

        """
        gated = await self.read(branch_name=branch_name)
        if gated is None:
            return None
        if gated.refusal is not None:
            raise StagedSchemaChangeApplyUnfinishedError(input_value=gated.refusal)
        return gated.staged

    async def check_reviewed(
        self, *, branch_name: str, schema_change_id: str
    ) -> StagedSchemaChangeState | ReviewedChangeRefusal:
        """Return the schema change staged on a branch when no apply of it runs or stopped and it is the one the user reviewed.

        Returns:
            The staged schema change; otherwise, in this order, the refusal of a branch that holds no staged schema
            change, of an apply that runs or stopped, and of a branch that stages another schema change than
            `schema_change_id`.

        """
        gated = await self.read(branch_name=branch_name)
        if gated is None:
            return StagedSchemaChangeNotFoundError(branch_name=branch_name)
        if gated.refusal is not None:
            return StagedSchemaChangeApplyUnfinishedError(input_value=gated.refusal)
        if gated.staged.schema_change.uuid != schema_change_id:
            return StagedSchemaChangeReplacedError(branch_name=branch_name, schema_change_id=schema_change_id)
        return gated.staged

    async def refuse_apply_found_running(self, *, branch_name: str) -> NoReturn:
        """Refuse a request whose write found a running application of an apply of the staged schema change.

        Raises:
            StagedSchemaChangeApplyUnfinishedError: Always; with the refusal of the state of the apply when an apply
                still runs or stopped, and otherwise with a refusal that says that the apply ended and to retry.

        """
        await self.refuse_unfinished_apply(branch_name=branch_name)
        raise StagedSchemaChangeApplyUnfinishedError(
            input_value=SCHEMA_CHANGE_STAGED_APPLY_ENDED_DURING_REQUEST_ERROR.format(branch=branch_name)
        )
