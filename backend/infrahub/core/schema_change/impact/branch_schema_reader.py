from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from infrahub.core.branch import Branch
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_BRANCH_SCHEMA_RELOAD_ATTEMPTS
from infrahub.core.schema_change.protocols import (
    BranchRegistrySchemaReader,
    BranchSchemaOwnCacheReader,
    BranchSchemaStateReader,
)

if TYPE_CHECKING:
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.lock import InfrahubLockRegistry


class BranchRegistryReloader(Protocol):
    """Loads the stored schema of a branch into the registry of this worker, with the branch and its GraphQL schema."""

    async def __call__(self, db: InfrahubDatabase, branch: Branch) -> None: ...


class BranchSchemaUnsettledError(Exception):
    """The schema of a branch changed again after each reload of a read."""

    def __init__(self, branch_name: str, attempts: int) -> None:
        super().__init__(f"The schema of the branch {branch_name} changed after each of {attempts} reloads")
        self.branch_name = branch_name
        self.attempts = attempts


@dataclass(frozen=True)
class BranchSchemaState:
    """The schema of a branch as the database holds it."""

    branch: Branch
    """The branch as the database held it when its schema was read."""
    schema: SchemaBranch
    """A copy of the schema of the registry, which no reload changes."""
    schema_hash: str
    """The hash of `schema`."""


class BranchSchemaReader(BranchSchemaStateReader, BranchSchemaOwnCacheReader, BranchRegistrySchemaReader):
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
        a copy, because a later reload changes the schema of the registry in place. The copy shares the node cache of
        the registry, so a schema built from it and installed in the registry is purged with the other branches.

        The lock of this worker does not stop another worker from loading a schema during a reload, so the branch is
        read again after each reload, and its schema hash must be the hash of the schema the registry then holds.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.
            BranchSchemaUnsettledError: When the schema of the branch changed again after each reload.

        """
        async with self.lock_registry.local_schema_lock():
            stored_branch, schema = await self._reload_if_older(branch_name=branch_name)
            return BranchSchemaState(branch=stored_branch, schema=schema.duplicate(), schema_hash=schema.get_hash())

    async def read_with_own_cache(self, *, branch_name: str) -> BranchSchemaState:
        """Return the stored branch and a copy of its schema with a node cache of its own, as `read` reloads it.

        The copy is made under the schema lock of this worker, because a purge of the registry deletes the node schemas
        that no branch of the registry uses, and loading into the copy must not grow the cache of the registry.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.
            BranchSchemaUnsettledError: When the schema of the branch changed again after each reload.

        """
        async with self.lock_registry.local_schema_lock():
            stored_branch, schema = await self._reload_if_older(branch_name=branch_name)
            copy = schema.duplicate_with_own_cache(name=branch_name)
            return BranchSchemaState(branch=stored_branch, schema=copy, schema_hash=copy.get_hash())

    async def read_schema(self, *, branch_name: str) -> SchemaBranch:
        return (await self.read(branch_name=branch_name)).schema

    async def refresh_registry(self, *, branch_name: str) -> SchemaBranch:
        """Return the schema of the branch in the registry, after reloading it when its hash differs from the stored one.

        The schema is the one of the registry, not a copy, so a later reload changes it in place: a caller that awaits
        while it uses the schema holds the schema lock of this worker.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.
            BranchSchemaUnsettledError: When the schema of the branch changed again after each reload.

        """
        stored_branch = await Branch.get_by_name(db=self.db, name=branch_name)
        schema = self.schema_manager.get_schema_branch(name=branch_name)
        if schema.get_hash() == stored_branch.active_schema_hash.main:
            return schema
        async with self.lock_registry.local_schema_lock():
            _, schema = await self._reload_if_older(branch_name=branch_name)
            return schema

    async def _reload_if_older(self, branch_name: str) -> tuple[Branch, SchemaBranch]:
        """Return the stored branch and the schema of the registry, once the registry holds the schema the branch names.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.
            BranchSchemaUnsettledError: When the schema of the branch changed again after each reload.

        """
        for reloads in range(SCHEMA_CHANGE_BRANCH_SCHEMA_RELOAD_ATTEMPTS + 1):
            stored_branch = await Branch.get_by_name(db=self.db, name=branch_name)
            schema = self.schema_manager.get_schema_branch(name=branch_name)
            if schema.get_hash() == stored_branch.active_schema_hash.main:
                return stored_branch, schema
            if reloads < SCHEMA_CHANGE_BRANCH_SCHEMA_RELOAD_ATTEMPTS:
                await self.registry_reloader(db=self.db, branch=stored_branch)
        raise BranchSchemaUnsettledError(branch_name=branch_name, attempts=SCHEMA_CHANGE_BRANCH_SCHEMA_RELOAD_ATTEMPTS)
