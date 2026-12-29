from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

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
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

PORT_KIND = "TestPort"
DEVICE_KIND = "TestDevice"

SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(
            name="Device",
            namespace="Test",
            attributes=[
                AttributeSchema(name="name", kind="Text"),
                AttributeSchema(name="rack_unit", kind="Number", optional=True),
                AttributeSchema(name="notes", kind="TextArea", optional=True),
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
    ]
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
    PeerOrderCase(name="peer_of_the_same_kind", kind=PORT_KIND, relationship="neighbor", order_by="name__value"),
    PeerOrderCase(name="several_peers_per_node", kind=DEVICE_KIND, relationship="ports", order_by="name__value"),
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
    """Sort the nodes on the value that a separate read of every complete path of each node elects."""
    branch_filter, params = branch.get_query_filter_path(at=at)
    schema = registry.schema.get_node_schema(name=case.kind, branch=branch, duplicate=False)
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
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, schema: SchemaBranch
    ) -> PeerOrderDataset:
        main = default_branch_scope_class
        devices: dict[str, Node] = {}
        for name, rack_unit in (("leaf1", 7), ("leaf2", None), ("spine1", 3), ("spine2", 9), ("unused", 1)):
            device = await Node.init(db=db, schema=DEVICE_KIND, branch=main)
            await device.new(db=db, name=name, rack_unit=rack_unit, notes=f"notes of {name}")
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
        before_changes = Timestamp()

        await _set_name(db=db, node=devices["leaf1"], branch=main, name="renamed-on-main")
        await _set_peer(db=db, port=ports["port5"], branch=main, name="device", peer=devices["leaf2"])
        await _set_peer(db=db, port=ports["port6"], branch=main, name="neighbor", peer=None)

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
            schema=registry.schema.get_node_schema(name=case.kind, branch=branch, duplicate=False),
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

    async def test_a_filter_and_a_page_keep_the_order_of_the_peers(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dataset: PeerOrderDataset
    ) -> None:
        names = ["port1", "port2", "port6", "port8"]

        ports = await NodeManager.query(
            db=db,
            schema=PORT_KIND,
            branch=default_branch_scope_class,
            at=dataset.before_changes,
            filters={"name__values": names},
            order=OrderModel(by=(OrderByEntry(field="device__name__value", direction=OrderDirection.DESC),)),
            offset=1,
            limit=2,
        )

        assert [port.get_attribute("name").value for port in ports] == ["port1", "port6"]
