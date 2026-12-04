from collections import defaultdict
from datetime import datetime
from typing import Any
from uuid import UUID

from prefect.client.schemas.objects import FlowRun, StateType
from prefect.client.schemas.objects import Log as PrefectLog
from pydantic import BaseModel, Field, ValidationInfo, field_validator

from infrahub.exceptions import ValidationError
from infrahub.workflows.constants import WorkflowType

from .constants import PREFECT_MAX_FLOW_RUNS_PER_CALL


class RelatedNodeInfo(BaseModel):
    id: str
    kind: str | None = None


class RelatedNodesInfo(BaseModel):
    flows: dict[UUID, dict[str, RelatedNodeInfo]] = Field(default_factory=lambda: defaultdict(dict))  # type: ignore[arg-type]
    nodes: dict[str, RelatedNodeInfo] = Field(default_factory=dict)

    def add_nodes(self, flow_id: UUID, node_ids: list[str]) -> None:
        for node_id in node_ids:
            self.add_node(flow_id=flow_id, node_id=node_id)

    def add_node(self, flow_id: UUID, node_id: str) -> None:
        if node_id not in self.nodes:
            node = RelatedNodeInfo(id=node_id)
            self.nodes[node_id] = node
        self.flows[flow_id][node_id] = self.nodes[node_id]

    def get_related_nodes(self, flow_id: UUID) -> list[RelatedNodeInfo]:
        if flow_id not in self.flows or len(self.flows[flow_id].keys()) == 0:
            return []
        return [item for item in self.flows[flow_id].values() if item.kind is not None]

    def get_related_nodes_as_dict(self, flow_id: UUID) -> list[dict[str, str | None]]:
        return [item.model_dump() for item in self.get_related_nodes(flow_id=flow_id)]

    def get_first_related_node(self, flow_id: UUID) -> RelatedNodeInfo | None:
        if nodes := self.get_related_nodes(flow_id=flow_id):
            return nodes[0]
        return None

    def get_unique_related_node_ids(self) -> list[str]:
        return list(self.nodes.keys())


class FlowLogs(BaseModel):
    logs: defaultdict[UUID, list[PrefectLog]] = Field(default_factory=lambda: defaultdict(list))  # type: ignore[arg-type]


class FlowProgress(BaseModel):
    data: dict[UUID, float] = Field(default_factory=dict)


class FlowHttpCaptures(BaseModel):
    """The most recent `http` capture (request/response/error) per flow run."""

    data: dict[UUID, dict[str, Any]] = Field(default_factory=dict)


class FlowRunQueryCriteria(BaseModel):
    """Transport-agnostic description of which flow runs to select."""

    q: str | None = None
    ids: list[str] | None = None
    related_nodes: list[str] | None = None
    statuses: list[StateType] | None = None
    workflows: list[str] | None = None
    tags: list[str] | None = None
    branch: str | None = None
    workflow_types: list[WorkflowType] | None = None
    expected_start_after: datetime | None = None
    expected_start_before: datetime | None = None
    limit: int | None = None
    offset: int | None = None

    @field_validator("expected_start_after", "expected_start_before")
    @classmethod
    def _require_timezone(cls, value: datetime | None, info: ValidationInfo) -> datetime | None:
        """Reject a time that Prefect would compare in an unknown timezone.

        Raises:
            ValidationError: When the time has no timezone.

        """
        if value is not None and value.tzinfo is None:
            raise ValidationError(input_value=f"{info.field_name} must include a timezone")
        return value

    @field_validator("limit")
    @classmethod
    def _cap_limit(cls, value: int | None) -> int | None:
        """Reject a limit that Prefect would refuse.

        Raises:
            ValidationError: When the limit is greater than the number of flow runs Prefect returns in one call.

        """
        if value is not None and value > PREFECT_MAX_FLOW_RUNS_PER_CALL:
            raise ValidationError(input_value=f"limit cannot be greater than {PREFECT_MAX_FLOW_RUNS_PER_CALL}")
        return value


class FlowRunFetchOptions(BaseModel):
    """Explicit selection of which data to gather, decoupled from any GraphQL selection set."""

    include_count: bool = False
    include_runs: bool = False
    include_logs: bool = False
    include_progress: bool = False
    include_related_nodes: bool = False
    include_workflow: bool = False
    include_http: bool = False
    log_limit: int | None = None
    log_offset: int | None = None


class EnrichedFlowRun(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    flow_run: FlowRun
    branch: str | None = None
    related_nodes: list[RelatedNodeInfo] = Field(default_factory=list)
    workflow_name: str | None = None
    workflow_type: WorkflowType | None = None
    progress: float | None = None
    logs: list[PrefectLog] = Field(default_factory=list)
    http: dict[str, Any] | None = None


class FlowRunQueryResult(BaseModel):
    count: int = 0
    runs: list[EnrichedFlowRun] = Field(default_factory=list)
