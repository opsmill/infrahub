import asyncio
from uuid import UUID

from prefect.client.orchestration import PrefectClient
from prefect.client.schemas.filters import FlowRunFilter, FlowRunFilterDeploymentId
from prefect.client.schemas.objects import FlowRun

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.workflows.models import WorkflowDefinition


def build_context() -> InfrahubContext:
    return InfrahubContext(
        branch=BranchContext(name="main", id="1111aaaa-0000-0000-0000-000000000000"),
        account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id="account-a"),
    )


async def deployment_run_ids(client: PrefectClient, workflow: WorkflowDefinition) -> set[UUID]:
    deployment = await client.read_deployment_by_name(name=workflow.full_name)
    runs = await client.read_flow_runs(
        flow_run_filter=FlowRunFilter(deployment_id=FlowRunFilterDeploymentId(any_=[deployment.id]))
    )
    return {run.id for run in runs}


async def dispatched_run(client: PrefectClient, workflow: WorkflowDefinition, seen_ids: set[UUID]) -> FlowRun:
    """Return the single flow run of the deployment that appeared since ``seen_ids`` was captured."""
    new_ids = await deployment_run_ids(client=client, workflow=workflow) - seen_ids
    assert len(new_ids) == 1
    return await client.read_flow_run(flow_run_id=new_ids.pop())


async def wait_for_dispatched_run(client: PrefectClient, workflow: WorkflowDefinition, seen_ids: set[UUID]) -> FlowRun:
    """Poll until the single new flow run of the deployment appears since ``seen_ids`` was captured.

    Raises:
        TimeoutError: When no new flow run appears within 30 seconds.

    """
    async with asyncio.timeout(30):
        while True:
            new_ids = await deployment_run_ids(client=client, workflow=workflow) - seen_ids
            if new_ids:
                assert len(new_ids) == 1
                return await client.read_flow_run(flow_run_id=new_ids.pop())
            await asyncio.sleep(0.5)


async def assert_linked_as_subflow(client: PrefectClient, child_run: FlowRun, parent_run: FlowRun) -> None:
    """Assert that ``child_run`` is linked to a task run of ``parent_run``, the link Prefect cancels subflows by."""
    assert child_run.parent_task_run_id is not None
    parent_task_run = await client.read_task_run(task_run_id=child_run.parent_task_run_id)
    assert parent_task_run.flow_run_id == parent_run.id
