from __future__ import annotations

from datetime import UTC, datetime
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from graphene import DateTime, Field, Int, List, NonNull, ObjectType, String
from prefect.client.orchestration import get_client
from prefect.client.schemas.objects import StateType

from infrahub.core.constants import TaskConclusion
from infrahub.graphql.auth.artifact_retry import ARTIFACT_RETRY_DENIED, ArtifactRetryPermissionGuard
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.queries.task_actions import AvailableAction, TaskActionGenerator
from infrahub.graphql.types.task import ScheduledWorkflows, TaskNodes, TaskState, TaskWorkflowType
from infrahub.proposed_change.artifact_task_retry import (
    ArtifactCheckTask,
    RetryRefusal,
    build_artifact_task_retry_planner,
)
from infrahub.task_manager.flow_run.constants import CONCLUSION_STATE_MAPPING, LOG_LEVEL_MAPPING
from infrahub.task_manager.flow_run.models import (
    EnrichedFlowRun,
    FlowRunFetchOptions,
    FlowRunQueryCriteria,
    FlowRunQueryResult,
)
from infrahub.task_manager.flow_run.scheduled import build_scheduled_workflow_summary_service
from infrahub.task_manager.flow_run.service import build_prefect_task_service
from infrahub.utils import get_nested_dict
from infrahub.workflows.catalogue import get_workflows
from infrahub.workflows.constants import WorkflowTag, WorkflowType

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from graphql import GraphQLResolveInfo

    from infrahub.graphql.initialization import GraphqlContext
    from infrahub.proposed_change.artifact_task_retry import ArtifactTaskRetryPlanner


NO_RETRY_REFUSALS: Mapping[str, str] = MappingProxyType({})


class ArtifactRetryRefusalReader:
    """Reads why a retry would be refused for the finished artifact check tasks among task runs."""

    def __init__(
        self,
        action_generator: TaskActionGenerator,
        planner: ArtifactTaskRetryPlanner,
        guard: ArtifactRetryPermissionGuard,
    ) -> None:
        self.action_generator = action_generator
        self.planner = planner
        self.guard = guard

    async def read(self, runs: Sequence[EnrichedFlowRun]) -> dict[str, str]:
        """Return the reason of each refused retry, keyed by the ID of the task."""
        finished_runs = [
            run
            for run in runs
            if self.action_generator.reads_retry_outcome(
                workflow_name=run.workflow_name, state_type=run.flow_run.state_type
            )
        ]
        if not finished_runs:
            return {}
        if not self.guard.can_view():
            return {str(run.flow_run.id): ARTIFACT_RETRY_DENIED for run in finished_runs}
        outcomes = await self.planner.plan(
            tasks=[
                ArtifactCheckTask(workflow_name=run.workflow_name, parameters=run.flow_run.parameters)
                for run in finished_runs
            ]
        )
        return {
            str(run.flow_run.id): outcome.reason
            for run, outcome in zip(finished_runs, outcomes, strict=True)
            if isinstance(outcome, RetryRefusal)
        }


class FlowRunConnectionSerializer:
    """Render flow-run query results into the GraphQL connection shape."""

    def __init__(self) -> None:
        self._action_generator = TaskActionGenerator()

    def serialize(
        self, result: FlowRunQueryResult, retry_refusals: Mapping[str, str] = NO_RETRY_REFUSALS
    ) -> dict[str, Any]:
        """Render the runs of a query result, with the reason of each refused retry keyed by the ID of its task."""
        return {
            "count": result.count,
            "edges": [{"node": self._serialize_node(run=run, retry_refusals=retry_refusals)} for run in result.runs],
        }

    def _serialize_node(self, run: EnrichedFlowRun, retry_refusals: Mapping[str, str]) -> dict[str, Any]:
        flow = run.flow_run
        related_node = run.related_nodes[0] if run.related_nodes else None
        http = run.http or {}
        logs = [
            {
                "node": {
                    "message": log.message,
                    "severity": LOG_LEVEL_MAPPING.get(log.level, "error"),
                    "timestamp": log.timestamp.isoformat(),
                }
            }
            for log in run.logs
        ]
        return {
            "title": flow.name,
            "conclusion": CONCLUSION_STATE_MAPPING.get(str(flow.state_name), TaskConclusion.UNKNOWN).value,
            "state": flow.state_type,
            "progress": run.progress,
            "parameters": flow.parameters,
            "branch": run.branch,
            "tags": flow.tags,
            "workflow": run.workflow_name,
            "workflow_type": run.workflow_type,
            "available_actions": self._available_actions(run=run, retry_refusals=retry_refusals),
            "related_node": related_node.id if related_node else None,
            "related_node_kind": related_node.kind if related_node else None,
            "related_nodes": [node.model_dump() for node in run.related_nodes],
            "created_at": flow.created.isoformat() if flow.created else None,
            "updated_at": flow.updated.isoformat() if flow.updated else None,
            "start_time": flow.start_time.isoformat() if flow.start_time else None,
            "id": flow.id,
            "logs": {"edges": logs, "count": len(logs)},
            "error": http.get("error"),
            "http_request": http.get("request"),
            "http_response": http.get("response"),
        }

    def _available_actions(self, run: EnrichedFlowRun, retry_refusals: Mapping[str, str]) -> list[AvailableAction]:
        actions = self._action_generator.generate(workflow_name=run.workflow_name, state_type=run.flow_run.state_type)
        retry_refusal = retry_refusals.get(str(run.flow_run.id))
        if retry_refusal is None:
            return actions
        return self._action_generator.refuse_retry(actions=actions, reason=retry_refusal)


def _build_fetch_options(fields: dict[str, Any], log_limit: int | None, log_offset: int | None) -> FlowRunFetchOptions:
    node_fields = get_nested_dict(nested_dict=fields, keys=["edges", "node"]) or {}
    log_fields = get_nested_dict(nested_dict=fields, keys=["edges", "node", "logs"])
    return FlowRunFetchOptions(
        include_count="count" in fields,
        include_runs=bool(node_fields),
        include_logs=bool(log_fields),
        include_progress="progress" in node_fields,
        include_related_nodes=any(key in node_fields for key in ("related_nodes", "related_node", "related_node_kind")),
        include_http=any(key in node_fields for key in ("http_request", "http_response", "error")),
        # The workflow name is the concrete-type discriminant, and the type of every returned node is
        # resolved regardless of which fields are selected (an inline fragment can request only common
        # fields), so the name must be fetched whenever runs are.
        include_workflow=bool(node_fields),
        log_limit=log_limit,
        log_offset=log_offset,
    )


def _selects_available_actions(fields: dict[str, Any]) -> bool:
    node_fields = get_nested_dict(nested_dict=fields, keys=["edges", "node"]) or {}
    return "available_actions" in node_fields


class Tasks(ObjectType):
    edges = List(NonNull(TaskNodes), required=True)
    count = Int(required=True)

    @staticmethod
    async def resolve(
        root: dict,  # noqa: ARG004
        info: GraphQLResolveInfo,
        limit: int = 10,
        offset: int = 0,
        ids: list[str] | None = None,
        branch: str | None = None,
        state: list | None = None,
        workflow: list[str] | None = None,
        workflow_type: list[WorkflowType] | None = None,
        expected_start_after: datetime | None = None,
        expected_start_before: datetime | None = None,
        related_node__ids: list | None = None,
        q: str | None = None,
        log_limit: int | None = None,
        log_offset: int | None = None,
    ) -> dict[str, Any]:
        related_nodes = related_node__ids or []
        ids = ids or []
        return await Tasks.query(
            info=info,
            branch=branch,
            limit=limit,
            offset=offset,
            q=q,
            ids=ids,
            statuses=state,
            workflows=workflow,
            workflow_types=workflow_type,
            expected_start_after=expected_start_after,
            expected_start_before=expected_start_before,
            related_nodes=related_nodes,
            log_limit=log_limit,
            log_offset=log_offset,
        )

    @staticmethod
    async def resolve_branch_status(
        root: dict,  # noqa: ARG004
        info: GraphQLResolveInfo,
        branch: str,
    ) -> dict[str, Any]:
        statuses: list[StateType] = [StateType.PENDING, StateType.RUNNING, StateType.CANCELLING, StateType.SCHEDULED]
        tags: list[str] = [WorkflowTag.DATABASE_CHANGE.render()]

        return await Tasks.query(info=info, branch=branch, statuses=statuses, tags=tags)

    @classmethod
    async def query(
        cls,
        info: GraphQLResolveInfo,
        related_nodes: list[str] | None = None,
        q: str | None = None,
        ids: list[str] | None = None,
        statuses: list[StateType] | None = None,
        workflows: list[str] | None = None,
        workflow_types: list[WorkflowType] | None = None,
        expected_start_after: datetime | None = None,
        expected_start_before: datetime | None = None,
        tags: list[str] | None = None,
        branch: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
        log_limit: int | None = None,
        log_offset: int | None = None,
    ) -> dict[str, Any]:
        graphql_context: GraphqlContext = info.context
        fields = extract_graphql_fields(info=info)

        criteria = FlowRunQueryCriteria(
            q=q,
            ids=ids,
            related_nodes=related_nodes,
            statuses=statuses,
            workflows=workflows,
            workflow_types=workflow_types,
            expected_start_after=expected_start_after,
            expected_start_before=expected_start_before,
            tags=tags,
            branch=branch,
            limit=limit,
            offset=offset,
        )
        options = _build_fetch_options(fields=fields, log_limit=log_limit, log_offset=log_offset)

        retry_refusals: dict[str, str] = {}
        async with get_client(sync_client=False) as client, graphql_context.db.start_session(read_only=True) as db:
            service = build_prefect_task_service(db=db, client=client, cache=graphql_context.active_service.cache)
            result = await service.query(criteria=criteria, options=options)
            if _selects_available_actions(fields=fields):
                refusal_reader = ArtifactRetryRefusalReader(
                    action_generator=TaskActionGenerator(),
                    planner=build_artifact_task_retry_planner(db=db),
                    guard=ArtifactRetryPermissionGuard(context=graphql_context),
                )
                retry_refusals = await refusal_reader.read(runs=result.runs)
        return FlowRunConnectionSerializer().serialize(result=result, retry_refusals=retry_refusals)


Task = Field(
    Tasks,
    limit=Int(required=False),
    offset=Int(required=False),
    related_node__ids=List(String),
    branch=String(required=False),
    state=List(TaskState),
    workflow=List(String),
    workflow_type=List(TaskWorkflowType),
    expected_start_after=DateTime(
        required=False,
        description="Return only the runs expected to start at or after this time. The value must include a timezone.",
    ),
    expected_start_before=DateTime(
        required=False,
        description="Return only the runs expected to start at or before this time. The value must include a timezone.",
    ),
    ids=List(String),
    q=String(required=False),
    log_limit=Int(required=False),
    log_offset=Int(required=False),
    resolver=Tasks.resolve,
    required=True,
)


async def resolve_scheduled_workflows(root: dict, info: GraphQLResolveInfo) -> dict[str, Any]:  # noqa: ARG001
    graphql_context: GraphqlContext = info.context
    async with get_client(sync_client=False) as client:
        service = build_scheduled_workflow_summary_service(client=client, cache=graphql_context.active_service.cache)
        summaries = await service.summarize(workflows=get_workflows(), now=datetime.now(tz=UTC))
    return {"count": len(summaries), "edges": [summary.model_dump() for summary in summaries]}


TaskScheduledWorkflows = Field(
    ScheduledWorkflows,
    description="Return one summary for each scheduled workflow, covering the last 24 hours.",
    resolver=resolve_scheduled_workflows,
    required=True,
)

TaskBranchStatus = Field(
    Tasks,
    branch=String(required=False),
    description="Return the list of all pending or running tasks that can modify the data, for a given branch",
    resolver=Tasks.resolve_branch_status,
    required=True,
)
