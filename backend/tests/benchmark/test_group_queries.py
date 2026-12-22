"""Benchmarks of the group reads that generators, artifacts and the UI use to find the members of a group."""

from collections.abc import Callable
from typing import Any

import pytest

from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import NBR_WARMUP, Fleet

MEMBER_COUNT = 100
GROUP_NAME = "benchmark-group"


@pytest.fixture(scope="module")
async def group_id(db: InfrahubDatabase, fleet: Fleet) -> str:
    """A group that holds `MEMBER_COUNT` of the cars."""
    group = await Node.init(db=db, schema="CoreStandardGroup", branch=fleet.branch)
    await group.new(db=db, name=GROUP_NAME, members=fleet.car_ids[:MEMBER_COUNT])
    await group.save(db=db)
    return group.id


def test_members_of_a_group(run_graphql: Callable[..., Any], fleet: Fleet, group_id: str) -> None:
    """The members of one group, which is the read behind the targets of a generator or an artifact."""
    query = """
    query ($group: String) {
        CoreStandardGroup(name__value: $group) {
            edges {
                node {
                    id
                    members { count edges { node { id display_label } } }
                }
            }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        group = data["CoreStandardGroup"]["edges"][0]["node"]
        assert group["id"] == group_id
        assert group["members"]["count"] == MEMBER_COUNT

    run_graphql(source=query, check=check, variables={"group": GROUP_NAME})


def test_nodes_that_belong_to_a_group(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    fleet: Fleet,
    group_id: str,
) -> None:
    """The reverse read: the cars that are members of a group, found from the car side."""
    kwargs = {"db": db, "schema": "TestCar", "filters": {"member_of_groups__ids": [group_id]}, "branch": fleet.branch}

    assert len(exec_async(NodeManager.query, **kwargs)) == MEMBER_COUNT
    for _ in range(NBR_WARMUP):
        exec_async(NodeManager.query, **kwargs)

    aio_benchmark(NodeManager.query, **kwargs)
