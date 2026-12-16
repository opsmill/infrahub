import asyncio
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from types import FrameType

import pytest
from infrahub_sdk import InfrahubClient
from prefect.client.orchestration import PrefectClient
from prefect.client.schemas import StateType
from prefect.client.schemas.objects import FlowRun, WorkPool
from prefect.deployments import run_deployment
from prefect.deployments.flow_runs import arun_deployment
from pydantic import ValidationError

from infrahub import __version__ as infrahub_version
from infrahub.core.branch import Branch
from infrahub.database import InfrahubDatabase
from infrahub.tasks.dummy import DUMMY_FLOW, DUMMY_FLOW_BROKEN, DummyInput, DummyOutput
from infrahub.workers.infrahub_async import (
    WORKER_DEFAULT_RESULT_STORAGE_BLOCK,
    WORKER_QUERY_SECONDS,
    InfrahubWorkerAsync,
)
from tests.helpers.test_worker import TestWorkerInfrahubAsync

# The entry points of a suspension observer in Prefect 3.9; the engine's own checks of the suspension request do not count.
SUSPENSION_OBSERVER_ENTRY_POINTS = {
    ("prefect._flow_run_suspension", "_start_flow_run_suspension_observer"),
    ("prefect._flow_run_suspension", "observe_flow_run_suspension"),
    ("prefect._flow_run_suspension", "observe_flow_run_suspension_async"),
    ("prefect._internal.observers", "FlowRunSuspendingObserver.__init__"),
}


@contextmanager
def record_suspension_observer_calls() -> Iterator[list[str]]:
    """Record every call, in any thread, to an entry point of a suspension observer while the context is open."""
    calls: list[str] = []

    def profile(frame: FrameType, event: str, arg: object) -> None:
        location = (frame.f_globals.get("__name__"), frame.f_code.co_qualname)
        if event == "call" and location in SUSPENSION_OBSERVER_ENTRY_POINTS:
            calls.append(".".join(str(part) for part in location))

    previous = threading.getprofile()
    threading.setprofile_all_threads(profile)
    try:
        yield calls
    finally:
        threading.setprofile_all_threads(previous)


class TestWorker(TestWorkerInfrahubAsync):
    async def test_flow_configuration(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
        dummy_flows_deployment: None,
        client: InfrahubClient,
    ) -> None:
        # Schedule the execution of the deployment from the server
        flow: FlowRun = await run_deployment(
            name=DUMMY_FLOW.full_name, parameters={"data": DummyInput(firstname="John", lastname="Doe")}, timeout=0
        )  # type: ignore[return-value, misc]

        # Prepare the execution of the flow, pull the information about the deployment
        assert flow.deployment_id
        deployment = await prefect_client.read_deployment(deployment_id=flow.deployment_id)
        flow_config = await prefect_worker.job_configuration.resolve_for_flow_run(
            flow,
            client=prefect_client,
            work_pool=prefect_worker.work_pool,
            worker_name=prefect_worker.name,
            deployment=deployment,
        )

        assert "PREFECT_WORKER_QUERY_SECONDS" in flow_config.env
        assert flow_config.env.get("PREFECT_WORKER_QUERY_SECONDS") == WORKER_QUERY_SECONDS

        assert "PREFECT_DEFAULT_RESULT_STORAGE_BLOCK" in flow_config.env
        assert flow_config.env.get("PREFECT_DEFAULT_RESULT_STORAGE_BLOCK") == WORKER_DEFAULT_RESULT_STORAGE_BLOCK

        assert "infrahub.app/version" in flow_config.labels
        assert flow_config.labels.get("infrahub.app/version") == infrahub_version

        # delete the flow
        await prefect_client.delete_flow_run(flow_run_id=flow.id)

    async def test_successfull_flow(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
        dummy_flows_deployment: None,
        client: InfrahubClient,
    ) -> None:
        # Schedule the execution of the deployment from the server
        flow: FlowRun = await run_deployment(
            name=DUMMY_FLOW.full_name, parameters={"data": DummyInput(firstname="John", lastname="Doe")}, timeout=0
        )  # type: ignore[return-value, misc]

        result_worker = await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=flow)
        assert result_worker.status_code == 0

        # Check the status of the flow in Prefect after the run
        flow_after = await prefect_client.read_flow_run(flow_run_id=flow.id)
        assert flow_after.state
        assert flow_after.state.type == StateType.COMPLETED

        result = await flow_after.state.result(raise_on_failure=True)
        assert isinstance(result, DummyOutput)
        assert result.full_name == "John, Doe"

    async def test_broken_flow(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
        dummy_flows_deployment: None,
        client: InfrahubClient,
    ) -> None:
        # Schedule the execution of the deployment from the server
        flow: FlowRun = await run_deployment(
            name=DUMMY_FLOW_BROKEN.full_name,
            parameters={"data": DummyInput(firstname="John", lastname="Doe")},
            timeout=0,
        )  # type: ignore[return-value, misc]

        result_worker = await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=flow)
        assert result_worker.status_code == 0

        # Check the status of the flow in Prefect after the run
        flow_after = await prefect_client.read_flow_run(flow_run_id=flow.id)
        assert flow_after.state
        assert flow_after.state.type == StateType.FAILED

        with pytest.raises(ValidationError) as exc:
            await flow_after.state.result(raise_on_failure=True)

        assert "validation error for DummyOutput" in str(exc.value)

    async def test_flow_run_starts_no_suspension_observer(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        prefect_client: PrefectClient,
        prefect_worker: InfrahubWorkerAsync,
        dummy_flows_deployment: None,
        client: InfrahubClient,
    ) -> None:
        flow = await arun_deployment(
            name=DUMMY_FLOW.full_name, parameters={"data": DummyInput(firstname="John", lastname="Doe")}, timeout=0
        )
        assert flow.deployment_id

        with record_suspension_observer_calls() as calls:
            result_worker = await self.worker_run_flow(worker=prefect_worker, client=prefect_client, flow=flow)

        assert result_worker.status_code == 0
        flow_after = await prefect_client.read_flow_run(flow_run_id=flow.id)
        assert flow_after.state
        assert flow_after.state.type == StateType.COMPLETED
        assert calls == []

    async def test_polling_client_uses_the_prefect_client_defaults(self, prefect_worker: InfrahubWorkerAsync) -> None:
        http_client = prefect_worker.client._client

        assert http_client.headers["accept-encoding"] == "identity"
        assert http_client.enable_csrf_support is False

    async def _run_git_command(self, *args: str) -> str | None:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        return stdout.decode().strip() if proc.returncode == 0 else None

    async def test_worker_has_set_git_user_config(
        self, client: InfrahubClient, work_pool: WorkPool, git_global_config_env_setting: None
    ) -> None:
        worker = InfrahubWorkerAsync(work_pool_name=work_pool.name)
        await worker.setup(client=client, metric_port=0)
        user_name = await self._run_git_command("config", "--global", "--get", "user.name")
        assert user_name == "Infrahub"

        user_email = await self._run_git_command("config", "--global", "--get", "user.email")
        assert user_email == "infrahub@opsmill.com"
