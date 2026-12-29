"""Benchmarks of the `NodeManager` reads that most requests go through: by ID, by HFID, by filter and by page."""

from collections.abc import Callable
from typing import Any

from infrahub.constants.enums import OrderDirection
from infrahub.core.manager import NodeManager
from infrahub.core.order import NodeMetaOrder, OrderModel
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import CARS_PER_OWNER, NBR_WARMUP, Fleet

PAGE_SIZE = 20
MANY_IDS = 50
SEATS = 2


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
