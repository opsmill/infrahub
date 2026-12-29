import asyncio

import pytest
from infrahub_sdk import InfrahubClient
from prefect.client.orchestration import PrefectClient
from prefect.client.schemas.filters import FlowRunFilter, FlowRunFilterParentFlowRunId
from prefect.client.schemas.objects import WorkPool
from prefect.context import AsyncClientContext
from prefect.exceptions import ObjectNotFound
from pydantic import ValidationError

from infrahub.core.branch import Branch
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import WorkflowOrchestrationError
from infrahub.services.adapters.workflow.worker import WorkflowWorkerExecution
from infrahub.tasks.dummy import DUMMY_FLOW, DUMMY_FLOW_BROKEN, DUMMY_FLOW_WITH_SUBFLOW, DummyInput, DummyOutput
from infrahub.tls.registry import TlsContextRegistry
from infrahub.workers.infrahub_async import (
    InfrahubWorkerAsync,
)
from infrahub.workflows.models import WorkflowDefinition
from tests.helpers.test_worker import TestWorkerInfrahubAsync


class TestWorkflowExecution(TestWorkerInfrahubAsync):
    async def test_execute_workflow_success(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
        dummy_flows_deployment: None,
        work_pool: WorkPool,
        client: InfrahubClient,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())

        task = asyncio.create_task(
            service.execute_workflow(
                workflow=DUMMY_FLOW, parameters={"data": DummyInput(firstname="John", lastname="Doe")}
            )
        )

        # Wait for the flow to show up in Prefect
        flow = await self.wait_for_flow(client=prefect_client, work_pool_id=work_pool.id)

        # Execute the flow
        worker_result = await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=flow)
        assert worker_result.status_code == 0

        result = await task
        assert isinstance(result, DummyOutput)
        assert result.full_name == "John, Doe"

    async def test_execute_workflow_tags_a_subflow_with_the_workflow_type_of_its_run(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
        dummy_flows_deployment: None,
        work_pool: WorkPool,
        client: InfrahubClient,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())

        task = asyncio.create_task(
            service.execute_workflow(
                workflow=DUMMY_FLOW_WITH_SUBFLOW, parameters={"data": DummyInput(firstname="John", lastname="Doe")}
            )
        )
        flow = await self.wait_for_flow(client=prefect_client, work_pool_id=work_pool.id)
        worker_result = await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=flow)
        assert worker_result.status_code == 0
        await task

        subflow_runs = await prefect_client.read_flow_runs(
            flow_run_filter=FlowRunFilter(parent_flow_run_id=FlowRunFilterParentFlowRunId(any_=[flow.id]))
        )

        assert [set(run.tags) for run in subflow_runs] == [{"infrahub.app/workflow-type/internal"}]

    async def test_execute_workflow_failure(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
        dummy_flows_deployment: None,
        work_pool: WorkPool,
        client: InfrahubClient,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())

        task = asyncio.create_task(
            service.execute_workflow(
                workflow=DUMMY_FLOW_BROKEN, parameters={"data": DummyInput(firstname="John", lastname="Doe")}
            )
        )

        # Wait for the flow to show up in Prefect
        flow = await self.wait_for_flow(client=prefect_client, work_pool_id=work_pool.id)

        # Execute the flow
        worker_result = await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=flow)
        assert worker_result.status_code == 0

        with pytest.raises(ValidationError) as exc:
            await task

        assert "validation error for DummyOutput" in str(exc.value)

    async def test_execute_workflow_without_deployment(
        self, prefect_client: PrefectClient, dummy_flows_deployment: None
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        workflow = WorkflowDefinition(
            name="dummy_flow_not_deployed", module="infrahub.tasks.dummy", function="dummy_flow"
        )

        with pytest.raises(
            WorkflowOrchestrationError,
            match=r"^The task manager could not start the run of workflow dummy_flow_not_deployed "
            r"or follow it to a final state\.$",
        ) as exc:
            await service.execute_workflow(
                workflow=workflow, parameters={"data": DummyInput(firstname="John", lastname="Doe")}
            )

        assert isinstance(exc.value.__cause__, ObjectNotFound)

    async def test_execute_workflow_without_deployment_inside_a_flow_run(
        self, prefect_client: PrefectClient, dummy_flows_deployment: None
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        workflow = WorkflowDefinition(
            name="dummy_flow_not_deployed", module="infrahub.tasks.dummy", function="dummy_flow"
        )

        # A flow run holds a client context, so the call creates its run and follows it through that client.
        async with AsyncClientContext():
            with pytest.raises(
                WorkflowOrchestrationError,
                match=r"^The task manager could not start the run of workflow dummy_flow_not_deployed "
                r"or follow it to a final state\.$",
            ) as exc:
                await service.execute_workflow(
                    workflow=workflow, parameters={"data": DummyInput(firstname="John", lastname="Doe")}
                )

        assert isinstance(exc.value.__cause__, ObjectNotFound)
