from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, NoReturn

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_ENDED_DURING_REQUEST_ERROR
from infrahub.core.schema_change.staging.apply_state import StagedApplyState, describe_unfinished_apply
from infrahub.exceptions import (
    StagedSchemaChangeApplyUnfinishedError,
    StagedSchemaChangeNotFoundError,
    StagedSchemaChangeReplacedError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.core.schema_change.protocols import ApplyStateReader, StagedSchemaChangeReader
    from infrahub.core.schema_change.repository import StagedSchemaChangeState
    from infrahub.core.timestamp import Timestamp


@dataclass(frozen=True)
class GatedStagedSchemaChange:
    """The schema change staged on a branch, with why the state of its apply refuses a request."""

    staged: StagedSchemaChangeState
    refusal: str | None
    """Why an apply that runs or that stopped refuses the request; none when no apply refuses it."""


class StagedApplyGate:
    """Refuses a request on the staged schema change of a branch while an apply of it runs, and after one stopped with its worker.

    It also refuses while a worker that stopped holds the apply lock of the branch with no application running, because
    an apply would wait for that lock.
    """

    def __init__(
        self,
        *,
        schema_changes: StagedSchemaChangeReader,
        apply_state_reader: ApplyStateReader,
        clock: Callable[[], Timestamp],
    ) -> None:
        self.schema_changes = schema_changes
        self.apply_state_reader = apply_state_reader
        self.clock = clock

    async def read(self, *, branch_name: str, holds_apply_lock: bool) -> GatedStagedSchemaChange | None:
        """Return the schema change staged on a branch, with the refusal of an apply of it that did not end.

        Args:
            holds_apply_lock: Whether the caller holds the apply lock of the branch. No apply runs then, so a running
                application of an apply is one that no worker runs, whatever the lock and the workers tell.

        Returns:
            The staged schema change and its refusal; none when the branch holds no staged schema change.

        """
        staged = await self.schema_changes.get_staged_schema_change(branch=branch_name)
        if staged is None:
            return None
        if holds_apply_lock:
            if staged.running_apply_started_at is None:
                return GatedStagedSchemaChange(staged=staged, refusal=None)
            state = StagedApplyState.LEFT_RUNNING
        else:
            # The lock is read even with no running application, because a worker that stopped before it started one, or
            # after it ended one, leaves the lock held.
            state = await self.apply_state_reader.read(
                branch=branch_name, running_apply_started_at=staged.running_apply_started_at, now=self.clock()
            )
        return GatedStagedSchemaChange(
            staged=staged, refusal=describe_unfinished_apply(branch_name=branch_name, state=state)
        )

    async def refuse_unfinished_apply(self, *, branch_name: str) -> StagedSchemaChangeState | None:
        """Return the schema change staged on a branch, once no apply of it runs or stopped.

        Returns:
            The staged schema change; none when the branch holds none.

        Raises:
            StagedSchemaChangeApplyUnfinishedError: When an apply of the staged schema change runs, or stopped with
                its worker; the message of a stopped apply names the command that recovers it.

        """
        gated = await self.read(branch_name=branch_name, holds_apply_lock=False)
        if gated is None:
            return None
        if gated.refusal is not None:
            raise StagedSchemaChangeApplyUnfinishedError(input_value=gated.refusal)
        return gated.staged

    async def read_reviewed(self, *, branch_name: str, schema_change_id: str) -> StagedSchemaChangeState:
        """Return the schema change staged on a branch, once no apply of it runs or stopped and it is the one the user reviewed.

        Raises:
            StagedSchemaChangeApplyUnfinishedError: When an apply of the staged schema change runs, or stopped with
                its worker.
            StagedSchemaChangeNotFoundError: When the branch holds no staged schema change.
            StagedSchemaChangeReplacedError: When the branch stages another schema change than `schema_change_id`.

        """
        staged = await self.refuse_unfinished_apply(branch_name=branch_name)
        if staged is None:
            raise StagedSchemaChangeNotFoundError(branch_name=branch_name)
        if staged.schema_change.uuid != schema_change_id:
            raise StagedSchemaChangeReplacedError(branch_name=branch_name, schema_change_id=schema_change_id)
        return staged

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
