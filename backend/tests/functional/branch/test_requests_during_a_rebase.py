from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from functools import partial
from typing import TYPE_CHECKING, Any
from uuid import UUID

import pytest
from infrahub_sdk.exceptions import GraphQLError

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.registry import registry
from infrahub.database.validation import verify_graph
from tests.helpers.blocked_transactions import wait_for_a_blocked_transaction
from tests.helpers.paused_migration import paused_migration
from tests.helpers.schema_load import store_default_branch_schema, widget_file
from tests.helpers.stopped_rebase_move import (
    hold_write_locks_on_branch_edges,
)
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable, Callable
    from contextlib import AbstractAsyncContextManager

    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.node import InfrahubNode

    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
NAME = {"name": "name", "kind": "Text"}
SERIAL = {"name": "serial", "kind": "Text", "optional": True}
SIZE = {"name": "size", "kind": "Number", "optional": True, "default_value": 3}
WEIGHT = {"name": "weight", "kind": "Number", "optional": True, "default_value": 7}
WIDGET_NAMES = ["one", "two"]

REBASE_DEADLINE_SECONDS = 120
"""How long a rebase may take to end once the test no longer holds the locks that paused it."""

BRANCH_REBASE = "mutation Rebase($branch: String!) { BranchRebase(data: { name: $branch }) { ok } }"
BRANCH_DELETE = "mutation Delete($branch: String!) { BranchDelete(data: { name: $branch }) { ok } }"
BEFORE_MERGE_RESULT_CALCULATE = "mutation { SchemaChangeBeforeMergeResultCalculate { ok started task { id } } }"
BEFORE_MERGE_RESULT = "query { InfrahubSchemaChangeBeforeMergeResult { status out_of_date refusals error } }"
STAGED_SCHEMA_CHANGE_DISCARD = (
    "mutation Discard($id: String!) { SchemaChangeStagedDiscard(schema_change_id: $id) { ok } }"
)
STAGED_SCHEMA_CHANGE_COUNT = "query { InfrahubSchemaChange(status: [STAGED]) { count } }"
REBASE_APPLICATION = """
query Application($branch: String!) {
  InfrahubSchemaChangeRebaseApplication(branch: $branch) {
    status
    steps { edges { node { position status } } }
  }
}
"""
PROPOSED_CHANGE_CREATE = """
mutation Create($name: String!, $source_branch: String!) {
  CoreProposedChangeCreate(
    data: { name: { value: $name }, source_branch: { value: $source_branch }, destination_branch: { value: "main" } }
  ) {
    ok
  }
}
"""


def describe_write_refused_until_rebase_ends(branch_name: str) -> str:
    return (
        f"A rebase of branch '{branch_name}' is running, or it stopped and Infrahub has not ended it yet. "
        "Send the request again once the rebase has ended."
    )


def describe_running_rebase(branch_name: str) -> str:
    return f"A rebase of branch '{branch_name}' is running. Wait until the rebase task ends, then retry."


async def read_refusal(request: Awaitable[object]) -> list[str]:
    """Return the messages of the errors that a GraphQL request returns.

    Raises:
        AssertionError: When the request is accepted.

    """
    try:
        await request
    except GraphQLError as refusal:
        return [error["message"] for error in refusal.errors]
    raise AssertionError("The request was accepted")


async def create_branch_with_two_widgets(client: InfrahubClient, branch_name: str) -> None:
    """Create a branch whose move of a rebase writes two `IS_PART_OF` edges, then `HAS_ATTRIBUTE` edges."""
    await client.branch.create(branch_name=branch_name)
    for name in WIDGET_NAMES:
        widget = await client.create(kind=WIDGET_KIND, name=name, branch=branch_name)
        await widget.save()


async def read_widget_names(client: InfrahubClient, branch_name: str) -> list[str]:
    return sorted(widget.name.value for widget in await client.all(kind=WIDGET_KIND, branch=branch_name))


def read_widget_attribute_names(branch_name: str) -> list[str]:
    return sorted(registry.schema.get(name=WIDGET_KIND, branch=branch_name, duplicate=False).attribute_names)


async def assert_requests_that_change_the_branch_are_refused(
    client: InfrahubClient, db: InfrahubDatabase, branch_name: str, unsaved_widget: InfrahubNode
) -> None:
    """Assert that a data write, a schema load, a rebase and a deletion are refused, and that the stored branch stays the same."""
    paused = await Branch.get_by_name(db=db, name=branch_name)

    assert await read_refusal(unsaved_widget.save()) == [describe_write_refused_until_rebase_ends(branch_name)]
    schema_load = await client.schema.load(schemas=[widget_file([NAME, SERIAL])], branch=branch_name)
    assert [error["message"] for error in schema_load.errors["errors"]] == [
        describe_write_refused_until_rebase_ends(branch_name)
    ]
    for mutation in (BRANCH_REBASE, BRANCH_DELETE):
        assert await read_refusal(client.execute_graphql(query=mutation, variables={"branch": branch_name})) == [
            describe_running_rebase(branch_name)
        ]

    assert (await Branch.get_by_name(db=db, name=branch_name)).model_dump() == paused.model_dump()


@asynccontextmanager
async def hold_move(*, db: InfrahubDatabase, branch_name: str) -> AsyncGenerator[Callable[[], Awaitable[None]]]:
    """Hold the move of a rebase at the first `HAS_ATTRIBUTE` edge of the branch until the block ends.

    The function that is given waits until the move reaches that edge.
    """
    async with hold_write_locks_on_branch_edges(
        db=db, branch_name=branch_name, edge_type=DatabaseEdgeType.HAS_ATTRIBUTE
    ):
        yield partial(wait_for_a_blocked_transaction, db=db)


@asynccontextmanager
async def hold_step() -> AsyncGenerator[Callable[[], Awaitable[None]]]:
    """Hold the first step of a rebase that adds an attribute until the block ends.

    The function that is given waits until that step starts its migration.
    """
    async with paused_migration(migration_name=SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD) as pause:
        yield pause.wait_until_reached


@asynccontextmanager
async def pause_rebase(
    *, client: InfrahubClient, branch_name: str, hold: AbstractAsyncContextManager[Callable[[], Awaitable[None]]]
) -> AsyncGenerator[asyncio.Future[dict[str, Any]]]:
    """Start a rebase of the branch through the API, and pause it where `hold` holds it until the block ends.

    The branch has the status `NEED_REBASE` and holds the start time of the rebase inside the block. After the block
    the rebase continues, and this function waits until the mutation returns its success.
    """
    rebase: asyncio.Future[dict[str, Any]] | None = None
    try:
        async with hold as wait_until_paused:
            rebase = asyncio.ensure_future(
                client.execute_graphql(query=BRANCH_REBASE, variables={"branch": branch_name})
            )
            await wait_until_paused()
            yield rebase
    finally:
        result = None if rebase is None else await asyncio.wait_for(rebase, timeout=REBASE_DEADLINE_SECONDS)
    assert result == {"BranchRebase": {"ok": True}}


class TestRequestsDuringARebase(TestInfrahubApp):
    """The tests share one default branch, and the last one adds an attribute to it."""

    @pytest.fixture(scope="class")
    async def widget_schema(self, initialize_registry: None, client: InfrahubClient, db: InfrahubDatabase) -> None:
        await store_default_branch_schema(db=db)
        response = await client.schema.load(schemas=[widget_file([NAME])])
        assert response.errors == {}

    async def test_writes_a_second_rebase_and_a_deletion_are_refused_while_a_rebase_of_the_branch_is_paused(
        self, widget_schema: None, client: InfrahubClient, db: InfrahubDatabase
    ) -> None:
        branch_name = "paused-rebase"
        await create_branch_with_two_widgets(client=client, branch_name=branch_name)
        before = await Branch.get_by_name(db=db, name=branch_name)
        third_widget = await client.create(kind=WIDGET_KIND, name="three", branch=branch_name)

        async with pause_rebase(
            client=client, branch_name=branch_name, hold=hold_move(db=db, branch_name=branch_name)
        ) as rebase:
            paused = await Branch.get_by_name(db=db, name=branch_name)
            assert paused.status is BranchStatus.NEED_REBASE
            assert paused.status_before_rebase is BranchStatus.OPEN
            assert paused.rebase_started_at is not None

            await assert_requests_that_change_the_branch_are_refused(
                client=client, db=db, branch_name=branch_name, unsaved_widget=third_widget
            )
            assert not rebase.done()

        rebased = await Branch.get_by_name(db=db, name=branch_name)
        assert rebased.status is BranchStatus.OPEN
        assert rebased.rebase_started_at is None
        assert rebased.status_before_rebase is None
        assert rebased.branched_from != before.branched_from
        assert await read_widget_names(client=client, branch_name=branch_name) == WIDGET_NAMES
        assert read_widget_attribute_names(branch_name=branch_name) == ["name"]
        await verify_graph(db=db)

    async def test_pre_merge_calculation_requested_while_a_rebase_is_paused_is_stored_and_out_of_date_after_the_rebase(
        self, widget_schema: None, client: InfrahubClient, db: InfrahubDatabase
    ) -> None:
        branch_name = "paused-rebase-calculation"
        await create_branch_with_two_widgets(client=client, branch_name=branch_name)

        async with pause_rebase(
            client=client, branch_name=branch_name, hold=hold_move(db=db, branch_name=branch_name)
        ) as rebase:
            requested = await client.execute_graphql(query=BEFORE_MERGE_RESULT_CALCULATE, branch_name=branch_name)
            task = requested["SchemaChangeBeforeMergeResultCalculate"].pop("task")
            assert requested == {"SchemaChangeBeforeMergeResultCalculate": {"ok": True, "started": True}}
            assert str(UUID(task["id"])) == task["id"]

            during_the_rebase = await client.execute_graphql(query=BEFORE_MERGE_RESULT, branch_name=branch_name)
            assert during_the_rebase == {
                "InfrahubSchemaChangeBeforeMergeResult": {
                    "status": "DONE",
                    "out_of_date": False,
                    "refusals": [],
                    "error": None,
                }
            }
            assert not rebase.done()

        after_the_rebase = await client.execute_graphql(query=BEFORE_MERGE_RESULT, branch_name=branch_name)
        assert after_the_rebase == {
            "InfrahubSchemaChangeBeforeMergeResult": {
                "status": "DONE",
                "out_of_date": True,
                "refusals": [],
                "error": None,
            }
        }
        assert (await Branch.get_by_name(db=db, name=branch_name)).status is BranchStatus.OPEN
        await verify_graph(db=db)

    async def test_discard_sent_while_a_rebase_is_paused_deletes_the_staged_schema_change_of_the_branch(
        self, widget_schema: None, client: InfrahubClient, db: InfrahubDatabase
    ) -> None:
        branch_name = "paused-rebase-discard"
        await create_branch_with_two_widgets(client=client, branch_name=branch_name)
        staged = await client.schema.stage(schemas=[widget_file([NAME, SERIAL])], branch=branch_name)
        assert staged.errors == {}
        assert staged.schema_change_id is not None
        assert await client.execute_graphql(query=STAGED_SCHEMA_CHANGE_COUNT, branch_name=branch_name) == {
            "InfrahubSchemaChange": {"count": 1}
        }

        async with pause_rebase(
            client=client, branch_name=branch_name, hold=hold_move(db=db, branch_name=branch_name)
        ) as rebase:
            discarded = await client.execute_graphql(
                query=STAGED_SCHEMA_CHANGE_DISCARD, variables={"id": staged.schema_change_id}, branch_name=branch_name
            )
            assert discarded == {"SchemaChangeStagedDiscard": {"ok": True}}
            assert await client.execute_graphql(query=STAGED_SCHEMA_CHANGE_COUNT, branch_name=branch_name) == {
                "InfrahubSchemaChange": {"count": 0}
            }
            assert not rebase.done()

        assert await client.execute_graphql(query=STAGED_SCHEMA_CHANGE_COUNT, branch_name=branch_name) == {
            "InfrahubSchemaChange": {"count": 0}
        }
        assert (await Branch.get_by_name(db=db, name=branch_name)).status is BranchStatus.OPEN
        assert read_widget_attribute_names(branch_name=branch_name) == ["name"]
        await verify_graph(db=db)

    async def test_proposed_change_of_a_branch_whose_rebase_is_paused_is_created_on_the_default_branch_and_refused_on_the_branch(
        self, widget_schema: None, client: InfrahubClient, db: InfrahubDatabase
    ) -> None:
        branch_name = "paused-rebase-proposed-change"
        await create_branch_with_two_widgets(client=client, branch_name=branch_name)

        async with pause_rebase(
            client=client, branch_name=branch_name, hold=hold_move(db=db, branch_name=branch_name)
        ) as rebase:
            assert await read_refusal(
                client.execute_graphql(
                    query=PROPOSED_CHANGE_CREATE,
                    variables={"name": "sent-on-the-branch", "source_branch": branch_name},
                    branch_name=branch_name,
                )
            ) == [describe_write_refused_until_rebase_ends(branch_name)]
            created = await client.execute_graphql(
                query=PROPOSED_CHANGE_CREATE,
                variables={"name": "sent-on-the-default-branch", "source_branch": branch_name},
            )
            assert created == {"CoreProposedChangeCreate": {"ok": True}}
            assert not rebase.done()

        proposed_changes = await client.filters(kind="CoreProposedChange", source_branch__value=branch_name)
        assert [
            (proposed_change.name.value, proposed_change.destination_branch.value, proposed_change.state.value)
            for proposed_change in proposed_changes
        ] == [("sent-on-the-default-branch", "main", "open")]
        assert (await Branch.get_by_name(db=db, name=branch_name)).status is BranchStatus.OPEN
        await verify_graph(db=db)

    async def test_requests_are_refused_and_the_application_reads_running_while_a_rebase_is_paused_in_a_step(
        self, widget_schema: None, client: InfrahubClient, db: InfrahubDatabase
    ) -> None:
        branch_name = "paused-step"
        await create_branch_with_two_widgets(client=client, branch_name=branch_name)
        for schema_branch_name, attribute in ((branch_name, WEIGHT), ("main", SIZE)):
            response = await client.schema.load(schemas=[widget_file([NAME, attribute])], branch=schema_branch_name)
            assert response.errors == {}
        third_widget = await client.create(kind=WIDGET_KIND, name="three", branch=branch_name)

        async def read_application() -> dict[str, Any]:
            data = await client.execute_graphql(query=REBASE_APPLICATION, variables={"branch": branch_name})
            application = data["InfrahubSchemaChangeRebaseApplication"]
            return {
                "status": application["status"],
                "steps": [(edge["node"]["position"], edge["node"]["status"]) for edge in application["steps"]["edges"]],
            }

        async with pause_rebase(client=client, branch_name=branch_name, hold=hold_step()) as rebase:
            assert await read_application() == {"status": "RUNNING", "steps": [(0, "RUNNING"), (1, "WAITING")]}
            await assert_requests_that_change_the_branch_are_refused(
                client=client, db=db, branch_name=branch_name, unsaved_widget=third_widget
            )
            assert not rebase.done()

        assert await read_application() == {"status": "APPLIED", "steps": [(0, "APPLIED"), (1, "APPLIED")]}
        assert (await Branch.get_by_name(db=db, name=branch_name)).status is BranchStatus.OPEN
        assert read_widget_attribute_names(branch_name=branch_name) == ["name", "size", "weight"]
        await client.schema.all(branch=branch_name, refresh=True)
        widgets = await client.all(kind=WIDGET_KIND, branch=branch_name)
        assert sorted((widget.name.value, widget.size.value, widget.weight.value) for widget in widgets) == [
            (name, 3, 7) for name in WIDGET_NAMES
        ]
        await verify_graph(db=db)
