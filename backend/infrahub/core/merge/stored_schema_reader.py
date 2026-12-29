from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.protocols import StoredSchemaReader

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


class DatabaseStoredSchemaReader(StoredSchemaReader):
    """Reads the schema of a branch from the database through a schema manager."""

    def __init__(self, db: InfrahubDatabase, schema_manager: SchemaManager) -> None:
        self.db = db
        self.schema_manager = schema_manager

    async def load_schema(self, *, branch: Branch, at: Timestamp | None = None) -> SchemaBranch:
        return await self.schema_manager.load_schema_from_db(db=self.db, branch=branch, at=at)
