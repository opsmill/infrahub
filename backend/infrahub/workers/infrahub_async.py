import contextlib
import logging
import os
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any, Self
from uuid import UUID

import httpx
import typer
from anyio.abc import TaskStatus
from infrahub_sdk import Config, InfrahubClient
from infrahub_sdk.exceptions import Error as SdkError
from prefect import Flow
from prefect import settings as prefect_settings
from prefect.client.schemas.objects import Flow as FlowSchema
from prefect.client.schemas.objects import FlowRun
from prefect.client.schemas.responses import DeploymentResponse, WorkerFlowRunResponse
from prefect.context import AsyncClientContext
from prefect.flow_engine import run_flow_async
from prefect.logging.handlers import APILogHandler
from prefect.workers.base import BaseJobConfiguration, BaseVariables, BaseWorker, BaseWorkerResult
from prefect_redis import RedisDatabase
from prometheus_client import start_http_server

from infrahub import __version__ as infrahub_version
from infrahub import config
from infrahub.components import ComponentType
from infrahub.core import registry
from infrahub.core.initialization import initialization
from infrahub.database.graph import validate_graph_version
from infrahub.dependencies.registry import build_component_registry
from infrahub.exceptions import InitializationError
from infrahub.execution_priority import bind_execution_priority
from infrahub.git import initialize_repositories_directory
from infrahub.git.global_config import apply_git_tls_config, set_git_global_setting
from infrahub.lock import initialize_lock
from infrahub.message_bus.types import KVTTL
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.priority import priority_of_work_queue
from infrahub.trace import configure_trace
from infrahub.worker import WORKER_IDENTITY
from infrahub.workers.dependencies import (
    get_cache,
    get_component,
    get_database,
    get_http,
    get_log_forwarding_service,
    get_message_bus,
    get_tls_registry,
    get_workflow,
    set_component_type,
)
from infrahub.workers.metrics import observe_start_delay, track_flow_run
from infrahub.workers.read_cache import ModelReadCache
from infrahub.workers.reservations import CacheFlowRunReservations
from infrahub.workers.submission import SUBMISSION_WINDOW_CAPACITY, SubmissionWindow, scheduled_flow_runs_per_poll
from infrahub.workers.suspension import skip_flow_run_suspension_observer
from infrahub.workers.utils import get_parameter_name, load_flow_function, with_opt_in_result_persistence
from infrahub.workflows.models import TASK_RESULT_STORAGE_NAME

WORKER_QUERY_SECONDS = "2"
WORKER_DEFAULT_RESULT_STORAGE_BLOCK = f"{RedisDatabase.get_block_type_slug()}/{TASK_RESULT_STORAGE_NAME}"
DEFAULT_TASK_LOGGERS = ["infrahub.tasks"]
# FastAPI traces the health-check server that Prefect runs in the worker process, and those spans describe no work.
PREFECT_WORKER_HEALTHCHECK_PATH = "/health"


def inject_service_parameter(func: Flow, parameters: dict[str, Any], service: InfrahubServices) -> None:
    """Inject the worker's service into ``parameters`` if the flow declares one.

    The service holds this worker's connections (database, cache, ...), so it never travels in the
    server payload. This mutates ``parameters``.

    Raises:
        ValueError: When ``parameters`` already contains an ``InfrahubServices`` instance.

    """
    if service_parameter_name := get_parameter_name(func=func, types=[InfrahubServices.__name__, InfrahubServices]):
        if any(isinstance(param_value, InfrahubServices) for param_value in parameters.values()):
            raise ValueError(f"{func.name} parameters contains an InfrahubServices object while it should be injected")
        parameters[service_parameter_name] = service


def build_worker_client_config(log: Any | None = None) -> Config:
    """Build the SDK configuration the worker uses for its own client to the Infrahub API.

    The client reaches the API like every other outbound component, so it uses the HTTP TLS settings
    instead of the trust store the SDK would pick on its own.

    Raises:
        InitializationError: When `internal_address` has not been configured.

    """
    client_config = Config(address=config.SETTINGS.main.infrahub_address, retry_on_failure=True, log=log)
    client_config.set_ssl_context(
        context=get_tls_registry().get(
            insecure=config.SETTINGS.http.tls_insecure, ca_bundle=config.SETTINGS.http.tls_ca_bundle
        )
    )
    return client_config


class InfrahubWorkerAsyncConfiguration(BaseJobConfiguration):
    env: dict[str, str | None] = {
        "PREFECT_WORKER_QUERY_SECONDS": WORKER_QUERY_SECONDS,
        "PREFECT_DEFAULT_RESULT_STORAGE_BLOCK": WORKER_DEFAULT_RESULT_STORAGE_BLOCK,
    }
    labels: dict[str, str] = {
        "infrahub.app/version": infrahub_version,
    }


class InfrahubWorkerAsyncTemplateVariables(BaseVariables):
    pass


class InfrahubWorkerAsyncResult(BaseWorkerResult):
    """Result returned by the InfrahubWorker."""


class InfrahubWorkerAsync(BaseWorker):
    type: str = "infrahubasync"
    job_configuration = InfrahubWorkerAsyncConfiguration
    job_configuration_variables = InfrahubWorkerAsyncTemplateVariables
    _documentation_url = "https://example.com/docs"
    _logo_url = "https://example.com/logo"
    _description = "Infrahub worker designed to run the flow in the main async loop."
    service: InfrahubServices  # keep a reference to `service` so we can inject it within flows parameters.
    component_type = ComponentType.GIT_AGENT
    _submission_window: SubmissionWindow
    _startup_completed: bool = False
    _poll_limit: int | None = None

    async def setup(
        self,
        client: InfrahubClient | None = None,
        metric_port: int | None = None,
        **kwargs: Any,
    ) -> None:
        logging.getLogger("websockets").setLevel(logging.ERROR)
        logging.getLogger("httpx").setLevel(logging.ERROR)
        logging.getLogger("httpcore").setLevel(logging.ERROR)
        logging.getLogger("neo4j").setLevel(logging.ERROR)
        logging.getLogger("aio_pika").setLevel(logging.ERROR)
        logging.getLogger("aiormq").setLevel(logging.ERROR)
        logging.getLogger("git").setLevel(logging.ERROR)
        # Prevent git from interactively prompting the user for passwords if the credentials provided
        # by the credential helper is failing.
        os.environ["GIT_TERMINAL_PROMPT"] = "0"

        if not config.SETTINGS.settings:
            config_file = os.environ.get("INFRAHUB_CONFIG", "infrahub.toml")
            config.load_and_exit(config_file_name=config_file)

        self._init_logger()

        # Initialize trace
        if config.SETTINGS.trace.enable:
            configure_trace(
                service="infrahub-task-worker",
                version=infrahub_version,
                exporter_type=config.SETTINGS.trace.exporter_type,
                sample_ratio=config.SETTINGS.trace.sample_ratio,
                exporter_endpoint=config.SETTINGS.trace.exporter_endpoint,
                exporter_protocol=config.SETTINGS.trace.exporter_protocol,
                insecure=config.SETTINGS.trace.insecure,
                tls_insecure=config.SETTINGS.trace.tls_insecure,
                tls_ca_bundle=config.SETTINGS.trace.tls_ca_bundle,
                excluded_server_paths=frozenset({PREFECT_WORKER_HEALTHCHECK_PATH}),
            )

        # Start metric endpoint
        if metric_port is None or metric_port != 0:
            metric_port = metric_port or int(os.environ.get("INFRAHUB_METRICS_PORT", "8000"))
            self._logger.info(f"Starting metric endpoint on port {metric_port}")
            start_http_server(metric_port)

        # Entered before the base setup so that the polling client it creates also skips the CSRF token request,
        # which the task manager refuses since it runs without CSRF protection.
        self._exit_stack.enter_context(
            prefect_settings.temporary_settings(
                updates={
                    prefect_settings.PREFECT_WORKER_QUERY_SECONDS: config.SETTINGS.workflow.worker_polling_interval,
                    prefect_settings.PREFECT_DEFAULT_RESULT_STORAGE_BLOCK: WORKER_DEFAULT_RESULT_STORAGE_BLOCK,
                },
                set_defaults={prefect_settings.PREFECT_CLIENT_CSRF_SUPPORT_ENABLED: False},
            )
        )
        await super().setup(**kwargs)
        self._cache_definition_reads()
        self._poll_limit = scheduled_flow_runs_per_poll(
            polling_interval_seconds=config.SETTINGS.workflow.worker_polling_interval
        )

        set_component_type(component_type=self.component_type)
        await self.set_git_global_config()
        await self._init_services(client=client)
        self._submission_window = SubmissionWindow(
            capacity=SUBMISSION_WINDOW_CAPACITY,
            reservations=CacheFlowRunReservations(cache=self.service.cache, owner=WORKER_IDENTITY, ttl=KVTTL.FIFTEEN),
        )

        if not registry.schema_has_been_initialized():
            initialize_lock(service=self.service)

            async with self.service.database.start_session() as db:
                await initialization(db=db)

            await self.service.component.refresh_schema_hash()

        async with self.service.database.start_session() as dbs:
            await validate_graph_version(db=dbs)

        initialize_repositories_directory()
        build_component_registry()
        await self.service.scheduler.start_schedule()
        self._logger.info("Worker initialization completed .. ")

    async def __aenter__(self) -> Self:
        worker = await super().__aenter__()
        self._startup_completed = True
        return worker

    def is_worker_still_polling(self, query_interval_seconds: float) -> bool:
        """Report the worker unhealthy until its startup has completed.

        Prefect 3.8.8 and later serve the health check of `prefect worker start --with-healthcheck` from the start of
        the process, so a readiness check on it would otherwise pass for a worker that then fails its startup.
        """
        return self._startup_completed and super().is_worker_still_polling(
            query_interval_seconds=query_interval_seconds
        )

    async def run(
        self,
        flow_run: FlowRun,
        configuration: BaseJobConfiguration,
        task_status: TaskStatus[Any] | None = None,
    ) -> BaseWorkerResult:
        flow_run_logger = self.get_flow_run_logger(flow_run)

        entrypoint: str = configuration._related_objects["deployment"].entrypoint

        file_path, flow_name = entrypoint.split(":")
        module_path = file_path.removeprefix("backend/").removesuffix(".py").replace("/", ".")
        flow_func = with_opt_in_result_persistence(load_flow_function(module_path=module_path, flow_name=flow_name))
        inject_service_parameter(func=flow_func, parameters=flow_run.parameters, service=self.service)
        flow_run_logger.debug("Validating parameters")
        params = flow_func.validate_parameters(parameters=flow_run.parameters)

        if task_status:
            # Flows run in this worker's event loop, so there is no infrastructure identifier to record.
            task_status.started()

        observe_start_delay(
            flow=flow_func.name,
            queue=flow_run.work_queue_name,
            expected_start_time=flow_run.expected_start_time,
            started_at=datetime.now(UTC),
        )
        with (
            track_flow_run(flow=flow_func.name, queue=flow_run.work_queue_name),
            bind_execution_priority(priority_of_work_queue(work_queue_name=flow_run.work_queue_name)),
            skip_flow_run_suspension_observer(flow_run_id=flow_run.id),
        ):
            async with AsyncClientContext(httpx_settings={"verify": get_http().verify_tls()}) as ctx:
                ctx._httpx_settings = None  # Hack to make all child task/flow runs use the same client
                await run_flow_async(flow=flow_func, flow_run=flow_run, parameters=params, return_type="state")

        return InfrahubWorkerAsyncResult(status_code=0, identifier=str(flow_run.id))

    def _cache_definition_reads(self) -> None:
        # Prefect 3.9 reads every claimed run's deployment and flow through this client, without a hook to supply them.
        client = self.client
        # Kept for the worker's lifetime: deployments and flows change only with an upgrade, which restarts workers.
        deployments = ModelReadCache(read=client.read_deployment)
        flows = ModelReadCache(read=client.read_flow)

        async def read_deployment(deployment_id: UUID | str) -> DeploymentResponse:
            return await deployments.read(key=deployment_id)

        async def read_flow(flow_id: UUID) -> FlowSchema:
            return await flows.read(key=flow_id)

        client.read_deployment = read_deployment  # type: ignore[method-assign]  # ty: ignore[invalid-assignment]
        client.read_flow = read_flow  # type: ignore[method-assign]  # ty: ignore[invalid-assignment]

    async def _propose_submitting_state(self, flow_run: FlowRun) -> None:  # noqa: ARG002
        # Prefect>=3.6.22 proposes Submitting before every run, but a flow starts in this event loop right after
        # its claim, so the state would only cost the task manager one more state transition per run.
        return

    async def _give_worker_labels_to_flow_run(self, flow_run_id: UUID) -> None:  # noqa: ARG002
        # Prefect>=3.1.2 labels every claimed run with the worker and its work pool; nothing reads these labels, and
        # adding them costs the task manager one more request per run.
        return

    async def _get_scheduled_flow_runs(self) -> list[WorkerFlowRunResponse]:
        """Read the head of the work pool's scheduled flow runs, in queue priority order.

        Prefect 3.9.8's client sends no limit for this poll, so the server would return up to its default of 200 runs.
        A task manager whose `PREFECT_SERVER_API_DEFAULT_LIMIT` is below the worker's limit refuses it, and the
        worker then polls without a limit.

        Raises:
            httpx.HTTPStatusError: When the task manager answers the poll with an error other than a missing work pool
                or a refused limit.

        """
        body: dict[str, Any] = {
            "scheduled_before": (datetime.now(UTC) + timedelta(seconds=self._prefetch_seconds)).isoformat()
        }
        if self._poll_limit is not None:
            body["limit"] = self._poll_limit
        if self._work_queues:
            body["work_queue_names"] = sorted(self._work_queues)
        try:
            response = await self.client.request(
                "POST",
                "/work_pools/{name}/get_scheduled_flow_runs",
                path_params={"name": self._work_pool_name},
                json=body,
            )
        except httpx.HTTPStatusError as exc:
            # A missing work pool is created by the next heartbeat, as in Prefect's own poll.
            if exc.response.status_code == HTTPStatus.NOT_FOUND:
                return []
            # Prefect's poll loop stops on any error below 500, so a refused limit must not reach it.
            if exc.response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY and self._poll_limit is not None:
                self._logger.warning(
                    f"The task manager refused a poll limit of {self._poll_limit}, polling without a limit"
                )
                self._poll_limit = None
                return await self._get_scheduled_flow_runs()
            raise
        scheduled_flow_runs = WorkerFlowRunResponse.model_validate_list(response.json())
        self._logger.debug(f"Discovered {len(scheduled_flow_runs)} scheduled flow runs")
        return scheduled_flow_runs

    async def _submit_scheduled_flow_runs(self, flow_run_response: list[WorkerFlowRunResponse]) -> list[FlowRun]:
        # Runs left out of the window stay scheduled on the server, where the next poll orders them by priority again.
        self._submission_window.replace_candidates(entries=flow_run_response)
        return await self._fill_submission_window()

    async def _submit_from_window(self) -> list[FlowRun]:
        entries = await self._submission_window.take()
        if not entries:
            return []
        try:
            submitted = await super()._submit_scheduled_flow_runs(flow_run_response=entries)
        except BaseException:
            # A run already handed to the run task group frees its own slot once its submission finishes.
            self._submission_window.abandon(
                flow_run_ids=[
                    entry.flow_run.id for entry in entries if entry.flow_run.id not in self._submitting_flow_run_ids
                ]
            )
            raise
        submitted_ids = {flow_run.id for flow_run in submitted}
        await self._submission_window.return_unsubmitted(
            flow_run_ids=[entry.flow_run.id for entry in entries if entry.flow_run.id not in submitted_ids]
        )
        return submitted

    async def _submit_run(self, flow_run: FlowRun) -> None:
        try:
            await super()._submit_run(flow_run)
        finally:
            self._submission_window.complete(flow_run_id=flow_run.id)
            if self._runs_task_group is not None:
                self._runs_task_group.start_soon(self._fill_submission_window)

    async def _fill_submission_window(self) -> list[FlowRun]:
        # A failed submission must not stop the poll loop or the run task group, since the next poll submits again.
        try:
            return await self._submit_from_window()
        except Exception:
            self._logger.exception("Unable to submit the next scheduled flow runs, waiting for the next poll")
            return []

    def _init_logger(self) -> None:
        """Initialize loggers to use the API handle provided by Prefect."""
        api_handler = APILogHandler()

        for logger_name in config.SETTINGS.workflow.extra_loggers + DEFAULT_TASK_LOGGERS:
            logger = logging.getLogger(logger_name)
            logger.setLevel(config.SETTINGS.workflow.extra_log_level.value)
            logger.addHandler(api_handler)

    async def _init_infrahub_client(self, client: InfrahubClient | None = None) -> InfrahubClient:
        if not client:
            self._logger.debug(f"Using Infrahub API at {config.SETTINGS.main.internal_address}")
            try:
                client_config = build_worker_client_config(log=self._logger)
            except InitializationError as err:
                self._logger.error(
                    "Infrahub client initialization failed due to missing configuration for internal_address."
                )
                raise typer.Exit(1) from err

            client = InfrahubClient(config=client_config)

        try:
            await client.branch.all()
        except SdkError as err:
            self._logger.error(f"Error in communication with Infrahub: {err.message}")
            raise typer.Exit(1) from err

        return client

    async def _init_services(self, client: InfrahubClient | None) -> None:
        client = await self._init_infrahub_client(client=client)

        log_forwarding = get_log_forwarding_service()
        service = await InfrahubServices.new(
            cache=await get_cache(),
            client=client,
            database=await get_database(),
            message_bus=await get_message_bus(),
            workflow=get_workflow(),
            component=await get_component(),
            component_type=self.component_type,
            http=get_http(),
            log_forwarding=log_forwarding,
        )
        await log_forwarding.start()

        self.service = service

    async def set_git_global_config(self) -> None:
        global_config_file = config.SETTINGS.git.global_config_file
        if not os.getenv("GIT_CONFIG_GLOBAL") and global_config_file:
            config_dir = Path(global_config_file).parent
            with contextlib.suppress(FileExistsError):
                config_dir.mkdir(exist_ok=True, parents=True)
            os.environ["GIT_CONFIG_GLOBAL"] = global_config_file
            self._logger.info(f"Set git config file to {global_config_file}")

        await set_git_global_setting("user.name", config.SETTINGS.git.user_name)
        await set_git_global_setting("user.email", config.SETTINGS.git.user_email)
        await set_git_global_setting("safe.directory", "*", replace_all=True)
        await set_git_global_setting("credential.usehttppath", "true")
        await set_git_global_setting("credential.helper", f"/usr/bin/env {config.SETTINGS.dev.git_credential_helper}")
        await apply_git_tls_config(settings=config.SETTINGS.git)
