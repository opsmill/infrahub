import importlib
import inspect
from collections.abc import Awaitable
from typing import Any, Self, TypeVar
from uuid import UUID

from prefect import Flow
from prefect.client.orchestration import PrefectClient
from prefect.client.schemas.actions import DeploymentScheduleCreate
from prefect.client.schemas.objects import ConcurrencyLimitStrategy, FlowRun
from prefect.client.schemas.schedules import CronSchedule
from pydantic import BaseModel, Field

from infrahub import __version__

from .constants import TAG_NAMESPACE, WorkflowPriority, WorkflowTag, WorkflowType

TASK_RESULT_STORAGE_NAME = "infrahub-storage"

TASK_RESULT_TTL_SECONDS = 2 * 24 * 60 * 60
"""A result is read at most once, by the caller waiting for its flow run, so it only has to outlive that wait."""

WorkflowReturn = TypeVar("WorkflowReturn")


class WorkerPoolDefinition(BaseModel):
    name: str
    worker_type: str | None = None
    description: str = ""


class WorkflowInfo(BaseModel):
    id: UUID
    info: FlowRun | None = None

    @classmethod
    def from_flow(cls, flow_run: FlowRun) -> Self:
        return cls(id=flow_run.id, info=flow_run)


class WorkflowParameter(BaseModel):
    name: str
    type: str
    required: bool


class WorkflowDefinition(BaseModel):
    name: str
    type: WorkflowType = WorkflowType.INTERNAL
    module: str
    function: str
    cron: str | None = None
    default_priority: WorkflowPriority = WorkflowPriority.MEDIUM
    tags: list[WorkflowTag] = Field(default_factory=list)
    concurrency_limit: int | None = Field(
        default=None,
        description="The concurrency limit for the deployment.",
    )
    concurrency_limit_strategy: ConcurrencyLimitStrategy | None = Field(
        default=None,
        description="The concurrency options for the deployment.",
    )

    @property
    def entrypoint(self) -> str:
        if self.type == WorkflowType.USER:
            return f"{self.module}:{self.function}"
        return f"backend/{self.module.replace('.', '/')}:{self.function}"

    @property
    def full_name(self) -> str:
        return f"{self.name}/{self.name}"

    def to_deployment(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": self.name,
            "entrypoint": self.entrypoint,
            "tags": self.get_tags(),
            "concurrency_limit": self.concurrency_limit,
            "work_queue_name": self.default_priority.queue_name,
            # A task worker reuses only the deployments saved by its own version.
            "version": __version__,
        }
        if self.concurrency_limit_strategy:
            payload["concurrency_options"] = {"collision_strategy": self.concurrency_limit_strategy}
        if self.cron:
            payload["schedules"] = [DeploymentScheduleCreate(schedule=CronSchedule(cron=self.cron))]

        return payload

    def get_tags(self) -> list[str]:
        tags: list[str] = []
        if self.type != WorkflowType.INTERNAL:
            tags.append(TAG_NAMESPACE)
        tags.append(WorkflowTag.WORKFLOWTYPE.render(identifier=self.type.value))
        tags += [tag.render() for tag in self.tags]
        return tags

    async def save(self, client: PrefectClient, work_pool: WorkerPoolDefinition) -> UUID:
        flow_id = await client.create_flow_from_name(self.name)
        data = self.to_deployment()
        data["work_pool_name"] = work_pool.name
        return await client.create_deployment(flow_id=flow_id, **data)

    def load_function(self) -> Flow[Any, Awaitable]:
        module = importlib.import_module(self.module)
        return getattr(module, self.function)

    def load_awaited_function(self) -> Flow[Any, Awaitable]:
        """Load the flow of a workflow whose caller waits for its result.

        Results are persisted only by flows that opt in, and a caller in another process can read
        back only a persisted result, including the exception of a failed run.

        Raises:
            ValueError: if the flow does not set `persist_result=True`.

        """
        flow = self.load_function()
        if flow.persist_result is not True:
            raise ValueError(
                f"Workflow {self.name!r} is executed and awaited, but its flow has persist_result={flow.persist_result}"
            )
        return flow

    def get_parameters(self) -> dict[str, WorkflowParameter]:
        fn = self.load_function()
        signature = inspect.signature(fn.fn)
        required_params = fn.parameters.required

        ANNOTATIONS_TO_EXCLUDE = ["InfrahubServices"]

        params = {}
        for item in signature.parameters.values():
            # Workflow signature will return a string if 'from __future__ import annotations' is used
            # Otherwise it will return a type object
            annotation = item.annotation if isinstance(item.annotation, str) else item.annotation.__name__
            if annotation in ANNOTATIONS_TO_EXCLUDE:
                continue
            param = WorkflowParameter(name=item.name, type=annotation, required=item.name in required_params)
            params[item.name] = param

        return params
