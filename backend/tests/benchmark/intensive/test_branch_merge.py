"""Benchmark of the merge of a branch into the default branch."""

import asyncio
import itertools
from typing import Any

import pytest
from pytest_codspeed import BenchmarkFixture

from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.manager import NodeManager
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.dependencies.registry import build_component_registry, get_component_registry
from tests.benchmark.conftest import CHANGED_CARS, NEW_CARS, Fleet, create_changed_branch

MERGE_ROUNDS = 3


@pytest.fixture(scope="module", autouse=True)
def load_component_dependency_registry() -> None:
    build_component_registry()


def test_branch_merge(benchmark: BenchmarkFixture, exec_async: Any, db: InfrahubDatabase, fleet: Fleet) -> None:
    """Merge the graph of a branch that recolors 20 cars and adds 10 cars.

    Each round merges a branch that its setup created and diffed, with a color that no earlier round
    used, so that the merge always has changes to apply.
    """
    loop = asyncio.get_event_loop()
    rounds = itertools.count()
    component_registry = get_component_registry()

    def prepare() -> tuple[tuple[DiffMerger], dict[str, Any]]:
        async def setup() -> DiffMerger:
            index = next(rounds)
            branch = await create_changed_branch(
                db=db, fleet=fleet, branch_name=f"merged-{index}", color=f"merged-color-{index}"
            )
            coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
            await coordinator.update_branch_diff(base_branch=fleet.branch, diff_branch=branch)
            return await component_registry.get_component(DiffMerger, db=db, branch=branch)

        return (loop.run_until_complete(setup()),), {}

    def merge(merger: DiffMerger) -> None:
        loop.run_until_complete(merger.merge_graph(at=Timestamp()))

    benchmark.pedantic(merge, setup=prepare, rounds=MERGE_ROUNDS)

    # The runner can call the merge once more than `MERGE_ROUNDS`, so the last color comes from the counter.
    merged_color = f"merged-color-{next(rounds) - 1}"
    recolored = exec_async(
        NodeManager.query, db=db, schema="TestCar", filters={"color__value": merged_color}, branch=fleet.branch
    )
    assert len(recolored) == CHANGED_CARS + NEW_CARS
