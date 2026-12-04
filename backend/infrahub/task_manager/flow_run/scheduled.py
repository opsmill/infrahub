import asyncio
from datetime import datetime, timedelta
from uuid import UUID

from prefect.client.orchestration import PrefectClient
from prefect.client.schemas.filters import (
    DeploymentFilter,
    DeploymentFilterName,
    FlowRunFilter,
    FlowRunFilterDeploymentId,
    FlowRunFilterExpectedStartTime,
    FlowRunFilterState,
    FlowRunFilterStateType,
)
from prefect.client.schemas.objects import FlowRun, StateType
from prefect.client.schemas.responses import DeploymentResponse
from prefect.client.schemas.schedules import CronSchedule
from prefect.client.schemas.sorting import FlowRunSort
from pydantic import BaseModel

from infrahub.log import get_logger
from infrahub.workers.dependencies import get_cache
from infrahub.workflows.constants import WorkflowType
from infrahub.workflows.models import WorkflowDefinition

from .cache_key import FlowRunCountCacheKeyBuilder
from .count import FlowRunCounter, FlowRunCounterProtocol
from .prefect_client import DeploymentReading, FlowRunQuerying, PrefectClientAdapter

log = get_logger()

SCHEDULED_SUMMARY_WINDOW = timedelta(hours=24)
FAILED_STATE_TYPES = [StateType.FAILED, StateType.CRASHED]
CANCELLED_STATE_TYPES = [StateType.CANCELLED]


class ScheduledWorkflowRun(BaseModel):
    id: UUID
    state: StateType | None = None
    expected_start_time: datetime | None = None
    start_time: datetime | None = None


class ScheduledWorkflowSummary(BaseModel):
    name: str
    workflow_type: WorkflowType
    schedules: list[str]
    paused: bool
    latest_run: ScheduledWorkflowRun | None = None
    failed_count: int
    cancelled_count: int
    window_start: datetime
    window_end: datetime


class ScheduledWorkflowSummaryService:
    """Summarize the recent health of each scheduled internal workflow from its Prefect deployment."""

    def __init__(
        self,
        deployment_reader: DeploymentReading,
        flow_run_reader: FlowRunQuerying,
        counter: FlowRunCounterProtocol,
    ) -> None:
        self.deployment_reader = deployment_reader
        self.flow_run_reader = flow_run_reader
        self.counter = counter

    async def summarize(self, workflows: list[WorkflowDefinition], now: datetime) -> list[ScheduledWorkflowSummary]:
        scheduled = sorted(
            (workflow for workflow in workflows if workflow.type == WorkflowType.INTERNAL and workflow.cron),
            key=lambda workflow: workflow.name,
        )
        if not scheduled:
            return []

        deployments = await self.deployment_reader.read_deployments(
            deployment_filter=DeploymentFilter(
                name=DeploymentFilterName(any_=[workflow.name for workflow in scheduled])
            )
        )
        deployments_by_name = {deployment.name: deployment for deployment in deployments}

        # Whole minutes keep the count filters, and so their cache keys, the same for every request in a minute.
        window_end = now.replace(second=0, microsecond=0)
        window_start = window_end - SCHEDULED_SUMMARY_WINDOW
        pairs: list[tuple[WorkflowDefinition, DeploymentResponse]] = []
        for workflow in scheduled:
            deployment = deployments_by_name.get(workflow.name)
            if deployment is None:
                log.warning(f"Scheduled workflow '{workflow.name}' has no deployment and is left out of the summary")
                continue
            pairs.append((workflow, deployment))

        return list(
            await asyncio.gather(
                *(
                    self._summarize_one(
                        workflow=workflow, deployment=deployment, window_start=window_start, window_end=window_end
                    )
                    for workflow, deployment in pairs
                )
            )
        )

    async def _summarize_one(
        self,
        workflow: WorkflowDefinition,
        deployment: DeploymentResponse,
        window_start: datetime,
        window_end: datetime,
    ) -> ScheduledWorkflowSummary:
        latest_runs, failed_count, cancelled_count = await asyncio.gather(
            self.flow_run_reader.read_flow_runs(
                flow_run_filter=FlowRunFilter(
                    deployment_id=FlowRunFilterDeploymentId(any_=[deployment.id]),
                    # A late run that is still scheduled stays eligible, because it is the sign of a stalled flow.
                    expected_start_time=FlowRunFilterExpectedStartTime(before_=window_end),
                ),
                limit=1,
                sort=FlowRunSort.EXPECTED_START_TIME_DESC,
            ),
            self._count(deployment_id=deployment.id, states=FAILED_STATE_TYPES, start=window_start, end=window_end),
            self._count(deployment_id=deployment.id, states=CANCELLED_STATE_TYPES, start=window_start, end=window_end),
        )

        return ScheduledWorkflowSummary(
            name=workflow.name,
            workflow_type=workflow.type,
            schedules=[
                schedule.schedule.cron
                for schedule in deployment.schedules
                if schedule.active and isinstance(schedule.schedule, CronSchedule)
            ],
            paused=bool(deployment.paused),
            latest_run=self._to_run(latest_runs[0]) if latest_runs else None,
            failed_count=failed_count,
            cancelled_count=cancelled_count,
            window_start=window_start,
            window_end=window_end,
        )

    async def _count(self, deployment_id: UUID, states: list[StateType], start: datetime, end: datetime) -> int:
        return await self.counter.count(
            flow_run_filter=FlowRunFilter(
                deployment_id=FlowRunFilterDeploymentId(any_=[deployment_id]),
                expected_start_time=FlowRunFilterExpectedStartTime(after_=start, before_=end),
                state=FlowRunFilterState(type=FlowRunFilterStateType(any_=states)),
            )
        )

    @staticmethod
    def _to_run(flow_run: FlowRun) -> ScheduledWorkflowRun:
        return ScheduledWorkflowRun(
            id=flow_run.id,
            state=flow_run.state_type,
            expected_start_time=flow_run.expected_start_time,
            start_time=flow_run.start_time,
        )


async def build_scheduled_workflow_summary_service(client: PrefectClient) -> ScheduledWorkflowSummaryService:
    cache = await get_cache()
    prefect = PrefectClientAdapter(client)
    return ScheduledWorkflowSummaryService(
        deployment_reader=prefect,
        flow_run_reader=prefect,
        counter=FlowRunCounter(client=prefect, cache=cache, cache_key_builder=FlowRunCountCacheKeyBuilder()),
    )
