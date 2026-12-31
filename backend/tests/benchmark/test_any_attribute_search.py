"""Benchmarks of a search on any attribute that matches every node of a kind with many attributes."""

from collections.abc import Callable
from typing import Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import BranchSupportType
from infrahub.core.query import Query
from infrahub.core.query.node import NodeGetListQuery
from infrahub.core.query.node_get_list_builder import NodeGetListQueryBuilder
from infrahub.core.schema import SchemaRoot
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import NBR_WARMUP, reset_database
from tests.helpers.planner_statistics import refresh_planner_statistics

DEVICE_KIND = "TestDevice"
DEVICE_COUNT = 1000
ATTRIBUTE_NAMES = [f"attribute_{index}" for index in range(20)]
PAGE_SIZE = 20

# In bytes. The parallel runtime needs several times the memory of the default one, and stays under this limit.
SEARCH_MEMORY_LIMIT = 15_000_000


@pytest.fixture(scope="module")
async def devices(db: InfrahubDatabase) -> Branch:
    """`DEVICE_COUNT` devices whose attributes all hold a text that contains `value`."""
    branch = await reset_database(db=db)
    schema_branch = registry.schema.get_schema_branch(name=branch.name)
    schema_branch.load_schema(
        schema=SchemaRoot(
            nodes=[
                {
                    "name": "Device",
                    "namespace": "Test",
                    "branch": BranchSupportType.AWARE.value,
                    "attributes": [{"name": name, "kind": "Text"} for name in ATTRIBUTE_NAMES],
                },
            ]
        )
    )
    schema_branch.process()
    branch.update_schema_hash()
    await branch.save(db=db)

    # One query creates the graph, because saving this many nodes one by one takes longer than the benchmark.
    await db.execute_query(
        query=f"""
        MATCH (root:Root)
        UNWIND range(1, $device_count) AS device_index
        CREATE (n:Node:{DEVICE_KIND} {{ uuid: "device-" + device_index, kind: $kind, branch_support: "aware" }})
        CREATE (n)-[:IS_PART_OF $edge]->(root)
        WITH n, device_index
        UNWIND $attribute_names AS name
        CREATE (n)-[:HAS_ATTRIBUTE $edge]->(a:Attribute {{ name: name, branch_support: "aware" }})
        CREATE (a)-[:HAS_VALUE $edge]->(
            :AttributeValue:AttributeValueIndexed {{ value: "value-" + name + "-" + device_index, is_default: false }}
        )
        """,
        params={
            "device_count": DEVICE_COUNT,
            "kind": DEVICE_KIND,
            "attribute_names": ATTRIBUTE_NAMES,
            "edge": {
                "branch": branch.name,
                "branch_level": branch.hierarchy_level,
                "status": "active",
                "from": Timestamp().to_string(),
            },
        },
    )
    await refresh_planner_statistics(db=db)
    return branch


def test_search_that_matches_every_node(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    check_peak_memory: Callable[[Query, int], None],
    db: InfrahubDatabase,
    devices: Branch,
) -> None:
    """Count the nodes that a search finds and read the first page of them."""

    async def build_query() -> NodeGetListQuery:
        return await NodeGetListQueryBuilder(db=db).build(
            schema=registry.schema.get_node_schema(name=DEVICE_KIND, branch=devices),
            branch=devices,
            filters={"any__value": "VALUE"},
            partial_match=True,
            limit=PAGE_SIZE,
        )

    async def search() -> tuple[int, int]:
        query = await build_query()
        count = await query.count(db=db)
        await query.execute(db=db)
        return count, len(query.get_node_ids())

    assert exec_async(search) == (DEVICE_COUNT, PAGE_SIZE)
    for _ in range(NBR_WARMUP):
        exec_async(search)

    check_peak_memory(exec_async(build_query), SEARCH_MEMORY_LIMIT)
    aio_benchmark(search)
