from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub import lock
from infrahub.log import get_logger

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.database import InfrahubDatabase
    from infrahub.log import InfrahubLogger


class BranchSchemaSynchronizer:
    """Brings a cached branch and its registry schema up to date with the schema stored in the database.

    Callers hold the global schema lock, so no other process changes the stored schema while it is read.
    """

    def __init__(
        self, db: InfrahubDatabase, schema_manager: SchemaManager, logger: InfrahubLogger | None = None
    ) -> None:
        self.db = db
        self.schema_manager = schema_manager
        self.log = logger or get_logger()

    async def synchronize(self, cached_branch: Branch, stored_branch: Branch) -> None:
        """Load the stored schema in full into the registry when the stored hash differs from the registry schema hash.

        ``stored_branch`` is the branch as the database holds it. ``cached_branch`` is the cached branch object: its schema
        hash and ``schema_changed_at`` are set to the stored values in place, so every holder of that object reads them. A
        stored branch without a hash leaves the registry and ``cached_branch`` unchanged.
        """
        stored_hash = stored_branch.schema_hash
        if stored_hash is None:
            return

        stored_schema = None
        # The cached branch can carry the stored hash while the registry schema is older, so the schema itself is compared.
        if self.schema_manager.get_schema_branch(name=stored_branch.name).get_hash() != stored_hash.main:
            self.log.info(
                f"Schema of branch {stored_branch.name!r} changed since this worker cached it, loading it from the database"
            )
            stored_schema = await self.schema_manager.load_schema_from_db(db=self.db, branch=stored_branch)
        async with lock.registry.local_schema_lock():
            if stored_schema is not None:
                self.schema_manager.set_schema_branch(name=stored_branch.name, schema=stored_schema)
            cached_branch.schema_hash = stored_hash
            cached_branch.schema_changed_at = stored_branch.schema_changed_at
