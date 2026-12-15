from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from infrahub.core.branch import Branch
from infrahub.core.schema_change.protocols import BranchRegistrySchemaReader, BranchSchemaStateReader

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

    branch: Branch
    """The branch as the database held it when its schema was read."""
    schema: SchemaBranch
    """A copy of the schema of the registry, which no reload changes."""
    schema_hash: str
    """The hash of `schema`."""


class BranchSchemaReader(BranchSchemaStateReader, BranchRegistrySchemaReader):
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

    async def read(self, *, branch_name: str) -> BranchSchemaState:
        """Return the stored branch and its schema, which is reloaded from the database when the registry holds another.

        The registry follows the database through a broadcast, and a worker that missed it holds an older schema.
        A reload replaces the schema, the cached branch and the GraphQL schema of the branch together, under the
        schema lock of this worker, so that no reader pairs the new schema with the older hash. The schema returned is
        a copy, because a later reload changes the schema of the registry in place.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        async with self.lock_registry.local_schema_lock():
            stored_branch, schema = await self._reload_if_older(branch_name=branch_name)
            return BranchSchemaState(branch=stored_branch, schema=schema.duplicate(), schema_hash=schema.get_hash())

    async def refresh_registry(self, *, branch_name: str) -> SchemaBranch:
        """Return the schema of the branch in the registry, after reloading it when its hash differs from the stored one.

        The schema is the one of the registry, not a copy, so a later reload changes it in place: a caller that awaits
        while it uses the schema holds the schema lock of this worker.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        stored_branch = await Branch.get_by_name(db=self.db, name=branch_name)
        schema = self.schema_manager.get_schema_branch(name=branch_name)
        if schema.get_hash() == stored_branch.active_schema_hash.main:
            return schema
        async with self.lock_registry.local_schema_lock():
            _, schema = await self._reload_if_older(branch_name=branch_name)
            return schema

    async def _reload_if_older(self, branch_name: str) -> tuple[Branch, SchemaBranch]:
        stored_branch = await Branch.get_by_name(db=self.db, name=branch_name)
        schema = self.schema_manager.get_schema_branch(name=branch_name)
        if schema.get_hash() != stored_branch.active_schema_hash.main:
            await self.registry_reloader(db=self.db, branch=stored_branch)
            schema = self.schema_manager.get_schema_branch(name=branch_name)
        return stored_branch, schema
