from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from tests.helpers.branch_edges import StoredEdge, has_end_time, read_edges
from tests.helpers.stopped_rebase_move import NBR_EDGES_OF_THE_FIRST_BATCH, stop_move_after_its_first_batch

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BATCH_SIZE = 2
"""Smaller than the number of edges that each pass changes, so that each pass needs several batches."""

BRANCH_NAME = "car-changes"
PREVIOUS_FROM = "rebase_previous_from"
"""The edge property in which the move stores the start time that an edge had before."""

NBR_OPEN_EDGES = 57
"""The edges of the branch that have no end time, which the move changes."""

NBR_CLOSED_EDGES = 4
"""The edges that the branch ended when it changed a value or a relationship a second time."""

NBR_EDGES_OF_A_PERSON = 13
"""The edges that the creation of a person writes."""

VERTICES_WITHOUT_EDGE_QUERY = """
MATCH (n)
WHERE NOT EXISTS { MATCH (n)--() }
RETURN elementId(n) AS vertex_id
"""


async def read_vertices_without_edge(db: InfrahubDatabase) -> set[str]:
    results = await db.execute_query(query=VERTICES_WITHOUT_EDGE_QUERY, name="test_vertices_without_edge")
    return {result["vertex_id"] for result in results}


def moved_edge(edge: StoredEdge, rebase_at: Timestamp) -> StoredEdge:
    """Return the edge as the move leaves an edge that has no end time."""
    return replace(
        edge,
        properties={**edge.properties, "from": rebase_at.to_string(), PREVIOUS_FROM: edge.properties["from"]},
    )


async def _create_person(db: InfrahubDatabase, branch: Branch, name: str) -> Node:
    person = await Node.init(db=db, schema="TestPerson", branch=branch)
    await person.new(db=db, name=name, height=180)
    await person.save(db=db)
    return person


async def _create_car(db: InfrahubDatabase, branch: Branch, name: str, owner: Node) -> Node:
    car = await Node.init(db=db, schema="TestCar", branch=branch)
    await car.new(db=db, name=name, nbr_seats=4, is_electric=False, owner=owner.id)
    await car.save(db=db)
    return car


@dataclass
class DefaultBranchNodes:
    first_owner: Node
    second_owner: Node
    third_owner: Node
    changed_car: Node
    deleted_car: Node


async def _create_default_branch_nodes(db: InfrahubDatabase, default_branch: Branch) -> DefaultBranchNodes:
    first_owner = await _create_person(db=db, branch=default_branch, name="John")
    return DefaultBranchNodes(
        first_owner=first_owner,
        second_owner=await _create_person(db=db, branch=default_branch, name="Jane"),
        third_owner=await _create_person(db=db, branch=default_branch, name="Alfred"),
        changed_car=await _create_car(db=db, branch=default_branch, name="accord", owner=first_owner),
        deleted_car=await _create_car(db=db, branch=default_branch, name="civic", owner=first_owner),
    )


async def _change_cars_on_new_branch(db: InfrahubDatabase, branch_name: str, nodes: DefaultBranchNodes) -> Branch:
    """Create a branch that creates a car, changes a value and the owner of a car twice each, and deletes a car."""
    branch = await create_branch(db=db, branch_name=branch_name)
    await _create_car(db=db, branch=branch, name="volt", owner=nodes.first_owner)
    for nbr_seats in (7, 9):
        car = await NodeManager.get_one(db=db, id=nodes.changed_car.id, branch=branch, raise_on_error=True)
        car.nbr_seats.value = nbr_seats
        await car.save(db=db)
    for owner in (nodes.second_owner, nodes.third_owner):
        car = await NodeManager.get_one(db=db, id=nodes.changed_car.id, branch=branch, raise_on_error=True)
        await car.owner.update(db=db, data=owner)
        await car.save(db=db)
    car = await NodeManager.get_one(db=db, id=nodes.deleted_car.id, branch=branch, raise_on_error=True)
    await car.delete(db=db)
    return branch


@dataclass
class ChangedBranches:
    branch: Branch
    rebase_at: Timestamp
    """A time after every change of the branch."""
    edges_before: dict[str, StoredEdge]
    """The edges of the branch before any pass."""
    vertices_without_edge_before: set[str]


class TestPassesOverTheEdgesOfABranch:
    """The tests run in order on one branch: each test starts from the edges that the test before it left."""

    @pytest.fixture(scope="class")
    async def branches(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, car_person_schema_scope_class: SchemaBranch
    ) -> ChangedBranches:
        nodes = await _create_default_branch_nodes(db=db, default_branch=default_branch_scope_class)
        branch = await _change_cars_on_new_branch(db=db, branch_name=BRANCH_NAME, nodes=nodes)
        return ChangedBranches(
            branch=branch,
            rebase_at=Timestamp(),
            edges_before=await read_edges(db=db, branch_name=BRANCH_NAME),
            vertices_without_edge_before=await read_vertices_without_edge(db=db),
        )

    @pytest.fixture
    def graph_rebaser(self, db: InfrahubDatabase) -> BranchGraphRebaser:
        return BranchGraphRebaser(db=db, batch_size=BATCH_SIZE)

    async def test_move_sets_the_rebase_time_on_each_open_edge_and_stores_its_earlier_start_time(
        self, db: InfrahubDatabase, branches: ChangedBranches, graph_rebaser: BranchGraphRebaser
    ) -> None:
        open_edges = [edge for edge in branches.edges_before.values() if not has_end_time(edge)]
        closed_edges = [edge for edge in branches.edges_before.values() if has_end_time(edge)]
        assert (len(open_edges), len(closed_edges)) == (NBR_OPEN_EDGES, NBR_CLOSED_EDGES)
        assert all(edge.properties["to"] < branches.rebase_at.to_string() for edge in closed_edges)

        nbr_moved = await graph_rebaser.move(branch=branches.branch, at=branches.rebase_at)

        assert nbr_moved == NBR_OPEN_EDGES
        assert await read_edges(db=db, branch_name=BRANCH_NAME) == {
            edge_id: edge if has_end_time(edge) else moved_edge(edge=edge, rebase_at=branches.rebase_at)
            for edge_id, edge in branches.edges_before.items()
        }

    async def test_second_move_changes_no_edge(
        self, db: InfrahubDatabase, branches: ChangedBranches, graph_rebaser: BranchGraphRebaser
    ) -> None:
        edges_after_first_move = await read_edges(db=db, branch_name=BRANCH_NAME)

        nbr_moved = await graph_rebaser.move(branch=branches.branch, at=branches.rebase_at)

        assert nbr_moved == 0
        assert await read_edges(db=db, branch_name=BRANCH_NAME) == edges_after_first_move

    async def test_restore_gives_each_edge_the_start_time_from_before_the_move(
        self, db: InfrahubDatabase, branches: ChangedBranches, graph_rebaser: BranchGraphRebaser
    ) -> None:
        nbr_restored = await graph_rebaser.restore(branch=branches.branch)

        assert nbr_restored == NBR_OPEN_EDGES
        assert await read_edges(db=db, branch_name=BRANCH_NAME) == branches.edges_before
        await verify_graph(db=db)

    async def test_second_restore_changes_no_edge(
        self, db: InfrahubDatabase, branches: ChangedBranches, graph_rebaser: BranchGraphRebaser
    ) -> None:
        nbr_restored = await graph_rebaser.restore(branch=branches.branch)

        assert nbr_restored == 0
        assert await read_edges(db=db, branch_name=BRANCH_NAME) == branches.edges_before

    async def test_restore_after_a_move_that_stopped_after_its_first_batch(
        self, db: InfrahubDatabase, branches: ChangedBranches, graph_rebaser: BranchGraphRebaser
    ) -> None:
        await stop_move_after_its_first_batch(db=db, branch=branches.branch, at=branches.rebase_at)
        edges_after_stop = await read_edges(db=db, branch_name=BRANCH_NAME)
        moved_edge_ids = [edge_id for edge_id, edge in edges_after_stop.items() if PREVIOUS_FROM in edge.properties]
        assert [edges_after_stop[edge_id].edge_type for edge_id in moved_edge_ids] == (
            ["IS_PART_OF"] * NBR_EDGES_OF_THE_FIRST_BATCH
        )
        assert edges_after_stop == {
            edge_id: moved_edge(edge=edge, rebase_at=branches.rebase_at) if edge_id in moved_edge_ids else edge
            for edge_id, edge in branches.edges_before.items()
        }

        nbr_restored = await graph_rebaser.restore(branch=branches.branch)

        assert nbr_restored == NBR_EDGES_OF_THE_FIRST_BATCH
        assert await read_edges(db=db, branch_name=BRANCH_NAME) == branches.edges_before
        await verify_graph(db=db)

    async def test_move_deletion_and_removal_leave_each_open_edge_at_the_rebase_time_and_no_closed_edge(
        self, db: InfrahubDatabase, branches: ChangedBranches, graph_rebaser: BranchGraphRebaser
    ) -> None:
        nbr_moved = await graph_rebaser.move(branch=branches.branch, at=branches.rebase_at)
        nbr_deleted = await graph_rebaser.delete_closed_edges(branch=branches.branch, at=branches.rebase_at)
        nbr_changed = await graph_rebaser.remove_start_times(branch=branches.branch)

        assert (nbr_moved, nbr_deleted, nbr_changed) == (NBR_OPEN_EDGES, NBR_CLOSED_EDGES, NBR_OPEN_EDGES)
        edges = await read_edges(db=db, branch_name=BRANCH_NAME)
        assert len(edges) == NBR_OPEN_EDGES
        assert edges == {
            edge_id: replace(edge, properties={**edge.properties, "from": branches.rebase_at.to_string()})
            for edge_id, edge in branches.edges_before.items()
            if not has_end_time(edge)
        }
        assert await read_vertices_without_edge(db=db) == branches.vertices_without_edge_before
        await verify_graph(db=db)

    async def test_second_deletion_and_second_removal_change_nothing(
        self, db: InfrahubDatabase, branches: ChangedBranches, graph_rebaser: BranchGraphRebaser
    ) -> None:
        edges_after_first_passes = await read_edges(db=db, branch_name=BRANCH_NAME)

        nbr_deleted = await graph_rebaser.delete_closed_edges(branch=branches.branch, at=branches.rebase_at)
        nbr_changed = await graph_rebaser.remove_start_times(branch=branches.branch)

        assert (nbr_deleted, nbr_changed) == (0, 0)
        assert await read_edges(db=db, branch_name=BRANCH_NAME) == edges_after_first_passes
        assert await read_vertices_without_edge(db=db) == branches.vertices_without_edge_before


async def test_move_leaves_an_edge_that_starts_at_or_after_the_rebase_time(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    branch = await create_branch(db=db, branch_name=BRANCH_NAME)
    rebase_at = Timestamp()
    person_at_rebase_time = await Node.init(db=db, schema="TestPerson", branch=branch)
    await person_at_rebase_time.new(db=db, name="John", height=180)
    await person_at_rebase_time.save(db=db, at=rebase_at)
    await _create_person(db=db, branch=branch, name="Jane")
    edges_before = await read_edges(db=db, branch_name=BRANCH_NAME)
    start_times = Counter(edge.properties["from"] == rebase_at.to_string() for edge in edges_before.values())
    assert start_times == {True: NBR_EDGES_OF_A_PERSON, False: NBR_EDGES_OF_A_PERSON}

    nbr_moved = await BranchGraphRebaser(db=db, batch_size=BATCH_SIZE).move(branch=branch, at=rebase_at)

    assert nbr_moved == 0
    assert await read_edges(db=db, branch_name=BRANCH_NAME) == edges_before


async def test_move_changes_and_deletion_keeps_an_edge_that_ends_at_the_rebase_time(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    """The branch changes a value three times, the last time at the rebase time, which ends the edge of the second change at that time."""
    owner = await _create_person(db=db, branch=default_branch, name="John")
    changed_car = await _create_car(db=db, branch=default_branch, name="accord", owner=owner)
    branch = await create_branch(db=db, branch_name=BRANCH_NAME)
    for nbr_seats in (7, 9):
        car = await NodeManager.get_one(db=db, id=changed_car.id, branch=branch, raise_on_error=True)
        car.nbr_seats.value = nbr_seats
        await car.save(db=db)
    rebase_at = Timestamp()
    car = await NodeManager.get_one(db=db, id=changed_car.id, branch=branch, raise_on_error=True)
    car.nbr_seats.value = 11
    await car.save(db=db, at=rebase_at)
    rebase_time = rebase_at.to_string()
    edges_before = await read_edges(db=db, branch_name=BRANCH_NAME)
    [id_of_edge_ended_before] = [
        edge_id for edge_id, edge in edges_before.items() if has_end_time(edge) and edge.properties["to"] < rebase_time
    ]
    [id_of_edge_ended_at_rebase_time] = [
        edge_id for edge_id, edge in edges_before.items() if edge.properties.get("to") == rebase_time
    ]
    [id_of_edge_started_at_rebase_time] = [
        edge_id for edge_id, edge in edges_before.items() if edge.properties["from"] == rebase_time
    ]
    assert set(edges_before) == {
        id_of_edge_ended_before,
        id_of_edge_ended_at_rebase_time,
        id_of_edge_started_at_rebase_time,
    }
    edge_ended_at_rebase_time = edges_before[id_of_edge_ended_at_rebase_time]
    assert edge_ended_at_rebase_time.properties["from"] < rebase_time
    graph_rebaser = BranchGraphRebaser(db=db, batch_size=BATCH_SIZE)

    nbr_moved = await graph_rebaser.move(branch=branch, at=rebase_at)

    assert nbr_moved == 1
    edges_after_move = {
        **edges_before,
        id_of_edge_ended_at_rebase_time: moved_edge(edge=edge_ended_at_rebase_time, rebase_at=rebase_at),
    }
    assert await read_edges(db=db, branch_name=BRANCH_NAME) == edges_after_move

    nbr_deleted = await graph_rebaser.delete_closed_edges(branch=branch, at=rebase_at)

    assert nbr_deleted == 1
    assert await read_edges(db=db, branch_name=BRANCH_NAME) == {
        edge_id: edge for edge_id, edge in edges_after_move.items() if edge_id != id_of_edge_ended_before
    }

    nbr_changed = await graph_rebaser.remove_start_times(branch=branch)

    assert nbr_changed == 1
    assert await read_edges(db=db, branch_name=BRANCH_NAME) == {
        id_of_edge_ended_at_rebase_time: replace(
            edge_ended_at_rebase_time, properties={**edge_ended_at_rebase_time.properties, "from": rebase_time}
        ),
        id_of_edge_started_at_rebase_time: edges_before[id_of_edge_started_at_rebase_time],
    }
    await verify_graph(db=db)


async def test_deletion_deletes_a_vertex_whose_edges_are_all_in_one_batch(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    nodes = await _create_default_branch_nodes(db=db, default_branch=default_branch)
    branch = await _change_cars_on_new_branch(db=db, branch_name=BRANCH_NAME, nodes=nodes)
    vertices_without_edge_before = await read_vertices_without_edge(db=db)
    rebase_at = Timestamp()
    graph_rebaser = BranchGraphRebaser(db=db, batch_size=NBR_CLOSED_EDGES)
    await graph_rebaser.move(branch=branch, at=rebase_at)

    nbr_deleted = await graph_rebaser.delete_closed_edges(branch=branch, at=rebase_at)

    assert nbr_deleted == NBR_CLOSED_EDGES
    edges = await read_edges(db=db, branch_name=BRANCH_NAME)
    assert [edge for edge in edges.values() if has_end_time(edge)] == []
    assert len(edges) == NBR_OPEN_EDGES
    assert await read_vertices_without_edge(db=db) == vertices_without_edge_before
    await verify_graph(db=db)
