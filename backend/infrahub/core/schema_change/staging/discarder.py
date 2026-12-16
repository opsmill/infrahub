from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.schema_change.staging.apply_state import describe_apply_ended_during_request
from infrahub.exceptions import StagedSchemaChangeApplyUnfinishedError

if TYPE_CHECKING:
    from infrahub.core.schema_change.protocols import StagedSchemaChangeDiscardStore
    from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate


class StagedSchemaChangeDiscarder:
    """Deletes the schema change staged on a branch, unless an apply of it runs or stopped with its worker."""

    def __init__(self, *, gate: StagedApplyGate, store: StagedSchemaChangeDiscardStore) -> None:
        self.gate = gate
        self.store = store

    async def discard(self, *, branch_name: str, schema_change_id: str) -> None:
        """Delete the schema change that the user reviewed, with its operations, its impact and its applies, when the branch still stages it.

        The statement checks that the schema change is the staged one of the branch, because a staging can replace it
        after any earlier read.

        Raises:
            StagedSchemaChangeApplyUnfinishedError: When an apply of the staged schema change runs, or stopped with
                its worker, or when the statement found a running apply that ended before the change was read again.
            StagedSchemaChangeNotFoundError: When the branch holds no staged schema change.
            StagedSchemaChangeReplacedError: When the branch stages another schema change.

        """
        await self.gate.refuse_unfinished_apply(branch_name=branch_name)
        if await self.store.discard_staged_schema_change(branch=branch_name, schema_change_id=schema_change_id):
            return
        # The statement also deletes nothing when an apply started after the first read.
        reviewed = await self.gate.check_reviewed(branch_name=branch_name, schema_change_id=schema_change_id)
        if not isinstance(reviewed, StagedSchemaChangeState):
            raise reviewed
        # The same change is still staged, so the statement found an apply of it that ended before this read.
        raise StagedSchemaChangeApplyUnfinishedError(
            input_value=describe_apply_ended_during_request(branch_name=branch_name)
        )
