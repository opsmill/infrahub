from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.database import InfrahubDatabase, InfrahubDatabaseMode

if TYPE_CHECKING:
    from neo4j import AsyncSession


class SessionOnlyInfrahubDatabase(InfrahubDatabase):
    """Database that fails a query run on itself, as a worker's shared database object must not run one."""

    @classmethod
    def from_db(cls, db: InfrahubDatabase) -> SessionOnlyInfrahubDatabase:
        """Build the database on the driver of an existing one."""
        return cls(
            mode=InfrahubDatabaseMode.DRIVER,
            driver=db._driver,
            db_type=db.db_type,
            default_neo4j_runtime=db.default_neo4j_runtime,
            queries_names_to_config=db.queries_names_to_config,
        )

    async def session(self) -> AsyncSession:
        """Return the session of a session or a transaction.

        Raises:
            AssertionError: A query runs on the driver-mode database instead of a session or a transaction of it.

        """
        if self._mode == InfrahubDatabaseMode.DRIVER:
            raise AssertionError("A query ran on the shared database object instead of a session or a transaction")
        return await super().session()
