"""Benchmarks of the IP address management reads and of the allocation of the next free address."""

import ipaddress
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import BranchSupportType, InfrahubKind, RelationshipHierarchyDirection
from infrahub.core.initialization import create_branch, create_ipam_namespace
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.resource_manager.ip_address_pool import CoreIPAddressPool
from infrahub.core.schema import SchemaRoot
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import NBR_WARMUP, reset_database

SUBNET_COUNT = 100
DELETED_SUBNET_COUNT = 10
ADDRESS_COUNT = 100
PAGE_SIZE = 20
ROOT_PREFIX = "10.0.0.0/8"
ADDRESS_SUBNET = "10.0.0.0/24"
POOL_PREFIX = "10.1.0.0/16"


@dataclass
class IpamData:
    branch: Branch
    namespace_id: str
    pool: CoreIPAddressPool
    root_id: str
    subnet_ids: list[str]


@pytest.fixture(scope="module")
async def ipam(db: InfrahubDatabase) -> IpamData:
    """A /8 with `SUBNET_COUNT` /24 subnets under it, `ADDRESS_COUNT` addresses in the first one and a pool of /16."""
    branch = await reset_database(db=db)
    schema_branch = registry.schema.get_schema_branch(name=branch.name)
    schema_branch.load_schema(
        schema=SchemaRoot(
            nodes=[
                {
                    "name": "IPPrefix",
                    "namespace": "Ipam",
                    "default_filter": "prefix__value",
                    "order_by": ["prefix__value"],
                    "display_label": "prefix__value",
                    "branch": BranchSupportType.AWARE.value,
                    "inherit_from": [InfrahubKind.IPPREFIX, InfrahubKind.WEIGHTED_POOL_RESOURCE],
                },
                {
                    "name": "IPAddress",
                    "namespace": "Ipam",
                    "default_filter": "address__value",
                    "order_by": ["address__value"],
                    "display_label": "address__value",
                    "branch": BranchSupportType.AWARE.value,
                    "inherit_from": [InfrahubKind.IPADDRESS],
                },
            ]
        )
    )
    schema_branch.process()
    branch.update_schema_hash()
    await branch.save(db=db)

    namespace = await create_ipam_namespace(db=db)
    registry.default_ipnamespace = namespace.id

    root = await Node.init(db=db, schema="IpamIPPrefix", branch=branch)
    await root.new(db=db, prefix=ROOT_PREFIX, ip_namespace=namespace)
    await root.save(db=db)

    subnets = ipaddress.ip_network(ROOT_PREFIX).subnets(new_prefix=24)
    parents: dict[str, Node] = {}
    for _, subnet in zip(range(SUBNET_COUNT), subnets, strict=False):
        prefix = await Node.init(db=db, schema="IpamIPPrefix", branch=branch)
        await prefix.new(db=db, prefix=str(subnet), ip_namespace=namespace, parent=root)
        await prefix.save(db=db)
        parents[str(subnet)] = prefix

    for host in list(ipaddress.ip_network(ADDRESS_SUBNET).hosts())[:ADDRESS_COUNT]:
        address = await Node.init(db=db, schema="IpamIPAddress", branch=branch)
        await address.new(db=db, address=f"{host}/24", ip_namespace=namespace, ip_prefix=parents[ADDRESS_SUBNET])
        await address.save(db=db)

    pool_prefix = await Node.init(db=db, schema="IpamIPPrefix", branch=branch)
    await pool_prefix.new(db=db, prefix=POOL_PREFIX, ip_namespace=namespace, parent=root)
    await pool_prefix.save(db=db)

    pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPADDRESSPOOL, branch=branch)
    pool = await CoreIPAddressPool.init(schema=pool_schema, db=db)
    await pool.new(
        db=db,
        name="benchmark-pool",
        resources=[pool_prefix],
        ip_namespace=namespace,
        default_address_type="IpamIPAddress",
    )
    await pool.save(db=db)

    return IpamData(
        branch=branch,
        namespace_id=namespace.id,
        pool=pool,
        root_id=root.id,
        subnet_ids=[prefix.id for prefix in parents.values()],
    )


@pytest.fixture(scope="module")
async def branch_with_deleted_subnets(db: InfrahubDatabase, ipam: IpamData) -> Branch:
    """A branch that deletes the last `DELETED_SUBNET_COUNT` subnets of the /8."""
    branch = await create_branch(db=db, branch_name="deleted-subnets")
    for subnet_id in ipam.subnet_ids[-DELETED_SUBNET_COUNT:]:
        subnet = await NodeManager.get_one(db=db, id=subnet_id, branch=branch, raise_on_error=True)
        await subnet.delete(db=db)
    return branch


@pytest.fixture
def benchmark_branch(ipam: IpamData) -> Branch:
    return ipam.branch


def test_list_of_prefixes(run_graphql: Callable[..., Any], ipam: IpamData) -> None:
    """The first page of the prefix list, which includes the parent and the children of each prefix."""
    query = """
    query ($limit: Int) {
        IpamIPPrefix(limit: $limit) {
            count
            edges { node { id prefix { value } parent { node { id } } children { count } } }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        assert data["IpamIPPrefix"]["count"] == SUBNET_COUNT + 2
        assert len(data["IpamIPPrefix"]["edges"]) == PAGE_SIZE

    run_graphql(source=query, check=check, variables={"limit": PAGE_SIZE})


def test_addresses_of_a_subnet(run_graphql: Callable[..., Any], ipam: IpamData) -> None:
    query = """
    query ($prefix: String) {
        IpamIPPrefix(prefix__value: $prefix) {
            edges { node { id ip_addresses { count edges { node { id address { value } } } } } }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        assert data["IpamIPPrefix"]["edges"][0]["node"]["ip_addresses"]["count"] == ADDRESS_COUNT

    run_graphql(source=query, check=check, variables={"prefix": ADDRESS_SUBNET})


def test_next_available_address(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, ipam: IpamData
) -> None:
    """Find the first free address of the pool, which looks at the addresses already allocated in it."""
    kwargs = {"db": db, "branch": ipam.branch}
    assert exec_async(ipam.pool.get_next, **kwargs) is not None
    for _ in range(NBR_WARMUP):
        exec_async(ipam.pool.get_next, **kwargs)

    aio_benchmark(ipam.pool.get_next, **kwargs)


def test_count_of_descendants_on_a_branch(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    ipam: IpamData,
    branch_with_deleted_subnets: Branch,
) -> None:
    """Count the prefixes below the /8 on a branch that deleted some of them."""
    kwargs = {
        "db": db,
        "id": ipam.root_id,
        "direction": RelationshipHierarchyDirection.DESCENDANTS,
        "node_schema": registry.schema.get_node_schema(name="IpamIPPrefix", branch=branch_with_deleted_subnets),
        "filters": {},
        "branch": branch_with_deleted_subnets,
    }
    assert exec_async(NodeManager.count_hierarchy, **kwargs) == SUBNET_COUNT + 1 - DELETED_SUBNET_COUNT
    for _ in range(NBR_WARMUP):
        exec_async(NodeManager.count_hierarchy, **kwargs)

    aio_benchmark(NodeManager.count_hierarchy, **kwargs)
