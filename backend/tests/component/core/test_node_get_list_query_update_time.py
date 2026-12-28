"""The update time and the user that the node list of a user branch sorts and filters on."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.constants.enums import OrderDirection
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.order import NodeMetaOrder, OrderModel
from infrahub.core.query.node import NodeGetListQuery
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema import NodeSchema
    from infrahub.database import InfrahubDatabase

ALICE = "user-alice"
BOB = "user-bob"
CAROL = "user-carol"
DAVE = "user-dave"

START = Timestamp("2026-01-01T00:00:00Z")
FORK_MINUTE = 10
CREATED_ON_BRANCH_MINUTE = 15
AFTER_ALL_CHANGES_MINUTE = 20

LATEST_FIRST = OrderModel(node_metadata=NodeMetaOrder(updated_at=OrderDirection.DESC))


def _at(minute: int) -> Timestamp:
    return START.add(minutes=minute)


@dataclass(frozen=True)
class UpdateTimeData:
    branch: Branch
    names: dict[str, str]
    """The name of each node, by its id."""


@dataclass(frozen=True)
class UpdateTimeCase:
    name: str
    expected: list[str]
    filters: dict[str, Any] | None = None
    branch_agnostic: bool = False


UPDATE_TIME_CASES: list[UpdateTimeCase] = [
    UpdateTimeCase(
        name="latest_change_that_the_branch_reads",
        expected=["created-on-branch", "changed-without-user", "changed", "changed-on-other-branch", "unchanged"],
    ),
    UpdateTimeCase(
        name="latest_change_on_any_branch",
        branch_agnostic=True,
        expected=["created-on-branch", "changed-on-other-branch", "changed-without-user", "changed", "unchanged"],
    ),
    UpdateTimeCase(
        name="updated_after_on_any_branch",
        branch_agnostic=True,
        filters={"node_metadata__updated_at__after": _at(13).to_string()},
        expected=["created-on-branch", "changed-on-other-branch"],
    ),
    UpdateTimeCase(
        name="user_of_the_latest_change_that_has_one",
        filters={"node_metadata__updated_by__ids": [ALICE]},
        expected=["created-on-branch", "changed-without-user", "changed-on-other-branch", "unchanged"],
    ),
    UpdateTimeCase(
        name="user_of_the_latest_change_on_any_branch",
        branch_agnostic=True,
        filters={"node_metadata__updated_by__ids": [DAVE]},
        expected=["changed-on-other-branch"],
    ),
]


class TestNodeListUpdateTime:
    @pytest.fixture(scope="class")
    async def data(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        criticality_schema_scope_class: NodeSchema,
    ) -> UpdateTimeData:
        """Nodes created on the default branch by Alice, then changed on one of two branches by another user."""
        names = {}

        async def create(name: str, minute: int, branch: Branch) -> str:
            node = await Node.init(db=db, schema=criticality_schema_scope_class, branch=branch)
            await node.new(db=db, name=name, level=1)
            await node.save(db=db, at=_at(minute), user_id=ALICE)
            names[node.get_id()] = name
            return node.get_id()

        async def change(node_id: str, minute: int, branch: Branch, user_id: str) -> None:
            node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
            node.get_attribute("level").value = 2
            node.get_attribute("description").value = "changed in the same save"
            await node.save(db=db, at=_at(minute), user_id=user_id)

        await create("unchanged", minute=1, branch=default_branch_scope_class)
        changed = await create("changed", minute=2, branch=default_branch_scope_class)
        changed_without_user = await create("changed-without-user", minute=3, branch=default_branch_scope_class)
        changed_on_other_branch = await create("changed-on-other-branch", minute=4, branch=default_branch_scope_class)

        fork = _at(FORK_MINUTE).to_string()
        branch = await create_branch(branch_name="update-time", db=db, at=fork)
        other_branch = await create_branch(branch_name="other-update-time", db=db, at=fork)
        await change(changed, minute=12, branch=branch, user_id=BOB)
        await change(changed_without_user, minute=13, branch=branch, user_id=CAROL)
        await change(changed_on_other_branch, minute=14, branch=other_branch, user_id=DAVE)
        await create("created-on-branch", minute=CREATED_ON_BRANCH_MINUTE, branch=branch)

        # Infrahub stored no user on an edge before it tracked the user of each change.
        edges = await db.execute_query(
            query="MATCH ()-[edge {from_user_id: $user}]->() REMOVE edge.from_user_id RETURN edge.from AS changed_at",
            params={"user": CAROL},
        )
        assert {edge["changed_at"] for edge in edges} == {_at(13).to_string()}

        return UpdateTimeData(branch=branch, names=names)

    async def _list_names(
        self, db: InfrahubDatabase, data: UpdateTimeData, schema: NodeSchema, **kwargs: Any
    ) -> list[str]:
        query = await NodeGetListQuery.init(db=db, branch=data.branch, schema=schema, **kwargs)
        await query.execute(db=db)
        return [data.names[node_id] for node_id in query.get_node_ids()]

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in UPDATE_TIME_CASES])
    async def test_list_by_latest_change(
        self,
        db: InfrahubDatabase,
        criticality_schema_scope_class: NodeSchema,
        data: UpdateTimeData,
        case: UpdateTimeCase,
    ) -> None:
        names = await self._list_names(
            db=db,
            data=data,
            schema=criticality_schema_scope_class,
            at=_at(AFTER_ALL_CHANGES_MINUTE),
            order=LATEST_FIRST,
            filters=case.filters,
            branch_agnostic=case.branch_agnostic,
        )
        assert names == case.expected

    async def test_node_without_a_change_before_the_requested_time(
        self, db: InfrahubDatabase, criticality_schema_scope_class: NodeSchema, data: UpdateTimeData
    ) -> None:
        """A node created at the requested time itself is in the list, and is not in the list sorted by update time."""
        kwargs = {"db": db, "data": data, "schema": criticality_schema_scope_class, "at": _at(CREATED_ON_BRANCH_MINUTE)}

        in_any_order = await self._list_names(**kwargs, order=OrderModel(disable=True))
        assert sorted(in_any_order) == sorted(data.names.values())

        by_update_time = await self._list_names(**kwargs, order=LATEST_FIRST)
        assert by_update_time == ["changed-without-user", "changed", "changed-on-other-branch", "unchanged"]
