import logging
from collections.abc import Iterable
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from prefect.client.schemas.filters import FlowFilter, FlowRunFilter
from prefect.client.schemas.objects import TERMINAL_STATES, FlowRun
from prefect.client.schemas.sorting import FlowRunSort

from infrahub.log import get_run_logger
from infrahub.task_manager.flow_run.branch_cleanup import BranchFlowRunDetacher
from infrahub.task_manager.flow_run.filters import FlowRunFilterBuilder
from infrahub.task_manager.flow_run.prefect_client import BranchCleanupPrefectClient

BRANCH_NAME = "feature-x"
BRANCH_TAG = "infrahub.app/branch/feature-x"
DELETED_BRANCH_TAG = "infrahub.app/deleted-branch/feature-x"
CUTOFF = datetime(2026, 3, 2, 12, 0, tzinfo=UTC)
LOGGER_NAME = "infrahub.tasks"


def make_run(tags: list[str] | None = None) -> FlowRun:
    return FlowRun(flow_id=uuid4(), name="run", tags=tags or ["infrahub.app", BRANCH_TAG])


class InMemoryDetachClient:
    """A faithful in-memory client: a run that lost a required tag no longer matches the filter on the next read."""

    def __init__(self, flow_runs: list[FlowRun] | None = None) -> None:
        self.runs: list[FlowRun] = list(flow_runs or [])
        self.read_filters: list[FlowRunFilter | None] = []
        self.updated: list[UUID] = []

    async def read_flow_runs(
        self,
        flow_filter: FlowFilter | None = None,
        flow_run_filter: FlowRunFilter | None = None,
        limit: int | None = None,
        offset: int = 0,
        sort: FlowRunSort | None = None,
    ) -> list[FlowRun]:
        self.read_filters.append(flow_run_filter)
        assert flow_run_filter is not None
        assert flow_run_filter.tags is not None
        required_tags = set(flow_run_filter.tags.all_ or [])
        return [run for run in self.runs if required_tags.issubset(run.tags)][:limit]

    async def replace_flow_run_tags(self, flow_run_id: UUID, tags: list[str]) -> None:
        self.updated.append(flow_run_id)
        self.runs = [run.model_copy(update={"tags": tags}) if run.id == flow_run_id else run for run in self.runs]

    def tags_by_id(self) -> dict[UUID, list[str]]:
        return {run.id: run.tags for run in self.runs}


class FailingUpdateDetachClient(InMemoryDetachClient):
    """Updates raise for the given ids, so those runs keep the branch tag and keep being returned."""

    def __init__(self, flow_runs: list[FlowRun], failing_ids: Iterable[UUID]) -> None:
        super().__init__(flow_runs)
        self.failing_ids = set(failing_ids)
        self.update_attempts: list[UUID] = []

    async def replace_flow_run_tags(self, flow_run_id: UUID, tags: list[str]) -> None:
        self.update_attempts.append(flow_run_id)
        if flow_run_id in self.failing_ids:
            raise RuntimeError("update boom")
        await super().replace_flow_run_tags(flow_run_id=flow_run_id, tags=tags)


class FailingReadDetachClient(InMemoryDetachClient):
    """Every read raises, standing in for a Prefect backend that is unreachable."""

    async def read_flow_runs(
        self,
        flow_filter: FlowFilter | None = None,
        flow_run_filter: FlowRunFilter | None = None,
        limit: int | None = None,
        offset: int = 0,
        sort: FlowRunSort | None = None,
    ) -> list[FlowRun]:
        raise RuntimeError("read boom")


class PersistingTagDetachClient(InMemoryDetachClient):
    """replace_flow_run_tags reports success but the tags stay, as under eventual consistency."""

    async def replace_flow_run_tags(self, flow_run_id: UUID, tags: list[str]) -> None:
        self.updated.append(flow_run_id)


class ReadFailsAfterFirstDetachClient(InMemoryDetachClient):
    """The first read (and its updates) succeed; the re-read that would confirm the updates fails."""

    def __init__(self, flow_runs: list[FlowRun]) -> None:
        super().__init__(flow_runs)
        self._reads = 0

    async def read_flow_runs(
        self,
        flow_filter: FlowFilter | None = None,
        flow_run_filter: FlowRunFilter | None = None,
        limit: int | None = None,
        offset: int = 0,
        sort: FlowRunSort | None = None,
    ) -> list[FlowRun]:
        self._reads += 1
        if self._reads >= 2:
            raise RuntimeError("read boom")
        return await super().read_flow_runs(flow_run_filter=flow_run_filter, limit=limit)


async def _detach(client: BranchCleanupPrefectClient, batch_size: int = 100) -> None:
    detacher = BranchFlowRunDetacher(
        client=client, filter_builder=FlowRunFilterBuilder(), log=get_run_logger(), batch_size=batch_size
    )
    await detacher.detach_for_branch(branch_name=BRANCH_NAME, expected_start_before=CUTOFF)


def _messages(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == LOGGER_NAME and record.levelno == level]


class TestBranchFlowRunDetacher:
    async def test_replaces_the_branch_tag_and_keeps_every_other_tag(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO, logger=LOGGER_NAME)
        plain = make_run()
        tagged = make_run(
            tags=[
                "infrahub.app",
                BRANCH_TAG,
                "infrahub.app/branch/main",
                "infrahub.app/node/node-1",
                "infrahub.app/workflow-type/user",
            ]
        )
        client = InMemoryDetachClient(flow_runs=[plain, tagged])

        await _detach(client)

        assert client.tags_by_id() == {
            plain.id: ["infrahub.app", DELETED_BRANCH_TAG],
            tagged.id: [
                "infrahub.app",
                DELETED_BRANCH_TAG,
                "infrahub.app/branch/main",
                "infrahub.app/node/node-1",
                "infrahub.app/workflow-type/user",
            ],
        }
        assert _messages(caplog, logging.WARNING) == []
        assert _messages(caplog, logging.INFO) == ["Detached 2 flow run(s) from deleted branch 'feature-x'"]

    async def test_selects_the_settled_runs_of_the_branch_expected_to_start_before_the_cutoff(self) -> None:
        client = InMemoryDetachClient()

        await _detach(client)

        assert len(client.read_filters) == 1
        flow_run_filter = client.read_filters[0]
        assert flow_run_filter is not None
        assert flow_run_filter.tags is not None
        assert flow_run_filter.tags.all_ == ["infrahub.app", BRANCH_TAG]
        assert flow_run_filter.state is not None
        assert flow_run_filter.state.type is not None
        assert flow_run_filter.state.type.any_ is not None
        assert set(flow_run_filter.state.type.any_) == set(TERMINAL_STATES)
        assert flow_run_filter.expected_start_time is not None
        assert flow_run_filter.expected_start_time.before_ == CUTOFF
        assert flow_run_filter.expected_start_time.after_ is None

    async def test_pages_through_multiple_batches(self) -> None:
        runs = [make_run() for _ in range(3)]
        client = InMemoryDetachClient(flow_runs=runs)

        await _detach(client, batch_size=2)

        assert client.updated == [run.id for run in runs]
        # Reads: batch of 2, batch of 1, then an empty read that ends the loop.
        assert len(client.read_filters) == 3

    async def test_a_failing_update_is_isolated_and_the_rest_still_detach(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO, logger=LOGGER_NAME)
        runs = [make_run() for _ in range(3)]
        client = FailingUpdateDetachClient(flow_runs=runs, failing_ids=[runs[1].id])

        await _detach(client)

        assert client.updated == [runs[0].id, runs[2].id]
        # The stuck run is retried once on the next read, then the no-progress guard stops the loop.
        assert client.update_attempts == [runs[0].id, runs[1].id, runs[2].id, runs[1].id]
        failure = f"Failed to detach flow run {runs[1].id} from deleted branch 'feature-x': update boom"
        assert _messages(caplog, logging.WARNING) == [
            failure,
            failure,
            "Stopped detaching flow runs from deleted branch 'feature-x': 1 run(s) kept the branch tag",
        ]
        assert _messages(caplog, logging.INFO) == ["Detached 2 flow run(s) from deleted branch 'feature-x'"]

    async def test_never_loops_forever_when_no_run_can_be_updated(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO, logger=LOGGER_NAME)
        runs = [make_run() for _ in range(2)]
        client = FailingUpdateDetachClient(flow_runs=runs, failing_ids=[run.id for run in runs])

        await _detach(client)

        # Every run kept the branch tag, so the batch made no progress and the loop stopped after one pass.
        assert client.updated == []
        assert client.update_attempts == [run.id for run in runs]
        assert _messages(caplog, logging.WARNING) == [
            f"Failed to detach flow run {runs[0].id} from deleted branch 'feature-x': update boom",
            f"Failed to detach flow run {runs[1].id} from deleted branch 'feature-x': update boom",
            "Stopped detaching flow runs from deleted branch 'feature-x': 2 run(s) kept the branch tag",
        ]
        assert _messages(caplog, logging.INFO) == ["Detached 0 flow run(s) from deleted branch 'feature-x'"]

    async def test_stops_when_updates_report_success_but_the_tag_persists(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO, logger=LOGGER_NAME)
        runs = [make_run() for _ in range(2)]
        client = PersistingTagDetachClient(flow_runs=runs)

        await _detach(client)

        # The runs never lose the tag, so the loop stops instead of updating them forever, and the
        # count reflects that nothing was actually detached.
        assert client.updated == [run.id for run in runs]
        assert len(client.read_filters) == 2
        assert _messages(caplog, logging.WARNING) == [
            "Stopped detaching flow runs from deleted branch 'feature-x': 2 run(s) kept the branch tag"
        ]
        assert _messages(caplog, logging.INFO) == ["Detached 0 flow run(s) from deleted branch 'feature-x'"]

    async def test_counts_updates_when_the_confirming_read_fails(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO, logger=LOGGER_NAME)
        runs = [make_run() for _ in range(2)]
        client = ReadFailsAfterFirstDetachClient(flow_runs=runs)

        await _detach(client)

        # Both updates succeeded before the confirming re-read failed, so they are still counted.
        assert client.updated == [run.id for run in runs]
        assert _messages(caplog, logging.WARNING) == [
            "Failed to read flow runs for deleted branch 'feature-x': read boom"
        ]
        assert _messages(caplog, logging.INFO) == ["Detached 2 flow run(s) from deleted branch 'feature-x'"]

    async def test_a_read_failure_does_not_propagate(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO, logger=LOGGER_NAME)
        client = FailingReadDetachClient()

        await _detach(client)

        assert client.updated == []
        assert _messages(caplog, logging.WARNING) == [
            "Failed to read flow runs for deleted branch 'feature-x': read boom"
        ]
        assert _messages(caplog, logging.INFO) == []
