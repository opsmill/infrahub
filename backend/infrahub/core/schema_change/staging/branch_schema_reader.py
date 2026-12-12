from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.schema_change.protocols import BranchSchemaStateReader

if TYPE_CHECKING:
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class BranchSchemaState:
    """The schema of a branch as the database holds it."""

    schema: SchemaBranch
    schema_hash: str
    """The hash that the database holds for the schema of the branch."""


class BranchSchemaReader(BranchSchemaStateReader):
    """Reads the schema of a branch as the database holds it, through the registry of this worker."""

    def __init__(self, db: InfrahubDatabase, schema_manager: SchemaManager) -> None:
        self.db = db
        self.schema_manager = schema_manager

    async def read(self, *, branch: Branch) -> BranchSchemaState:
        """Return the schema of the branch, loaded from the database into the registry when the registry holds another one.

        The registry follows the database through a broadcast, and a worker that missed it holds an older schema.
        Only the schema of the branch is loaded: the branch that the registry caches is left as it is.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        stored_branch = await Branch.get_by_name(db=self.db, name=branch.name)
        stored_hash = stored_branch.active_schema_hash.main
        schema = self.schema_manager.get_schema_branch(name=branch.name)
        if schema.get_hash() != stored_hash:
            schema = await self.schema_manager.load_schema(db=self.db, branch=stored_branch)
        return BranchSchemaState(schema=schema, schema_hash=stored_hash)
