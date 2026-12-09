from __future__ import annotations

from infrahub.constants.database import DatabaseType

from .base import DatabaseDialect
from .memgraph import MemgraphDialect
from .neo4j import Neo4jDialect

__all__ = ["DatabaseDialect", "get_database_dialect"]


def get_database_dialect(db_type: DatabaseType) -> DatabaseDialect:
    """Select the Cypher dialect for the configured graph backend."""
    if db_type is DatabaseType.MEMGRAPH:
        return MemgraphDialect()
    return Neo4jDialect()
