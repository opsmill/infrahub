from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any
from uuid import UUID

import pytest
from infrahub_sdk.exceptions import GraphQLError

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.diff.diff_locker import DiffLocker
from infrahub.core.registry import registry
from infrahub.database.validation import verify_graph
from tests.helpers.blocked_transactions import wait_for_a_blocked_transaction
from tests.helpers.lock import wait_until_waiting
from tests.helpers.schema_load import widget_file
from tests.helpers.stopped_rebase_move import (
    hold_write_locks_on_branch_edges,
)
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable

    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from tests.adapters.lock import LockTimeline

WIDGET_KIND = "TestingWidget"
NAME = {"name": "name", "kind": "Text"}
SERIAL = {"name": "serial", "kind": "Text", "optional": True}
WIDGET_NAMES = ["one", "two"]

REBASE_DEADLINE_SECONDS = 120
"""How long a rebase may take to end once the test no longer holds the locks that paused it."""

BRANCH_REBASE = "mutation Rebase($branch: String!) { BranchRebase(data: { name: $branch }) { ok } }"
BRANCH_DELETE = "mutation Delete($branch: String!) { BranchDelete(data: { name: $branch }) { ok } }"
BEFORE_MERGE_RESULT_CALCULATE = "mutation { SchemaChangeBeforeMergeResultCalculate { ok started task { id } } }"
BEFORE_MERGE_RESULT = "query { InfrahubSchemaChangeBeforeMergeResult { status out_of_date refusals error } }"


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


@asynccontextmanager
async def pause_rebase(
    *, client: InfrahubClient, db: InfrahubDatabase, branch_name: str
) -> AsyncGenerator[asyncio.Future[dict[str, Any]]]:
    """Start a rebase of the branch through the API, and hold its move at the first `HAS_ATTRIBUTE` edge of the branch until the block ends.

    The branch has the status `NEED_REBASE` and holds the start time of the rebase inside the block. After the block
    the rebase continues, and this function waits until the mutation returns its success.
    """
    rebase: asyncio.Future[dict[str, Any]] | None = None
    try:
        async with hold_write_locks_on_branch_edges(
            db=db, branch_name=branch_name, edge_type=DatabaseEdgeType.HAS_ATTRIBUTE
        ):
            rebase = asyncio.ensure_future(
                client.execute_graphql(query=BRANCH_REBASE, variables={"branch": branch_name})
            )
            await wait_for_a_blocked_transaction(db=db)
            yield rebase
    finally:
        result = None if rebase is None else await asyncio.wait_for(rebase, timeout=REBASE_DEADLINE_SECONDS)
    assert result == {"BranchRebase": {"ok": True}}


class TestRequestsDuringARebase(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def widget_schema(self, initialize_registry: None, client: InfrahubClient) -> None:
        response = await client.schema.load(schemas=[widget_file([NAME])])
        assert response.errors == {}

    async def test_writes_a_second_rebase_and_a_deletion_are_refused_while_a_rebase_of_the_branch_is_paused(
        self, widget_schema: None, client: InfrahubClient, db: InfrahubDatabase
    ) -> None:
        branch_name = "paused-rebase"
        await create_branch_with_two_widgets(client=client, branch_name=branch_name)
        before = await Branch.get_by_name(db=db, name=branch_name)
        third_widget = await client.create(kind=WIDGET_KIND, name="three", branch=branch_name)

        async with pause_rebase(client=client, db=db, branch_name=branch_name) as rebase:
            paused = await Branch.get_by_name(db=db, name=branch_name)
            assert paused.status is BranchStatus.NEED_REBASE
            assert paused.status_before_rebase is BranchStatus.OPEN
            assert paused.rebase_started_at is not None

            assert await read_refusal(third_widget.save()) == [describe_write_refused_until_rebase_ends(branch_name)]
            schema_load = await client.schema.load(schemas=[widget_file([NAME, SERIAL])], branch=branch_name)
            assert [error["message"] for error in schema_load.errors["errors"]] == [
                describe_write_refused_until_rebase_ends(branch_name)
            ]
            assert await read_refusal(
                client.execute_graphql(query=BRANCH_REBASE, variables={"branch": branch_name})
            ) == [describe_running_rebase(branch_name)]
            assert await read_refusal(
                client.execute_graphql(query=BRANCH_DELETE, variables={"branch": branch_name})
            ) == [describe_running_rebase(branch_name)]

            assert (await Branch.get_by_name(db=db, name=branch_name)).model_dump() == paused.model_dump()
            assert not rebase.done()

        rebased = await Branch.get_by_name(db=db, name=branch_name)
        assert rebased.status is BranchStatus.OPEN
        assert rebased.rebase_started_at is None
        assert rebased.status_before_rebase is None
        assert rebased.branched_from != before.branched_from
        assert await read_widget_names(client=client, branch_name=branch_name) == WIDGET_NAMES
        assert read_widget_attribute_names(branch_name=branch_name) == ["name"]
        await verify_graph(db=db)

    async def test_pre_merge_calculation_requested_while_a_rebase_is_paused_waits_for_it_and_its_result_is_out_of_date(
        self,
        widget_schema: None,
        client: InfrahubClient,
        db: InfrahubDatabase,
        recording_lock_timeline: LockTimeline,
    ) -> None:
        """A calculation requested again after the rebase gives a result that is not out of date."""
        branch_name = "paused-rebase-calculation"
        await create_branch_with_two_widgets(client=client, branch_name=branch_name)
        diff_lock = DiffLocker().acquire_lock(target_branch_name="main", source_branch_name=branch_name)

        async def calculate() -> None:
            requested = await client.execute_graphql(query=BEFORE_MERGE_RESULT_CALCULATE, branch_name=branch_name)
            task = requested["SchemaChangeBeforeMergeResultCalculate"].pop("task")
            assert requested == {"SchemaChangeBeforeMergeResultCalculate": {"ok": True, "started": True}}
            assert str(UUID(task["id"])) == task["id"]

        async def read_result() -> dict[str, Any]:
            data = await client.execute_graphql(query=BEFORE_MERGE_RESULT, branch_name=branch_name)
            return data["InfrahubSchemaChangeBeforeMergeResult"]

        async with pause_rebase(client=client, db=db, branch_name=branch_name) as rebase:
            # The workflow runs inside the request, so the request waits for the rebase as the calculation does.
            calculation = asyncio.ensure_future(calculate())
            await wait_until_waiting(timeline=recording_lock_timeline, name=diff_lock.name)
            assert await read_result() == {"status": "RUNNING", "out_of_date": None, "refusals": [], "error": None}
            assert not calculation.done()
            assert not rebase.done()

        await asyncio.wait_for(calculation, timeout=REBASE_DEADLINE_SECONDS)
        assert await read_result() == {"status": "DONE", "out_of_date": True, "refusals": [], "error": None}
        assert (await Branch.get_by_name(db=db, name=branch_name)).status is BranchStatus.OPEN

        await calculate()

        assert await read_result() == {"status": "DONE", "out_of_date": False, "refusals": [], "error": None}
        await verify_graph(db=db)
