from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.schema_change.protocols import StoredSchemaReader

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.timestamp import Timestamp


class SchemaBeforeRebaseReader(StoredSchemaReader):
    """Reads the stored schema of a branch at its `branched_from` from before a rebase, also once the rebase moved it."""

    def __init__(self, schema_reader: StoredSchemaReader, branched_from: Timestamp) -> None:
        """Build the reader.

        Args:
            branched_from: The `branched_from` of the branch from before the rebase.

        """
        self.schema_reader = schema_reader
        self.branched_from = branched_from

    @override
    async def load_schema(self, *, branch: Branch, at: Timestamp | None = None) -> SchemaBranch:
        branch_before_rebase = branch.model_copy(update={"branched_from": self.branched_from.to_string()})
        return await self.schema_reader.load_schema(branch=branch_before_rebase, at=at)
