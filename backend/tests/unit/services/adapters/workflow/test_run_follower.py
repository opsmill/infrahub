import asyncio
from uuid import UUID, uuid4

import pytest
from prefect.client.schemas.filters import FlowRunFilter
from prefect.client.schemas.objects import FlowRun, StateType

from infrahub.exceptions import WorkflowOrchestrationError
from infrahub.services.adapters.workflow.run_follower import (
    POLLS_PER_DELETED_RUN_CHECK,
    READ_PAGE_SIZE,
    FlowRunFollower,
)


class FinishingRunsReader:
    """Reports each followed run as final once it has been read `polls_until_final` times, and records every read.

    An unfinished run is reported only by a read of any state, and a run of `deleted_ids` by none.
    """

    def __init__(self, polls_until_final: int = 1, deleted_ids: frozenset[UUID] = frozenset()) -> None:
        self.polls_until_final = polls_until_final
        self.deleted_ids = deleted_ids
        self.reads: list[list[UUID]] = []
        self._times_read: dict[UUID, int] = {}

    async def read_flow_runs(
        self, *, flow_run_filter: FlowRunFilter | None = None, limit: int | None = None
    ) -> list[FlowRun]:
        assert flow_run_filter is not None
        assert flow_run_filter.id is not None
        ids = list(flow_run_filter.id.any_ or [])
        assert limit is not None
        assert len(ids) <= limit
        self.reads.append(ids)
        flow_runs = []
        for flow_run_id in ids:
            if flow_run_id in self.deleted_ids:
                continue
            self._times_read[flow_run_id] = self._times_read.get(flow_run_id, 0) + 1
            finished = self._times_read[flow_run_id] >= self.polls_until_final
            if finished or flow_run_filter.state is None:
                state_type = StateType.COMPLETED if finished else StateType.RUNNING
                flow_runs.append(FlowRun(id=flow_run_id, flow_id=uuid4(), state_type=state_type))
        return flow_runs


class UnreachableReader:
    async def read_flow_runs(
        self, *, flow_run_filter: FlowRunFilter | None = None, limit: int | None = None
    ) -> list[FlowRun]:
        raise ConnectionError("task manager unreachable")


async def test_each_poll_reads_all_followed_runs_in_pages() -> None:
    reader = FinishingRunsReader(polls_until_final=2)
    follower = FlowRunFollower(client=reader, poll_interval=0)
    flow_run_ids = [uuid4() for _ in range(2 * READ_PAGE_SIZE + 50)]

    flow_runs = await asyncio.gather(*(follower.wait(flow_run_id=flow_run_id) for flow_run_id in flow_run_ids))

    assert [flow_run.id for flow_run in flow_runs] == flow_run_ids
    assert [len(ids) for ids in reader.reads] == [READ_PAGE_SIZE, READ_PAGE_SIZE, 50] * 2


async def test_a_read_error_fails_every_followed_run() -> None:
    follower = FlowRunFollower(client=UnreachableReader(), poll_interval=0)

    results = await asyncio.gather(
        *(follower.wait(flow_run_id=uuid4()) for _ in range(3)),
        return_exceptions=True,
    )

    assert all(isinstance(result, ConnectionError) for result in results)


async def test_a_deleted_run_fails_its_wait_while_an_unfinished_run_is_still_followed() -> None:
    deleted, unfinished = uuid4(), uuid4()
    reader = FinishingRunsReader(
        polls_until_final=2 * POLLS_PER_DELETED_RUN_CHECK + 1, deleted_ids=frozenset({deleted})
    )
    follower = FlowRunFollower(client=reader, poll_interval=0)

    unfinished_wait = asyncio.create_task(follower.wait(flow_run_id=unfinished))
    with pytest.raises(
        WorkflowOrchestrationError,
        match=rf"^The flow run {deleted} was deleted from the task manager before its final state was read, "
        r"so its result is not known\.$",
    ):
        await asyncio.wait_for(follower.wait(flow_run_id=deleted), timeout=5)

    assert (await asyncio.wait_for(unfinished_wait, timeout=5)).id == unfinished


async def test_a_run_followed_after_the_previous_ones_ended_is_still_followed() -> None:
    follower = FlowRunFollower(client=FinishingRunsReader(), poll_interval=0)
    first, second = uuid4(), uuid4()

    assert (await follower.wait(flow_run_id=first)).id == first
    assert (await asyncio.wait_for(follower.wait(flow_run_id=second), timeout=5)).id == second


async def test_a_cancelled_wait_stops_being_followed() -> None:
    reader = FinishingRunsReader(polls_until_final=1_000_000)
    follower = FlowRunFollower(client=reader, poll_interval=0)
    wait = asyncio.create_task(follower.wait(flow_run_id=uuid4()))
    await asyncio.sleep(0.01)

    wait.cancel()
    with pytest.raises(asyncio.CancelledError):
        await wait
    reads_after_cancel = len(reader.reads)
    await asyncio.sleep(0.01)

    assert len(reader.reads) <= reads_after_cancel + 1
