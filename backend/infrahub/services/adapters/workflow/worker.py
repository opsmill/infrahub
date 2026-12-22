from __future__ import annotations

import weakref
from typing import TYPE_CHECKING, Any, overload

import httpx
from prefect.client.schemas.objects import StateType
from prefect.context import AsyncClientContext
from prefect.deployments import arun_deployment
from prefect.exceptions import ObjectNotFound

from infrahub import config
from infrahub.core.registry import registry
from infrahub.core.template_fingerprint.seeder import TemplateFingerprintSeeder
from infrahub.exceptions import WorkflowOrchestrationError
from infrahub.schema.storage.branches import RegistrySchemaBranches
from infrahub.trigger.setup import template_fingerprint_locks
from infrahub.workers.submission import SUBMISSION_WINDOW_CAPACITY
from infrahub.workers.utils import inject_context_parameter
from infrahub.workflows.models import WorkflowInfo

from . import InfrahubWorkflow, Return
from .creation_slots import RunCreationSlots
from .initializer import TaskManagerInitializer
from .priority import prepare_dispatch
from .run_follower import FlowRunFollower
from .task_manager_setup import PrefectTaskManagerSetup

if TYPE_CHECKING:
    from prefect.client.orchestration import PrefectClient
    from prefect.client.schemas.objects import FlowRun

    from infrahub.context import InfrahubContext
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext
    from infrahub.tls.registry import TlsContextRegistry
    from infrahub.workflows.constants import WorkflowPriority
    from infrahub.workflows.models import WorkflowDefinition

# Creating a run sends several requests through the Prefect client the flow run shares with its own state proposals,
# so no more runs are created at once than the worker lets its submissions take.
RUN_CREATION_SLOTS = SUBMISSION_WINDOW_CAPACITY
RUN_STATE_POLL_INTERVAL = 1


class WorkflowWorkerExecution(InfrahubWorkflow):
    def __init__(self, tls_registry: TlsContextRegistry) -> None:
        self._tls_registry = tls_registry
        self._creation_slots = RunCreationSlots(capacity=RUN_CREATION_SLOTS)
        # A follower holds its client, so only the follower is weak: both go away once no wait holds the follower.
        self._followers: weakref.WeakValueDictionary[PrefectClient, FlowRunFollower] = weakref.WeakValueDictionary()

    def _follower(self, client: PrefectClient) -> FlowRunFollower:
        follower = self._followers.get(client)
        if follower is None:
            follower = FlowRunFollower(client=client, poll_interval=RUN_STATE_POLL_INTERVAL)
            self._followers[client] = follower
        return follower

    @staticmethod
    async def initialize(
        database: InfrahubDatabase, component_is_primary_server: bool, is_initial_setup: bool = False
    ) -> None:
        initializer = TaskManagerInitializer(
            locks=template_fingerprint_locks,
            task_manager=PrefectTaskManagerSetup(),
            seeder=TemplateFingerprintSeeder(db=database, schema_branches=RegistrySchemaBranches(registry=registry)),
        )
        await initializer.initialize(is_initial_setup=is_initial_setup, is_primary_server=component_is_primary_server)

    @overload
    async def execute_workflow(
        self,
        workflow: WorkflowDefinition,
        expected_return: type[Return],
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = ...,
        tags: list[str] | None = ...,
        priority: WorkflowPriority | None = ...,
    ) -> Return: ...

    @overload
    async def execute_workflow(
        self,
        workflow: WorkflowDefinition,
        expected_return: None = ...,
        context: InfrahubContext | EventContext | None = ...,
        parameters: dict[str, Any] | None = ...,
        tags: list[str] | None = ...,
        priority: WorkflowPriority | None = ...,
    ) -> Any: ...

    # TODO Make expected_return mandatory and remove above overloads.
    async def execute_workflow(
        self,
        workflow: WorkflowDefinition,
        expected_return: type[Return] | None = None,  # noqa: ARG002
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> Any:
        flow_func = workflow.load_function()
        parameters = dict(parameters) if parameters is not None else {}
        dispatch_context, work_queue_name = prepare_dispatch(workflow=workflow, context=context, priority=priority)
        inject_context_parameter(func=flow_func, parameters=parameters, context=dispatch_context)

        client_context = AsyncClientContext.get()
        try:
            if client_context is None:
                response: FlowRun = await arun_deployment(
                    name=workflow.full_name,
                    poll_interval=RUN_STATE_POLL_INTERVAL,
                    parameters=parameters or {},
                    tags=tags,
                    work_queue_name=work_queue_name,
                )
            else:
                client = client_context.client
                async with self._creation_slots.slot(client=client):
                    flow_run: FlowRun = await arun_deployment(
                        name=workflow.full_name,
                        timeout=0,
                        parameters=parameters or {},
                        tags=tags,
                        work_queue_name=work_queue_name,
                    )
                response = await self._follower(client=client).wait(flow_run_id=flow_run.id)
        except (httpx.HTTPError, ObjectNotFound, OSError) as exc:
            raise WorkflowOrchestrationError(
                f"The task manager could not start the run of workflow {workflow.name} or follow it to a final state."
            ) from exc
        if not response.state:
            raise WorkflowOrchestrationError(
                f"The task manager returned no state for the run of workflow {workflow.name}."
            )

        if response.state.type == StateType.CRASHED:
            raise RuntimeError(response.state.message)

        return await response.state.result(raise_on_failure=True)

    async def submit_workflow(
        self,
        workflow: WorkflowDefinition,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> WorkflowInfo:
        flow_func = workflow.load_function()
        parameters = dict(parameters) if parameters is not None else {}
        dispatch_context, work_queue_name = prepare_dispatch(workflow=workflow, context=context, priority=priority)
        inject_context_parameter(func=flow_func, parameters=parameters, context=dispatch_context)

        tls_insecure = config.SETTINGS.http.tls_insecure
        tls_ca_bundle = config.SETTINGS.http.tls_ca_bundle
        tls_context = self._tls_registry.get(insecure=tls_insecure, ca_bundle=tls_ca_bundle)
        async with AsyncClientContext(httpx_settings={"verify": tls_context}):
            flow_run = await arun_deployment(
                name=workflow.full_name,
                timeout=0,
                parameters=parameters or {},
                tags=tags,
                work_queue_name=work_queue_name,
            )
        return WorkflowInfo.from_flow(flow_run=flow_run)
