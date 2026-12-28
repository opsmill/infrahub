"""The update time that the node list of a user branch sorts and filters on, and the user that it filters on."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.constants.enums import OrderDirection
from infrahub.core import registry
from infrahub.core.constants import MetadataOptions
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.order import NodeMetaOrder, OrderModel
from infrahub.core.query.node import NodeGetListQuery
from infrahub.core.timestamp import Timestamp
from tests.helpers.schema.agnostic_retirement import AGNOSTIC_RETIREMENT_SCHEMA, WIDGET_KIND

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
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
        expected=[
            "owner-removed",
            "created-on-branch",
            "changed-without-user",
            "changed",
            "changed-on-other-branch",
            "unchanged",
        ],
    ),
    UpdateTimeCase(
        name="latest_change_on_any_branch",
        branch_agnostic=True,
        expected=[
            "created-on-branch",
            "changed-on-other-branch",
            "changed-without-user",
            "changed",
            "owner-removed",
            "unchanged",
        ],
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
        name="user_who_removed_a_property_that_every_branch_shares",
        filters={"node_metadata__updated_by__ids": [DAVE]},
        expected=["owner-removed"],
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
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> UpdateTimeData:
        """Nodes created by Alice, one of them on the branch, and four of them then changed by another user."""
        registry.schema.register_schema(schema=AGNOSTIC_RETIREMENT_SCHEMA, branch=default_branch_scope_class.name)
        names = {}

        async def create(name: str, minute: int, branch: Branch, serial_owner: str | None = None) -> str:
            node = await Node.init(db=db, schema=WIDGET_KIND, branch=branch)
            await node.new(db=db, name=name, serial={"value": minute, "owner": serial_owner})
            await node.save(db=db, at=_at(minute), user_id=ALICE)
            names[node.get_id()] = name
            return node.get_id()

        async def change(node_id: str, minute: int, branch: Branch, user_id: str) -> None:
            node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
            node.get_attribute("name").value = f"renamed-by-{user_id}"
            await node.save(db=db, at=_at(minute), user_id=user_id)

        unchanged = await create("unchanged", minute=1, branch=default_branch_scope_class)
        changed = await create("changed", minute=2, branch=default_branch_scope_class)
        changed_without_user = await create("changed-without-user", minute=3, branch=default_branch_scope_class)
        changed_on_other_branch = await create("changed-on-other-branch", minute=4, branch=default_branch_scope_class)
        owner_removed = await create(
            "owner-removed", minute=5, branch=default_branch_scope_class, serial_owner=unchanged
        )

        fork = _at(FORK_MINUTE).to_string()
        branch = await create_branch(branch_name="update-time", db=db, at=fork)
        other_branch = await create_branch(branch_name="other-update-time", db=db, at=fork)
        await change(changed, minute=12, branch=branch, user_id=BOB)
        await change(changed_without_user, minute=13, branch=branch, user_id=CAROL)
        await change(changed_on_other_branch, minute=14, branch=other_branch, user_id=DAVE)
        await create("created-on-branch", minute=CREATED_ON_BRANCH_MINUTE, branch=branch)

        # The serial is branch-agnostic, so this closes an edge that the branch reads too.
        node = await NodeManager.get_one(
            db=db,
            id=owner_removed,
            branch=default_branch_scope_class,
            include_metadata=MetadataOptions.OWNER,
            raise_on_error=True,
        )
        node.get_attribute("serial").clear_owner()
        await node.save(db=db, at=_at(16), user_id=DAVE)

        # Infrahub stored no user on an edge before it tracked the user of each change.
        edges = await db.execute_query(
            query="MATCH ()-[edge {from_user_id: $user}]->() REMOVE edge.from_user_id RETURN edge.from AS changed_at",
            params={"user": CAROL},
        )
        assert {edge["changed_at"] for edge in edges} == {_at(13).to_string()}

        return UpdateTimeData(branch=branch, names=names)

    async def _list_names(self, db: InfrahubDatabase, data: UpdateTimeData, **kwargs: Any) -> list[str]:
        schema = registry.schema.get_node_schema(name=WIDGET_KIND, branch=data.branch)
        query = await NodeGetListQuery.init(db=db, branch=data.branch, schema=schema, **kwargs)
        await query.execute(db=db)
        return [data.names[node_id] for node_id in query.get_node_ids()]

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in UPDATE_TIME_CASES])
    async def test_list_by_latest_change(
        self, db: InfrahubDatabase, data: UpdateTimeData, case: UpdateTimeCase
    ) -> None:
        names = await self._list_names(
            db=db,
            data=data,
            at=_at(AFTER_ALL_CHANGES_MINUTE),
            order=LATEST_FIRST,
            filters=case.filters,
            branch_agnostic=case.branch_agnostic,
        )
        assert names == case.expected

    async def test_node_without_a_change_before_the_requested_time(
        self, db: InfrahubDatabase, data: UpdateTimeData
    ) -> None:
        """A node created at the requested time itself is in the list, and is not in the list sorted by update time."""
        requested_time = _at(CREATED_ON_BRANCH_MINUTE)

        in_any_order = await self._list_names(db=db, data=data, at=requested_time, order=OrderModel(disable=True))
        assert sorted(in_any_order) == sorted(data.names.values())

        by_update_time = await self._list_names(db=db, data=data, at=requested_time, order=LATEST_FIRST)
        assert by_update_time == [
            "changed-without-user",
            "changed",
            "owner-removed",
            "changed-on-other-branch",
            "unchanged",
        ]
