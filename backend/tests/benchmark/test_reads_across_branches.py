"""Benchmarks of the queries that check what every live branch reads, on a graph with many branches."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import BranchSupportType, InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.query import Query
from infrahub.core.query.node_agnostic_retirement import RetireNodeAgnosticFieldsQuery
from infrahub.core.query.resource_manager import (
    NumberPoolAttributeBranchValuesQuery,
    NumberPoolGetAllocated,
    NumberPoolGetDivisions,
    NumberPoolGetFree,
)
from infrahub.core.schema import SchemaRoot
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.pools.scope import DivisionElementPath
from tests.benchmark.conftest import NBR_WARMUP, reset_database
from tests.helpers.number_pool import add_pool_range
from tests.helpers.planner_statistics import refresh_planner_statistics

VLAN_KIND = "TestVlan"
VLAN_COUNT = 100
USER_BRANCH_COUNT = 20
"""Every user branch is created after the VLANs, so each one reads every number of the pool."""
ROLES = ("access", "core")
POOL_END = 4094
PAGE_SIZE = 10

# In bytes, about twice what Neo4j Enterprise reports for each query on this data.
PAGE_MEMORY_LIMIT = 5_000_000
NEXT_FREE_MEMORY_LIMIT = 150_000
DIVISIONS_MEMORY_LIMIT = 3_000_000
BRANCH_VALUES_MEMORY_LIMIT = 4_000_000
RETENTION_MEMORY_LIMIT = 3_500_000


@dataclass(frozen=True)
class ManyBranchesData:
    branch: Branch
    pool: CoreNumberPool
    vlan_ids: list[str]
    attribute_ids: list[str]
    """The `vlan_id` attribute of each VLAN."""


@pytest.fixture(scope="module")
async def many_branches_data(db: InfrahubDatabase) -> ManyBranchesData:
    """A pool that allocated a number to each of `VLAN_COUNT` VLANs, and `USER_BRANCH_COUNT` branches created after it."""
    branch = await reset_database(db=db)
    schema_branch = registry.schema.get_schema_branch(name=branch.name)
    schema_branch.load_schema(
        schema=SchemaRoot(
            nodes=[
                {
                    "name": "Vlan",
                    "namespace": "Test",
                    "default_filter": "name__value",
                    "branch": BranchSupportType.AWARE.value,
                    "attributes": [
                        {"name": "name", "kind": "Text"},
                        {"name": "role", "kind": "Text"},
                        {"name": "vlan_id", "kind": "Number"},
                        {"name": "serial", "kind": "Text", "branch": BranchSupportType.AGNOSTIC.value},
                    ],
                },
            ]
        )
    )
    schema_branch.process()
    branch.update_schema_hash()
    await branch.save(db=db)

    registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool
    pool = await CoreNumberPool.init(db=db, schema=InfrahubKind.NUMBERPOOL)
    await pool.new(db=db, name="vlans", node=VLAN_KIND, node_attribute="vlan_id", start_range=1, end_range=POOL_END)
    await pool.save(db=db)
    await add_pool_range(db=db, pool=pool, start=1, end=POOL_END)

    vlan_ids = []
    attribute_ids = []
    for index in range(VLAN_COUNT):
        vlan = await Node.init(db=db, schema=VLAN_KIND, branch=branch)
        await vlan.new(
            db=db,
            name=f"vlan-{index}",
            role=ROLES[index % len(ROLES)],
            serial=f"serial-{index}",
            vlan_id={"from_pool": {"id": pool.id}},
        )
        await vlan.save(db=db)
        vlan_ids.append(vlan.id)
        attribute_id = vlan.get_attribute("vlan_id").id
        assert attribute_id is not None
        attribute_ids.append(attribute_id)

    for index in range(USER_BRANCH_COUNT):
        await create_branch(db=db, branch_name=f"branch-{index}")
    # The memory of a query depends on its plan, which must not come from the data of an earlier benchmark module.
    await refresh_planner_statistics(db=db)

    return ManyBranchesData(branch=branch, pool=pool, vlan_ids=vlan_ids, attribute_ids=attribute_ids)


def test_page_of_the_numbers_a_pool_tracks(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    check_peak_memory: Callable[[Query, int], None],
    db: InfrahubDatabase,
    many_branches_data: ManyBranchesData,
) -> None:
    """Count the tracked numbers and read one page of them, with one row per number and branch holding it."""

    async def build_query() -> NumberPoolGetAllocated:
        return await NumberPoolGetAllocated.init(
            db=db,
            branch=many_branches_data.branch,
            pool=many_branches_data.pool,
            ranges=[[1, POOL_END]],
            offset=0,
            limit=PAGE_SIZE,
        )

    async def read_page() -> tuple[int, int]:
        query = await build_query()
        count = await query.count(db=db)
        await query.execute(db=db)
        return count, len(query.get_data())

    assert exec_async(read_page) == (VLAN_COUNT * (USER_BRANCH_COUNT + 1), PAGE_SIZE)
    for _ in range(NBR_WARMUP):
        exec_async(read_page)

    check_peak_memory(exec_async(build_query), PAGE_MEMORY_LIMIT)
    aio_benchmark(read_page)


def test_next_free_number_of_a_pool(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    check_peak_memory: Callable[[Query, int], None],
    db: InfrahubDatabase,
    many_branches_data: ManyBranchesData,
) -> None:
    async def build_query() -> NumberPoolGetFree:
        return await NumberPoolGetFree.init(
            db=db, branch=many_branches_data.branch, pool=many_branches_data.pool, min_value=1, max_value=POOL_END
        )

    async def find_free() -> int | None:
        query = await build_query()
        await query.execute(db=db)
        return query.get_result_value()

    assert exec_async(find_free) == VLAN_COUNT + 1
    for _ in range(NBR_WARMUP):
        exec_async(find_free)

    check_peak_memory(exec_async(build_query), NEXT_FREE_MEMORY_LIMIT)
    aio_benchmark(find_free)


def test_numbers_per_division_of_a_pool(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    check_peak_memory: Callable[[Query, int], None],
    db: InfrahubDatabase,
    many_branches_data: ManyBranchesData,
) -> None:
    """Count the numbers held for each role, as for a pool that allocates per role."""

    async def build_query() -> NumberPoolGetDivisions:
        return await NumberPoolGetDivisions.init(
            db=db,
            branch=many_branches_data.branch,
            pool=many_branches_data.pool,
            ranges=[[1, POOL_END]],
            elements=[DivisionElementPath(name="role", value_indexed=True)],
        )

    async def count_per_role() -> dict[Any, int]:
        query = await build_query()
        await query.execute(db=db)
        return {division.values[0]: division.used for division in query.get_data()}

    assert exec_async(count_per_role) == dict.fromkeys(ROLES, VLAN_COUNT // len(ROLES))
    for _ in range(NBR_WARMUP):
        exec_async(count_per_role)

    check_peak_memory(exec_async(build_query), DIVISIONS_MEMORY_LIMIT)
    aio_benchmark(count_per_role)


def test_number_each_branch_holds(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    check_peak_memory: Callable[[Query, int], None],
    db: InfrahubDatabase,
    many_branches_data: ManyBranchesData,
) -> None:
    async def build_query() -> NumberPoolAttributeBranchValuesQuery:
        return await NumberPoolAttributeBranchValuesQuery.init(db=db, attribute_ids=many_branches_data.attribute_ids)

    async def read_values() -> int:
        query = await build_query()
        await query.execute(db=db)
        return len(query.get_data())

    assert exec_async(read_values) == VLAN_COUNT * (USER_BRANCH_COUNT + 1)
    for _ in range(NBR_WARMUP):
        exec_async(read_values)

    check_peak_memory(exec_async(build_query), BRANCH_VALUES_MEMORY_LIMIT)
    aio_benchmark(read_values)


def test_branch_agnostic_values_that_a_branch_still_reads(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    check_peak_memory: Callable[[Query, int], None],
    db: InfrahubDatabase,
    many_branches_data: ManyBranchesData,
) -> None:
    """Look for the branch-agnostic values that no branch reads. Every branch reads them, so each round writes nothing."""
    at = Timestamp()

    async def build_query() -> RetireNodeAgnosticFieldsQuery:
        return await RetireNodeAgnosticFieldsQuery.init(db=db, node_uuids=many_branches_data.vlan_ids, at=at)

    async def retire() -> int:
        query = await build_query()
        await query.execute(db=db)
        return query.get_data().edges_closed

    assert exec_async(retire) == 0
    for _ in range(NBR_WARMUP):
        exec_async(retire)

    check_peak_memory(exec_async(build_query), RETENTION_MEMORY_LIMIT)
    aio_benchmark(retire)
