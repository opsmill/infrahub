"""Which edges of its node a change writes: one that starts at the time of the change, or only one that ends then."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema_change.staging.data_change_checker import DATA_CHANGE_EDGE_TYPES
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "edges-of-a-change"
CAR_KIND = "TestElectricCar"
PERSON_KIND = "TestPerson"
CREATE = "create"
ATTRIBUTE_UPDATE = "attribute_update"
RELATIONSHIP_ADD = "relationship_add"
RELATIONSHIP_REMOVE = "relationship_remove"
DELETE = "delete"


@dataclass(frozen=True)
class ChangeWindow:
    node_id: str
    """The car that the change changed."""

    started: Timestamp
    ended: Timestamp


@dataclass(frozen=True)
class EdgesOfChanges:
    windows: dict[tuple[str, str], ChangeWindow]
    """The window of each change, by the name of its branch and the name of the change."""


async def _create(*, db: InfrahubDatabase, branch: Branch, kind: str, **values: Any) -> Node:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, **values)
    await node.save(db=db)
    return node


async def _on_branch(db: InfrahubDatabase, branch: Branch, node: Node) -> Node:
    return await NodeManager.get_one(db=db, id=node.id, branch=branch, raise_on_error=True)


async def _changed_node_ids(
    db: InfrahubDatabase, branch: str, started: Timestamp, ended: Timestamp, edge_time: str
) -> set[str]:
    """Return the nodes that an edge of the branch or of the global branch that started or ended in the window belongs to.

    Args:
        edge_time: `from` for the edges that started in the window, `to` for those that ended in it.

    """
    edge_types = "|".join(edge_type.value for edge_type in DATA_CHANGE_EDGE_TYPES)
    results = await db.execute_query(
        query=f"""
        MATCH (start)-[e:{edge_types}]->(end)
        WHERE e.{edge_time} > $started AND e.{edge_time} <= $ended AND e.branch IN $branch_names
        CALL (start, end) {{
            UNWIND [start, end] AS n
            WITH n WHERE n:Node
            RETURN n
            UNION
            MATCH (start)<-[:HAS_ATTRIBUTE|IS_RELATED]-(n:Node)
            RETURN n
            UNION
            MATCH (start)-[:IS_RELATED]->(n:Node)
            RETURN n
        }}
        RETURN collect(DISTINCT n.uuid) AS node_ids
        """,
        params={
            "started": started.to_string(),
            "ended": ended.to_string(),
            "branch_names": [branch, GLOBAL_BRANCH_NAME],
        },
        name="test_changed_node_ids",
    )
    return set(results[0]["node_ids"])


@dataclass(frozen=True)
class EdgeCase:
    name: str
    branch_name: str
    change: str
    has_started: bool
    """Whether an edge of the node started in the window of the change."""

    has_ended: bool
    """Whether an edge of the node ended in the window of the change."""


EDGE_CASES = [
    EdgeCase(name="create_on_a_branch", branch_name=BRANCH_NAME, change=CREATE, has_started=True, has_ended=False),
    EdgeCase(
        name="attribute_update_on_a_branch",
        branch_name=BRANCH_NAME,
        change=ATTRIBUTE_UPDATE,
        has_started=True,
        has_ended=False,
    ),
    EdgeCase(
        name="relationship_add_on_a_branch",
        branch_name=BRANCH_NAME,
        change=RELATIONSHIP_ADD,
        has_started=True,
        has_ended=False,
    ),
    EdgeCase(
        name="relationship_remove_on_a_branch",
        branch_name=BRANCH_NAME,
        change=RELATIONSHIP_REMOVE,
        has_started=True,
        has_ended=False,
    ),
    EdgeCase(name="delete_on_a_branch", branch_name=BRANCH_NAME, change=DELETE, has_started=True, has_ended=False),
    EdgeCase(
        name="create_on_the_default_branch",
        branch_name=DEFAULT_BRANCH_NAME,
        change=CREATE,
        has_started=True,
        has_ended=False,
    ),
    EdgeCase(
        name="attribute_update_on_the_default_branch",
        branch_name=DEFAULT_BRANCH_NAME,
        change=ATTRIBUTE_UPDATE,
        has_started=True,
        has_ended=True,
    ),
    EdgeCase(
        name="relationship_add_on_the_default_branch",
        branch_name=DEFAULT_BRANCH_NAME,
        change=RELATIONSHIP_ADD,
        has_started=True,
        has_ended=False,
    ),
    EdgeCase(
        name="relationship_remove_on_the_default_branch",
        branch_name=DEFAULT_BRANCH_NAME,
        change=RELATIONSHIP_REMOVE,
        has_started=False,
        has_ended=True,
    ),
    EdgeCase(
        name="delete_on_the_default_branch",
        branch_name=DEFAULT_BRANCH_NAME,
        change=DELETE,
        has_started=True,
        has_ended=True,
    ),
]


class TestEdgesOfAChange:
    """Each change of a car runs in a window of its own, on a branch and on the default branch."""

    @pytest.fixture(scope="class")
    async def edges_of_changes(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, generic_car_person_schema_scope_class: None
    ) -> EdgesOfChanges:
        main = default_branch_scope_class
        owner = await _create(db=db, branch=main, kind=PERSON_KIND, name="owner")
        cars = {
            (branch_name, change): await _create(
                db=db, branch=main, kind=CAR_KIND, name=f"{branch_name}-{change}", color="white"
            )
            for branch_name in (BRANCH_NAME, DEFAULT_BRANCH_NAME)
            for change in (ATTRIBUTE_UPDATE, RELATIONSHIP_ADD, RELATIONSHIP_REMOVE, DELETE)
        }
        for branch_name in (BRANCH_NAME, DEFAULT_BRANCH_NAME):
            with_owner = cars[branch_name, RELATIONSHIP_REMOVE]
            await with_owner.get_relationship(name="owner").update(db=db, data=owner)
            await with_owner.save(db=db)
        branch = await create_branch(db=db, branch_name=BRANCH_NAME)

        windows: dict[tuple[str, str], ChangeWindow] = {}
        for changed_branch in (branch, main):

            async def create(node: Node | None, on: Branch = changed_branch) -> Node:
                return await _create(db=db, branch=on, kind=CAR_KIND, name=f"{on.name}-created", color="white")

            async def update(node: Node | None, on: Branch = changed_branch) -> Node:
                assert node is not None
                car = await _on_branch(db=db, branch=on, node=node)
                car.get_attribute(name="color").value = "red"
                await car.save(db=db)
                return car

            async def add_relationship(node: Node | None, on: Branch = changed_branch) -> Node:
                assert node is not None
                car = await _on_branch(db=db, branch=on, node=node)
                await car.get_relationship(name="owner").update(db=db, data=owner)
                await car.save(db=db)
                return car

            async def remove_relationship(node: Node | None, on: Branch = changed_branch) -> Node:
                assert node is not None
                car = await _on_branch(db=db, branch=on, node=node)
                await car.get_relationship(name="owner").update(db=db, data=None)
                await car.save(db=db)
                return car

            async def delete(node: Node | None, on: Branch = changed_branch) -> Node:
                assert node is not None
                car = await _on_branch(db=db, branch=on, node=node)
                await car.delete(db=db)
                return car

            changes: dict[str, Callable[[Node | None], Awaitable[Node]]] = {
                CREATE: create,
                ATTRIBUTE_UPDATE: update,
                RELATIONSHIP_ADD: add_relationship,
                RELATIONSHIP_REMOVE: remove_relationship,
                DELETE: delete,
            }
            for change, run in changes.items():
                started = Timestamp()
                changed = await run(cars.get((changed_branch.name, change)))
                windows[changed_branch.name, change] = ChangeWindow(
                    node_id=changed.id, started=started, ended=Timestamp()
                )
        return EdgesOfChanges(windows=windows)

    @pytest.mark.parametrize("case", EDGE_CASES, ids=lambda case: case.name)
    async def test_change_writes_an_edge_of_its_node_that_starts_in_its_window_except_a_relationship_removal_on_the_default_branch(
        self, db: InfrahubDatabase, edges_of_changes: EdgesOfChanges, case: EdgeCase
    ) -> None:
        window = edges_of_changes.windows[case.branch_name, case.change]

        started_ids, ended_ids = [
            await _changed_node_ids(
                db=db, branch=case.branch_name, started=window.started, ended=window.ended, edge_time=edge_time
            )
            for edge_time in ("from", "to")
        ]

        assert (window.node_id in started_ids, window.node_id in ended_ids) == (case.has_started, case.has_ended)
