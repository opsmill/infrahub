from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.exceptions import StagedSchemaChangeNotFoundError, StagedSchemaChangeReplacedError

if TYPE_CHECKING:
    from infrahub.core.schema_change.protocols import StagedSchemaChangeDiscardStore
    from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
    from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache


class StagedSchemaChangeDiscarder:
    """Deletes the schema change staged on a branch, unless an apply of it runs or stopped with its worker."""

    def __init__(
        self, *, gate: StagedApplyGate, store: StagedSchemaChangeDiscardStore, staged_schemas: StagedSchemaCache
    ) -> None:
        self.gate = gate
        self.store = store
        self.staged_schemas = staged_schemas

    async def discard(self, *, branch_name: str, schema_change_id: str) -> None:
        """Delete the schema change that the user reviewed, with its operations, its impact and its applies, when the branch still stages it.

        The staged schema of the branch also leaves the cache of this process. The statement checks that the schema
        change is the staged one of the branch, because a staging can replace it after any earlier read.

        Raises:
            StagedSchemaChangeApplyUnfinishedError: When an apply of the staged schema change runs, or stopped with
                its worker, or when the statement found an apply running that ended before the change was read again.
            StagedSchemaChangeNotFoundError: When the branch holds no staged schema change.
            StagedSchemaChangeReplacedError: When the branch stages another schema change.

        """
        await self.gate.refuse_unfinished_apply(branch_name=branch_name)
        if await self.store.discard_staged_schema_change(branch=branch_name, schema_change_id=schema_change_id):
            self.staged_schemas.clear(branch=branch_name)
            return
        # The statement also deletes nothing when an apply started after the first read.
        staged = await self.gate.refuse_unfinished_apply(branch_name=branch_name)
        if staged is None:
            raise StagedSchemaChangeNotFoundError(branch_name=branch_name)
        if staged.schema_change.uuid != schema_change_id:
            raise StagedSchemaChangeReplacedError(branch_name=branch_name, schema_change_id=schema_change_id)
        # The same change is still staged, so the statement found an apply of it that ended before this read.
        await self.gate.refuse_apply_found_running(branch_name=branch_name)
