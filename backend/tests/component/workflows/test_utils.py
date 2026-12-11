from __future__ import annotations

import json
from typing import TYPE_CHECKING
from uuid import UUID

from prefect import flow, get_client, tags
from prefect.context import AsyncClientContext
from prefect.runtime import flow_run

from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.workflows.constants import WorkflowTag, WorkflowType
from infrahub.workflows.utils import add_tags

if TYPE_CHECKING:
    import httpx
    from prefect.client.orchestration import PrefectClient

ADDED_TAGS = {
    "infrahub.app",
    "infrahub.app/branch/feature",
    "infrahub.app/node/node-1",
    "custom",
    "infrahub.app/database-change",
}


@flow(name="add-tags-under-test")
async def _tagging_flow() -> str:
    await add_tags(branches=["feature", GLOBAL_BRANCH_NAME], nodes=["node-1"], others=["custom"], db_change=True)
    return flow_run.id


async def test_add_tags_merges_into_the_tags_the_run_started_with(prefect_client: PrefectClient) -> None:
    with tags("set-at-creation"):
        flow_run_id = await _tagging_flow()

    run = await prefect_client.read_flow_run(flow_run_id=UUID(flow_run_id))

    assert set(run.tags) == {"set-at-creation", *ADDED_TAGS}


async def test_add_tags_updates_the_run_through_the_running_flow_client() -> None:
    sent: list[httpx.Request] = []

    async def record(request: httpx.Request) -> None:
        sent.append(request)

    async with AsyncClientContext(httpx_settings={"event_hooks": {"request": [record]}}):
        flow_run_id = await _tagging_flow()

    run_path = f"/flow_runs/{flow_run_id}"
    state_updates = [request for request in sent if request.url.path.endswith(f"{run_path}/set_state")]
    tag_updates = [
        json.loads(request.content)["tags"]
        for request in sent
        if request.method == "PATCH" and request.url.path.endswith(run_path) and b'"tags"' in request.content
    ]

    # The run's own state changes prove the recording client is the one the flow ran with.
    assert state_updates
    assert len(tag_updates) == 1
    assert set(tag_updates[0]) == ADDED_TAGS


INTERNAL_TYPE_TAG = WorkflowTag.WORKFLOWTYPE.render(identifier=WorkflowType.INTERNAL.value)


@flow(name="add-tags-child-under-test")
async def _child_tagging_flow() -> str:
    await add_tags(branches=["feature"])
    return flow_run.id


@flow(name="add-tags-parent-under-test")
async def _parent_flow(run_tags: list[str]) -> str:
    # A deployment sets the run tags of its runs without a tags context, so a child flow does not receive them.
    async with get_client() as client:
        await client.update_flow_run(flow_run_id=UUID(flow_run.id), tags=run_tags)
    return await _child_tagging_flow()


async def test_add_tags_gives_a_child_flow_the_workflow_type_of_its_parent(prefect_client: PrefectClient) -> None:
    child_run_id = await _parent_flow(run_tags=[INTERNAL_TYPE_TAG])

    child_run = await prefect_client.read_flow_run(flow_run_id=UUID(child_run_id))

    assert set(child_run.tags) == {"infrahub.app", "infrahub.app/branch/feature", INTERNAL_TYPE_TAG}


async def test_add_tags_adds_no_workflow_type_when_no_parent_has_one(prefect_client: PrefectClient) -> None:
    child_run_id = await _parent_flow(run_tags=["unrelated"])

    child_run = await prefect_client.read_flow_run(flow_run_id=UUID(child_run_id))

    assert set(child_run.tags) == {"infrahub.app", "infrahub.app/branch/feature"}


@flow(name="add-tags-untyped-parent-under-test")
async def _untyped_parent_flow() -> str:
    return await _child_tagging_flow()


@flow(name="add-tags-grandparent-under-test")
async def _grandparent_flow(run_tags: list[str]) -> str:
    async with get_client() as client:
        await client.update_flow_run(flow_run_id=UUID(flow_run.id), tags=run_tags)
    return await _untyped_parent_flow()


async def test_add_tags_gives_a_child_flow_the_workflow_type_of_a_grandparent_past_an_untyped_parent(
    prefect_client: PrefectClient,
) -> None:
    child_run_id = await _grandparent_flow(run_tags=[INTERNAL_TYPE_TAG])

    child_run = await prefect_client.read_flow_run(flow_run_id=UUID(child_run_id))

    assert set(child_run.tags) == {"infrahub.app", "infrahub.app/branch/feature", INTERNAL_TYPE_TAG}


async def test_add_tags_still_tags_a_child_flow_when_its_parent_run_cannot_be_read(
    prefect_client: PrefectClient,
) -> None:
    async def parent_task_run_not_found(response: httpx.Response) -> None:
        request = response.request
        if request.method == "GET" and "/task_runs/" in request.url.path:
            response.status_code = 404

    async with AsyncClientContext(httpx_settings={"event_hooks": {"response": [parent_task_run_not_found]}}):
        child_run_id = await _parent_flow(run_tags=[INTERNAL_TYPE_TAG])

    child_run = await prefect_client.read_flow_run(flow_run_id=UUID(child_run_id))

    assert set(child_run.tags) == {"infrahub.app", "infrahub.app/branch/feature"}
