import asyncio
from contextlib import suppress

import pytest
from prefect.client.orchestration import PrefectClient
from prefect.client.schemas.objects import StateType, WorkPool
from prefect.client.schemas.schedules import CronSchedule

from infrahub.services.adapters.workflow.worker import WorkflowWorkerExecution
from infrahub.tasks.dummy import DUMMY_FLOW, DummyInput
from infrahub.tls.registry import TlsContextRegistry
from infrahub.workers.infrahub_async import InfrahubWorkerAsync
from infrahub.workflows.catalogue import CLEAN_UP_DEADLOCKS, INFRAHUB_WORKER_POOL
from infrahub.workflows.constants import WorkflowPriority
from infrahub.workflows.initialization import setup_work_queues
from tests.helpers.test_worker import TestWorkerInfrahubAsync
from tests.integration.services.adapters.workflow.fixture_flows import (
    PRIORITY_CHILD,
    PRIORITY_FIXTURE_WORKFLOWS,
    PRIORITY_GRANDCHILD,
    PRIORITY_LEAF_HIGH_DEFAULT,
    PRIORITY_PARENT,
    PRIORITY_PARENT_BLOCKING,
    PRIORITY_PARENT_HIGH_DEFAULT_CHILD,
    PRIORITY_PARENT_OVERRIDING,
)
from tests.integration.services.adapters.workflow.helpers import (
    assert_linked_as_subflow,
    build_context,
    deployment_run_ids,
    dispatched_run,
    wait_for_dispatched_run,
)


class TestWorkflowPriority(TestWorkerInfrahubAsync):
    @pytest.fixture(scope="class")
    async def priority_work_queues(self, work_pool: WorkPool, prefect_client: PrefectClient) -> None:
        await setup_work_queues(client=prefect_client)

    @pytest.fixture(scope="class")
    async def priority_deployments(self, priority_work_queues: None, prefect_client: PrefectClient) -> None:
        for workflow in [DUMMY_FLOW, CLEAN_UP_DEADLOCKS, *PRIORITY_FIXTURE_WORKFLOWS]:
            await workflow.save(client=prefect_client, work_pool=INFRAHUB_WORKER_POOL)

    async def test_setup_creates_priority_queues_with_converged_precedence(
        self,
        priority_work_queues: None,
        prefect_client: PrefectClient,
        work_pool: WorkPool,
    ) -> None:
        queues = await prefect_client.read_work_queues(work_pool_name=work_pool.name)
        precedences = {queue.name: queue.priority for queue in queues}

        assert precedences["high"] == 1
        assert precedences["medium"] == 2
        assert precedences["low"] == 3
        # The server assigns the built-in default queue a precedence as a side effect of
        # inserting the three pinned queues; only its relative position is guaranteed.
        assert precedences["default"] > precedences["low"]

    @pytest.mark.parametrize("priority", [pytest.param(priority, id=priority.value) for priority in WorkflowPriority])
    async def test_dispatch_with_explicit_priority_lands_in_matching_queue(
        self,
        priority: WorkflowPriority,
        priority_deployments: None,
        prefect_client: PrefectClient,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())

        workflow_info = await service.submit_workflow(
            workflow=DUMMY_FLOW,
            parameters={"data": DummyInput(firstname="John", lastname="Doe")},
            priority=priority,
        )

        flow_run = await prefect_client.read_flow_run(flow_run_id=workflow_info.id)
        assert flow_run.work_queue_name == priority.queue_name

    async def test_dispatch_without_priority_lands_in_medium_queue(
        self,
        priority_deployments: None,
        prefect_client: PrefectClient,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())

        workflow_info = await service.submit_workflow(
            workflow=DUMMY_FLOW,
            parameters={"data": DummyInput(firstname="John", lastname="Doe")},
        )

        flow_run = await prefect_client.read_flow_run(flow_run_id=workflow_info.id)
        assert flow_run.work_queue_name == WorkflowPriority.MEDIUM.queue_name

    async def test_cron_deployment_attached_to_tier_queue_with_schedule_intact(
        self,
        priority_deployments: None,
        prefect_client: PrefectClient,
    ) -> None:
        deployment = await prefect_client.read_deployment_by_name(name=CLEAN_UP_DEADLOCKS.full_name)

        assert deployment.work_queue_name == CLEAN_UP_DEADLOCKS.default_priority.queue_name
        assert len(deployment.schedules) == 1
        schedule = deployment.schedules[0].schedule
        assert isinstance(schedule, CronSchedule)
        assert schedule.cron == CLEAN_UP_DEADLOCKS.cron

    async def test_root_priority_inherited_by_context_only_descendants(
        self,
        priority_deployments: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        child_seen = await deployment_run_ids(client=prefect_client, workflow=PRIORITY_CHILD)
        grandchild_seen = await deployment_run_ids(client=prefect_client, workflow=PRIORITY_GRANDCHILD)

        workflow_info = await service.submit_workflow(
            workflow=PRIORITY_PARENT, context=build_context(), priority=WorkflowPriority.HIGH
        )
        parent_run = await prefect_client.read_flow_run(flow_run_id=workflow_info.id)
        assert parent_run.work_queue_name == WorkflowPriority.HIGH.queue_name

        await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=parent_run)
        child_run = await dispatched_run(client=prefect_client, workflow=PRIORITY_CHILD, seen_ids=child_seen)
        assert child_run.work_queue_name == WorkflowPriority.HIGH.queue_name
        await assert_linked_as_subflow(client=prefect_client, child_run=child_run, parent_run=parent_run)

        await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=child_run)
        grandchild_run = await dispatched_run(
            client=prefect_client, workflow=PRIORITY_GRANDCHILD, seen_ids=grandchild_seen
        )
        assert grandchild_run.work_queue_name == WorkflowPriority.HIGH.queue_name

    async def test_low_root_keeps_high_default_child_at_low(
        self,
        priority_deployments: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        leaf_seen = await deployment_run_ids(client=prefect_client, workflow=PRIORITY_LEAF_HIGH_DEFAULT)

        workflow_info = await service.submit_workflow(
            workflow=PRIORITY_PARENT_HIGH_DEFAULT_CHILD, context=build_context(), priority=WorkflowPriority.LOW
        )
        parent_run = await prefect_client.read_flow_run(flow_run_id=workflow_info.id)
        assert parent_run.work_queue_name == WorkflowPriority.LOW.queue_name

        await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=parent_run)
        leaf_run = await dispatched_run(client=prefect_client, workflow=PRIORITY_LEAF_HIGH_DEFAULT, seen_ids=leaf_seen)
        assert leaf_run.work_queue_name == WorkflowPriority.LOW.queue_name

    async def test_explicit_override_mid_tree_reroots_its_subtree(
        self,
        priority_deployments: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        child_seen = await deployment_run_ids(client=prefect_client, workflow=PRIORITY_CHILD)
        grandchild_seen = await deployment_run_ids(client=prefect_client, workflow=PRIORITY_GRANDCHILD)

        workflow_info = await service.submit_workflow(
            workflow=PRIORITY_PARENT_OVERRIDING, context=build_context(), priority=WorkflowPriority.HIGH
        )
        parent_run = await prefect_client.read_flow_run(flow_run_id=workflow_info.id)
        assert parent_run.work_queue_name == WorkflowPriority.HIGH.queue_name

        await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=parent_run)
        child_run = await dispatched_run(client=prefect_client, workflow=PRIORITY_CHILD, seen_ids=child_seen)
        assert child_run.work_queue_name == WorkflowPriority.LOW.queue_name

        await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=child_run)
        grandchild_run = await dispatched_run(
            client=prefect_client, workflow=PRIORITY_GRANDCHILD, seen_ids=grandchild_seen
        )
        assert grandchild_run.work_queue_name == WorkflowPriority.LOW.queue_name

    async def test_dispatch_tree_without_priority_lands_in_medium(
        self,
        priority_deployments: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        child_seen = await deployment_run_ids(client=prefect_client, workflow=PRIORITY_CHILD)

        workflow_info = await service.submit_workflow(workflow=PRIORITY_PARENT, context=build_context())
        parent_run = await prefect_client.read_flow_run(flow_run_id=workflow_info.id)
        assert parent_run.work_queue_name == WorkflowPriority.MEDIUM.queue_name

        await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=parent_run)
        child_run = await dispatched_run(client=prefect_client, workflow=PRIORITY_CHILD, seen_ids=child_seen)
        assert child_run.work_queue_name == WorkflowPriority.MEDIUM.queue_name

    async def test_default_priority_tree_keeps_high_default_leaf_in_medium(
        self,
        priority_deployments: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        leaf_seen = await deployment_run_ids(client=prefect_client, workflow=PRIORITY_LEAF_HIGH_DEFAULT)

        workflow_info = await service.submit_workflow(
            workflow=PRIORITY_PARENT_HIGH_DEFAULT_CHILD, context=build_context()
        )
        parent_run = await prefect_client.read_flow_run(flow_run_id=workflow_info.id)
        assert parent_run.work_queue_name == WorkflowPriority.MEDIUM.queue_name

        await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=parent_run)
        leaf_run = await dispatched_run(client=prefect_client, workflow=PRIORITY_LEAF_HIGH_DEFAULT, seen_ids=leaf_seen)
        assert leaf_run.work_queue_name == WorkflowPriority.MEDIUM.queue_name

    async def test_blocking_dispatch_child_inherits_root_priority(
        self,
        priority_deployments: None,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        child_seen = await deployment_run_ids(client=prefect_client, workflow=PRIORITY_GRANDCHILD)

        workflow_info = await service.submit_workflow(
            workflow=PRIORITY_PARENT_BLOCKING, context=build_context(), priority=WorkflowPriority.HIGH
        )
        parent_run = await prefect_client.read_flow_run(flow_run_id=workflow_info.id)
        assert parent_run.work_queue_name == WorkflowPriority.HIGH.queue_name

        # The parent blocks on its child's result, so it runs in a background task
        # while the test drives the child run through the worker.
        parent_task = asyncio.create_task(
            self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=parent_run)
        )
        try:
            child_run = await wait_for_dispatched_run(
                client=prefect_client, workflow=PRIORITY_GRANDCHILD, seen_ids=child_seen
            )
            assert child_run.work_queue_name == WorkflowPriority.HIGH.queue_name
            await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=child_run)
            await parent_task
        finally:
            if not parent_task.done():
                parent_task.cancel()
                with suppress(asyncio.CancelledError):
                    await parent_task

        parent_after = await prefect_client.read_flow_run(flow_run_id=parent_run.id)
        assert parent_after.state is not None
        assert parent_after.state.type == StateType.COMPLETED
        await assert_linked_as_subflow(client=prefect_client, child_run=child_run, parent_run=parent_run)
