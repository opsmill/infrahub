from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from infrahub.core.branch import Branch
from infrahub.core.schema_change.protocols import BranchSchemaCopyReader, BranchSchemaStateReader

if TYPE_CHECKING:
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.lock import InfrahubLockRegistry


class BranchRegistryReloader(Protocol):
    """Loads the stored schema of a branch into the registry of this worker, with the branch and its GraphQL schema."""

    async def __call__(self, db: InfrahubDatabase, branch: Branch) -> None: ...


@dataclass(frozen=True)
class BranchSchemaState:
    """The schema of a branch as the database holds it."""

    schema: SchemaBranch
    schema_hash: str
    """The hash of `schema`."""


class BranchSchemaReader(BranchSchemaStateReader, BranchSchemaCopyReader):
    """Reads the schema of a branch as the database holds it, through the registry of this worker."""

    def __init__(
        self,
        db: InfrahubDatabase,
        schema_manager: SchemaManager,
        lock_registry: InfrahubLockRegistry,
        registry_reloader: BranchRegistryReloader,
    ) -> None:
        self.db = db
        self.schema_manager = schema_manager
        self.lock_registry = lock_registry
        self.registry_reloader = registry_reloader

    async def read(self, *, branch: Branch) -> BranchSchemaState:
        """Return the schema of the branch, reloaded from the database when the registry holds another one.

        The registry follows the database through a broadcast, and a worker that missed it holds an older schema.
        A reload replaces the schema, the cached branch and the GraphQL schema of the branch together, under the
        schema lock of this worker, so that no reader pairs the new schema with the older hash.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        async with self.lock_registry.local_schema_lock():
            schema = await self._read_current(branch=branch)
            return BranchSchemaState(schema=schema, schema_hash=schema.get_hash())

    async def read_copy(self, *, branch: Branch) -> BranchSchemaState:
        """Return a copy of the schema of the branch with a node cache of its own, read as `read` reads it.

        A refresh of the registry changes its schema in place, so the copy is made before any other task runs.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        async with self.lock_registry.local_schema_lock():
            schema = (await self._read_current(branch=branch)).duplicate_with_own_cache(name=branch.name)
            return BranchSchemaState(schema=schema, schema_hash=schema.get_hash())

    async def _read_current(self, branch: Branch) -> SchemaBranch:
        stored_branch = await Branch.get_by_name(db=self.db, name=branch.name)
        schema = self.schema_manager.get_schema_branch(name=branch.name)
        if schema.get_hash() != stored_branch.active_schema_hash.main:
            await self.registry_reloader(db=self.db, branch=stored_branch)
            schema = self.schema_manager.get_schema_branch(name=branch.name)
        return schema
