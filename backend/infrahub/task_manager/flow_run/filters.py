from uuid import UUID

from prefect.client.schemas.filters import (
    FlowFilter,
    FlowFilterName,
    FlowRunFilter,
    FlowRunFilterExpectedStartTime,
    FlowRunFilterId,
    FlowRunFilterName,
    FlowRunFilterState,
    FlowRunFilterStateType,
    FlowRunFilterTags,
)

from infrahub.exceptions import ValidationError
from infrahub.workflows.constants import TAG_NAMESPACE, WorkflowTag, WorkflowType

from .models import FlowRunQueryCriteria


class FlowRunFilterBuilder:
    """Translate selection criteria into the filter objects understood by Prefect."""

    def build_flow_filter(self, workflows: list[str] | None = None) -> FlowFilter:
        flow_filter = FlowFilter()
        if workflows:
            flow_filter.name = FlowFilterName(any_=workflows)
        return flow_filter

    def build_flow_run_filter(self, criteria: FlowRunQueryCriteria) -> FlowRunFilter:
        workflow_types = criteria.workflow_types or []
        # Every type selects every run, also the runs that never received a workflow-type tag.
        type_tags = (
            []
            if set(workflow_types) == set(WorkflowType)
            else [WorkflowTag.WORKFLOWTYPE.render(identifier=workflow_type.value) for workflow_type in workflow_types]
        )
        # Internal deployments carry no namespace tag, so a type selection or a lookup by id must not require it.
        filter_tags = [] if workflow_types or criteria.ids else [TAG_NAMESPACE]

        if criteria.tags:
            filter_tags.extend(criteria.tags)
        if criteria.branch:
            filter_tags.append(WorkflowTag.BRANCH.render(identifier=criteria.branch))
        # Only one related node is supported for now; how (and whether) to support more is unresolved.
        if criteria.related_nodes:
            filter_tags.append(WorkflowTag.RELATED_NODE.render(identifier=criteria.related_nodes[0]))

        flow_run_filter = FlowRunFilter(
            tags=FlowRunFilterTags(all_=filter_tags or None, any_=type_tags or None),
        )

        if criteria.expected_start_after or criteria.expected_start_before:
            flow_run_filter.expected_start_time = FlowRunFilterExpectedStartTime(
                after_=criteria.expected_start_after, before_=criteria.expected_start_before
            )

        if criteria.ids:
            flow_run_filter.id = FlowRunFilterId(any_=[self._to_uuid(id) for id in criteria.ids])
        if criteria.statuses:
            flow_run_filter.state = FlowRunFilterState(type=FlowRunFilterStateType(any_=criteria.statuses))
        if criteria.q:
            flow_run_filter.name = FlowRunFilterName(like_=criteria.q)

        return flow_run_filter

    @staticmethod
    def _to_uuid(value: str) -> UUID:
        try:
            return UUID(value)
        except ValueError as exc:
            raise ValidationError(input_value=f"'{value}' is not a valid task id") from exc
