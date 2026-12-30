"""The number pool queries read the live branches as one list, which they keep out of the keys Neo4j compares rows on.

Neo4j counts the memory of every key for each distinct row of a `Distinct` and each group of an aggregation, so a key
that holds one entry per branch makes the memory grow with the numbers of the pool times the branches.

The cases are the variants whose memory no benchmark limits, and the numbers per division: its benchmark stays under its
limit when the list is a key of only one grouping.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.query.resource_manager import (
    NumberPoolGetAllocated,
    NumberPoolGetDivisions,
    NumberPoolGetFree,
    NumberPoolGetHeldOutsideRanges,
    NumberPoolGetUsed,
)
from infrahub.pools.scope import Division, division_element_path
from tests.helpers.number_pool import SCOPED_ATTRIBUTE_NAME, SCOPED_DEVICE, scoped_pool
from tests.helpers.planner_statistics import refresh_planner_statistics
from tests.helpers.query_plan import explain_plan_operators, operators_comparing

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
    from infrahub.core.query import Query
    from infrahub.database import InfrahubDatabase

RANGES = [[1, 100]]
SITE_ELEMENT = division_element_path(field=SCOPED_DEVICE.get_relationship(name="site"))
ROLE_ELEMENT = division_element_path(field=SCOPED_DEVICE.get_attribute(name="role"))
SITE_AND_ROLE = Division(elements=(SITE_ELEMENT, ROLE_ELEMENT), values=("site-id", "leaf"))
BRANCH_LISTS = ("branch_windows", "deleting_branches")


@dataclass(frozen=True)
class PoolQueryCase:
    name: str
    query_class: type[Query]
    arguments: dict[str, Any] = field(default_factory=dict)
    reads_pool: bool = True


CASES = [
    PoolQueryCase(
        name="allocated-without-inheriting-branches",
        query_class=NumberPoolGetAllocated,
        arguments={"ranges": RANGES, "include_inherited_branches": False},
    ),
    PoolQueryCase(
        name="allocated-in-a-division",
        query_class=NumberPoolGetAllocated,
        arguments={"ranges": RANGES, "division": SITE_AND_ROLE},
    ),
    PoolQueryCase(name="used", query_class=NumberPoolGetUsed, arguments={"ranges": RANGES}),
    PoolQueryCase(
        name="free-in-a-division",
        query_class=NumberPoolGetFree,
        arguments={"min_value": 1, "max_value": 100, "division": SITE_AND_ROLE},
    ),
    PoolQueryCase(
        name="numbers-per-division",
        query_class=NumberPoolGetDivisions,
        arguments={"ranges": RANGES, "elements": [SITE_ELEMENT, ROLE_ELEMENT]},
    ),
    PoolQueryCase(
        name="held-outside-ranges",
        query_class=NumberPoolGetHeldOutsideRanges,
        arguments={
            "pool_id": "pool-id",
            "attribute_name": SCOPED_ATTRIBUTE_NAME,
            "node_kind": SCOPED_DEVICE.kind,
            "ranges": RANGES,
            "listed": 10,
        },
        reads_pool=False,
    ),
]


class TestNumberPoolQueryPlans:
    @pytest.fixture(scope="class")
    async def pool(self, db: InfrahubDatabase, scoped_schema_scope_class: None) -> CoreNumberPool:
        pool = await scoped_pool(db=db, name="vlan-per-site-and-role", allocation_scope=["site", "role"])
        # With index statistics from the data of an earlier test, Neo4j can join two index reads with a `Distinct` on
        # every variable, the list of branches included.
        await refresh_planner_statistics(db=db)
        return pool

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CASES])
    async def test_no_row_is_compared_on_the_list_of_branches(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, pool: CoreNumberPool, case: PoolQueryCase
    ) -> None:
        arguments = {**case.arguments, "pool": pool} if case.reads_pool else case.arguments
        query = await case.query_class.init(db=db, branch=default_branch_scope_class, **arguments)

        operators = await explain_plan_operators(db=db, query=query)

        assert any("AS branch_windows" in operator for operator in operators)
        assert [
            found for name in BRANCH_LISTS for found in operators_comparing(operators=operators, variable=name)
        ] == []
