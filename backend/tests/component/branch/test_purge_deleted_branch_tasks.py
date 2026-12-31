import asyncio
from uuid import UUID, uuid4

import pytest
from fast_depends import Provider
from prefect import flow
from prefect.client.orchestration import PrefectClient
from prefect.client.schemas.filters import (
    FlowFilter,
    FlowFilterName,
    FlowRunFilter,
    FlowRunFilterId,
    FlowRunFilterState,
    FlowRunFilterStateType,
)
from prefect.client.schemas.objects import FlowRun, State, StateType
from prefect.flow_engine import run_flow_async
from prefect.states import Scheduled

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.branch.tasks import purge_deleted_branch_tasks
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.tasks import delete_branch
from infrahub.core.initialization import create_branch
from infrahub.database import InfrahubDatabase
from infrahub.graphql.mutations.tasks import merge_branch_mutation
from infrahub.graphql.queries.task import FlowRunConnectionSerializer
from infrahub.services.adapters.workflow.worker import WorkflowWorkerExecution
from infrahub.task_manager.flow_run.filters import FlowRunFilterBuilder
from infrahub.task_manager.flow_run.models import EnrichedFlowRun, FlowRunQueryCriteria, FlowRunQueryResult
from infrahub.tls.registry import TlsContextRegistry
from infrahub.workers.dependencies import build_database
from infrahub.workflows.catalogue import BRANCH_MERGE, BRANCH_MERGE_MUTATION, INFRAHUB_WORKER_POOL
from infrahub.workflows.constants import TAG_NAMESPACE, WorkflowTag
from infrahub.workflows.initialization import setup_worker_pools
from infrahub.workflows.models import WorkflowDefinition
from infrahub.workflows.utils import add_tags
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.dependency_override import override_dependency
from tests.helpers.workflow_override import override_workflow

POLL_INTERVAL_SECONDS = 0.05
SUBMISSION_TIMEOUT_SECONDS = 30.0
CALLER_TIMEOUT_SECONDS = 30.0


@flow
def _noop_flow() -> None:
    """A trivial flow used only to create branch-tagged flow runs standing in for tasks."""


@flow(persist_result=True)
async def _merged_branch_flow(branch: str) -> None:
    """Stand in for a merge that succeeds, under the tags a merge gives its run."""
    await add_tags(branches=[branch, "main"])


@pytest.fixture
def context(default_branch: Branch) -> InfrahubContext:
    return InfrahubContext.init(
        branch=default_branch,
        account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE),
    )


@pytest.fixture
async def merge_deployments(prefect_client: PrefectClient) -> None:
    await setup_worker_pools(client=prefect_client)
    for workflow in (BRANCH_MERGE_MUTATION, BRANCH_MERGE):
        await workflow.save(client=prefect_client, work_pool=INFRAHUB_WORKER_POOL)


async def _tags_by_id(client: PrefectClient, run_ids: list[UUID]) -> dict[UUID, list[str]]:
    runs = await client.read_flow_runs(flow_run_filter=FlowRunFilter(id=FlowRunFilterId(any_=run_ids)))
    return {run.id: sorted(run.tags) for run in runs}


async def _updated_time_shown(client: PrefectClient, run_id: UUID) -> str:
    """Return the updated time that the task queries give for the run."""
    run = await client.read_flow_run(run_id)
    result = FlowRunQueryResult(count=1, runs=[EnrichedFlowRun(flow_run=run)])
    return FlowRunConnectionSerializer().serialize(result=result)["edges"][0]["node"]["updated_at"]


async def _wait_for_submitted_run(client: PrefectClient, workflow: WorkflowDefinition, branch: str) -> FlowRun:
    """Return the run of the workflow for the branch that waits for a worker.

    Raises:
        TimeoutError: When no run is submitted within the timeout.

    """
    async with asyncio.timeout(SUBMISSION_TIMEOUT_SECONDS):
        while True:
            runs = await client.read_flow_runs(
                flow_filter=FlowFilter(name=FlowFilterName(any_=[workflow.name])),
                flow_run_filter=FlowRunFilter(
                    state=FlowRunFilterState(type=FlowRunFilterStateType(any_=[StateType.SCHEDULED]))
                ),
            )
            for run in runs:
                if run.parameters["branch"] == branch:
                    return run
            await asyncio.sleep(POLL_INTERVAL_SECONDS)


async def test_purge_detaches_settled_runs_of_a_deleted_branch_but_leaves_running_ones(
    prefect_client: PrefectClient,
) -> None:
    """A settled run stays readable by id and leaves the branch's list, and a run in flight keeps its branch tag."""
    branch_name = f"task-leak-branch-{uuid4()}"
    branch_tag = WorkflowTag.BRANCH.render(identifier=branch_name)
    settled_run = await prefect_client.create_flow_run(
        flow=_noop_flow, tags=[TAG_NAMESPACE, branch_tag], state=State(type=StateType.COMPLETED)
    )
    running_run = await prefect_client.create_flow_run(
        flow=_noop_flow, tags=[TAG_NAMESPACE, branch_tag], state=State(type=StateType.RUNNING)
    )
    updated_time_before = await _updated_time_shown(prefect_client, run_id=settled_run.id)

    await purge_deleted_branch_tasks(branch_name=branch_name)

    assert await _tags_by_id(prefect_client, run_ids=[settled_run.id, running_run.id]) == {
        settled_run.id: ["infrahub.app", f"infrahub.app/deleted-branch/{branch_name}"],
        running_run.id: ["infrahub.app", f"infrahub.app/branch/{branch_name}"],
    }
    assert await _updated_time_shown(prefect_client, run_id=settled_run.id) == updated_time_before
    listed_on_branch = await prefect_client.read_flow_runs(
        flow_run_filter=FlowRunFilterBuilder().build_flow_run_filter(FlowRunQueryCriteria(branch=branch_name))
    )
    assert [run.id for run in listed_on_branch] == [running_run.id]


async def test_delayed_purge_leaves_the_runs_of_a_branch_recreated_with_the_same_name(
    prefect_client: PrefectClient,
) -> None:
    """The purge can wait for a free worker while a new branch takes the name and runs tasks of its own."""
    branch_name = f"recreated-branch-{uuid4()}"
    tags = [TAG_NAMESPACE, WorkflowTag.BRANCH.render(identifier=branch_name)]
    deleted_branch_run = await prefect_client.create_flow_run(
        flow=_noop_flow, tags=tags, state=State(type=StateType.COMPLETED)
    )
    purge_run = await prefect_client.create_flow_run(
        flow=purge_deleted_branch_tasks, parameters={"branch_name": branch_name}, state=Scheduled()
    )
    recreated_branch_run = await prefect_client.create_flow_run(
        flow=_noop_flow, tags=tags, state=State(type=StateType.COMPLETED)
    )

    await run_flow_async(purge_deleted_branch_tasks, flow_run=purge_run, parameters={"branch_name": branch_name})

    assert await _tags_by_id(prefect_client, run_ids=[deleted_branch_run.id, recreated_branch_run.id]) == {
        deleted_branch_run.id: ["infrahub.app", f"infrahub.app/deleted-branch/{branch_name}"],
        recreated_branch_run.id: ["infrahub.app", f"infrahub.app/branch/{branch_name}"],
    }


async def test_purge_leaves_the_run_that_deleted_the_branch(
    db: InfrahubDatabase,
    context: InfrahubContext,
    dependency_provider: Provider,
    workflow_recorder: WorkflowRecorder,
    prefect_client: PrefectClient,
) -> None:
    """The deletion's run carries no tag of the branch, so a branch re-created with the same name never lists it."""
    branch = await create_branch(db=db, branch_name=f"purge-deleting-run-{uuid4().hex[:8]}")
    branch_task = await prefect_client.create_flow_run(
        flow=_noop_flow,
        tags=[TAG_NAMESPACE, WorkflowTag.BRANCH.render(identifier=branch.name)],
        state=State(type=StateType.COMPLETED),
    )
    with override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider):  # noqa: ARG005
        deletion = await delete_branch(
            branch=branch.name, branch_id=str(branch.uuid), context=context, return_state=True
        )
    deletion_run_id = deletion.state_details.flow_run_id
    assert deletion_run_id is not None

    await purge_deleted_branch_tasks(branch_name=branch.name)

    assert deletion.type == StateType.COMPLETED
    assert await _tags_by_id(prefect_client, run_ids=[deletion_run_id, branch_task.id]) == {
        deletion_run_id: ["infrahub.app"],
        branch_task.id: ["infrahub.app", f"infrahub.app/deleted-branch/{branch.name}"],
    }


async def test_merge_caller_gets_success_when_the_purge_runs_before_it_reads_the_run(
    db: InfrahubDatabase,
    context: InfrahubContext,
    dependency_provider: Provider,
    workflow_recorder: WorkflowRecorder,
    merge_deployments: None,
    prefect_client: PrefectClient,
) -> None:
    """The API server waits outside any flow, and reads the run by id once per second until it is final."""
    branch = await create_branch(db=db, branch_name=f"merge-caller-{uuid4().hex[:8]}")
    parameters = {"branch": branch.name, "context": context}
    caller = asyncio.create_task(
        WorkflowWorkerExecution(tls_registry=TlsContextRegistry()).execute_workflow(
            workflow=BRANCH_MERGE_MUTATION, context=context, parameters={"branch": branch.name}
        )
    )
    try:
        merge_run = await _wait_for_submitted_run(prefect_client, workflow=BRANCH_MERGE_MUTATION, branch=branch.name)
        with override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider):  # noqa: ARG005
            await run_flow_async(merge_branch_mutation, flow_run=merge_run, parameters=parameters)

        await purge_deleted_branch_tasks(branch_name=branch.name)

        assert await asyncio.wait_for(caller, timeout=CALLER_TIMEOUT_SECONDS) is None
    finally:
        caller.cancel()
    assert workflow_recorder.get_execute_calls_for(BRANCH_MERGE) == [
        {"kind": "execute", "workflow": BRANCH_MERGE, "parameters": {"branch": branch.name}}
    ]


async def test_merge_mutation_run_finishes_when_the_purge_runs_before_it_reads_the_merge_run(
    db: InfrahubDatabase,
    context: InfrahubContext,
    dependency_provider: Provider,
    merge_deployments: None,
    prefect_client: PrefectClient,
) -> None:
    """A run that waits on another one polls for its final state, and would wait forever for a run that is gone."""
    branch = await create_branch(db=db, branch_name=f"merge-follower-{uuid4().hex[:8]}")
    with (
        override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider),  # noqa: ARG005
        override_workflow(
            WorkflowWorkerExecution(tls_registry=TlsContextRegistry()), dependency_provider=dependency_provider
        ),
    ):
        mutation = asyncio.create_task(merge_branch_mutation(branch=branch.name, context=context, return_state=True))
        try:
            merge_run = await _wait_for_submitted_run(prefect_client, workflow=BRANCH_MERGE, branch=branch.name)
            await run_flow_async(_merged_branch_flow, flow_run=merge_run, parameters={"branch": branch.name})

            await purge_deleted_branch_tasks(branch_name=branch.name)

            state = await asyncio.wait_for(mutation, timeout=CALLER_TIMEOUT_SECONDS)
        finally:
            mutation.cancel()
    assert state.type == StateType.COMPLETED
