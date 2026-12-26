from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core import registry
from infrahub.core.initialization import create_ipam_namespace
from tests.query_benchmark.growth.cases import CASES
from tests.query_benchmark.growth.graph import ADDRESS, DEVICE, INTERFACE, PREFIX, SCHEMA, VLAN, GrowingGraph
from tests.query_benchmark.growth.report import (
    BASE_BRANCHES,
    BRANCH_FACTOR,
    NODE_FACTOR,
    Growth,
    Measurement,
    measure,
    render_report,
)

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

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


@pytest.mark.timeout(900)
async def test_report_the_queries_that_fail_on_a_large_instance(
    db: InfrahubDatabase, graph: GrowingGraph, capsys: pytest.CaptureFixture[str]
) -> None:
    async def measure_all() -> list[Measurement]:
        return [await measure(db=db, query=await case.build(graph), counts_rows=case.counts_rows) for case in CASES]

    await graph.open_branches(BASE_BRANCHES)
    await graph.grow_to(1)
    base = await measure_all()
    await graph.grow_to(NODE_FACTOR)
    more_nodes = await measure_all()
    await graph.open_branches(BASE_BRANCHES * BRANCH_FACTOR)
    more_branches = await measure_all()

    growths = [
        Growth(case=case, base=first, more_nodes=nodes, more_branches=branches)
        for case, first, nodes, branches in zip(CASES, base, more_nodes, more_branches, strict=True)
    ]
    with capsys.disabled():
        print(f"\n\n{render_report(growths)}\n")

    empty = [
        growth.case.name
        for growth in growths
        if growth.case.returns_rows and not growth.error and growth.base.rows == 0
    ]
    assert not empty, "A case that returns no rows does not reach the data it should measure"
