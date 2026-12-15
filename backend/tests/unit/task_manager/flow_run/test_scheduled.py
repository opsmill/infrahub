from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from prefect.client.schemas.filters import DeploymentFilter, FlowFilter, FlowRunFilter
from prefect.client.schemas.objects import DeploymentSchedule, FlowRun, State, StateType
from prefect.client.schemas.responses import DeploymentResponse
from prefect.client.schemas.schedules import CronSchedule
from prefect.client.schemas.sorting import FlowRunSort
from structlog.testing import capture_logs

from infrahub.task_manager.flow_run.scheduled import (
    SCHEDULED_SUMMARY_WINDOW,
    ScheduledWorkflowSummaryService,
)
from infrahub.workflows.constants import WorkflowType
from infrahub.workflows.models import WorkflowDefinition

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def make_workflow(
    name: str, workflow_type: WorkflowType = WorkflowType.INTERNAL, cron: str | None = "* * * * *"
) -> WorkflowDefinition:
    return WorkflowDefinition(
        name=name, type=workflow_type, module="infrahub.tasks.dummy", function="dummy_flow", cron=cron
    )


def make_deployment(name: str, crons: list[str], paused: bool = False, active: bool = True) -> DeploymentResponse:
    deployment_id = uuid4()
    return DeploymentResponse(
        id=deployment_id,
        name=name,
        flow_id=uuid4(),
        paused=paused,
        labels={},
        schedules=[
            DeploymentSchedule(deployment_id=deployment_id, schedule=CronSchedule(cron=cron), active=active)
            for cron in crons
        ],
    )


class FakeDeploymentReader:
    def __init__(self, deployments: list[DeploymentResponse]) -> None:
        self.deployments = deployments
        self.calls: list[DeploymentFilter] = []

    async def read_deployments(self, deployment_filter: DeploymentFilter) -> list[DeploymentResponse]:
        self.calls.append(deployment_filter)
        assert deployment_filter.name is not None
        names = deployment_filter.name.any_ or []
        return [deployment for deployment in self.deployments if deployment.name in names]


class FakeFlowRunReader:
    def __init__(self, latest_runs: dict[UUID, FlowRun]) -> None:
        self.latest_runs = latest_runs
        self.calls: list[dict[str, Any]] = []

    async def read_flow_runs(
        self,
        flow_filter: FlowFilter | None = None,
        flow_run_filter: FlowRunFilter | None = None,
        limit: int | None = None,
        offset: int = 0,
        sort: FlowRunSort | None = None,
    ) -> list[FlowRun]:
        self.calls.append({"flow_run_filter": flow_run_filter, "limit": limit, "sort": sort})
        assert flow_run_filter is not None
        assert flow_run_filter.deployment_id is not None
        deployment_id = (flow_run_filter.deployment_id.any_ or [])[0]
        run = self.latest_runs.get(deployment_id)
        return [run] if run else []


class FakeCounter:
    def __init__(self, counts: dict[tuple[UUID, frozenset[StateType]], int]) -> None:
        self.counts = counts
        self.calls: list[FlowRunFilter] = []

    async def count(self, flow_filter: FlowFilter | None = None, flow_run_filter: FlowRunFilter | None = None) -> int:
        assert flow_run_filter is not None
        self.calls.append(flow_run_filter)
        assert flow_run_filter.deployment_id is not None
        assert flow_run_filter.state is not None
        assert flow_run_filter.state.type is not None
        deployment_id = (flow_run_filter.deployment_id.any_ or [])[0]
        states = frozenset(flow_run_filter.state.type.any_ or [])
        return self.counts.get((deployment_id, states), 0)


def build_service(
    deployments: list[DeploymentResponse],
    latest_runs: dict[UUID, FlowRun] | None = None,
    counts: dict[tuple[UUID, frozenset[StateType]], int] | None = None,
) -> tuple[ScheduledWorkflowSummaryService, FakeFlowRunReader, FakeCounter]:
    reader = FakeFlowRunReader(latest_runs=latest_runs or {})
    counter = FakeCounter(counts=counts or {})
    service = ScheduledWorkflowSummaryService(
        deployment_reader=FakeDeploymentReader(deployments=deployments), flow_run_reader=reader, counter=counter
    )
    return service, reader, counter


class TestScheduledWorkflowSummaryService:
    async def test_only_scheduled_internal_workflows_are_summarized_in_name_order(self) -> None:
        workflows = [
            make_workflow("zeta-sync"),
            make_workflow("alpha-cleanup"),
            make_workflow("event-driven", cron=None),
            make_workflow("core-scheduled", workflow_type=WorkflowType.CORE),
        ]
        deployments = [
            make_deployment("zeta-sync", ["* * * * *"]),
            make_deployment("alpha-cleanup", ["*/5 * * * *"]),
            make_deployment("core-scheduled", ["0 1 * * *"]),
        ]
        service, _, _ = build_service(deployments=deployments)

        summaries = await service.summarize(workflows=workflows, now=NOW)

        assert [summary.name for summary in summaries] == ["alpha-cleanup", "zeta-sync"]
        assert {summary.workflow_type for summary in summaries} == {WorkflowType.INTERNAL}

    async def test_schedules_come_from_the_active_deployment_schedules(self) -> None:
        deployment = make_deployment("daily-send", ["42 2 * * *"])
        deployment.schedules.append(
            DeploymentSchedule(deployment_id=deployment.id, schedule=CronSchedule(cron="0 0 * * *"), active=False)
        )
        service, _, _ = build_service(deployments=[deployment])

        summaries = await service.summarize(workflows=[make_workflow("daily-send", cron="7 2 * * *")], now=NOW)

        assert summaries[0].schedules == ["42 2 * * *"]
        assert summaries[0].paused is False

    async def test_workflow_without_deployment_is_left_out_and_logged(self) -> None:
        service, _, _ = build_service(deployments=[make_deployment("deployed", ["* * * * *"])])

        with capture_logs() as logs:
            summaries = await service.summarize(
                workflows=[make_workflow("deployed"), make_workflow("not-deployed")], now=NOW
            )

        assert [summary.name for summary in summaries] == ["deployed"]
        assert [(entry["log_level"], entry["event"]) for entry in logs] == [
            ("warning", "Scheduled workflow 'not-deployed' has no deployment and is left out of the summary")
        ]

    async def test_failures_and_cancellations_are_counted_in_the_window(self) -> None:
        deployment = make_deployment("clean-up-deadlocks", ["* * * * *"])
        counts = {
            (deployment.id, frozenset({StateType.FAILED, StateType.CRASHED})): 3,
            (deployment.id, frozenset({StateType.CANCELLED})): 57,
        }
        service, _, counter = build_service(deployments=[deployment], counts=counts)

        summaries = await service.summarize(workflows=[make_workflow("clean-up-deadlocks")], now=NOW)

        assert summaries[0].failed_count == 3
        assert summaries[0].cancelled_count == 57
        assert summaries[0].window_start == NOW - timedelta(hours=24)
        assert summaries[0].window_end == NOW
        assert len(counter.calls) == 2
        for flow_run_filter in counter.calls:
            assert flow_run_filter.expected_start_time is not None
            assert flow_run_filter.expected_start_time.after_ == NOW - SCHEDULED_SUMMARY_WINDOW
            assert flow_run_filter.expected_start_time.before_ == NOW

    async def test_latest_run_is_the_most_recent_due_run(self) -> None:
        deployment = make_deployment("git_repositories_sync", ["* * * * *"])
        run = FlowRun(
            flow_id=uuid4(),
            name="run",
            deployment_id=deployment.id,
            state=State(type=StateType.CANCELLED),
            state_type=StateType.CANCELLED,
            expected_start_time=NOW - timedelta(minutes=1),
        )
        service, reader, _ = build_service(deployments=[deployment], latest_runs={deployment.id: run})

        summaries = await service.summarize(workflows=[make_workflow("git_repositories_sync")], now=NOW)

        latest = summaries[0].latest_run
        assert latest is not None
        assert latest.id == run.id
        assert latest.state == StateType.CANCELLED
        assert latest.expected_start_time == NOW - timedelta(minutes=1)
        assert latest.start_time is None

        flow_run_filter = reader.calls[0]["flow_run_filter"]
        assert reader.calls[0]["limit"] == 1
        assert reader.calls[0]["sort"] == FlowRunSort.EXPECTED_START_TIME_DESC
        assert flow_run_filter.expected_start_time.before_ == NOW
        assert flow_run_filter.state is None

    async def test_the_window_ends_on_the_minute_so_requests_in_one_minute_share_their_counts(self) -> None:
        deployment = make_deployment("clean-up-deadlocks", ["* * * * *"])
        service, reader, counter = build_service(deployments=[deployment])

        early = await service.summarize(workflows=[make_workflow("clean-up-deadlocks")], now=NOW + timedelta(seconds=5))
        late = await service.summarize(workflows=[make_workflow("clean-up-deadlocks")], now=NOW + timedelta(seconds=50))

        assert early[0].window_end == NOW
        assert late[0].window_end == NOW
        assert early[0].window_start == NOW - SCHEDULED_SUMMARY_WINDOW
        assert counter.calls[:2] == counter.calls[2:]
        assert reader.calls[0]["flow_run_filter"].expected_start_time.before_ == NOW

    async def test_latest_run_is_none_when_the_flow_has_not_run(self) -> None:
        service, _, _ = build_service(deployments=[make_deployment("anonymous_telemetry_send", ["3 2 * * *"])])

        summaries = await service.summarize(workflows=[make_workflow("anonymous_telemetry_send")], now=NOW)

        assert summaries[0].latest_run is None
        assert summaries[0].failed_count == 0
        assert summaries[0].cancelled_count == 0
