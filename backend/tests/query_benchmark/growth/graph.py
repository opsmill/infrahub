"""A graph that grows by copying nodes that Infrahub saved, so its stored shape follows the data model."""

from __future__ import annotations

from dataclasses import dataclass
from ipaddress import IPv4Interface, IPv4Network
from itertools import batched
from typing import TYPE_CHECKING, Any

from infrahub.core import registry
from infrahub.core.constants import InfrahubKind, RelationshipKind
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from tests.helpers.bulk_branches import create_branches_in_bulk
from tests.helpers.number_pool import add_pool_range
from tests.helpers.planner_statistics import refresh_planner_statistics

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

DEVICE = "TestingDevice"
INTERFACE = "TestingInterface"
PREFIX = "TestingPrefix"
ADDRESS = "TestingAddress"
VLAN = "TestingVlan"

DEVICE_INTERFACES = "device__interfaces"

DEVICES_PER_UNIT = 50
INTERFACES_PER_DEVICE = 48
SITE_PREFIXES_PER_UNIT = 4
SUBNETS_PER_SITE_PREFIX = 49
SUBNETS_WITH_ADDRESSES = 25
ADDRESSES_PER_SUBNET = 10
VLANS_PER_UNIT = 250
MAX_UNITS = 60
HIGHEST_VLAN_ID = 1_000_000
COPIES_PER_TRANSACTION = 300

NODES_PER_UNIT = {
    DEVICE: DEVICES_PER_UNIT,
    INTERFACE: DEVICES_PER_UNIT * INTERFACES_PER_DEVICE,
    PREFIX: SITE_PREFIXES_PER_UNIT * (1 + SUBNETS_PER_SITE_PREFIX),
    ADDRESS: SITE_PREFIXES_PER_UNIT * SUBNETS_WITH_ADDRESSES * ADDRESSES_PER_SUBNET,
    VLAN: VLANS_PER_UNIT,
}

SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(
            name="Device",
            namespace="Testing",
            order_by=["name__value"],
            attributes=[
                AttributeSchema(name="name", kind="Text", unique=True),
                AttributeSchema(name="description", kind="Text", optional=True),
            ],
            relationships=[
                RelationshipSchema(
                    name="interfaces",
                    peer=INTERFACE,
                    identifier=DEVICE_INTERFACES,
                    cardinality="many",
                    kind=RelationshipKind.COMPONENT,
                )
            ],
        ),
        NodeSchema(
            name="Interface",
            namespace="Testing",
            order_by=["name__value"],
            attributes=[
                AttributeSchema(name="name", kind="Text"),
                AttributeSchema(name="enabled", kind="Boolean", default_value=True),
                AttributeSchema(name="description", kind="Text", optional=True),
            ],
            relationships=[
                RelationshipSchema(
                    name="device",
                    peer=DEVICE,
                    identifier=DEVICE_INTERFACES,
                    cardinality="one",
                    kind=RelationshipKind.PARENT,
                    optional=False,
                )
            ],
        ),
        NodeSchema(
            name="Prefix",
            namespace="Testing",
            inherit_from=[InfrahubKind.IPPREFIX],
            attributes=[AttributeSchema(name="description", kind="Text", optional=True)],
        ),
        NodeSchema(
            name="Address",
            namespace="Testing",
            inherit_from=[InfrahubKind.IPADDRESS],
            attributes=[AttributeSchema(name="description", kind="Text", optional=True)],
        ),
        NodeSchema(
            name="Vlan",
            namespace="Testing",
            order_by=["name__value"],
            attributes=[
                AttributeSchema(name="name", kind="Text"),
                AttributeSchema(name="vlan_id", kind="Number", optional=True),
            ],
        ),
    ]
)

# A value that a row does not give keeps the stored vertex of the template, as saving an equal value would.
COPY_NODES = """
MATCH (template:Node {uuid: $template})
UNWIND $rows AS row
CREATE (node:$(labels(template)))
SET node = properties(template), node.uuid = row.uuid
WITH template, node, row
CALL (template, node) {
    MATCH (template)-[edge:IS_PART_OF]->(root)
    CREATE (node)-[copy:IS_PART_OF]->(root)
    SET copy = properties(edge)
}
CALL (template, node, row) {
    MATCH (template)-[edge:HAS_ATTRIBUTE]->(old)
    CREATE (node)-[copy:HAS_ATTRIBUTE]->(new:$(labels(old)))
    SET copy = properties(edge), new = properties(old), new.uuid = row.uuid + '.' + old.name
    WITH old, new, row.values[old.name] AS value
    CALL (old, new) {
        MATCH (old)-[edge:!HAS_VALUE]->(property)
        CREATE (new)-[copy:$(type(edge))]->(property)
        SET copy = properties(edge)
    }
    CALL (old, new, value) {
        MATCH (old)<-[edge:IS_RESERVED]-(pool)
        CREATE (new)<-[copy:IS_RESERVED]-(pool)
        SET copy = properties(edge), copy.identifier = new.uuid, copy.allocated_values = [value.value]
    }
    CALL (old, new, value) {
        MATCH (old)-[edge:HAS_VALUE]->(stored)
        WHERE value IS NULL
        CREATE (new)-[copy:HAS_VALUE]->(stored)
        SET copy = properties(edge)
    }
    CALL (old, new, value) {
        MATCH (old)-[edge:HAS_VALUE]->(stored)
        WHERE value IS NOT NULL
        CREATE (new)-[copy:HAS_VALUE]->(own:$(labels(stored)))
        SET copy = properties(edge), own = properties(stored), own += value
    }
}
CALL (template, node, row) {
    MATCH (template)-[near:IS_RELATED]-(old:Relationship)-[far:IS_RELATED]-(template_peer:Node)
    WHERE old.uuid IN $relationships
    OPTIONAL MATCH (row_peer:Node {uuid: row.peers[old.name]})
    WITH node, near, old, far, row, coalesce(row_peer, template_peer) AS peer
    CREATE (new:$(labels(old)))
    SET new = properties(old), new.uuid = row.uuid + '.' + old.name
    WITH node, near, old, far, peer, new
    CALL (old, new) {
        MATCH (old)-[edge:!IS_RELATED]->(property)
        CREATE (new)-[copy:$(type(edge))]->(property)
        SET copy = properties(edge)
    }
    CALL (node, near, old, new) {
        WITH node, near, old, new
        WHERE endNode(near) = old
        CREATE (node)-[copy:IS_RELATED]->(new)
        SET copy = properties(near)
    }
    CALL (node, near, old, new) {
        WITH node, near, old, new
        WHERE startNode(near) = old
        CREATE (node)<-[copy:IS_RELATED]-(new)
        SET copy = properties(near)
    }
    CALL (far, old, new, peer) {
        WITH far, old, new, peer
        WHERE startNode(far) = old
        CREATE (new)-[copy:IS_RELATED]->(peer)
        SET copy = properties(far)
    }
    CALL (far, old, new, peer) {
        WITH far, old, new, peer
        WHERE endNode(far) = old
        CREATE (new)<-[copy:IS_RELATED]-(peer)
        SET copy = properties(far)
    }
}
"""


READ_RELATIONSHIPS = """
MATCH (:Node {uuid: $uuid})-[:IS_RELATED]-(relationship:Relationship)
RETURN relationship.uuid AS uuid
"""


@dataclass
class Template:
    """A saved node, with the relationships it had before another node was related to it."""

    node: Node
    relationships: list[str]


def _network_value(network: IPv4Network) -> dict[str, Any]:
    return {
        "value": str(network),
        "binary_address": f"{int(network.network_address):032b}",
        "prefixlen": network.prefixlen,
    }


def _address_value(address: IPv4Interface) -> dict[str, Any]:
    return {
        "value": str(address),
        "binary_address": f"{int(address.ip):032b}",
        "prefixlen": address.network.prefixlen,
    }


class GrowingGraph:
    """Devices with interfaces, an IPAM tree and a number pool, in a multiple of `NODES_PER_UNIT`."""

    def __init__(self, db: InfrahubDatabase, default_branch: Branch, namespace_id: str) -> None:
        self.db = db
        self.default_branch = default_branch
        self.namespace_id = namespace_id
        self.units = 0
        self.nbr_branches = 1
        self.branch: Branch
        self.pool: CoreNumberPool
        self.root_prefix_id: str
        self._templates: dict[str, Template] = {}

    async def create_templates(self) -> None:
        """Save one node of each kind through Infrahub, then create the branch that reads the copies."""
        device = await self._save_template(DEVICE, name="template")
        await self._save_template(INTERFACE, name="template", device=device)
        root = await self.save(PREFIX, prefix="10.0.0.0/8", ip_namespace=self.namespace_id)
        self.root_prefix_id = root.get_id()
        prefix = await self._save_template(PREFIX, prefix="10.0.0.0/24", ip_namespace=self.namespace_id, parent=root)
        await self._save_template(ADDRESS, address="10.0.0.1/24", ip_namespace=self.namespace_id, ip_prefix=prefix)

        registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool
        self.pool = await CoreNumberPool.init(db=self.db, schema=InfrahubKind.NUMBERPOOL)
        await self.pool.new(db=self.db, name="vlans", node=VLAN, node_attribute="vlan_id")
        await self.pool.save(db=self.db)
        await add_pool_range(db=self.db, pool=self.pool, start=1, end=HIGHEST_VLAN_ID)
        await self._save_template(VLAN, name="template", vlan_id={"from_pool": {"id": self.pool.get_id()}})

        self.branch = await create_branch(branch_name="growth", db=self.db)
        self.nbr_branches += 1

    async def grow_to(self, units: int) -> None:
        """Copy the templates until the graph holds `units` times `NODES_PER_UNIT`.

        Raises:
            ValueError: When the address plan has no room for `units`.

        """
        if units > MAX_UNITS:
            raise ValueError(f"The address plan has room for {MAX_UNITS} units")
        for unit in range(self.units, units):
            await self._add_unit(unit=unit)
        self.units = units
        await refresh_planner_statistics(db=self.db)

    async def open_branches(self, total: int) -> None:
        """Create open branches until `total` exist, the default branch included."""
        names = [f"growth-{index}" for index in range(self.nbr_branches, total)]
        await create_branches_in_bulk(db=self.db, names=names, branched_from=self.branch.branched_from)
        self.nbr_branches = max(self.nbr_branches, total)

    async def save(self, kind: str, **values: Any) -> Node:  # noqa: ANN401
        node = await Node.init(db=self.db, schema=kind)
        await node.new(db=self.db, **values)
        await node.save(db=self.db)
        return node

    async def _save_template(self, kind: str, **values: Any) -> Node:  # noqa: ANN401
        node = await self.save(kind, **values)
        rows = await self.db.execute_query(
            query=READ_RELATIONSHIPS, params={"uuid": node.get_id()}, name="growth_read_relationships"
        )
        self._templates[kind] = Template(node=node, relationships=[row["uuid"] for row in rows])
        return node

    async def _copy(self, kind: str, rows: list[dict[str, Any]]) -> None:
        template = self._templates[kind]
        for batch in batched(rows, COPIES_PER_TRANSACTION):
            await self.db.execute_query(
                query=COPY_NODES,
                params={
                    "template": template.node.get_id(),
                    "relationships": template.relationships,
                    "rows": list(batch),
                },
                name="growth_copy",
            )

    async def _add_unit(self, unit: int) -> None:
        devices = [f"device-{unit}-{index}" for index in range(DEVICES_PER_UNIT)]
        await self._copy(DEVICE, [{"uuid": uuid, "values": {"name": {"value": uuid}}, "peers": {}} for uuid in devices])
        await self._copy(
            INTERFACE,
            [
                {
                    "uuid": f"{device}-interface-{index}",
                    "values": {"name": {"value": f"{device}-interface-{index}"}},
                    "peers": {DEVICE_INTERFACES: device},
                }
                for device in devices
                for index in range(INTERFACES_PER_DEVICE)
            ],
        )
        await self._add_ipam(unit=unit)
        await self._copy(
            VLAN,
            [
                {
                    "uuid": f"vlan-{number}",
                    "values": {"name": {"value": f"vlan-{number}"}, "vlan_id": {"value": number}},
                    "peers": {},
                }
                for number in range(unit * VLANS_PER_UNIT + 2, (unit + 1) * VLANS_PER_UNIT + 2)
            ],
        )

    async def _add_ipam(self, unit: int) -> None:
        first_octet = 1 + unit * SITE_PREFIXES_PER_UNIT
        sites = [IPv4Network(f"10.{first_octet + index}.0.0/16") for index in range(SITE_PREFIXES_PER_UNIT)]
        subnets = [
            (site, subnet) for site in sites for subnet in list(site.subnets(new_prefix=24))[:SUBNETS_PER_SITE_PREFIX]
        ]
        await self._copy(
            PREFIX,
            [{"uuid": f"prefix-{site}", "values": {"prefix": _network_value(site)}, "peers": {}} for site in sites],
        )
        await self._copy(
            PREFIX,
            [
                {
                    "uuid": f"prefix-{subnet}",
                    "values": {"prefix": _network_value(subnet)},
                    "peers": {"parent__child": f"prefix-{site}"},
                }
                for site, subnet in subnets
            ],
        )
        addresses = [
            (subnet, IPv4Interface(f"{subnet.network_address + host}/24"))
            for site in sites
            for subnet in list(site.subnets(new_prefix=24))[:SUBNETS_WITH_ADDRESSES]
            for host in range(1, ADDRESSES_PER_SUBNET + 1)
        ]
        await self._copy(
            ADDRESS,
            [
                {
                    "uuid": f"address-{address}",
                    "values": {"address": _address_value(address)},
                    "peers": {"ip_prefix__ip_address": f"prefix-{subnet}"},
                }
                for subnet, address in addresses
            ],
        )
