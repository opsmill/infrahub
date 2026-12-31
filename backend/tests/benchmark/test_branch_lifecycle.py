"""Benchmarks of the branch operations that a change goes through before it is merged."""

import asyncio
import itertools
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from pytest_codspeed import BenchmarkFixture

from infrahub.core.branch import Branch
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.query.branch import REBASE_PREVIOUS_FROM_PROPERTY
from infrahub.core.rebase.constants import REBASE_EDGE_BATCH_SIZE
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import build_component_registry, get_component_registry
from tests.benchmark.conftest import CHANGED_CARS, NBR_WARMUP, NEW_CARS, Fleet, create_changed_branch
from tests.helpers.branch_rebase import rebase_branch_graph

OWNERS_OF_NEW_CARS = 1
"""The new cars share one owner, whose `cars` relationship changes with them."""

REBASE_ROUNDS = 5

FLEET_KINDS = ["TestCar", "TestPerson"]
"""The kinds that the graph checks are limited to, because the check of every kind needs a `NoOwner` vertex, which the dataset does not hold."""


BRANCH_EDGES_QUERY = f"""
MATCH ()-[r]->()
WHERE r.branch = $branch_name
RETURN type(r) AS edge_type, r.from AS start_time, r.{REBASE_PREVIOUS_FROM_PROPERTY} IS NOT NULL AS has_stored_start_time,
    r.to IS NOT NULL AS is_ended, count(r) AS nbr_edges
"""


@dataclass(frozen=True)
class BranchEdges:
    """The edges of a branch that share a type and a start time, and that are all ended or all not ended."""

    edge_type: str
    start_time: str
    has_stored_start_time: bool
    is_ended: bool
    nbr_edges: int


async def read_branch_edges(db: InfrahubDatabase, branch_name: str) -> list[BranchEdges]:
    results = await db.execute_query(
        query=BRANCH_EDGES_QUERY, params={"branch_name": branch_name}, name="benchmark_branch_edges"
    )
    return [
        BranchEdges(
            edge_type=result["edge_type"],
            start_time=result["start_time"],
            has_stored_start_time=result["has_stored_start_time"],
            is_ended=result["is_ended"],
            nbr_edges=result["nbr_edges"],
        )
        for result in results
    ]


@pytest.fixture(scope="module", autouse=True)
def load_component_dependency_registry() -> None:
    build_component_registry()


@pytest.fixture(scope="module")
async def changed_branch(db: InfrahubDatabase, fleet: Fleet) -> Branch:
    return await create_changed_branch(db=db, fleet=fleet, branch_name="changed")


def test_branch_create(aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet) -> None:
    """Create a branch, which copies the schema of the default branch and writes the branch node."""
    names = (f"created-branch-{index}" for index in itertools.count())

    async def create() -> None:
        await create_branch(db=db, branch_name=next(names))

    aio_benchmark(create)


def test_branch_rebase(
    exec_async: Callable[..., Any],
    benchmark: BenchmarkFixture,
    db: InfrahubDatabase,
    fleet: Fleet,
    changed_branch: Branch,
) -> None:
    """Move the fork point of a branch that changed 30 nodes to the present.

    The setup of each round changes the color of the changed cars once more, so each rebase deletes the edges that
    the branch ended.
    """
    colors = (f"repainted-{index}" for index in itertools.count())
    loop = asyncio.get_event_loop()

    async def repaint_changed_cars() -> None:
        color = next(colors)
        for car_id in fleet.car_ids[:CHANGED_CARS]:
            car = await NodeManager.get_one(db=db, id=car_id, branch=changed_branch, raise_on_error=True)
            car.get_attribute("color").value = color
            await car.save(db=db)

    def repaint() -> None:
        loop.run_until_complete(repaint_changed_cars())

    def rebase() -> None:
        loop.run_until_complete(rebase_branch_graph(db=db, branch=changed_branch, at=Timestamp()))

    exec_async(repaint_changed_cars)
    edges_before = exec_async(read_branch_edges, db=db, branch_name=changed_branch.name)
    assert {edge.edge_type for edge in edges_before if edge.is_ended} == {DatabaseEdgeType.HAS_VALUE.value}
    assert sum(edge.nbr_edges for edge in edges_before if edge.is_ended) == CHANGED_CARS

    rebase_at = Timestamp()
    exec_async(rebase_branch_graph, db=db, branch=changed_branch, at=rebase_at)
    assert changed_branch.branched_from == rebase_at.to_string()
    edges = exec_async(read_branch_edges, db=db, branch_name=changed_branch.name)
    assert {edge.start_time for edge in edges} == {rebase_at.to_string()}
    assert sum(edge.nbr_edges for edge in edges if edge.edge_type == DatabaseEdgeType.IS_PART_OF.value) == NEW_CARS
    assert not any(edge.has_stored_start_time or edge.is_ended for edge in edges)

    benchmark.pedantic(rebase, setup=repaint, rounds=REBASE_ROUNDS, warmup_rounds=NBR_WARMUP)


def test_branch_rebase_move_then_restore(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    fleet: Fleet,
    changed_branch: Branch,
) -> None:
    """Move the edges of a branch that changed 30 nodes to the present, then set their start times back."""
    graph_rebaser = BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE)

    async def move_then_restore() -> None:
        await graph_rebaser.move(branch=changed_branch, at=Timestamp())
        await graph_rebaser.restore(branch=changed_branch)

    edges_before = exec_async(read_branch_edges, db=db, branch_name=changed_branch.name)
    nbr_edges = sum(edge.nbr_edges for edge in edges_before)
    assert sum(edge.nbr_edges for edge in edges_before if edge.edge_type == DatabaseEdgeType.IS_PART_OF.value) == (
        NEW_CARS
    )
    assert not any(edge.has_stored_start_time for edge in edges_before)

    rebase_at = Timestamp()
    assert exec_async(graph_rebaser.move, branch=changed_branch, at=rebase_at) == nbr_edges
    moved_edges = exec_async(read_branch_edges, db=db, branch_name=changed_branch.name)
    assert {(edge.start_time, edge.has_stored_start_time) for edge in moved_edges} == {(rebase_at.to_string(), True)}
    assert exec_async(graph_rebaser.restore, branch=changed_branch) == nbr_edges
    restored_edges = exec_async(read_branch_edges, db=db, branch_name=changed_branch.name)
    assert len(restored_edges) == len(edges_before)
    assert set(restored_edges) == set(edges_before)
    exec_async(verify_graph, db=db, kinds=FLEET_KINDS)

    for _ in range(NBR_WARMUP):
        exec_async(move_then_restore)

    aio_benchmark(move_then_restore)


def test_diff_of_a_branch(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    fleet: Fleet,
    changed_branch: Branch,
) -> None:
    """Calculate the diff of a branch that changed nodes and added nodes, without storing it."""
    component_registry = get_component_registry()
    coordinator = exec_async(component_registry.get_component, DiffCoordinator, db=db, branch=changed_branch)
    kwargs = {
        "base_branch": fleet.branch,
        "diff_branch": changed_branch,
        "from_time": Timestamp(changed_branch.branched_from),
        "to_time": Timestamp(),
    }

    diff = exec_async(coordinator.calculate_arbitrary_timeframe_diff, **kwargs)
    assert len(diff.nodes) == CHANGED_CARS + NEW_CARS + OWNERS_OF_NEW_CARS

    for _ in range(NBR_WARMUP):
        exec_async(coordinator.calculate_arbitrary_timeframe_diff, **kwargs)

    aio_benchmark(coordinator.calculate_arbitrary_timeframe_diff, **kwargs)
