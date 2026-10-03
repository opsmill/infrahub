import logging
import re
from dataclasses import dataclass
from urllib.parse import urlparse
from uuid import UUID

import pytest
from httpx import codes
from prefect.client.orchestration import PrefectClient
from prefect.client.schemas.objects import WorkPool
from prefect.exceptions import ObjectNotFound

from infrahub.services.adapters.workflow.worker import WorkflowWorkerExecution
from infrahub.tasks.dummy import DUMMY_FLOW, DummyInput
from infrahub.tls.registry import TlsContextRegistry
from infrahub.workflows.catalogue import INFRAHUB_WORKER_POOL
from infrahub.workflows.constants import WorkflowPriority
from infrahub.workflows.initialization import setup_work_queues
from infrahub.workflows.models import WorkflowDefinition
from tests.helpers.test_worker import TestWorkerInfrahubAsync

HTTP_REQUEST_LOG = re.compile(r'^HTTP Request: (?P<method>\w+) (?P<url>\S+) "HTTP/[\d.]+ (?P<status>\d+)')
# The Prefect client sends a request again after one of these answers, which the task manager gives when its
# SQLite database is busy.
CLIENT_RESENT_STATUSES = frozenset(
    {codes.REQUEST_TIMEOUT, codes.TOO_MANY_REQUESTS, codes.BAD_GATEWAY, codes.SERVICE_UNAVAILABLE}
)

UNKNOWN_WORKFLOW = WorkflowDefinition(
    name="dispatch_fixture_unknown",
    module=DUMMY_FLOW.module,
    function=DUMMY_FLOW.function,
)


@dataclass(frozen=True)
class DeploymentRequest:
    method: str
    path: str
    status: int


def dispatch_requests(caplog: pytest.LogCaptureFixture) -> list[DeploymentRequest]:
    """Return the deployment lookups and flow run creations sent to the task manager, in order.

    An attempt that the Prefect client sends again is left out, so that each request appears once.
    """
    requests = []
    for record in caplog.records:
        match = HTTP_REQUEST_LOG.match(record.getMessage()) if record.name == "httpx" else None
        if match is None or int(match["status"]) in CLIENT_RESENT_STATUSES:
            continue
        path = urlparse(match["url"]).path.removeprefix("/api")
        if path.startswith("/deployments/name/") or path.endswith("/create_flow_run"):
            requests.append(DeploymentRequest(method=match["method"], path=path, status=int(match["status"])))
    return requests


def lookup(workflow: WorkflowDefinition) -> DeploymentRequest:
    return DeploymentRequest(method="GET", path=f"/deployments/name/{workflow.full_name}", status=200)


def create(deployment_id: UUID, status: int = 201) -> DeploymentRequest:
    return DeploymentRequest(method="POST", path=f"/deployments/{deployment_id}/create_flow_run", status=status)


class TestWorkflowDispatch(TestWorkerInfrahubAsync):
    @pytest.fixture(scope="class")
    async def dispatch_deployments(self, work_pool: WorkPool, prefect_client: PrefectClient) -> None:
        await setup_work_queues(client=prefect_client)
        await DUMMY_FLOW.save(client=prefect_client, work_pool=INFRAHUB_WORKER_POOL)

    @pytest.fixture
    def http_requests(self, caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
        caplog.set_level(logging.INFO, logger="httpx")
        return caplog

    @classmethod
    async def submit_dummy(
        cls,
        service: WorkflowWorkerExecution,
        workflow: WorkflowDefinition = DUMMY_FLOW,
        priority: WorkflowPriority | None = None,
    ) -> UUID:
        workflow_info = await service.submit_workflow(
            workflow=workflow, parameters={"data": DummyInput(firstname="John", lastname="Doe")}, priority=priority
        )
        return workflow_info.id

    async def test_repeated_dispatches_look_up_the_deployment_once(
        self,
        dispatch_deployments: None,
        prefect_client: PrefectClient,
        http_requests: pytest.LogCaptureFixture,
    ) -> None:
        deployment = await prefect_client.read_deployment_by_name(name=DUMMY_FLOW.full_name)
        http_requests.clear()
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())

        high_run_id = await self.submit_dummy(service=service, priority=WorkflowPriority.HIGH)
        low_run_id = await self.submit_dummy(service=service, priority=WorkflowPriority.LOW)

        assert dispatch_requests(caplog=http_requests) == [
            lookup(workflow=DUMMY_FLOW),
            create(deployment_id=deployment.id),
            create(deployment_id=deployment.id),
        ]
        high_run = await prefect_client.read_flow_run(flow_run_id=high_run_id)
        low_run = await prefect_client.read_flow_run(flow_run_id=low_run_id)
        assert [(run.deployment_id, run.work_queue_name, run.parent_task_run_id) for run in (high_run, low_run)] == [
            (deployment.id, WorkflowPriority.HIGH.queue_name, None),
            (deployment.id, WorkflowPriority.LOW.queue_name, None),
        ]

    async def test_deployment_saved_again_keeps_the_looked_up_id(
        self,
        dispatch_deployments: None,
        prefect_client: PrefectClient,
        http_requests: pytest.LogCaptureFixture,
    ) -> None:
        deployment = await prefect_client.read_deployment_by_name(name=DUMMY_FLOW.full_name)
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        http_requests.clear()

        await self.submit_dummy(service=service, priority=WorkflowPriority.MEDIUM)
        saved_id = await DUMMY_FLOW.save(client=prefect_client, work_pool=INFRAHUB_WORKER_POOL)
        run_id = await self.submit_dummy(service=service, priority=WorkflowPriority.MEDIUM)

        assert saved_id == deployment.id
        assert dispatch_requests(caplog=http_requests) == [
            lookup(workflow=DUMMY_FLOW),
            create(deployment_id=deployment.id),
            create(deployment_id=deployment.id),
        ]
        run = await prefect_client.read_flow_run(flow_run_id=run_id)
        assert run.deployment_id == deployment.id

    async def test_dispatch_to_recreated_deployment_looks_it_up_again(
        self,
        dispatch_deployments: None,
        prefect_client: PrefectClient,
        http_requests: pytest.LogCaptureFixture,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        await self.submit_dummy(service=service, priority=WorkflowPriority.MEDIUM)
        deleted = await prefect_client.read_deployment_by_name(name=DUMMY_FLOW.full_name)
        await prefect_client.delete_deployment(deployment_id=deleted.id)
        recreated_id = await DUMMY_FLOW.save(client=prefect_client, work_pool=INFRAHUB_WORKER_POOL)
        assert recreated_id != deleted.id
        http_requests.clear()

        run_id = await self.submit_dummy(service=service, priority=WorkflowPriority.HIGH)

        assert dispatch_requests(caplog=http_requests) == [
            create(deployment_id=deleted.id, status=404),
            lookup(workflow=DUMMY_FLOW),
            create(deployment_id=recreated_id),
        ]
        run = await prefect_client.read_flow_run(flow_run_id=run_id)
        assert (run.deployment_id, run.work_queue_name) == (recreated_id, WorkflowPriority.HIGH.queue_name)

    async def test_dispatch_of_missing_deployment_creates_no_run(
        self,
        dispatch_deployments: None,
        prefect_client: PrefectClient,
    ) -> None:
        service = WorkflowWorkerExecution(tls_registry=TlsContextRegistry())
        runs_before = await prefect_client.count_flow_runs()

        with pytest.raises(ObjectNotFound):
            await self.submit_dummy(service=service, workflow=UNKNOWN_WORKFLOW)

        assert await prefect_client.count_flow_runs() == runs_before
