"""Benchmarks of IPv6 prefix pool allocation."""

import ipaddress
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import BranchSupportType, InfrahubKind
from infrahub.core.initialization import create_ipam_namespace
from infrahub.core.node import Node
from infrahub.core.query.ipam import IPv6PrefixSubnetFetchFree
from infrahub.core.schema import SchemaRoot
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import NBR_WARMUP, reset_database

IPV6_SUBNET_COUNT = 500
IPV6_POOL_PREFIX = "2001:db8::/48"


@dataclass(frozen=True)
class IpamPoolData:
    branch: Branch
    namespace_id: str
    ipv6_root_id: str
    ipv6_root_network: ipaddress.IPv6Network


@pytest.fixture(scope="module")
async def ipam_pool_data(db: InfrahubDatabase) -> IpamPoolData:
    """Seed a /48 IPv6 supernet with `IPV6_SUBNET_COUNT` allocated /64 child prefixes."""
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

    ipv6_network = ipaddress.IPv6Network(IPV6_POOL_PREFIX)
    ipv6_root = await Node.init(db=db, schema="IpamIPPrefix", branch=branch)
    await ipv6_root.new(db=db, prefix=IPV6_POOL_PREFIX, ip_namespace=namespace)
    await ipv6_root.save(db=db)

    for _, subnet in zip(range(IPV6_SUBNET_COUNT), ipv6_network.subnets(new_prefix=64), strict=False):
        prefix = await Node.init(db=db, schema="IpamIPPrefix", branch=branch)
        await prefix.new(db=db, prefix=str(subnet), ip_namespace=namespace, parent=ipv6_root)
        await prefix.save(db=db)

    return IpamPoolData(
        branch=branch,
        namespace_id=namespace.id,
        ipv6_root_id=ipv6_root.id,
        ipv6_root_network=ipv6_network,
    )


def test_next_available_ipv6_prefix(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    ipam_pool_data: IpamPoolData,
) -> None:
    """Find the next free /64 inside a /48 with `IPV6_SUBNET_COUNT` allocated /64 children."""

    async def fetch_free() -> ipaddress.IPv6Network | None:
        query = await IPv6PrefixSubnetFetchFree.init(
            db=db,
            branch=ipam_pool_data.branch,
            obj=ipam_pool_data.ipv6_root_network,
            target_prefixlen=64,
            namespace=ipam_pool_data.namespace_id,
            parent_uuid=ipam_pool_data.ipv6_root_id,
            branch_agnostic=True,
        )
        await query.execute(db=db)
        data = query.get_prefix_data()
        return ipaddress.IPv6Network((int(data.free_start_bin, 2), 64)) if data else None

    expected = ipaddress.IPv6Network(f"2001:db8:0:{IPV6_SUBNET_COUNT:x}::/64")
    assert exec_async(fetch_free) == expected
    for _ in range(NBR_WARMUP):
        exec_async(fetch_free)

    aio_benchmark(fetch_free)
