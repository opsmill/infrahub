"""The queries the growth check measures, each with a call that a user action makes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.constants.enums import OrderDirection
from infrahub.core import registry
from infrahub.core.constants import (
    InfrahubKind,
    RelationshipDirection,
    RelationshipHierarchyDirection,
    SchemaPathType,
)
from infrahub.core.migrations.query.attribute_remove import AttributeRemoveQuery
from infrahub.core.order import NodeMetaOrder, OrderModel
from infrahub.core.path import SchemaPath
from infrahub.core.query.dependent_nodes import DependentNodesQuery
from infrahub.core.query.node import NodeGetHierarchyQuery, NodeGetListQuery, NodeListGetAttributeQuery
from infrahub.core.query.relationship import RelationshipGetPeerQuery
from infrahub.core.query.resource_manager import NumberPoolGetAllocated, NumberPoolGetFree
from infrahub.core.relationship import Relationship
from infrahub.core.validators.relationship.optional import RelationshipOptionalUpdateValidatorQuery
from infrahub.core.validators.uniqueness.model import (
    NodeUniquenessQueryRequestValued,
    QueryAttributePathValued,
    QueryRelationshipPathValued,
)
from infrahub.core.validators.uniqueness.query.validation import UniquenessValidationQuery
from tests.query_benchmark.growth.graph import (
    ADDRESS,
    DEVICE,
    DEVICE_INTERFACES,
    HIGHEST_VLAN_ID,
    INTERFACE,
    PREFIX,
    VLAN,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.core.query import Query
    from tests.query_benchmark.growth.graph import GrowingGraph

PAGE_SIZE = 40


@dataclass(frozen=True)
class GrowthCase:
    """One query, and an estimate of how many nodes of `kind` a large instance holds.

    `kind` is the kind whose number of nodes decides the cost of the query.
    `reads_every_node` gives the reason when the query has to read all of them for a small answer.
    `returns_rows` is false for a check that returns nothing on valid data. `user_waits` is false for
    a query that runs once, during a schema change or an upgrade.
    """

    name: str
    kind: str
    full_size: int
    build: Callable[[GrowingGraph], Awaitable[Query]]
    counts_rows: bool = False
    reads_every_node: str | None = None
    returns_rows: bool = True
    user_waits: bool = True


async def _list_page(graph: GrowingGraph) -> Query:
    return await NodeGetListQuery.init(
        db=graph.db,
        branch=graph.default_branch,
        schema=registry.schema.get(name=INTERFACE, branch=graph.default_branch),
        limit=PAGE_SIZE,
        offset=0,
    )


async def _list_page_by_update_time_on_branch(graph: GrowingGraph) -> Query:
    return await NodeGetListQuery.init(
        db=graph.db,
        branch=graph.branch,
        schema=registry.schema.get(name=INTERFACE, branch=graph.branch),
        order=OrderModel(node_metadata=NodeMetaOrder(updated_at=OrderDirection.DESC)),
        limit=PAGE_SIZE,
        offset=0,
    )


async def _empty_dropdown_search(graph: GrowingGraph) -> Query:
    return await NodeGetListQuery.init(
        db=graph.db,
        branch=graph.default_branch,
        schema=registry.schema.get(name=INTERFACE, branch=graph.default_branch),
        filters={"any__value": ""},
        partial_match=True,
        limit=PAGE_SIZE,
        offset=0,
    )


async def _attributes_of_one_page(graph: GrowingGraph) -> Query:
    return await NodeListGetAttributeQuery.init(
        db=graph.db, branch=graph.default_branch, ids=[f"device-0-0-interface-{index}" for index in range(PAGE_SIZE)]
    )


async def _descendants_on_branch(graph: GrowingGraph) -> Query:
    return await NodeGetHierarchyQuery.init(
        db=graph.db,
        branch=graph.branch,
        direction=RelationshipHierarchyDirection.DESCENDANTS,
        node_schema=registry.schema.get(name=PREFIX, branch=graph.branch),
        node_id=graph.root_prefix_id,
    )


async def _dependents_of_one_node(graph: GrowingGraph) -> Query:
    return await DependentNodesQuery.init(
        db=graph.db,
        branch=graph.branch,
        node_kind=INTERFACE,
        relationship_identifier=DEVICE_INTERFACES,
        relationship_direction=RelationshipDirection.BIDIR,
        peer_uuids=["device-0-7"],
        default_branch_name=registry.default_branch,
    )


async def _numbers_in_use(graph: GrowingGraph) -> Query:
    return await NumberPoolGetAllocated.init(
        db=graph.db,
        branch=graph.default_branch,
        pool=graph.pool,
        ranges=[[1, HIGHEST_VLAN_ID]],
        limit=PAGE_SIZE,
        offset=0,
    )


async def _next_free_number(graph: GrowingGraph) -> Query:
    return await NumberPoolGetFree.init(
        db=graph.db, branch=graph.default_branch, pool=graph.pool, min_value=1, max_value=HIGHEST_VLAN_ID
    )


async def _remove_attribute(graph: GrowingGraph) -> Query:
    return await AttributeRemoveQuery.init(
        db=graph.db, branch=graph.default_branch, attribute_name="description", node_kinds=[ADDRESS]
    )


async def _make_relationship_mandatory(graph: GrowingGraph) -> Query:
    return await RelationshipOptionalUpdateValidatorQuery.init(
        db=graph.db,
        branch=graph.default_branch,
        node_schema=registry.schema.get(name=INTERFACE, branch=graph.default_branch),
        schema_path=SchemaPath(path_type=SchemaPathType.RELATIONSHIP, schema_kind=INTERFACE, field_name="device"),
    )


async def _related_nodes(graph: GrowingGraph, kind: str, node_id: str, relationship: str) -> Query:
    return await RelationshipGetPeerQuery.init(
        db=graph.db,
        branch=graph.default_branch,
        source_ids=[node_id],
        source_kind=kind,
        schema=registry.schema.get(name=kind, branch=graph.default_branch).get_relationship(relationship),
        filters={},
        rel=Relationship,
        limit=PAGE_SIZE,
        offset=0,
    )


async def _interfaces_of_one_device(graph: GrowingGraph) -> Query:
    return await _related_nodes(graph, kind=DEVICE, node_id="device-0-7", relationship="interfaces")


async def _addresses_of_one_namespace(graph: GrowingGraph) -> Query:
    return await _related_nodes(
        graph, kind=InfrahubKind.NAMESPACE, node_id=graph.namespace_id, relationship="ip_addresses"
    )


def _address_paths(graph: GrowingGraph) -> tuple[QueryRelationshipPathValued, QueryAttributePathValued]:
    schema = registry.schema.get(name=ADDRESS, branch=graph.default_branch)
    return (
        QueryRelationshipPathValued(
            relationship_schema=schema.get_relationship("ip_namespace"),
            peer_id=graph.namespace_id,
            attribute_name=None,
            attribute_value=None,
        ),
        QueryAttributePathValued(attribute_name="address", value="10.1.3.4/24"),
    )


async def _save_checks_namespace_then_address(graph: GrowingGraph) -> Query:
    namespace, address = _address_paths(graph)
    return await UniquenessValidationQuery.init(
        db=graph.db,
        branch=graph.default_branch,
        query_request=NodeUniquenessQueryRequestValued(kind=ADDRESS, unique_valued_paths=[namespace, address]),
    )


async def _save_checks_address_then_namespace(graph: GrowingGraph) -> Query:
    namespace, address = _address_paths(graph)
    return await UniquenessValidationQuery.init(
        db=graph.db,
        branch=graph.default_branch,
        query_request=NodeUniquenessQueryRequestValued(kind=ADDRESS, unique_valued_paths=[address, namespace]),
    )


CASES = [
    GrowthCase(
        name="open a list page",
        kind=INTERFACE,
        full_size=240_000,
        build=_list_page,
        reads_every_node="the page is sorted, so the query reads the kind before it returns the first rows",
    ),
    GrowthCase(
        name="sort a list by update time on a branch",
        kind=INTERFACE,
        full_size=240_000,
        build=_list_page_by_update_time_on_branch,
        reads_every_node="the update time is computed for each node before the sort",
    ),
    GrowthCase(name="open a dropdown search", kind=INTERFACE, full_size=240_000, build=_empty_dropdown_search),
    GrowthCase(
        name="read the attributes of one page", kind=INTERFACE, full_size=240_000, build=_attributes_of_one_page
    ),
    GrowthCase(
        name="count the descendants of a prefix on a branch",
        kind=PREFIX,
        full_size=10_000,
        build=_descendants_on_branch,
        counts_rows=True,
        reads_every_node="the count covers every descendant",
    ),
    GrowthCase(
        name="find the nodes that depend on one node", kind=INTERFACE, full_size=240_000, build=_dependents_of_one_node
    ),
    GrowthCase(
        name="list the numbers in use of a pool",
        kind=VLAN,
        full_size=20_000,
        build=_numbers_in_use,
        reads_every_node="the page is sorted by value across the whole pool",
    ),
    GrowthCase(
        name="allocate the next free number",
        kind=VLAN,
        full_size=20_000,
        build=_next_free_number,
        reads_every_node="every number in use is compared to find a free one",
    ),
    GrowthCase(
        name="remove an attribute from the schema",
        kind=ADDRESS,
        full_size=100_000,
        build=_remove_attribute,
        reads_every_node="the migration updates every node of the kind",
        user_waits=False,
    ),
    GrowthCase(
        name="make a relationship mandatory",
        kind=INTERFACE,
        full_size=240_000,
        build=_make_relationship_mandatory,
        reads_every_node="the check covers every node of the kind",
        returns_rows=False,
        user_waits=False,
    ),
    GrowthCase(
        name="save an address, unique by namespace and address",
        kind=ADDRESS,
        full_size=100_000,
        build=_save_checks_namespace_then_address,
    ),
    GrowthCase(
        name="save an address, unique by address and namespace",
        kind=ADDRESS,
        full_size=100_000,
        build=_save_checks_address_then_namespace,
    ),
    GrowthCase(
        name="open the interfaces of a device", kind=INTERFACE, full_size=240_000, build=_interfaces_of_one_device
    ),
    GrowthCase(
        name="open the addresses of a namespace",
        kind=ADDRESS,
        full_size=100_000,
        build=_addresses_of_one_namespace,
        reads_every_node="the page is sorted by address across the whole namespace",
    ),
    GrowthCase(
        name="count the addresses of a namespace",
        kind=ADDRESS,
        full_size=100_000,
        build=_addresses_of_one_namespace,
        counts_rows=True,
        reads_every_node="the count covers every address of the namespace",
    ),
]
