from __future__ import annotations

from typing import TYPE_CHECKING

from prefect.client.schemas.objects import StateType
from prefect.client.schemas.sorting import FlowRunSort

from infrahub.core.schema_change.before_merge.protocols import BranchMergeTaskFinder
from infrahub.task_manager.flow_run.models import FlowRunQueryCriteria
from infrahub.workflows.catalogue import BRANCH_MERGE

if TYPE_CHECKING:
    from infrahub.task_manager.flow_run.filters import FlowRunFilterBuilder
    from infrahub.task_manager.flow_run.prefect_client import FlowRunQuerying


class PrefectBranchMergeTaskFinder(BranchMergeTaskFinder):
    """Look up a merge in progress by its source branch tag."""

    def __init__(self, *, client: FlowRunQuerying, filter_builder: FlowRunFilterBuilder) -> None:
        self.client = client
        self.filter_builder = filter_builder

    async def find_running(self, *, branch_name: str) -> str | None:
        runs = await self.client.read_flow_runs(
            flow_filter=self.filter_builder.build_flow_filter(workflows=[BRANCH_MERGE.name]),
            flow_run_filter=self.filter_builder.build_flow_run_filter(
                criteria=FlowRunQueryCriteria(branch=branch_name, statuses=[StateType.RUNNING, StateType.CANCELLING])
            ),
            sort=FlowRunSort.START_TIME_DESC,
            limit=1,
        )
        return str(runs[0].id) if runs else None
