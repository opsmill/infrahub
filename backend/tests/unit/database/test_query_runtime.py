from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

from infrahub.constants.database import DatabaseType, Neo4jRuntime
from infrahub.core.query import QueryType
from infrahub.database import InfrahubDatabase, InfrahubDatabaseMode, QueryConfig

if TYPE_CHECKING:
    from neo4j import AsyncDriver

QUERY_NAME = "unit_probe"


@dataclass(frozen=True)
class QueryRuntimeCase:
    name: str
    expected: Neo4jRuntime
    query_type: QueryType | None = QueryType.READ
    default_runtime: Neo4jRuntime = Neo4jRuntime.SLOTTED
    configs: dict[str, QueryConfig] = field(default_factory=dict)
    db_type: DatabaseType = DatabaseType.NEO4J
    mode: InfrahubDatabaseMode = InfrahubDatabaseMode.DRIVER


QUERY_RUNTIME_CASES = [
    QueryRuntimeCase(name="default_of_the_database_object", expected=Neo4jRuntime.SLOTTED),
    QueryRuntimeCase(
        name="default_of_the_database_object_in_a_transaction",
        mode=InfrahubDatabaseMode.TRANSACTION,
        expected=Neo4jRuntime.SLOTTED,
    ),
    QueryRuntimeCase(name="no_runtime_configured", default_runtime=Neo4jRuntime.DEFAULT, expected=Neo4jRuntime.DEFAULT),
    QueryRuntimeCase(
        name="undefined_default_runtime", default_runtime=Neo4jRuntime.UNDEFINED, expected=Neo4jRuntime.DEFAULT
    ),
    QueryRuntimeCase(name="write_query", query_type=QueryType.WRITE, expected=Neo4jRuntime.DEFAULT),
    QueryRuntimeCase(name="query_without_a_type", query_type=None, expected=Neo4jRuntime.DEFAULT),
    QueryRuntimeCase(
        name="runtime_of_this_query",
        configs={QUERY_NAME: QueryConfig(neo4j_runtime=Neo4jRuntime.PIPELINED)},
        expected=Neo4jRuntime.PIPELINED,
    ),
    QueryRuntimeCase(
        name="configuration_of_this_query_without_a_runtime",
        configs={QUERY_NAME: QueryConfig(profile_memory=True)},
        expected=Neo4jRuntime.SLOTTED,
    ),
    QueryRuntimeCase(
        name="runtime_of_another_query",
        configs={"another_query": QueryConfig(neo4j_runtime=Neo4jRuntime.PIPELINED)},
        expected=Neo4jRuntime.SLOTTED,
    ),
    QueryRuntimeCase(
        name="runtime_of_this_query_on_memgraph",
        db_type=DatabaseType.MEMGRAPH,
        configs={QUERY_NAME: QueryConfig(neo4j_runtime=Neo4jRuntime.PIPELINED)},
        expected=Neo4jRuntime.SLOTTED,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in QUERY_RUNTIME_CASES])
async def test_the_runtime_of_a_query(driver: AsyncDriver, case: QueryRuntimeCase) -> None:
    db = InfrahubDatabase(
        driver=driver,
        mode=case.mode,
        db_type=case.db_type,
        default_neo4j_runtime=case.default_runtime,
        queries_names_to_config=case.configs,
    )

    assert db.get_query_runtime(name=QUERY_NAME, type=case.query_type) == case.expected
