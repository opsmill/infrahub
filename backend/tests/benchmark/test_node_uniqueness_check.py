"""Benchmarks of the uniqueness check that runs when a user creates or updates a node.

The constraint combines a relationship and an attribute. One of the two is shared by every node of the kind and comes
first in the schema, so a check that starts from the first field reads every node.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import BranchSupportType
from infrahub.core.node import Node
from infrahub.core.node.constraints.grouped_uniqueness import NodeGroupedUniquenessConstraint
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.database import InfrahubDatabase
from infrahub.dependencies.registry import build_component_registry
from infrahub.exceptions import UniquenessViolationError
from tests.benchmark.conftest import NBR_WARMUP, reset_database

DEVICE_COUNT = 500
SHARED_ROLE = "leaf"
STORED_NAME = "device-0"
NEW_NAME = "new-device"


@dataclass
class SiteData:
    branch: Branch
    full_site: Node
    """The site of `DEVICE_COUNT` devices."""
    small_site: Node
    """The site of one device."""
    empty_site: Node


@dataclass
class DeviceValues:
    name: str
    site: Node


@pytest.fixture(scope="module")
async def sites(db: InfrahubDatabase) -> SiteData:
    """`DEVICE_COUNT` devices in one site and one in a second site, all with the same role."""
    branch = await reset_database(db=db)
    schema_branch = registry.schema.get_schema_branch(name=branch.name)
    schema_branch.load_schema(
        schema=SchemaRoot(
            nodes=[
                {
                    "name": "Site",
                    "namespace": "Test",
                    "branch": BranchSupportType.AWARE.value,
                    "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                },
                {
                    "name": "Device",
                    "namespace": "Test",
                    "branch": BranchSupportType.AWARE.value,
                    "attributes": [{"name": "name", "kind": "Text"}, {"name": "role", "kind": "Text"}],
                    "relationships": [
                        {"name": "site", "peer": "TestSite", "cardinality": "one", "optional": False},
                    ],
                },
            ]
        )
    )
    schema_branch.process()

    async def create_site(name: str) -> Node:
        site = await Node.init(db=db, schema="TestSite", branch=branch)
        await site.new(db=db, name=name)
        await site.save(db=db)
        return site

    data = SiteData(
        branch=branch,
        full_site=await create_site(name="full-site"),
        small_site=await create_site(name="small-site"),
        empty_site=await create_site(name="empty-site"),
    )
    for index in range(DEVICE_COUNT):
        await (await _new_device(db=db, data=data, name=f"device-{index}", site=data.full_site)).save(db=db)
    await (await _new_device(db=db, data=data, name=STORED_NAME, site=data.small_site)).save(db=db)
    return data


async def _new_device(db: InfrahubDatabase, data: SiteData, name: str, site: Node) -> Node:
    device = await Node.init(db=db, schema="TestDevice", branch=data.branch)
    await device.new(db=db, name=name, role=SHARED_ROLE, site=site)
    return device


@pytest.fixture
def run_check(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, sites: SiteData
) -> Callable[..., Any]:
    """Measure the check of a new device that breaks no constraint, after a first check of one that does."""

    def _run(constraint: list[str], stored: DeviceValues, free: DeviceValues) -> None:
        device_schema = registry.schema.get_node_schema(name="TestDevice", branch=sites.branch, duplicate=False)
        device_schema.uniqueness_constraints = [constraint]
        checker = exec_async(
            build_component_registry().get_component, NodeGroupedUniquenessConstraint, db=db, branch=sites.branch
        )
        stored_device = exec_async(_new_device, db=db, data=sites, name=stored.name, site=stored.site)
        with pytest.raises(UniquenessViolationError):
            exec_async(checker.check, node=stored_device)

        free_device = exec_async(_new_device, db=db, data=sites, name=free.name, site=free.site)
        for _ in range(NBR_WARMUP):
            exec_async(checker.check, node=free_device)

        aio_benchmark(checker.check, node=free_device)

    return _run


def test_check_when_every_node_shares_the_peer(run_check: Callable[..., Any], sites: SiteData) -> None:
    run_check(
        constraint=["site", "name__value"],
        stored=DeviceValues(name=STORED_NAME, site=sites.full_site),
        free=DeviceValues(name=NEW_NAME, site=sites.full_site),
    )


def test_check_when_every_node_shares_the_value(run_check: Callable[..., Any], sites: SiteData) -> None:
    run_check(
        constraint=["role__value", "site"],
        stored=DeviceValues(name=NEW_NAME, site=sites.small_site),
        free=DeviceValues(name=NEW_NAME, site=sites.empty_site),
    )
