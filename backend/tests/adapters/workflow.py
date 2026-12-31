from __future__ import annotations

import asyncio
import os
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import ValidatorConclusion
from infrahub.services.adapters.workflow import InfrahubWorkflow
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from infrahub.workflows.models import WorkflowDefinition, WorkflowInfo

if TYPE_CHECKING:
    from collections.abc import Generator

    from infrahub.context import InfrahubContext
    from infrahub.events.models import EventContext
    from infrahub.workflows.constants import WorkflowPriority


class WorkflowRecorder(InfrahubWorkflow):
    """Records workflow calls without executing them. Use for testing code that submits workflows."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.execute_results: dict[str, Any] = {}
        self.created_during = os.environ.get("PYTEST_CURRENT_TEST")

    def __repr__(self) -> str:
        return f"<{type(self).__name__} created during {self.created_during}>"

    def reset(self) -> None:
        # execute_calls/submit_calls are derived views, so clearing them leaves the backing store
        # untouched; reset the store itself to isolate one test's recorded calls from the next.
        self.calls.clear()

    @property
    def execute_calls(self) -> list[dict[str, Any]]:
        return [call for call in self.calls if call["kind"] == "execute"]

    @property
    def submit_calls(self) -> list[dict[str, Any]]:
        return [call for call in self.calls if call["kind"] == "submit"]

    async def execute_workflow(
        self,
        workflow: WorkflowDefinition,
        expected_return: type | None = None,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> Any:
        self.calls.append({"kind": "execute", "workflow": workflow, "parameters": parameters or {}})
        if workflow.name in self.execute_results:
            return self.execute_results[workflow.name]
        if expected_return is ValidatorConclusion:
            return ValidatorConclusion.SUCCESS
        return None

    async def submit_workflow(
        self,
        workflow: WorkflowDefinition,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> WorkflowInfo:
        self.calls.append({"kind": "submit", "workflow": workflow, "parameters": parameters or {}, "tags": tags or []})
        return WorkflowInfo(id=uuid.uuid4())

    def get_execute_calls_for(self, workflow: WorkflowDefinition) -> list[dict[str, Any]]:
        return [call for call in self.execute_calls if call["workflow"] == workflow]

    def get_submit_calls_for(self, workflow: WorkflowDefinition) -> list[dict[str, Any]]:
        return [call for call in self.submit_calls if call["workflow"] == workflow]


@dataclass(frozen=True)
class HeldWorkflow:
    workflow: WorkflowDefinition
    context: InfrahubContext | EventContext | None
    parameters: dict[str, Any]
    priority: WorkflowPriority | None


class HoldingWorkflowExecution(WorkflowLocalExecution):
    """Runs workflows in process, but holds the ones submitted while a test asks it to.

    A submitted workflow runs on whichever worker picks it up first, so a test runs the held ones in the
    order its scenario needs.
    """

    def __init__(self) -> None:
        self.held: list[HeldWorkflow] | None = None

    @contextmanager
    def hold(self) -> Generator[list[HeldWorkflow]]:
        held: list[HeldWorkflow] = []
        self.held = held
        try:
            yield held
        finally:
            self.held = None

    async def submit_workflow(
        self,
        workflow: WorkflowDefinition,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> WorkflowInfo:
        if self.held is None:
            return await super().submit_workflow(
                workflow=workflow, context=context, parameters=parameters, tags=tags, priority=priority
            )
        self.held.append(
            HeldWorkflow(workflow=workflow, context=context, parameters=dict(parameters or {}), priority=priority)
        )
        return WorkflowInfo(id=uuid.uuid4())

    async def run(self, held: HeldWorkflow) -> None:
        await super().submit_workflow(
            workflow=held.workflow, context=held.context, parameters=held.parameters, priority=held.priority
        )


class ContextRecordingWorkflow(WorkflowRecorder):
    """Records each submission as its parent does, and the context of each submission in `contexts`, in order.

    The ID of the task that each submission returned is in `task_ids`, in order. An error that a test appends to
    `failures` is raised by the next submission, before it records anything.
    """

    def __init__(self) -> None:
        super().__init__()
        self.contexts: list[InfrahubContext | EventContext | None] = []
        self.failures: list[Exception] = []
        self.task_ids: list[str] = []

    async def submit_workflow(
        self,
        workflow: WorkflowDefinition,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> WorkflowInfo:
        if self.failures:
            raise self.failures.pop(0)
        self.contexts.append(context)
        info = await super().submit_workflow(
            workflow=workflow, context=context, parameters=parameters, tags=tags, priority=priority
        )
        self.task_ids.append(str(info.id))
        return info


class HeldSubmissionWorkflow(ContextRecordingWorkflow):
    """Holds each submission until a test sets `release`, then submits as its parent does.

    `waiting` is set once a submission waits.
    """

    def __init__(self) -> None:
        super().__init__()
        self.waiting = asyncio.Event()
        self.release = asyncio.Event()

    async def submit_workflow(
        self,
        workflow: WorkflowDefinition,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> WorkflowInfo:
        self.waiting.set()
        await self.release.wait()
        return await super().submit_workflow(
            workflow=workflow, context=context, parameters=parameters, tags=tags, priority=priority
        )


class ExecutionRecordingWorkflow(WorkflowRecorder):
    """Records each execution as its parent does, and the context of each execution in `contexts`, in order.

    An error that a test appends to `failures` is raised by the next execution, after it is recorded.
    """

    def __init__(self) -> None:
        super().__init__()
        self.contexts: list[InfrahubContext | EventContext | None] = []
        self.failures: list[Exception] = []

    async def execute_workflow(
        self,
        workflow: WorkflowDefinition,
        expected_return: type | None = None,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> Any:
        self.contexts.append(context)
        result = await super().execute_workflow(
            workflow=workflow,
            expected_return=expected_return,
            context=context,
            parameters=parameters,
            tags=tags,
            priority=priority,
        )
        if self.failures:
            raise self.failures.pop(0)
        return result
