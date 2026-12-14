import asyncio
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import anyio
import pytest
from prefect import Flow, flow
from prefect.client.orchestration import PrefectClient, get_client
from prefect.client.schemas.objects import FlowRun, State, StateType
from prefect.flow_runs import asuspend_flow_run
from prefect.states import Pending
from prefect.utilities.engine import propose_state
from prefect.workers.base import BaseJobConfiguration, BaseWorkerResult

from infrahub.workers.infrahub_async import InfrahubWorkerAsync, InfrahubWorkerAsyncResult
from infrahub.workflows.catalogue import INFRAHUB_WORKER_POOL
from infrahub.workflows.models import WorkerPoolDefinition, WorkflowDefinition
from tests.helpers.test_worker import TestWorkerInfrahubAsync

SHORT_HOLD_SECONDS = 10
LONG_HOLD_SECONDS = 60
RUNNING_TIMEOUT_SECONDS = 30
STATE_POLL_SECONDS = 0.2
SUSPEND_TIMEOUT_SECONDS = 300


@flow(name="hold-flow")
async def hold_flow(seconds: int) -> None:
    await asyncio.sleep(seconds)


async def release_concurrency_lease(flow: Flow[Any, Any], flow_run: FlowRun, state: State) -> None:
    """Make the server drop the lease of the run that just started, as it does for a lease it revokes.

    Raises:
        ValueError: When the run holds no concurrency lease.

    """
    lease_id = state.state_details.deployment_concurrency_lease_id
    if lease_id is None:
        raise ValueError(f"The flow run {flow_run.id} holds no concurrency lease")
    async with get_client() as client:
        await client.release_concurrency_slots_with_lease(lease_id=lease_id)


@flow(name="hold-flow-losing-its-lease", on_running=[release_concurrency_lease])
async def hold_flow_losing_its_lease(seconds: int) -> None:
    await asyncio.sleep(seconds)


@flow(name="suspending-flow")
async def suspending_flow() -> None:
    await asuspend_flow_run(timeout=SUSPEND_TIMEOUT_SECONDS)


SUSPENDING_FLOW = WorkflowDefinition(name="suspending-flow", module=__name__, function="suspending_flow")
HOLD_FLOW = WorkflowDefinition(name="hold-flow", module=__name__, function="hold_flow")
HOLD_FLOW_LOSING_ITS_LEASE = WorkflowDefinition(
    name="hold-flow-losing-its-lease", module=__name__, function="hold_flow_losing_its_lease", concurrency_limit=1
)


@dataclass
class WorkerRuns:
    """What the worker's group of runs reported once every run in it ended."""

    results: list[BaseWorkerResult] = field(default_factory=list)
    errors: list[BaseException] = field(default_factory=list)
    group_was_cancelled: bool = False


class TestRunIsolation(TestWorkerInfrahubAsync):
    @pytest.fixture(scope="class")
    async def hold_flow_deployments(
        self, work_pool: WorkerPoolDefinition, prefect_client: PrefectClient
    ) -> dict[str, UUID]:
        return {
            workflow.name: await workflow.save(client=prefect_client, work_pool=INFRAHUB_WORKER_POOL)
            for workflow in [HOLD_FLOW, HOLD_FLOW_LOSING_ITS_LEASE]
        }

    @pytest.fixture(scope="class")
    async def suspending_flow_deployment(self, work_pool: WorkerPoolDefinition, prefect_client: PrefectClient) -> UUID:
        return await SUSPENDING_FLOW.save(client=prefect_client, work_pool=INFRAHUB_WORKER_POOL)

    @classmethod
    async def claim_run(cls, client: PrefectClient, deployment_id: UUID, seconds: int | None = None) -> FlowRun:
        """Create a run of the deployment and claim it the way a worker does, so that it holds its deployment slot."""
        scheduled = await client.create_flow_run_from_deployment(
            deployment_id=deployment_id, parameters={} if seconds is None else {"seconds": seconds}
        )
        await propose_state(client, Pending(), flow_run_id=scheduled.id)
        return await client.read_flow_run(flow_run_id=scheduled.id)

    @classmethod
    async def job_configuration(
        cls, worker: InfrahubWorkerAsync, client: PrefectClient, flow_run: FlowRun
    ) -> BaseJobConfiguration:
        assert flow_run.deployment_id
        deployment = await client.read_deployment(deployment_id=flow_run.deployment_id)
        return await worker.job_configuration.resolve_for_flow_run(
            flow_run,
            client=client,
            work_pool=worker.work_pool,
            worker_name=worker.name,
            deployment=deployment,
        )

    @classmethod
    async def run_together(
        cls,
        worker: InfrahubWorkerAsync,
        client: PrefectClient,
        flow_runs: list[FlowRun],
        cancel_once_running: bool = False,
    ) -> WorkerRuns:
        """Run `flow_runs` in one task group, each one started the way the worker starts a run."""
        outcome = WorkerRuns()
        configurations = [
            await cls.job_configuration(worker=worker, client=client, flow_run=flow_run) for flow_run in flow_runs
        ]

        async def run_and_record(
            flow_run: FlowRun, configuration: BaseJobConfiguration, task_status: anyio.abc.TaskStatus[int]
        ) -> None:
            outcome.results.append(
                await worker.run(flow_run=flow_run, configuration=configuration, task_status=task_status)
            )

        try:
            async with anyio.create_task_group() as group:
                for flow_run, configuration in zip(flow_runs, configurations, strict=True):
                    await group.start(run_and_record, flow_run, configuration)
                if cancel_once_running:
                    await cls.wait_until_running(client=client, flow_runs=flow_runs)
                    group.cancel_scope.cancel()
        except BaseExceptionGroup as raised:
            outcome.errors.extend(raised.exceptions)
        outcome.group_was_cancelled = group.cancel_scope.cancel_called
        return outcome

    @classmethod
    async def wait_until_running(cls, client: PrefectClient, flow_runs: list[FlowRun]) -> None:
        async with asyncio.timeout(RUNNING_TIMEOUT_SECONDS):
            while True:
                states = {await cls.state_type(client=client, flow_run_id=flow_run.id) for flow_run in flow_runs}
                if states == {StateType.RUNNING}:
                    return
                await asyncio.sleep(STATE_POLL_SECONDS)

    @classmethod
    async def state_type(cls, client: PrefectClient, flow_run_id: UUID) -> StateType | None:
        return (await client.read_flow_run(flow_run_id=flow_run_id)).state_type

    async def test_run_that_loses_its_concurrency_lease_ends_alone(
        self, prefect_client: PrefectClient, prefect_worker: InfrahubWorkerAsync, hold_flow_deployments: dict[str, UUID]
    ) -> None:
        """The run whose lease the server dropped crashes, and the worker's other run completes."""
        other_run = await self.claim_run(
            client=prefect_client, deployment_id=hold_flow_deployments[HOLD_FLOW.name], seconds=SHORT_HOLD_SECONDS
        )
        leased_run = await self.claim_run(
            client=prefect_client,
            deployment_id=hold_flow_deployments[HOLD_FLOW_LOSING_ITS_LEASE.name],
            seconds=LONG_HOLD_SECONDS,
        )
        assert leased_run.state
        assert leased_run.state.state_details.deployment_concurrency_lease_id is not None

        outcome = await self.run_together(
            worker=prefect_worker, client=prefect_client, flow_runs=[other_run, leased_run]
        )

        assert await self.state_type(client=prefect_client, flow_run_id=leased_run.id) == StateType.CRASHED
        assert await self.state_type(client=prefect_client, flow_run_id=other_run.id) == StateType.COMPLETED
        assert [result for result in outcome.results if result.identifier == str(other_run.id)] == [
            InfrahubWorkerAsyncResult(status_code=0, identifier=str(other_run.id))
        ]
        assert outcome.group_was_cancelled is False
        assert outcome.errors == []

    async def test_run_that_suspends_itself_ends_alone(
        self,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
        hold_flow_deployments: dict[str, UUID],
        suspending_flow_deployment: UUID,
    ) -> None:
        """The run that suspends itself leaves the worker as paused, and the worker's other run completes."""
        other_run = await self.claim_run(
            client=prefect_client, deployment_id=hold_flow_deployments[HOLD_FLOW.name], seconds=SHORT_HOLD_SECONDS
        )
        suspended_run = await self.claim_run(client=prefect_client, deployment_id=suspending_flow_deployment)

        outcome = await self.run_together(
            worker=prefect_worker, client=prefect_client, flow_runs=[other_run, suspended_run]
        )

        assert await self.state_type(client=prefect_client, flow_run_id=suspended_run.id) == StateType.PAUSED
        assert await self.state_type(client=prefect_client, flow_run_id=other_run.id) == StateType.COMPLETED
        assert sorted(outcome.results, key=lambda result: result.identifier) == sorted(
            [
                InfrahubWorkerAsyncResult(status_code=0, identifier=str(other_run.id)),
                InfrahubWorkerAsyncResult(status_code=0, identifier=str(suspended_run.id)),
            ],
            key=lambda result: result.identifier,
        )
        assert outcome.group_was_cancelled is False
        assert outcome.errors == []

    async def test_worker_shutdown_ends_every_run(
        self, prefect_client: PrefectClient, prefect_worker: InfrahubWorkerAsync, hold_flow_deployments: dict[str, UUID]
    ) -> None:
        """When the worker cancels its group of runs, no run is reported as finished and each one is crashed."""
        first_run = await self.claim_run(
            client=prefect_client, deployment_id=hold_flow_deployments[HOLD_FLOW.name], seconds=LONG_HOLD_SECONDS
        )
        second_run = await self.claim_run(
            client=prefect_client, deployment_id=hold_flow_deployments[HOLD_FLOW.name], seconds=LONG_HOLD_SECONDS
        )

        outcome = await self.run_together(
            worker=prefect_worker, client=prefect_client, flow_runs=[first_run, second_run], cancel_once_running=True
        )

        assert outcome.results == []
        assert outcome.errors == []
        assert await self.state_type(client=prefect_client, flow_run_id=first_run.id) == StateType.CRASHED
        assert await self.state_type(client=prefect_client, flow_run_id=second_run.id) == StateType.CRASHED
