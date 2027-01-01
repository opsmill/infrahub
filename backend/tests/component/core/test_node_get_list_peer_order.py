from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.constants.enums import OrderDirection
from infrahub.core.constants import RelationshipCardinality, RelationshipDirection
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.order import OrderByEntry, OrderModel
from infrahub.core.query.node import NodeGetListQuery
from infrahub.core.query.subquery import build_subquery_order
from infrahub.core.registry import registry
from infrahub.core.schema import (
    AttributeSchema,
    DropdownChoice,
    GenericSchema,
    NodeSchema,
    RelationshipSchema,
    SchemaRoot,
)
from infrahub.core.timestamp import Timestamp
from tests.helpers.query_plan import explain_plan_operators, operators_comparing

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

PORT_KIND = "TestPort"
DEVICE_KIND = "TestDevice"
SERVER_KIND = "TestServer"
CHASSIS_KIND = "TestChassis"
EQUIPMENT_KIND = "TestEquipment"

SCHEMA = SchemaRoot(
    generics=[
        GenericSchema(
            name="Chassis",
            namespace="Test",
            attributes=[
                AttributeSchema(name="name", kind="Text"),
                AttributeSchema(name="rack_unit", kind="Number", optional=True),
            ],
        ),
        GenericSchema(
            name="Equipment",
            namespace="Test",
            attributes=[AttributeSchema(name="name", kind="Text")],
            relationships=[
                RelationshipSchema(
                    name="device",
                    peer=CHASSIS_KIND,
                    identifier="chassis__equipment",
                    cardinality=RelationshipCardinality.ONE,
                    direction=RelationshipDirection.OUTBOUND,
                    optional=True,
                ),
            ],
        ),
    ],
    nodes=[
        NodeSchema(
            name="Device",
            namespace="Test",
            inherit_from=[CHASSIS_KIND],
            attributes=[
                AttributeSchema(name="notes", kind="TextArea", optional=True),
                AttributeSchema(
                    name="status",
                    kind="Dropdown",
                    optional=True,
                    choices=[
                        DropdownChoice(name="active", label="In use"),
                        DropdownChoice(name="maintenance", label="Out of service"),
                    ],
                ),
                AttributeSchema(name="address", kind="IPHost", optional=True),
                AttributeSchema(name="network", kind="IPNetwork", optional=True),
            ],
            relationships=[
                RelationshipSchema(
                    name="ports",
                    peer=PORT_KIND,
                    identifier="device__port",
                    cardinality=RelationshipCardinality.MANY,
                    direction=RelationshipDirection.INBOUND,
                    optional=True,
                ),
            ],
        ),
        NodeSchema(
            name="Port",
            namespace="Test",
            attributes=[AttributeSchema(name="name", kind="Text")],
            relationships=[
                RelationshipSchema(
                    name="device",
                    peer=DEVICE_KIND,
                    identifier="device__port",
                    cardinality=RelationshipCardinality.ONE,
                    direction=RelationshipDirection.OUTBOUND,
                    optional=True,
                ),
                RelationshipSchema(
                    name="neighbor",
                    peer=PORT_KIND,
                    identifier="port__neighbor",
                    cardinality=RelationshipCardinality.ONE,
                    optional=True,
                ),
            ],
        ),
        NodeSchema(name="Server", namespace="Test", inherit_from=[EQUIPMENT_KIND]),
    ],
)


@dataclass
class PeerOrderDataset:
    feature_branch: Branch
    before_changes: Timestamp
    devices: dict[str, Node] = field(default_factory=dict)
    ports: dict[str, Node] = field(default_factory=dict)


@dataclass(frozen=True)
class PeerOrderCase:
    name: str
    kind: str
    relationship: str
    order_by: str


PEER_ORDER_CASES = [
    PeerOrderCase(name="text_of_a_shared_peer", kind=PORT_KIND, relationship="device", order_by="name__value"),
    PeerOrderCase(name="number_with_nulls", kind=PORT_KIND, relationship="device", order_by="rack_unit__value"),
    PeerOrderCase(name="text_too_large_for_an_index", kind=PORT_KIND, relationship="device", order_by="notes__value"),
    PeerOrderCase(name="label_of_a_dropdown", kind=PORT_KIND, relationship="device", order_by="status__label"),
    PeerOrderCase(
        name="binary_address_of_an_address", kind=PORT_KIND, relationship="device", order_by="address__binary_address"
    ),
    PeerOrderCase(
        name="prefix_length_of_an_address", kind=PORT_KIND, relationship="device", order_by="address__prefixlen"
    ),
    PeerOrderCase(
        name="binary_address_of_a_network", kind=PORT_KIND, relationship="device", order_by="network__binary_address"
    ),
    PeerOrderCase(
        name="prefix_length_of_a_network", kind=PORT_KIND, relationship="device", order_by="network__prefixlen"
    ),
    PeerOrderCase(name="peer_of_the_same_kind", kind=PORT_KIND, relationship="neighbor", order_by="name__value"),
    PeerOrderCase(name="several_peers_per_node", kind=DEVICE_KIND, relationship="ports", order_by="name__value"),
    PeerOrderCase(
        name="generic_with_a_generic_peer", kind=EQUIPMENT_KIND, relationship="device", order_by="rack_unit__value"
    ),
    PeerOrderCase(name="parent_in_a_hierarchy", kind="LocationRack", relationship="parent", order_by="name__value"),
]


@dataclass(frozen=True)
class SortKeysCase:
    name: str
    fields: tuple[str, ...]
    groups_nodes_on_default_branch: bool
    groups_nodes_on_another_branch: bool
    filters: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FilterCase:
    name: str
    filters: dict[str, Any]
    expected_count: int


FILTER_CASES = [
    FilterCase(
        name="attribute_of_the_node", filters={"name__values": ["port2", "port3", "port6", "port8"]}, expected_count=4
    ),
    FilterCase(name="other_attribute_of_the_same_peer", filters={"device__rack_unit__value": 3}, expected_count=2),
    FilterCase(
        name="attribute_of_another_peer",
        filters={"neighbor__name__values": ["port2", "z-renamed-on-branch"]},
        expected_count=2,
    ),
    FilterCase(
        name="same_attribute_of_the_same_peer", filters={"device__name__values": ["leaf2", "spine1"]}, expected_count=5
    ),
    FilterCase(name="without_the_peer", filters={"device__isnull": True}, expected_count=1),
    FilterCase(name="without_owner", filters={"node_metadata__owners__isnull": True}, expected_count=9),
]


SORT_KEYS_CASES = [
    SortKeysCase(
        name="peer_first",
        fields=("device__name__value", "name__value"),
        groups_nodes_on_default_branch=True,
        groups_nodes_on_another_branch=True,
    ),
    SortKeysCase(
        name="label_of_a_peer_first",
        fields=("device__status__label", "name__value"),
        groups_nodes_on_default_branch=False,
        groups_nodes_on_another_branch=False,
    ),
    SortKeysCase(
        name="attribute_first",
        fields=("name__value", "device__name__value"),
        groups_nodes_on_default_branch=False,
        groups_nodes_on_another_branch=False,
    ),
    SortKeysCase(
        name="creation_time_first",
        fields=("node_metadata__created_at", "device__name__value"),
        groups_nodes_on_default_branch=False,
        groups_nodes_on_another_branch=False,
    ),
    SortKeysCase(
        name="update_time_last",
        fields=("device__name__value", "node_metadata__updated_at"),
        groups_nodes_on_default_branch=True,
        groups_nodes_on_another_branch=True,
    ),
    SortKeysCase(
        name="update_time_before_a_later_key",
        fields=("device__name__value", "node_metadata__updated_at", "name__value"),
        groups_nodes_on_default_branch=True,
        groups_nodes_on_another_branch=False,
    ),
    SortKeysCase(
        name="filter_on_the_update_time_and_a_later_key",
        fields=("device__name__value", "name__value"),
        groups_nodes_on_default_branch=True,
        groups_nodes_on_another_branch=False,
        filters={"node_metadata__updated_at__after": Timestamp("2020-01-01T00:00:00Z").to_datetime()},
    ),
    SortKeysCase(
        name="filter_on_the_user_of_the_last_update_and_a_later_key",
        fields=("device__name__value", "name__value"),
        groups_nodes_on_default_branch=True,
        groups_nodes_on_another_branch=False,
        filters={"node_metadata__updated_by__id": "any-user"},
    ),
]


async def _set_peer(db: InfrahubDatabase, port: Node, branch: Branch, name: str, peer: Node | None) -> None:
    port = await NodeManager.get_one(db=db, id=port.id, branch=branch, raise_on_error=True)
    await port.get_relationship(name).update(db=db, data=peer)
    await port.save(db=db)


async def _set_name(db: InfrahubDatabase, node: Node, branch: Branch, name: str) -> None:
    node = await NodeManager.get_one(db=db, id=node.id, branch=branch, raise_on_error=True)
    node.get_attribute("name").value = name
    await node.save(db=db)


async def _read_order_from_every_path(
    db: InfrahubDatabase, branch: Branch, at: Timestamp, case: PeerOrderCase, direction: OrderDirection
) -> list[str]:
    """Sort the nodes by the value at the end of the latest path of each node, read separately for each node."""
    branch_filter, params = branch.get_query_filter_path(at=at)
    schema = registry.schema.get(name=case.kind, branch=branch, duplicate=False)
    order_subquery, order_params, order_value = await build_subquery_order(
        db=db,
        field=schema.get_relationship(name=case.relationship),
        name=case.relationship,
        order_by=case.order_by,
        branch_filter=branch_filter,
        branch=branch,
    )
    results = await db.execute_query(
        query=f"""
        MATCH (n:{case.kind})
        CALL (n) {{
            MATCH (:Root)<-[r:IS_PART_OF]-(n)
            WHERE {branch_filter}
            RETURN r.status = "active" AS exists
            ORDER BY r.branch_level DESC, r.from DESC
            LIMIT 1
        }}
        WITH n
        WHERE exists
        CALL (n) {{ {order_subquery} }}
        RETURN n.uuid AS uuid
        ORDER BY {order_value} {direction.value}, n.uuid
        """,
        params=params | order_params,
    )
    return [result["uuid"] for result in results]


class TestOrderByPeerAttribute:
    @pytest.fixture(scope="class")
    async def schema(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> SchemaBranch:
        return registry.schema.register_schema(schema=SCHEMA, branch=default_branch_scope_class.name)

    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        schema: SchemaBranch,
        hierarchical_location_data_scope_class: dict[str, Node],
    ) -> PeerOrderDataset:
        main = default_branch_scope_class
        devices: dict[str, Node] = {}
        # The text, the binary address and the prefix length each give another order of the addresses and the networks.
        for name, rack_unit, status, address, network in (
            ("leaf1", 7, "maintenance", "10.0.0.10/24", "10.0.0.0/24"),
            ("leaf2", None, "active", "10.0.0.2/32", "10.64.0.0/10"),
            ("spine1", 3, "maintenance", None, None),
            ("spine2", 9, "active", "9.0.0.1/8", "9.0.0.0/16"),
            ("unused", 1, None, None, None),
            ("retired", 2, None, None, None),
        ):
            device = await Node.init(db=db, schema=DEVICE_KIND, branch=main)
            await device.new(
                db=db,
                name=name,
                rack_unit=rack_unit,
                notes=f"notes of {name}",
                status=status,
                address=address,
                network=network,
            )
            await device.save(db=db)
            devices[name] = device

        ports: dict[str, Node] = {}
        for name, device_name, neighbor_name in (
            ("port1", "spine2", None),
            ("port2", "leaf1", "port1"),
            ("port3", "leaf1", None),
            ("port4", None, "port3"),
            ("port5", "spine1", None),
            ("port6", "leaf2", "port5"),
            ("port7", "leaf2", None),
            ("port8", None, None),
        ):
            port = await Node.init(db=db, schema=PORT_KIND, branch=main)
            await port.new(
                db=db,
                name=name,
                device=devices[device_name] if device_name else None,
                neighbor=ports[neighbor_name] if neighbor_name else None,
            )
            await port.save(db=db)
            ports[name] = port
        for name, device_name in (
            ("server1", "spine1"),
            ("server2", None),
            ("server3", "retired"),
            ("server4", "leaf1"),
        ):
            server = await Node.init(db=db, schema=SERVER_KIND, branch=main)
            await server.new(db=db, name=name, device=devices[device_name] if device_name else None)
            await server.save(db=db)
        before_changes = Timestamp()

        await _set_name(db=db, node=devices["leaf1"], branch=main, name="renamed-on-main")
        await _set_peer(db=db, port=ports["port5"], branch=main, name="device", peer=devices["leaf2"])
        await _set_peer(db=db, port=ports["port6"], branch=main, name="neighbor", peer=None)
        border = await Node.init(db=db, schema=DEVICE_KIND, branch=main)
        await border.new(db=db, name="border1", rack_unit=5, notes="notes of border1")
        await border.save(db=db)
        border_port = await Node.init(db=db, schema=PORT_KIND, branch=main)
        await border_port.new(db=db, name="port9", device=border)
        await border_port.save(db=db)

        feature_branch = await create_branch(branch_name="peer-order", db=db)
        await _set_name(db=db, node=devices["spine2"], branch=feature_branch, name="a-renamed-on-branch")
        # The device that the port leaves holds a later value than the device that it joins, and the other way round.
        await _set_peer(db=db, port=ports["port7"], branch=feature_branch, name="device", peer=devices["spine1"])
        await _set_peer(db=db, port=ports["port2"], branch=feature_branch, name="device", peer=devices["spine1"])
        await _set_peer(db=db, port=ports["port3"], branch=feature_branch, name="device", peer=None)
        await _set_peer(db=db, port=ports["port8"], branch=feature_branch, name="device", peer=devices["leaf2"])
        deleted_port = await NodeManager.get_one(
            db=db, id=ports["port4"].id, branch=feature_branch, raise_on_error=True
        )
        await deleted_port.delete(db=db)
        retired_device = await NodeManager.get_one(
            db=db, id=devices["retired"].id, branch=feature_branch, raise_on_error=True
        )
        await retired_device.delete(db=db)
        # For border1, the new port has the highest branch levels, and the port that moves to it has the latest value.
        branch_port = await Node.init(db=db, schema=PORT_KIND, branch=feature_branch)
        await branch_port.new(db=db, name="port10", device=border)
        await branch_port.save(db=db)
        await _set_peer(db=db, port=ports["port1"], branch=feature_branch, name="device", peer=border)
        await _set_name(db=db, node=ports["port1"], branch=feature_branch, name="z-renamed-on-branch")
        leaf2 = await NodeManager.get_one(db=db, id=devices["leaf2"].id, branch=feature_branch, raise_on_error=True)
        await leaf2.get_attribute("notes").delete(db=db)

        # Both ports of core1 get their name at the same time, so the port that was created last decides.
        core = await Node.init(db=db, schema=DEVICE_KIND, branch=main)
        await core.new(db=db, name="core1", rack_unit=4, notes="notes of core1")
        await core.save(db=db)
        core_ports = []
        for name in ("port11", "port12"):
            core_port = await Node.init(db=db, schema=PORT_KIND, branch=main)
            await core_port.new(db=db, name=name, device=core)
            await core_port.save(db=db)
            core_ports.append(core_port)
        renamed_at = Timestamp()
        for core_port, name in zip(core_ports, ("z-created-first", "a-created-last"), strict=True):
            core_port.get_attribute("name").value = name
            await core_port.save(db=db, at=renamed_at)

        await _set_name(db=db, node=devices["leaf2"], branch=main, name="renamed-after-the-branch")
        return PeerOrderDataset(
            feature_branch=feature_branch, before_changes=before_changes, devices=devices, ports=ports
        )

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in PEER_ORDER_CASES])
    @pytest.mark.parametrize("direction", list(OrderDirection))
    @pytest.mark.parametrize("on_feature_branch", [False, True])
    @pytest.mark.parametrize("before_changes", [False, True])
    async def test_the_order_is_the_one_of_a_read_of_every_path(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: PeerOrderDataset,
        case: PeerOrderCase,
        direction: OrderDirection,
        on_feature_branch: bool,
        before_changes: bool,
    ) -> None:
        branch = dataset.feature_branch if on_feature_branch else default_branch_scope_class
        at = dataset.before_changes if before_changes else Timestamp()
        query = await NodeGetListQuery.init(
            db=db,
            branch=branch,
            at=at,
            schema=registry.schema.get(name=case.kind, branch=branch, duplicate=False),
            order=OrderModel(by=(OrderByEntry(field=f"{case.relationship}__{case.order_by}", direction=direction),)),
        )

        await query.execute(db=db)

        expected = await _read_order_from_every_path(db=db, branch=branch, at=at, case=case, direction=direction)
        assert expected
        assert query.get_node_ids() == expected

    async def test_ports_follow_the_names_of_their_devices_and_ports_without_a_device_come_last(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: PeerOrderDataset
    ) -> None:
        order = OrderModel(
            by=(
                OrderByEntry(field="device__name__value", direction=OrderDirection.ASC),
                OrderByEntry(field="name__value", direction=OrderDirection.DESC),
            )
        )

        ports = await NodeManager.query(
            db=db, schema=PORT_KIND, branch=default_branch_scope_class, at=dataset.before_changes, order=order
        )

        assert [port.get_attribute("name").value for port in ports] == [
            "port3",
            "port2",
            "port7",
            "port6",
            "port5",
            "port1",
            "port8",
            "port4",
        ]

    async def test_ports_of_one_device_follow_the_time_of_their_last_update_and_then_their_name_on_the_default_branch(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: PeerOrderDataset
    ) -> None:
        order = OrderModel(
            by=(
                OrderByEntry(field="device__name__value", direction=OrderDirection.ASC),
                OrderByEntry(field="node_metadata__updated_at", direction=OrderDirection.DESC),
                OrderByEntry(field="name__value", direction=OrderDirection.ASC),
            )
        )

        ports = await NodeManager.query(db=db, schema=PORT_KIND, branch=default_branch_scope_class, order=order)

        assert [port.get_attribute("name").value for port in ports] == [
            "port9",
            "a-created-last",
            "z-created-first",
            "port6",
            "port5",
            "port7",
            "port3",
            "port2",
            "port1",
            "port8",
            "port4",
        ]

    async def test_a_second_attribute_of_the_device_sorts_the_ports_that_the_first_leaves_equal(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: PeerOrderDataset
    ) -> None:
        order = OrderModel(
            by=(
                OrderByEntry(field="device__status__value", direction=OrderDirection.DESC),
                OrderByEntry(field="device__name__value", direction=OrderDirection.DESC),
                OrderByEntry(field="name__value", direction=OrderDirection.ASC),
            )
        )

        ports = await NodeManager.query(
            db=db, schema=PORT_KIND, branch=default_branch_scope_class, at=dataset.before_changes, order=order
        )

        assert [port.get_attribute("name").value for port in ports] == [
            "port4",
            "port8",
            "port5",
            "port2",
            "port3",
            "port1",
            "port6",
            "port7",
        ]

    async def test_a_server_whose_device_is_deleted_on_a_branch_comes_last_only_on_that_branch(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: PeerOrderDataset
    ) -> None:
        order = OrderModel(by=(OrderByEntry(field="device__rack_unit__value"), OrderByEntry(field="name__value")))

        names = {
            branch.name: [
                server.get_attribute("name").value
                for server in await NodeManager.query(db=db, schema=EQUIPMENT_KIND, branch=branch, order=order)
            ]
            for branch in (default_branch_scope_class, dataset.feature_branch)
        }

        assert names == {
            default_branch_scope_class.name: ["server3", "server1", "server4", "server2"],
            dataset.feature_branch.name: ["server1", "server4", "server2", "server3"],
        }

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FILTER_CASES])
    @pytest.mark.parametrize("direction", list(OrderDirection))
    async def test_the_pages_and_the_count_of_a_filtered_list_match_the_order_of_the_peers(
        self, db: InfrahubDatabase, dataset: PeerOrderDataset, case: FilterCase, direction: OrderDirection
    ) -> None:
        page_size = 2
        branch = dataset.feature_branch
        at = Timestamp()
        matching_ports = await NodeManager.query(
            db=db, schema=PORT_KIND, branch=branch, at=at, filters=case.filters, order=OrderModel(disable=True)
        )
        matching_ids = {port.id for port in matching_ports}
        complete_order = await _read_order_from_every_path(
            db=db, branch=branch, at=at, case=PEER_ORDER_CASES[0], direction=direction
        )
        order = OrderModel(by=(OrderByEntry(field="device__name__value", direction=direction),))

        pages = [
            await NodeManager.query(
                db=db,
                schema=PORT_KIND,
                branch=branch,
                at=at,
                filters=case.filters,
                order=order,
                offset=offset,
                limit=page_size,
            )
            for offset in range(0, case.expected_count, page_size)
        ]
        count = await NodeManager.count(db=db, schema=PORT_KIND, branch=branch, at=at, filters=case.filters)

        assert count == case.expected_count
        assert [port.id for page in pages for port in page] == [
            port_id for port_id in complete_order if port_id in matching_ids
        ]

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in SORT_KEYS_CASES])
    @pytest.mark.parametrize("on_feature_branch", [False, True])
    async def test_the_sort_keys_the_filters_and_the_branch_decide_if_the_nodes_are_grouped_by_their_peers(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: PeerOrderDataset,
        case: SortKeysCase,
        on_feature_branch: bool,
    ) -> None:
        branch = dataset.feature_branch if on_feature_branch else default_branch_scope_class
        query = await NodeGetListQuery.init(
            db=db,
            branch=branch,
            schema=registry.schema.get_node_schema(name=PORT_KIND, branch=branch, duplicate=False),
            filters=case.filters,
            order=OrderModel(by=tuple(OrderByEntry(field=field) for field in case.fields)),
            limit=2,
        )

        operators = await explain_plan_operators(db=db, query=query)

        expected = case.groups_nodes_on_another_branch if on_feature_branch else case.groups_nodes_on_default_branch
        assert bool(operators_comparing(operators=operators, variable="peer_paths")) is expected, operators

    @pytest.mark.parametrize("direction", list(OrderDirection))
    async def test_neo4j_reads_a_later_sort_key_after_it_sorts_the_nodes_by_the_first(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: PeerOrderDataset,
        direction: OrderDirection,
    ) -> None:
        query = await NodeGetListQuery.init(
            db=db,
            branch=default_branch_scope_class,
            schema=registry.schema.get_node_schema(name=PORT_KIND, branch=default_branch_scope_class, duplicate=False),
            order=OrderModel(
                by=(OrderByEntry(field="device__name__value", direction=direction), OrderByEntry(field="name__value"))
            ),
            limit=2,
        )

        operators = await explain_plan_operators(db=db, query=query)

        # Neo4j ends a page with PartialTop only when its rows arrive sorted by the first key.
        assert any(operator.startswith("PartialTop") for operator in operators), operators


class TestPagesOrderedByPeerAttribute:
    @pytest.fixture(scope="class")
    async def branch_with_servers(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Branch:
        registry.schema.register_schema(schema=SCHEMA, branch=default_branch_scope_class.name)
        branch = await create_branch(branch_name="peer-order-pages", db=db)
        devices: list[Node | None] = [None]
        for rack_unit in range(4):
            device = await Node.init(db=db, schema=DEVICE_KIND, branch=branch)
            await device.new(db=db, name=f"device{rack_unit}", rack_unit=rack_unit)
            await device.save(db=db)
            devices.append(device)

        for index in range(40):
            server = await Node.init(db=db, schema=SERVER_KIND, branch=branch)
            await server.new(db=db, name=f"server{index:02}", device=devices[index % len(devices)])
            await server.save(db=db)
        return branch

    @pytest.mark.parametrize(
        "later_fields",
        [
            pytest.param((), id="equal_values_only"),
            pytest.param(("name__value",), id="attribute_of_the_node"),
            pytest.param(("device__name__value",), id="other_attribute_of_the_peer"),
            pytest.param(("node_metadata__updated_at", "name__value"), id="update_time_and_attribute_of_the_node"),
        ],
    )
    @pytest.mark.parametrize("first_direction", list(OrderDirection))
    async def test_a_page_holds_the_nodes_of_its_part_of_the_list(
        self,
        db: InfrahubDatabase,
        branch_with_servers: Branch,
        first_direction: OrderDirection,
        later_fields: tuple[str, ...],
    ) -> None:
        page_size = 5
        branch = branch_with_servers
        schema = registry.schema.get_node_schema(name=SERVER_KIND, branch=branch, duplicate=False)
        at = Timestamp()
        order = OrderModel(
            by=(
                OrderByEntry(field="device__rack_unit__value", direction=first_direction),
                *(OrderByEntry(field=later_field, direction=OrderDirection.DESC) for later_field in later_fields),
            )
        )

        async def read_ids(limit: int | None = None, offset: int | None = None) -> list[str]:
            query = await NodeGetListQuery.init(
                db=db, branch=branch, at=at, schema=schema, order=order, limit=limit, offset=offset
            )
            await query.execute(db=db)
            return query.get_node_ids()

        complete_list = await read_ids()

        pages = {
            offset: await read_ids(limit=page_size, offset=offset)
            for offset in range(len(complete_list) - page_size + 1)
        }

        assert len(complete_list) == 40
        assert pages == {offset: complete_list[offset : offset + page_size] for offset in pages}

    async def test_the_highest_value_sorts_a_node_whose_peers_were_written_at_the_same_time(
        self, db: InfrahubDatabase, branch_with_servers: Branch
    ) -> None:
        branch = branch_with_servers
        written_at = Timestamp()
        for device_name, port_names in (("one-port", ("m-port",)), ("two-ports", ("a-port", "z-port"))):
            device = await Node.init(db=db, schema=DEVICE_KIND, branch=branch)
            await device.new(db=db, name=device_name)
            await device.save(db=db, at=written_at)
            for port_name in port_names:
                port = await Node.init(db=db, schema=PORT_KIND, branch=branch)
                await port.new(db=db, name=port_name, device=device)
                await port.save(db=db, at=written_at)

        devices = await NodeManager.query(
            db=db,
            schema=DEVICE_KIND,
            branch=branch,
            filters={"name__values": ["one-port", "two-ports"]},
            order=OrderModel(by=(OrderByEntry(field="ports__name__value"),)),
        )

        assert [device.get_attribute("name").value for device in devices] == ["one-port", "two-ports"]
