import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import BranchSupportType
from infrahub.core.initialization import create_default_branch, create_global_branch, create_root_node
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.utils import delete_all_nodes
from infrahub.database import InfrahubDatabase

NBR_WARMUP = int(os.getenv("INFRAHUB_BENCHMARK_NBR_WARMUP", "5"))
CAR_COUNT = 600
CARS_OF_JOHN = 3
LOOKED_UP_CAR_INDEX = 300
"""A car owned by the fleet, so a lookup by its name starts from a value that one node holds."""
SITE_COUNT = 20
RACKS_PER_SITE = 10


@dataclass
class FilteredLookupData:
    john_id: str
    fleet_id: str
    car_name: str


@pytest.fixture(scope="module")
async def reset_environment(db: InfrahubDatabase) -> None:
    registry.delete_all()
    await delete_all_nodes(db=db)
    await create_root_node(db=db)


@pytest.fixture(scope="module")
async def default_branch(reset_environment: None, db: InfrahubDatabase) -> Branch:
    branch = await create_default_branch(db=db)
    await create_global_branch(db=db)
    registry.schema = SchemaManager()
    return branch


@pytest.fixture(scope="module")
async def car_owner_schema(db: InfrahubDatabase, default_branch: Branch) -> SchemaBranch:
    schema_branch = registry.schema.get_schema_branch(name=default_branch.name)
    schema_branch.load_schema(schema=SchemaRoot(**internal_schema))
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.load_schema(
        schema=SchemaRoot(
            generics=[
                {
                    "name": "Location",
                    "namespace": "Test",
                    "default_filter": "name__value",
                    "branch": BranchSupportType.AWARE.value,
                    "hierarchical": True,
                    "attributes": [{"name": "name", "kind": "Text"}],
                }
            ],
            nodes=[
                {
                    "name": "Site",
                    "namespace": "Test",
                    "inherit_from": ["TestLocation"],
                    "parent": "",
                    "children": "TestRack",
                },
                {
                    "name": "Rack",
                    "namespace": "Test",
                    "inherit_from": ["TestLocation"],
                    "parent": "TestSite",
                    "children": "",
                },
                {
                    "name": "Person",
                    "namespace": "Test",
                    "default_filter": "name__value",
                    "branch": BranchSupportType.AWARE.value,
                    "attributes": [{"name": "name", "kind": "Text"}],
                    "relationships": [{"name": "cars", "peer": "TestCar", "cardinality": "many"}],
                },
                {
                    "name": "Car",
                    "namespace": "Test",
                    "default_filter": "name__value",
                    "branch": BranchSupportType.AWARE.value,
                    "attributes": [{"name": "name", "kind": "Text"}],
                    "relationships": [{"name": "owner", "peer": "TestPerson", "cardinality": "one"}],
                },
            ],
        )
    )
    schema_branch.process()
    default_branch.update_schema_hash()
    await default_branch.save(db=db)
    return schema_branch


@pytest.fixture(scope="module")
async def filtered_lookup_data(
    db: InfrahubDatabase, default_branch: Branch, car_owner_schema: SchemaBranch
) -> FilteredLookupData:
    """Two owners and `CAR_COUNT` cars: john owns `CARS_OF_JOHN` of them and the fleet owns every other one."""
    persons: dict[str, Node] = {}
    for name in ("john", "fleet"):
        person = await Node.init(db=db, schema="TestPerson", branch=default_branch)
        await person.new(db=db, name=name)
        await person.save(db=db)
        persons[name] = person

    for index in range(CAR_COUNT):
        owner = persons["john"] if index < CARS_OF_JOHN else persons["fleet"]
        car = await Node.init(db=db, schema="TestCar", branch=default_branch)
        await car.new(db=db, name=f"car-{index}", owner=owner)
        await car.save(db=db)

    return FilteredLookupData(
        john_id=persons["john"].id, fleet_id=persons["fleet"].id, car_name=f"car-{LOOKED_UP_CAR_INDEX}"
    )


@pytest.fixture(scope="module")
async def racks_in_sites(db: InfrahubDatabase, default_branch: Branch, car_owner_schema: SchemaBranch) -> None:
    """`SITE_COUNT` sites with `RACKS_PER_SITE` racks each."""
    for site_index in range(SITE_COUNT):
        site = await Node.init(db=db, schema="TestSite", branch=default_branch)
        await site.new(db=db, name=f"site-{site_index}")
        await site.save(db=db)
        for rack_index in range(RACKS_PER_SITE):
            rack = await Node.init(db=db, schema="TestRack", branch=default_branch)
            await rack.new(db=db, name=f"rack-{site_index}-{rack_index}", parent=site)
            await rack.save(db=db)


def _run_lookup(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    lookup: Callable[..., Any],
    db: InfrahubDatabase,
    branch: Branch,
    filters: dict[str, Any],
    expected: int,
    schema: str = "TestCar",
    partial_match: bool = False,
) -> None:
    """Benchmark `lookup` after a warm-up, which gives Neo4j the time to plan the query text once."""
    arguments = {"db": db, "schema": schema, "filters": filters, "branch": branch, "partial_match": partial_match}
    result = exec_async(lookup, **arguments)
    assert (len(result) if isinstance(result, list) else result) == expected

    for _ in range(NBR_WARMUP):
        exec_async(lookup, **arguments)

    aio_benchmark(lookup, **arguments)


def test_lookup_by_exact_name(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    filtered_lookup_data: FilteredLookupData,
) -> None:
    """One node holds the value, so the lookup starts from the value."""
    _run_lookup(
        exec_async=exec_async,
        aio_benchmark=aio_benchmark,
        lookup=NodeManager.query,
        db=db,
        branch=default_branch,
        filters={"name__value": filtered_lookup_data.car_name},
        expected=1,
    )


def test_lookup_by_owner_with_few_cars(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    filtered_lookup_data: FilteredLookupData,
) -> None:
    """The owner has few cars, so the lookup starts from the owner."""
    _run_lookup(
        exec_async=exec_async,
        aio_benchmark=aio_benchmark,
        lookup=NodeManager.query,
        db=db,
        branch=default_branch,
        filters={"owner__ids": [filtered_lookup_data.john_id]},
        expected=CARS_OF_JOHN,
    )


def test_lookup_by_name_of_owner_with_few_cars(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    filtered_lookup_data: FilteredLookupData,
) -> None:
    """One owner with few cars holds the name, so the lookup starts from the name and goes through the owner."""
    _run_lookup(
        exec_async=exec_async,
        aio_benchmark=aio_benchmark,
        lookup=NodeManager.query,
        db=db,
        branch=default_branch,
        filters={"owner__name__value": "john"},
        expected=CARS_OF_JOHN,
    )


def test_count_by_owner_with_most_cars(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    filtered_lookup_data: FilteredLookupData,
) -> None:
    """The owner has most cars, so the count keeps reading every node of the kind and the extra query is a cost."""
    _run_lookup(
        exec_async=exec_async,
        aio_benchmark=aio_benchmark,
        lookup=NodeManager.count,
        db=db,
        branch=default_branch,
        filters={"owner__ids": [filtered_lookup_data.fleet_id]},
        expected=CAR_COUNT - CARS_OF_JOHN,
    )


def test_lookup_by_part_of_a_name(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    filtered_lookup_data: FilteredLookupData,
) -> None:
    """One name contains the text in another case, so the lookup starts from the values that contain it."""
    _run_lookup(
        exec_async=exec_async,
        aio_benchmark=aio_benchmark,
        lookup=NodeManager.query,
        db=db,
        branch=default_branch,
        filters={"name__value": filtered_lookup_data.car_name.upper()},
        expected=1,
        partial_match=True,
    )


def test_count_by_part_of_every_name(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    filtered_lookup_data: FilteredLookupData,
) -> None:
    """Every name contains the text, so the count keeps reading every node of the kind and the extra query is a cost."""
    _run_lookup(
        exec_async=exec_async,
        aio_benchmark=aio_benchmark,
        lookup=NodeManager.count,
        db=db,
        branch=default_branch,
        filters={"name__value": "car-"},
        expected=CAR_COUNT,
        partial_match=True,
    )


def test_lookup_by_name_of_parent(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    racks_in_sites: None,
) -> None:
    """One site holds the name, so the lookup starts from the name and goes down the hierarchy."""
    _run_lookup(
        exec_async=exec_async,
        aio_benchmark=aio_benchmark,
        lookup=NodeManager.query,
        db=db,
        branch=default_branch,
        filters={"parent__name__value": "site-7"},
        expected=RACKS_PER_SITE,
        schema="TestRack",
    )


def test_lookup_by_name_of_child(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    racks_in_sites: None,
) -> None:
    """One rack holds the name, so the lookup starts from the name and goes up the hierarchy."""
    _run_lookup(
        exec_async=exec_async,
        aio_benchmark=aio_benchmark,
        lookup=NodeManager.query,
        db=db,
        branch=default_branch,
        filters={"children__name__value": "rack-7-3"},
        expected=1,
        schema="TestSite",
    )
