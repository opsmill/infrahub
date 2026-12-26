from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.registry import registry
from infrahub.database import InfrahubDatabase, InfrahubDatabaseMode

if TYPE_CHECKING:
    from neo4j import Record

    from infrahub.core.query import QueryType


class RegistryPurgingDatabase(InfrahubDatabase):
    """Database that purges the schema registry before each query, as a refresh of the registry by another task of the process does.

    The purge deletes from the node cache of the registry each node schema that no branch of the registry uses.
    """

    @classmethod
    def from_db(cls, db: InfrahubDatabase) -> RegistryPurgingDatabase:
        """Build a purging database on the driver of an existing one."""
        return cls(
            mode=InfrahubDatabaseMode.DRIVER,
            driver=db._driver,
            db_type=db.db_type,
            default_neo4j_runtime=db.default_neo4j_runtime,
            queries_names_to_config=db.queries_names_to_config,
        )

    async def execute_query_with_metadata(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        name: str = "undefined",
        context: dict[str, str] | None = None,
        type: QueryType | None = None,
        timeout_seconds: float | None = None,
    ) -> tuple[list[Record], dict[str, Any]]:
        registry.schema.purge_inactive_branches(active_branches=registry.schema.get_branches())
        return await super().execute_query_with_metadata(
            query=query, params=params, name=name, context=context, type=type, timeout_seconds=timeout_seconds
        )
