import asyncio
from uuid import UUID

import anyio
import pytest
from prefect.client.orchestration import PrefectClient
from prefect.client.schemas.actions import DeploymentUpdate
from prefect.client.schemas.filters import FlowRunFilter, FlowRunFilterId
from prefect.client.schemas.objects import StateType, WorkPool

from infrahub.services.adapters.workflow.worker import WorkflowWorkerExecution
from infrahub.tasks.dummy import DUMMY_FLOW, DUMMY_FLOW_BROKEN, DummyInput
from infrahub.tls.registry import TlsContextRegistry
from infrahub.workers.infrahub_async import InfrahubWorkerAsync
from infrahub.workers.submission import SUBMISSION_WINDOW_CAPACITY, SubmissionWindow
from infrahub.workflows.catalogue import INFRAHUB_WORKER_POOL
from infrahub.workflows.constants import WorkflowPriority
from infrahub.workflows.initialization import setup_work_queues
from tests.helpers.flow_run_reservations import UnreachableReservations
from tests.helpers.test_worker import TestWorkerInfrahubAsync


class TestSubmissionWindow(TestWorkerInfrahubAsync):
    @pytest.fixture(scope="class")
    async def dummy_deployment_in_priority_queues(self, work_pool: WorkPool, prefect_client: PrefectClient) -> None:
        await setup_work_queues(client=prefect_client)
        await DUMMY_FLOW.save(client=prefect_client, work_pool=INFRAHUB_WORKER_POOL)

    @classmethod
    async def submit_dummy(cls, service: WorkflowWorkerExecution, priority: WorkflowPriority) -> UUID:
        workflow_info = await service.submit_workflow(
            workflow=DUMMY_FLOW,
            parameters={"data": DummyInput(firstname="John", lastname="Doe")},
            priority=priority,
        )
        return workflow_info.id

    @classmethod
    async def delete_flow_runs(cls, prefect_client: PrefectClient, flow_run_ids: list[UUID]) -> None:
        # A failed delete must not leave the other runs scheduled for the tests that follow.
        results = await asyncio.gather(
            *(prefect_client.delete_flow_run(flow_run_id=flow_run_id) for flow_run_id in flow_run_ids),
            return_exceptions=True,
        )
        if errors := [result for result in results if isinstance(result, Exception)]:
            raise ExceptionGroup("Unable to delete the flow runs of the test", errors)

    @classmethod
    async def wait_for_completion(cls, prefect_client: PrefectClient, flow_run_ids: list[UUID]) -> None:
        async with asyncio.timeout(60):
            while True:
                runs = await prefect_client.read_flow_runs(
                    flow_run_filter=FlowRunFilter(id=FlowRunFilterId(any_=flow_run_ids))
                )
                if len(runs) == len(flow_run_ids) and all(run.state_type == StateType.COMPLETED for run in runs):
                    return
                await asyncio.sleep(1)

    async def test_poll_claims_the_high_priority_run_first_and_drains_the_rest_without_polling_again(
        self,
        dummy_deployment_in_priority_queues: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        low_ids = [
            await self.submit_dummy(service=service, priority=WorkflowPriority.LOW)
            for _ in range(SUBMISSION_WINDOW_CAPACITY + 4)
        ]
        high_id = await self.submit_dummy(service=service, priority=WorkflowPriority.HIGH)

        submitted = await prefect_worker.get_and_submit_flow_runs()

        assert [flow_run.id for flow_run in submitted] == [high_id, *low_ids[: SUBMISSION_WINDOW_CAPACITY - 1]]

        await self.wait_for_completion(prefect_client=prefect_client, flow_run_ids=[high_id, *low_ids])

    async def test_poll_returns_only_the_highest_priority_runs_up_to_its_limit(
        self,
        dummy_deployment_in_priority_queues: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        low_ids: list[UUID] = []
        high_ids: list[UUID] = []
        try:
            for _ in range(100):
                low_ids.append(await self.submit_dummy(service=service, priority=WorkflowPriority.LOW))
            high_ids.append(await self.submit_dummy(service=service, priority=WorkflowPriority.HIGH))

            polled = await prefect_worker._get_scheduled_flow_runs()

            assert [entry.flow_run.id for entry in polled] == [*high_ids, *low_ids[:99]]
        finally:
            await self.delete_flow_runs(prefect_client=prefect_client, flow_run_ids=[*high_ids, *low_ids])

    async def test_poll_refused_its_limit_polls_without_a_limit_from_then_on(
        self,
        dummy_deployment_in_priority_queues: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        run_ids: list[UUID] = []
        poll_limit = prefect_worker._poll_limit
        # The task manager refuses a limit above its default API limit of 200.
        prefect_worker._poll_limit = 201
        try:
            run_ids.append(await self.submit_dummy(service=service, priority=WorkflowPriority.LOW))

            polled = await prefect_worker._get_scheduled_flow_runs()

            assert [entry.flow_run.id for entry in polled] == run_ids
            assert prefect_worker._poll_limit is None
        finally:
            prefect_worker._poll_limit = poll_limit
            await self.delete_flow_runs(prefect_client=prefect_client, flow_run_ids=run_ids)

    async def test_poll_with_unreachable_reservations_leaves_its_runs_scheduled_for_the_next_poll(
        self,
        dummy_deployment_in_priority_queues: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        run_id = await self.submit_dummy(service=service, priority=WorkflowPriority.HIGH)

        window = prefect_worker._submission_window
        prefect_worker._submission_window = SubmissionWindow(
            capacity=SUBMISSION_WINDOW_CAPACITY, reservations=UnreachableReservations()
        )
        try:
            assert await prefect_worker.get_and_submit_flow_runs() == []
            assert prefect_worker._submission_window.in_flight == 0
        finally:
            prefect_worker._submission_window = window

        run = await prefect_client.read_flow_run(flow_run_id=run_id)
        assert run.state_type == StateType.SCHEDULED

        assert [flow_run.id for flow_run in await prefect_worker.get_and_submit_flow_runs()] == [run_id]
        await self.wait_for_completion(prefect_client=prefect_client, flow_run_ids=[run_id])

    async def test_poll_meeting_a_run_that_holds_a_limit_slot_frees_only_the_slots_it_did_not_submit(
        self,
        dummy_deployment_in_priority_queues: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        submitted_id = await self.submit_dummy(service=service, priority=WorkflowPriority.HIGH)
        executing_id = await self.submit_dummy(service=service, priority=WorkflowPriority.LOW)
        limiter = anyio.CapacityLimiter(SUBMISSION_WINDOW_CAPACITY)
        limiter.acquire_on_behalf_of_nowait(executing_id)

        prefect_worker._limiter = limiter
        try:
            # The second run already holds a limit slot, so Prefect skips it and hands over only the first run.
            assert [flow_run.id for flow_run in await prefect_worker.get_and_submit_flow_runs()] == [submitted_id]
            assert prefect_worker._submission_window.in_flight == 1
        finally:
            prefect_worker._limiter = None

        await self.wait_for_completion(prefect_client=prefect_client, flow_run_ids=[submitted_id])
        assert prefect_worker._submission_window.in_flight == 0

        assert [flow_run.id for flow_run in await prefect_worker.get_and_submit_flow_runs()] == [executing_id]
        await self.wait_for_completion(prefect_client=prefect_client, flow_run_ids=[executing_id])

    async def test_worker_keeps_serving_a_deployment_it_read_after_the_server_changes_it(
        self,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        deployment_id = await DUMMY_FLOW_BROKEN.save(client=prefect_client, work_pool=INFRAHUB_WORKER_POOL)
        read_by_worker = await prefect_worker.client.read_deployment(deployment_id=deployment_id)

        await prefect_client.update_deployment(
            deployment_id=deployment_id, deployment=DeploymentUpdate(description="re-saved")
        )

        assert (await prefect_client.read_deployment(deployment_id=deployment_id)).description == "re-saved"
        assert (
            await prefect_worker.client.read_deployment(deployment_id=deployment_id)
        ).description == read_by_worker.description

    async def test_submitted_run_records_no_infrastructure_id(
        self,
        dummy_deployment_in_priority_queues: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        flow_run_id = await self.submit_dummy(service=service, priority=WorkflowPriority.HIGH)

        submitted = await prefect_worker.get_and_submit_flow_runs()

        assert flow_run_id in {run.id for run in submitted}
        await self.wait_for_completion(prefect_client=prefect_client, flow_run_ids=[flow_run_id])
        run = await prefect_client.read_flow_run(flow_run_id=flow_run_id)
        assert run.infrastructure_pid is None

    async def test_submitted_run_goes_from_pending_to_running(
        self,
        dummy_deployment_in_priority_queues: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        flow_run_id = await self.submit_dummy(service=service, priority=WorkflowPriority.HIGH)

        submitted = await prefect_worker.get_and_submit_flow_runs()

        assert flow_run_id in {run.id for run in submitted}
        async with asyncio.timeout(60):
            while True:
                run = await prefect_client.read_flow_run(flow_run_id)
                if run.state_type == StateType.COMPLETED:
                    break
                await asyncio.sleep(1)
        states = await prefect_client.read_flow_run_states(flow_run_id)
        assert [state.name for state in states] == ["Scheduled", "Pending", "Running", "Completed"]

    async def test_submitted_run_gets_no_worker_labels(
        self,
        dummy_deployment_in_priority_queues: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        flow_run_id = await self.submit_dummy(service=service, priority=WorkflowPriority.HIGH)

        submitted = await prefect_worker.get_and_submit_flow_runs()

        assert flow_run_id in {run.id for run in submitted}
        async with asyncio.timeout(60):
            while True:
                run = await prefect_client.read_flow_run(flow_run_id)
                if run.state_type == StateType.COMPLETED:
                    break
                await asyncio.sleep(1)
        assert not [label for label in run.labels if label.startswith(("prefect.worker.", "prefect.work-pool."))]
