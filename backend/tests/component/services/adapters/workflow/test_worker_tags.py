from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from prefect import flow
from prefect.client.schemas.actions import WorkPoolCreate
from prefect.client.schemas.filters import FlowRunFilter, FlowRunFilterDeploymentId
from pydantic import BaseModel

from infrahub.services.adapters.workflow.worker import WorkflowWorkerExecution
from infrahub.tls.registry import TlsContextRegistry
from infrahub.workflows.models import WorkerPoolDefinition, WorkflowDefinition

if TYPE_CHECKING:
    from uuid import UUID

    from prefect.client.orchestration import PrefectClient
    from prefect.client.schemas.objects import FlowRun

RUN_CREATION_TIMEOUT_SECONDS = 30

WORK_POOL = WorkerPoolDefinition(name="tag-probe-pool", worker_type="process")


class TaggedModel(BaseModel):
    branch: str

    @property
    def flow_run_tags(self) -> list[str]:
        return [f"infrahub.app/branch/{self.branch}"]


@flow(name="tag-probe")
async def tag_probe(model: TaggedModel) -> None:
    """Accept a model that provides tags; its runs are created and never executed."""


SUBMITTED_PROBE = WorkflowDefinition(
    name="tag-probe-submitted",
    module="tests.component.services.adapters.workflow.test_worker_tags",
    function="tag_probe",
)

EXECUTED_PROBE = WorkflowDefinition(
    name="tag-probe-executed",
    module="tests.component.services.adapters.workflow.test_worker_tags",
    function="tag_probe",
)

EXPECTED_TAGS = {
    "infrahub.app/workflow-type/internal",
    "infrahub.app/branch/feature",
    "custom",
}


async def _deploy(client: PrefectClient, workflow: WorkflowDefinition) -> UUID:
    await client.create_work_pool(
        work_pool=WorkPoolCreate(name=WORK_POOL.name, type=WORK_POOL.worker_type), overwrite=True
    )
    return await workflow.save(client=client, work_pool=WORK_POOL)


async def _wait_for_run(client: PrefectClient, deployment_id: UUID) -> FlowRun:
    deployment_filter = FlowRunFilter(deployment_id=FlowRunFilterDeploymentId(any_=[deployment_id]))
    async with asyncio.timeout(RUN_CREATION_TIMEOUT_SECONDS):
        while True:
            if runs := await client.read_flow_runs(flow_run_filter=deployment_filter):
                assert len(runs) == 1
                return runs[0]
            await asyncio.sleep(0.1)


async def test_submitted_run_is_created_with_the_tags_of_its_model(prefect_client: PrefectClient) -> None:
    await _deploy(client=prefect_client, workflow=SUBMITTED_PROBE)
    service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())

    info = await service.submit_workflow(
        workflow=SUBMITTED_PROBE, parameters={"model": TaggedModel(branch="feature")}, tags=["custom"]
    )

    run = await prefect_client.read_flow_run(flow_run_id=info.id)
    assert set(run.tags) == EXPECTED_TAGS


async def test_executed_run_is_created_with_the_tags_of_its_model(prefect_client: PrefectClient) -> None:
    deployment_id = await _deploy(client=prefect_client, workflow=EXECUTED_PROBE)
    service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())

    # No worker serves the pool, so the call waits for its run until the test cancels it.
    execution = asyncio.create_task(
        service.execute_workflow(
            workflow=EXECUTED_PROBE, parameters={"model": TaggedModel(branch="feature")}, tags=["custom"]
        )
    )
    try:
        run = await _wait_for_run(client=prefect_client, deployment_id=deployment_id)
    finally:
        execution.cancel()
        with pytest.raises(asyncio.CancelledError):
            await execution

    assert set(run.tags) == EXPECTED_TAGS
