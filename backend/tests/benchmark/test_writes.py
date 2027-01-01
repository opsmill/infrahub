"""Benchmarks of the writes that users run most often, at the node level and through GraphQL mutations.

A write changes the data that the next round reads, so each round either creates a node with a name
that no other round used or changes a value to one that differs from the stored one.
"""

import asyncio
import itertools
from collections.abc import Callable
from typing import Any

import pytest
from pytest_codspeed import BenchmarkFixture

from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.database import InfrahubDatabase
from infrahub.dependencies.registry import build_component_registry
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.services import InfrahubServices
from tests.adapters.message_bus import BusRecorder
from tests.adapters.workflow import WorkflowRecorder
from tests.benchmark.conftest import NBR_WARMUP, Fleet
from tests.helpers.graphql import graphql


@pytest.fixture(scope="module", autouse=True)
def load_component_dependency_registry() -> None:
    """The mutations resolve their constraints and validators from the component registry."""
    build_component_registry()


DELETE_ROUNDS = 10
SEATS_CYCLE = 5
TAGS_PER_CAR = 3


async def _create_car(db: InfrahubDatabase, fleet: Fleet, name: str) -> Node:
    car = await Node.init(db=db, schema="TestCar", branch=fleet.branch)
    await car.new(db=db, name=name, color="red", nbr_seats=4, owner=fleet.owner_ids[0])
    return car


def test_node_create(aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet) -> None:
    """Validate the constraints of a new node and write it with its attributes and its relationship."""
    names = (f"created-car-{index}" for index in itertools.count())

    async def create() -> None:
        car = await _create_car(db=db, fleet=fleet, name=next(names))
        await car.save(db=db)

    aio_benchmark(create)


def test_node_update(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    """Change one attribute of a stored node to a new value."""
    car = exec_async(NodeManager.get_one, db=db, id=fleet.car_ids[0], branch=fleet.branch)
    seats = itertools.count(start=car.nbr_seats.value + 1)

    async def update() -> None:
        car.nbr_seats.value = next(seats)
        await car.save(db=db)

    aio_benchmark(update)

    stored = exec_async(NodeManager.get_one, db=db, id=fleet.car_ids[0], branch=fleet.branch)
    assert stored.nbr_seats.value == car.nbr_seats.value


def test_node_delete(
    exec_async: Callable[..., Any], benchmark: BenchmarkFixture, db: InfrahubDatabase, fleet: Fleet
) -> None:
    """Delete a node and its relationships. Each round deletes a node that its setup created."""
    names = (f"deleted-car-{index}" for index in itertools.count())
    count_before = exec_async(NodeManager.count, db=db, schema="TestCar", branch=fleet.branch)
    loop = asyncio.get_event_loop()

    def new_car() -> tuple[tuple[Node], dict[str, Any]]:
        async def create() -> Node:
            car = await _create_car(db=db, fleet=fleet, name=next(names))
            await car.save(db=db)
            return car

        return (loop.run_until_complete(create()),), {}

    def delete(car: Node) -> None:
        loop.run_until_complete(car.delete(db=db))

    benchmark.pedantic(delete, setup=new_car, rounds=DELETE_ROUNDS)
    assert exec_async(NodeManager.count, db=db, schema="TestCar", branch=fleet.branch) == count_before


@pytest.fixture
async def service(db: InfrahubDatabase) -> InfrahubServices:
    return await InfrahubServices.new(database=db, message_bus=BusRecorder(), workflow=WorkflowRecorder())


@pytest.fixture
async def run_mutation(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    fleet: Fleet,
    service: InfrahubServices,
) -> Callable[..., Any]:
    """Measure a mutation that `variables` rebuilds for each round, after a first round that checks its result."""

    def _run(source: str, variables: Callable[[], dict[str, Any]], check: Callable[[dict[str, Any]], None]) -> None:
        fleet.branch.update_schema_hash()
        gql_params = exec_async(prepare_graphql_params, db=db, branch=fleet.branch, service=service)

        async def mutate() -> Any:
            return await graphql(
                schema=gql_params.schema,
                source=source,
                context_value=gql_params.context,
                root_value=None,
                variable_values=variables(),
            )

        result = exec_async(mutate)
        assert result.errors is None, result.errors
        assert result.data
        check(result.data)

        for _ in range(NBR_WARMUP):
            exec_async(mutate)

        aio_benchmark(mutate)

    return _run


def test_graphql_create(run_mutation: Callable[..., Any], fleet: Fleet) -> None:
    source = """
    mutation ($name: String, $owner: String) {
        TestCarCreate(data: {name: {value: $name}, color: {value: "blue"}, nbr_seats: {value: 4}, owner: {peer: {id: $owner}}}) {
            ok
            object { id }
        }
    }
    """
    names = (f"graphql-created-car-{index}" for index in itertools.count())

    def check(data: dict[str, Any]) -> None:
        assert data["TestCarCreate"]["ok"] is True

    run_mutation(source=source, variables=lambda: {"name": next(names), "owner": fleet.owner_ids[0]}, check=check)


def test_graphql_update(run_mutation: Callable[..., Any], fleet: Fleet) -> None:
    source = """
    mutation ($id: String, $seats: BigInt) {
        TestCarUpdate(data: {id: $id, nbr_seats: {value: $seats}}) {
            ok
        }
    }
    """
    seats = itertools.count(start=SEATS_CYCLE * 100)

    def check(data: dict[str, Any]) -> None:
        assert data["TestCarUpdate"]["ok"] is True

    run_mutation(source=source, variables=lambda: {"id": fleet.car_ids[1], "seats": next(seats)}, check=check)


def test_graphql_upsert_of_an_existing_node(run_mutation: Callable[..., Any], fleet: Fleet) -> None:
    """An upsert that finds the node by its name and updates it, which is how the SDK loads objects."""
    source = """
    mutation ($name: String, $seats: BigInt, $owner: String) {
        TestCarUpsert(data: {name: {value: $name}, nbr_seats: {value: $seats}, owner: {peer: {id: $owner}}}) {
            ok
            object { id }
        }
    }
    """
    seats = itertools.count(start=SEATS_CYCLE * 100)

    def check(data: dict[str, Any]) -> None:
        assert data["TestCarUpsert"]["ok"] is True
        assert data["TestCarUpsert"]["object"]["id"] == fleet.car_ids[2]

    run_mutation(
        source=source,
        variables=lambda: {"name": fleet.car_names[2], "seats": next(seats), "owner": fleet.owner_ids[2]},
        check=check,
    )


@pytest.fixture(scope="module")
async def tag_ids(db: InfrahubDatabase, fleet: Fleet) -> list[str]:
    ids = []
    for index in range(TAGS_PER_CAR):
        tag = await Node.init(db=db, schema="BuiltinTag", branch=fleet.branch)
        await tag.new(db=db, name=f"tag-{index}")
        await tag.save(db=db)
        ids.append(tag.id)
    return ids


def test_graphql_relationship_add_then_remove(
    run_mutation: Callable[..., Any], fleet: Fleet, tag_ids: list[str]
) -> None:
    """Add the tags to a car and remove them again, so that every round starts from the same state."""
    source = """
    mutation ($id: String, $tags: [RelatedNodeInput]) {
        RelationshipAdd(data: {id: $id, name: "tags", nodes: $tags}) { ok }
        RelationshipRemove(data: {id: $id, name: "tags", nodes: $tags}) { ok }
    }
    """

    def check(data: dict[str, Any]) -> None:
        assert data["RelationshipAdd"]["ok"] is True
        assert data["RelationshipRemove"]["ok"] is True

    run_mutation(
        source=source,
        variables=lambda: {"id": fleet.car_ids[3], "tags": [{"id": tag_id} for tag_id in tag_ids]},
        check=check,
    )


@pytest.fixture(scope="module")
async def group_id(db: InfrahubDatabase, fleet: Fleet) -> str:
    """A group with all cars except the last two, so that a round can change a member and leave hundreds unchanged."""
    group = await Node.init(db=db, schema="CoreStandardGroup", branch=fleet.branch)
    await group.new(db=db, name="large-group", members=fleet.car_ids[:-2])
    await group.save(db=db)
    return group.id


def test_graphql_update_replaces_one_member_of_a_large_group(
    exec_async: Callable[..., Any],
    run_mutation: Callable[..., Any],
    db: InfrahubDatabase,
    fleet: Fleet,
    group_id: str,
) -> None:
    """Send the complete list of members, of which one differs from the stored list."""
    source = """
    mutation ($id: String, $members: [RelatedNodeInput]) {
        CoreStandardGroupUpdate(data: {id: $id, members: {peers: $members}}) { ok }
    }
    """
    last_members = itertools.cycle(fleet.car_ids[-2:])

    def check(data: dict[str, Any]) -> None:
        assert data["CoreStandardGroupUpdate"]["ok"] is True
        group = exec_async(NodeManager.get_one, db=db, id=group_id, branch=fleet.branch)
        members = exec_async(group.members.get_relationships, db=db)
        assert {member.peer_id for member in members} == set(fleet.car_ids[:-1])

    run_mutation(
        source=source,
        variables=lambda: {
            "id": group_id,
            "members": [{"id": car_id} for car_id in [*fleet.car_ids[:-2], next(last_members)]],
        },
        check=check,
    )


def test_graphql_relationship_add_then_remove_of_a_large_group(
    run_mutation: Callable[..., Any], fleet: Fleet, group_id: str
) -> None:
    """Add a member and remove it again, so that every round starts from the same state."""
    source = """
    mutation ($id: String, $members: [RelatedNodeInput]) {
        RelationshipAdd(data: {id: $id, name: "members", nodes: $members}) { ok }
        RelationshipRemove(data: {id: $id, name: "members", nodes: $members}) { ok }
    }
    """

    def check(data: dict[str, Any]) -> None:
        assert data["RelationshipAdd"]["ok"] is True
        assert data["RelationshipRemove"]["ok"] is True

    run_mutation(source=source, variables=lambda: {"id": group_id, "members": [{"id": fleet.car_ids[-1]}]}, check=check)
