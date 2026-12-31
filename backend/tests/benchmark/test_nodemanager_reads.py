"""Benchmarks of the `NodeManager` reads that most requests go through: by ID, by HFID, by filter and by page."""

from collections.abc import Callable
from typing import Any

import pytest

from infrahub.constants.enums import OrderDirection
from infrahub.core.branch import Branch
from infrahub.core.manager import NodeManager
from infrahub.core.order import NodeMetaOrder, OrderModel
from infrahub.core.query import Query
from infrahub.core.query.node import NodeGetListQuery
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import (
    CARS_PER_OWNER,
    CHANGED_CARS,
    NBR_WARMUP,
    NEW_CARS,
    Fleet,
    create_changed_branch,
)
from tests.helpers.planner_statistics import refresh_planner_statistics

PAGE_SIZE = 20
MANY_IDS = 50
SEATS = 2

# In bytes, about twice what Neo4j Enterprise reports for the query on this data.
UPDATE_TIME_PAGE_MEMORY_LIMIT = 800_000


def _measure(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    check: Callable[[Any], None],
    func: Callable[..., Any],
    **kwargs: Any,
) -> None:
    """Check the result of `func` once, warm it up so Neo4j plans the query text once, then measure it."""
    check(exec_async(func, **kwargs))

    for _ in range(NBR_WARMUP):
        exec_async(func, **kwargs)

    aio_benchmark(func, **kwargs)


def test_get_one_by_id(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    car_id = fleet.car_ids[len(fleet.car_ids) // 2]

    def check(node: Any) -> None:
        assert node.id == car_id

    _measure(exec_async, aio_benchmark, check, NodeManager.get_one, db=db, id=car_id, branch=fleet.branch)


def test_get_one_with_prefetched_relationships(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    car_id = fleet.car_ids[len(fleet.car_ids) // 2]

    def check(node: Any) -> None:
        assert node.id == car_id

    _measure(
        exec_async,
        aio_benchmark,
        check,
        NodeManager.get_one,
        db=db,
        id=car_id,
        branch=fleet.branch,
        prefetch_relationships=True,
    )


def test_get_one_by_hfid(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    car_name = fleet.car_names[len(fleet.car_names) // 2]

    def check(node: Any) -> None:
        assert node.name.value == car_name

    _measure(
        exec_async,
        aio_benchmark,
        check,
        NodeManager.get_one_by_hfid,
        db=db,
        hfid=[car_name],
        kind="TestCar",
        branch=fleet.branch,
    )


def test_get_many_by_ids(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    ids = fleet.car_ids[:MANY_IDS]

    def check(nodes: dict[str, Any]) -> None:
        assert set(nodes) == set(ids)

    _measure(exec_async, aio_benchmark, check, NodeManager.get_many, db=db, ids=ids, branch=fleet.branch)


def test_query_first_page(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    def check(nodes: list[Any]) -> None:
        assert len(nodes) == PAGE_SIZE

    _measure(
        exec_async,
        aio_benchmark,
        check,
        NodeManager.query,
        db=db,
        schema="TestCar",
        limit=PAGE_SIZE,
        offset=0,
        branch=fleet.branch,
    )


def test_query_last_page(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    """A deep offset makes the query skip every earlier node, so the cost of paging grows with the offset."""
    offset = fleet.car_count - PAGE_SIZE

    def check(nodes: list[Any]) -> None:
        assert len(nodes) == PAGE_SIZE

    _measure(
        exec_async,
        aio_benchmark,
        check,
        NodeManager.query,
        db=db,
        schema="TestCar",
        limit=PAGE_SIZE,
        offset=offset,
        branch=fleet.branch,
    )


def test_query_ordered_by_creation_date(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    def check(nodes: list[Any]) -> None:
        assert len(nodes) == PAGE_SIZE

    _measure(
        exec_async,
        aio_benchmark,
        check,
        NodeManager.query,
        db=db,
        schema="TestCar",
        limit=PAGE_SIZE,
        order=OrderModel(node_metadata=NodeMetaOrder(created_at=OrderDirection.DESC)),
        branch=fleet.branch,
    )


def test_query_filtered_on_two_attributes(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    filters = {"color__value": "red", "nbr_seats__value": SEATS}

    def check(nodes: list[Any]) -> None:
        assert nodes
        assert all(node.color.value == "red" and node.nbr_seats.value == SEATS for node in nodes)

    _measure(
        exec_async,
        aio_benchmark,
        check,
        NodeManager.query,
        db=db,
        schema="TestCar",
        filters=filters,
        branch=fleet.branch,
    )


def test_query_filtered_on_relationship_attribute(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    filters = {"owner__name__value": fleet.owner_names[0]}

    def check(nodes: list[Any]) -> None:
        assert len(nodes) == CARS_PER_OWNER

    _measure(
        exec_async,
        aio_benchmark,
        check,
        NodeManager.query,
        db=db,
        schema="TestCar",
        filters=filters,
        branch=fleet.branch,
    )


def test_query_any_attribute_search(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    """The search that a UI list runs when a user types in its filter box."""
    filters = {"any__value": "car-3-1"}

    def check(nodes: list[Any]) -> None:
        assert nodes

    _measure(
        exec_async,
        aio_benchmark,
        check,
        NodeManager.query,
        db=db,
        schema="TestCar",
        filters=filters,
        partial_match=True,
        branch=fleet.branch,
    )


def test_count_all_nodes_of_a_kind(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    def check(count: int) -> None:
        assert count == fleet.car_count

    _measure(exec_async, aio_benchmark, check, NodeManager.count, db=db, schema="TestCar", branch=fleet.branch)


@pytest.fixture(scope="module")
async def changed_branch(db: InfrahubDatabase, fleet: Fleet) -> Branch:
    branch = await create_changed_branch(db=db, fleet=fleet, branch_name="changed")
    # The memory of a query depends on its plan, which must not come from the data of an earlier benchmark module.
    await refresh_planner_statistics(db=db)
    return branch


def test_query_ordered_by_update_date_on_a_branch(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    check_peak_memory: Callable[[Query, int], None],
    db: InfrahubDatabase,
    fleet: Fleet,
    changed_branch: Branch,
) -> None:
    """The update date of a node on a branch is the latest one of its attributes and relationships."""
    newest_first = OrderModel(node_metadata=NodeMetaOrder(updated_at=OrderDirection.DESC))

    async def build_query() -> Query:
        schema = db.schema.get_node_schema(name="TestCar", branch=changed_branch)
        return await NodeGetListQuery.init(
            db=db, schema=schema, limit=PAGE_SIZE, order=newest_first, branch=changed_branch
        )

    def check(nodes: list[Any]) -> None:
        names = [node.name.value for node in nodes]
        new_cars = [f"{changed_branch.name}-car-{index}" for index in reversed(range(NEW_CARS))]
        changed_cars = list(reversed(fleet.car_names[:CHANGED_CARS]))
        assert names == [*new_cars, *changed_cars][:PAGE_SIZE]

    check_peak_memory(exec_async(build_query), UPDATE_TIME_PAGE_MEMORY_LIMIT)
    _measure(
        exec_async,
        aio_benchmark,
        check,
        NodeManager.query,
        db=db,
        schema="TestCar",
        limit=PAGE_SIZE,
        order=newest_first,
        branch=changed_branch,
    )
