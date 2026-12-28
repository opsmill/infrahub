from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core import registry
from infrahub.core.initialization import create_ipam_namespace
from infrahub.core.query import Query, QueryType
from tests.query_benchmark.conftest import RESULTS_FOLDER
from tests.query_benchmark.growth.cases import CASES
from tests.query_benchmark.growth.graph import ADDRESS, DEVICE, INTERFACE, PREFIX, SCHEMA, VLAN, GrowingGraph
from tests.query_benchmark.growth.report import (
    BASE_BRANCHES,
    BRANCH_FACTOR,
    MEBIBYTE,
    Growth,
    Measurement,
    describe_large_instance,
    measure,
    render_report,
    write_plans,
)

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

PLANS = RESULTS_FOLDER / "growth"
PREFIX_WITHOUT_ADDRESSES = "prefix-10.1.48.0/24"

STORED_SHAPE = """
MATCH (node:Node {uuid: $uuid})-[near]-(vertex)
WHERE vertex:Attribute OR vertex:Relationship
MATCH (vertex)-[far]-(other)
WHERE far <> near
RETURN type(near) AS near, startNode(near) = node AS near_out, vertex.name AS vertex, type(far) AS far,
    startNode(far) = vertex AS far_out, labels(other) AS other, keys(near) AS near_keys, keys(far) AS far_keys
"""


@pytest.fixture
async def graph(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> GrowingGraph:
    registry.schema.register_schema(schema=SCHEMA, branch=default_branch.name)
    namespace = await create_ipam_namespace(db=db)
    graph = GrowingGraph(db=db, default_branch=default_branch, namespace_id=namespace.get_id())
    await graph.create_templates()
    return graph


async def _stored_shape(db: InfrahubDatabase, uuid: str) -> list[str]:
    rows = await db.execute_query(query=STORED_SHAPE, params={"uuid": uuid}, name="growth_stored_shape")
    return sorted(str([sorted(value) if isinstance(value, list) else value for value in row.values()]) for row in rows)


async def test_copied_nodes_are_stored_as_saved_nodes(db: InfrahubDatabase, graph: GrowingGraph) -> None:
    await graph.grow_to(1)
    namespace = graph.namespace_id
    device = await graph.save(DEVICE, name="saved")

    interface = await graph.save(INTERFACE, name="saved", device=device)
    assert await _stored_shape(db, interface.get_id()) == await _stored_shape(db, "device-0-0-interface-0")

    prefix = await graph.save(PREFIX, prefix="10.0.1.0/24", ip_namespace=namespace, parent=graph.root_prefix_id)
    assert await _stored_shape(db, prefix.get_id()) == await _stored_shape(db, PREFIX_WITHOUT_ADDRESSES)

    address = await graph.save(ADDRESS, address="10.0.1.1/24", ip_namespace=namespace, ip_prefix=prefix)
    assert await _stored_shape(db, address.get_id()) == await _stored_shape(db, "address-10.1.0.1/24")

    vlan = await graph.save(VLAN, name="saved", vlan_id={"from_pool": {"id": graph.pool.get_id()}})
    assert await _stored_shape(db, vlan.get_id()) == await _stored_shape(db, "vlan-2")


class _CreateNodesQuery(Query):
    name = "growth_create_nodes"
    type = QueryType.WRITE

    async def query_init(self, db: InfrahubDatabase, **kwargs: object) -> None:
        self.add_to_query("UNWIND range(1, 20000) AS number\nCREATE (created:GrowthCreated {number: number})")
        self.return_labels = ["count(created) AS created"]


async def test_measure_counts_uncommitted_changes_and_undoes_them(db: InfrahubDatabase) -> None:
    query = await _CreateNodesQuery.init(db=db)

    measurement = await measure(db=db, query=query, counts_rows=False)

    assert measurement.memory > 5 * MEBIBYTE, "The profile alone reports less than 1 MiB for this query"
    left = await db.execute_query("MATCH (created:GrowthCreated) RETURN count(created) AS count", name="growth_left")
    assert left[0]["count"] == 0


@pytest.mark.timeout(1800)
async def test_report_the_queries_that_fail_on_a_large_instance(
    db: InfrahubDatabase, graph: GrowingGraph, pytestconfig: pytest.Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = [case for case in CASES if pytestconfig.getoption("growth_case") in case.name]
    units = pytestconfig.getoption("growth_units")
    assert cases, "No case has this text in its name"

    async def measure_all() -> list[Measurement]:
        return [await measure(db=db, query=await case.build(graph), counts_rows=case.counts_rows) for case in cases]

    await graph.open_branches(BASE_BRANCHES)
    await graph.grow_to(1)
    base = await measure_all()
    await graph.grow_to(units)
    more_nodes = await measure_all()
    await graph.open_branches(BASE_BRANCHES * BRANCH_FACTOR)
    more_branches = await measure_all()

    growths = [
        Growth(case=case, units=units, base=first, more_nodes=nodes, more_branches=branches)
        for case, first, nodes, branches in zip(cases, base, more_nodes, more_branches, strict=True)
    ]
    write_plans(growths, folder=PLANS)
    with capsys.disabled():
        print(f"\n\n{render_report(growths)}\n\n{describe_large_instance()}\nThe plans are in {PLANS}")

    empty = [
        growth.case.name
        for growth in growths
        if growth.case.returns_rows and not growth.base.out_of_memory and growth.base.rows == 0
    ]
    assert not empty, "A case that returns no rows does not reach the data it should measure"
