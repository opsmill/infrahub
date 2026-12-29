from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override
from unittest.mock import patch

import pytest

from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import DatabaseType, InfrahubDatabase, InfrahubDatabaseMode, QueryType
from tests.helpers.planner_statistics import statistics_refreshed_after_core_schema_writes

if TYPE_CHECKING:
    from neo4j import Record


class QueryRecordingDatabase(InfrahubDatabase):
    """Records the names of its queries instead of running them, with no connection to a database."""

    def __init__(self, *, in_transaction: bool) -> None:
        self.db_type = DatabaseType.NEO4J
        self._mode = InfrahubDatabaseMode.TRANSACTION if in_transaction else InfrahubDatabaseMode.DRIVER
        self.query_names: list[str] = []

    @override
    async def execute_query(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        name: str = "undefined",
        context: dict[str, str] | None = None,
        type: QueryType | None = None,
        timeout_seconds: float | None = None,
    ) -> list[Record]:
        self.query_names.append(name)
        return []


def _schema(namespace: str) -> SchemaBranch:
    schema = SchemaBranch(cache={}, name="main")
    schema.load_schema(schema=SchemaRoot(generics=[{"name": "Node", "namespace": namespace}]))
    return schema


@dataclass
class WriteCase:
    name: str
    namespace: str
    limit: list[str] | None
    is_transaction: bool
    refreshes: bool


WRITE_CASES = [
    WriteCase(name="core_schema", namespace="Core", limit=None, is_transaction=False, refreshes=True),
    WriteCase(name="a_few_kinds", namespace="Core", limit=["CoreNode"], is_transaction=False, refreshes=False),
    WriteCase(name="schema_without_core", namespace="Test", limit=None, is_transaction=False, refreshes=False),
    WriteCase(name="inside_a_transaction", namespace="Core", limit=None, is_transaction=True, refreshes=False),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in WRITE_CASES])
async def test_only_a_committed_write_of_the_core_schema_refreshes_the_statistics(case: WriteCase) -> None:
    db = QueryRecordingDatabase(in_transaction=case.is_transaction)

    async def record_write(*_: Any, **__: Any) -> None:
        db.query_names.append("write_schema")

    with (
        patch.object(SchemaManager, "load_schema_to_db", record_write),
        statistics_refreshed_after_core_schema_writes(),
    ):
        await SchemaManager().load_schema_to_db(schema=_schema(case.namespace), db=db, limit=case.limit)

    assert db.query_names == ["write_schema", *(["refresh_planner_statistics"] if case.refreshes else [])]
