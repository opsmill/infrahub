from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from infrahub.core.merge.schema_plan_builder import MergeSchemaSource

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class SchemaDatabaseLoad:
    branch: str
    at: str


class CountingMergeSchemaSource(MergeSchemaSource):
    """A schema source that keeps each read of a schema from the database, and reads through a schema manager."""

    def __init__(self, schema_manager: SchemaManager) -> None:
        self.schema_manager = schema_manager
        self.database_loads: list[SchemaDatabaseLoad] = []

    @override
    def get_schema_branch(self, *, name: str) -> SchemaBranch:
        return self.schema_manager.get_schema_branch(name=name)

    @override
    async def load_schema_from_db(self, *, db: InfrahubDatabase, branch: Branch, at: Timestamp) -> SchemaBranch:
        self.database_loads.append(SchemaDatabaseLoad(branch=branch.name, at=at.to_string()))
        return await self.schema_manager.load_schema_from_db(db=db, branch=branch, at=at)
