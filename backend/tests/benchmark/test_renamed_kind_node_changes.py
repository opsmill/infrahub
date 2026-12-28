"""Benchmark of the read of the nodes of a renamed kind that a branch changed."""

from collections.abc import Callable
from typing import Any

import pytest

from infrahub.core.branch import Branch
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.schema_change.kind_node_change_repository import KindNodeChangeRepository, KindNodeChanges
from infrahub.core.schema_change.replay.renamed_kind_node_detector import EVERY_NODE_CHANGE
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import CHANGED_CARS, NBR_WARMUP, Fleet

CAR_KIND = "TestCar"
MAX_LISTED = 10


@pytest.fixture(scope="module")
async def branch_with_other_owners(db: InfrahubDatabase, fleet: Fleet) -> Branch:
    """A branch that gave `CHANGED_CARS` cars of the first owner to the last owner."""
    branch = await create_branch(db=db, branch_name="other-owners")
    for car_id in fleet.car_ids[:CHANGED_CARS]:
        car = await NodeManager.get_one(db=db, id=car_id, branch=branch, raise_on_error=True)
        await car.get_relationship("owner").update(db=db, data=fleet.owner_ids[-1])
        await car.save(db=db)
    return branch


def test_read_of_the_cars_that_a_branch_changed(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    fleet: Fleet,
    branch_with_other_owners: Branch,
) -> None:
    """Read every car of the default branch, and keep the ones whose vertex has an edge of the branch."""
    repository = KindNodeChangeRepository(db=db, default_branch=fleet.branch.name)
    kwargs = {
        "kinds": [CAR_KIND],
        "branch": branch_with_other_owners.name,
        "branched_from": Timestamp(branch_with_other_owners.get_branched_from()),
        "edge_statuses": EVERY_NODE_CHANGE.edge_statuses,
        "max_listed": MAX_LISTED,
    }
    changed_ids = sorted(fleet.car_ids[:CHANGED_CARS])
    assert exec_async(repository.get_nodes_changed_on_branch, **kwargs) == [
        KindNodeChanges(kind=CAR_KIND, node_ids=tuple(changed_ids[:MAX_LISTED]), total=CHANGED_CARS)
    ]

    for _ in range(NBR_WARMUP):
        exec_async(repository.get_nodes_changed_on_branch, **kwargs)

    aio_benchmark(repository.get_nodes_changed_on_branch, **kwargs)
