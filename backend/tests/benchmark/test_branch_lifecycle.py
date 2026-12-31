"""Benchmarks of the branch operations that a change goes through before it is merged."""

import asyncio
import itertools
from collections.abc import Callable
from typing import Any

import pytest
from pytest_codspeed import BenchmarkFixture

from infrahub.core.branch import Branch
from infrahub.core.branch.data_deleter import BranchDataDeleter, BranchDeleteResult
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.query.bulk_merge import (
    BulkMergeAttributePropertyEdgesQuery,
    BulkMergeNodeExistenceQuery,
    BulkMergeRelationshipEdgesQuery,
    BulkMergeRelationshipPropertyEdgesQuery,
)
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.dependencies.registry import build_component_registry, get_component_registry
from tests.benchmark.conftest import CHANGED_CARS, NBR_WARMUP, NEW_CARS, Fleet, create_changed_branch

DELETE_ROUNDS = 5
OWNERS_OF_NEW_CARS = 1
"""The new cars share one owner, whose `cars` relationship changes with them."""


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


def test_branch_delete(benchmark: BenchmarkFixture, db: InfrahubDatabase, fleet: Fleet) -> None:
    """Delete a branch that recolors 20 cars and adds 10 cars. Each round deletes a branch that its setup created."""
    loop = asyncio.get_event_loop()
    names = (f"deleted-branch-{index}" for index in itertools.count())
    deleter = BranchDataDeleter(db=db, batch_size=1000)
    results: list[BranchDeleteResult] = []

    def prepare() -> tuple[tuple[Branch], dict[str, Any]]:
        branch = loop.run_until_complete(create_changed_branch(db=db, fleet=fleet, branch_name=next(names)))
        return (branch,), {}

    def delete(branch: Branch) -> None:
        results.append(loop.run_until_complete(deleter.delete(branch=branch)))

    benchmark.pedantic(delete, setup=prepare, rounds=DELETE_ROUNDS)
    assert all(result.branch_deleted and result.edges_removed > 0 for result in results)


def test_branch_rebase(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    fleet: Fleet,
    changed_branch: Branch,
) -> None:
    """Move the fork point of a branch that changed 30 nodes to the present."""

    async def rebase() -> None:
        await changed_branch.rebase(db=db, at=Timestamp())

    exec_async(rebase)
    for _ in range(NBR_WARMUP):
        exec_async(rebase)

    aio_benchmark(rebase)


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


def test_merge_queries_of_a_branch(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    fleet: Fleet,
) -> None:
    """Merge the edges of a branch that changed 30 nodes.

    It runs last, because it changes the default branch. The first run writes the changes; the measured runs read the
    same edges of the branch, and find them on the default branch.
    """
    branch = exec_async(create_changed_branch, db=db, fleet=fleet, branch_name="merged")

    async def merge() -> None:
        at = Timestamp()
        queries = [
            await BulkMergeNodeExistenceQuery.init(
                db=db, branch=branch, at=at, target_branch=fleet.branch, excluded_node_uuids=[]
            ),
            await BulkMergeRelationshipEdgesQuery.init(
                db=db,
                branch=branch,
                at=at,
                target_branch=fleet.branch,
                excluded_node_uuids=[],
                excluded_relationship_paths=[],
            ),
            await BulkMergeAttributePropertyEdgesQuery.init(
                db=db,
                branch=branch,
                at=at,
                target_branch=fleet.branch,
                excluded_node_uuids=[],
                excluded_attribute_property_paths=[],
            ),
            await BulkMergeRelationshipPropertyEdgesQuery.init(
                db=db,
                branch=branch,
                at=at,
                target_branch=fleet.branch,
                excluded_node_uuids=[],
                excluded_relationship_paths=[],
                excluded_relationship_property_paths=[],
            ),
        ]
        for query in queries:
            await query.execute(db=db)

    exec_async(merge)
    cars = exec_async(NodeManager.query, db=db, schema="TestCar", branch=fleet.branch)
    assert len(cars) == fleet.car_count + NEW_CARS

    for _ in range(NBR_WARMUP):
        exec_async(merge)

    aio_benchmark(merge)
