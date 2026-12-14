from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.exceptions import StagedSchemaChangeNotFoundError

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

    async def discard(self, *, branch_name: str) -> str:
        """Delete the schema change staged on a branch, with its operations, its impact and its applies.

        The staged schema of the branch also leaves the cache of this process.

        Returns:
            The ID of the deleted schema change, which the statement returns: a read before it could name another
            schema change, because a staging can replace the staged one in between.

        Raises:
            StagedSchemaChangeApplyUnfinishedError: When an apply of the staged schema change runs, or stopped with
                its worker.
            StagedSchemaChangeNotFoundError: When the branch holds no staged schema change.

        """
        await self.gate.refuse_unfinished_apply(branch_name=branch_name)
        discarded_id = await self.store.discard_staged_schema_change(branch=branch_name)
        if discarded_id is None:
            # The statement also deletes nothing when an apply started after the first read.
            await self.gate.refuse_unfinished_apply(branch_name=branch_name)
            raise StagedSchemaChangeNotFoundError(branch_name=branch_name)
        self.staged_schemas.clear(branch=branch_name)
        return discarded_id
