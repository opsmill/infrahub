from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub import lock
from infrahub.core.branch import Branch
from infrahub.log import get_logger

if TYPE_CHECKING:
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

    async def synchronize(self, branch: Branch) -> None:
        """Load the stored schema in full into the registry when the stored hash differs from the registry schema hash.

        ``branch`` is the cached branch object: its schema hash and ``schema_changed_at`` are set to the stored values in
        place, so every holder of that object reads them. A stored branch without a hash leaves the registry and
        ``branch`` unchanged.
        """
        db_branch = await Branch.get_by_name(db=self.db, name=branch.name)
        db_hash = db_branch.schema_hash
        if db_hash is None:
            return

        db_schema = None
        # The cached branch can carry the stored hash while the registry schema is older, so the schema itself is compared.
        if self.schema_manager.get_schema_branch(name=branch.name).get_hash() != db_hash.main:
            self.log.info(
                f"Schema of branch {branch.name!r} changed since this worker cached it, loading it from the database"
            )
            db_schema = await self.schema_manager.load_schema_from_db(db=self.db, branch=db_branch)
        async with lock.registry.local_schema_lock():
            if db_schema is not None:
                self.schema_manager.set_schema_branch(name=db_branch.name, schema=db_schema)
            branch.schema_hash = db_hash
            branch.schema_changed_at = db_branch.schema_changed_at
