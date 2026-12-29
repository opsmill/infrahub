from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.branch import Branch
from infrahub.core.merge.schema_plan_builder import CurrentSchemaReader

if TYPE_CHECKING:
    from infrahub.core.merge.stored_schema_reader import StoredSchemaReader
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


class StoredHashSchemaReader(CurrentSchemaReader):
    """Returns the registry schema of a branch, or the stored schema when the stored hash is not the one of the registry.

    The registry follows the database through messages, so a worker that has not received one holds an older schema.
    """

    def __init__(self, db: InfrahubDatabase, schema_manager: SchemaManager, schema_reader: StoredSchemaReader) -> None:
        self.db = db
        self.schema_manager = schema_manager
        self.schema_reader = schema_reader

    @override
    async def read_schema(self, *, branch_name: str) -> SchemaBranch:
        """Return the current schema of the branch, without changing the registry.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        stored_branch = await Branch.get_by_name(db=self.db, name=branch_name)
        registry_schema = self.schema_manager.get_schema_branch(name=branch_name)
        if stored_branch.schema_hash is None or registry_schema.get_hash() == stored_branch.schema_hash.main:
            return registry_schema
        stored_schema = await self.schema_reader.load_schema(branch=stored_branch)
        # A refresh of the registry deletes from its shared cache the node schemas that no current branch uses.
        return stored_schema.duplicate_with_own_cache(name=branch_name)
