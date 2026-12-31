from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Protocol

from prefect.client.schemas.filters import (
    FlowRunFilter,
    FlowRunFilterId,
    FlowRunFilterState,
    FlowRunFilterStateType,
)
from prefect.client.schemas.objects import StateType

from infrahub.exceptions import WorkflowOrchestrationError

if TYPE_CHECKING:
    from uuid import UUID

    from prefect.client.schemas.objects import FlowRun

FINAL_STATE_TYPES = [StateType.COMPLETED, StateType.FAILED, StateType.CRASHED, StateType.CANCELLED]
# The Prefect API returns at most 200 flow runs per request.
READ_PAGE_SIZE = 200
# Only this many polls apart, because reading unfinished runs returns each of them whole, parameters included.
POLLS_PER_DELETED_RUN_CHECK = 10


class FlowRunReader(Protocol):
    """The part of the Prefect client the follower reads flow runs with."""

    async def read_flow_runs(
        self, *, flow_run_filter: FlowRunFilter | None = None, limit: int | None = None
    ) -> list[FlowRun]: ...


class FlowRunFollower:
    """Follow every flow run awaited through one Prefect client, reading them all at each poll in pages of 200."""

    def __init__(self, client: FlowRunReader, poll_interval: float) -> None:
        self._client = client
        self._poll_interval = poll_interval
        self._waiters: dict[UUID, asyncio.Future[FlowRun]] = {}
        self._poller: asyncio.Task[None] | None = None

    async def wait(self, flow_run_id: UUID) -> FlowRun:
        """Return the flow run once it reaches a final state.

        Raises:
            WorkflowOrchestrationError: The flow run was deleted before its final state was read.
            Exception: Whatever reading the flow runs raised, once the client has given up on its retries.

        """
        future: asyncio.Future[FlowRun] = asyncio.get_running_loop().create_future()
        self._waiters[flow_run_id] = future
        if self._poller is None or self._poller.done():
            self._poller = asyncio.create_task(self._poll())
        try:
            return await future
        finally:
            self._waiters.pop(flow_run_id, None)

    async def _poll(self) -> None:
        polls = 0
        while self._waiters:
            await asyncio.sleep(self._poll_interval)
            polls += 1
            check_deleted = polls % POLLS_PER_DELETED_RUN_CHECK == 0
            flow_run_ids = list(self._waiters)
            try:
                flow_runs = await self._read_runs(flow_run_ids=flow_run_ids, final_only=not check_deleted)
            # Poller boundary: every waiter must receive the read failure, or it would wait forever.
            except Exception as exc:  # noqa: BLE001
                for future in self._waiters.values():
                    if not future.done():
                        future.set_exception(exc)
                return
            for flow_run in flow_runs:
                waiter = self._waiters.get(flow_run.id)
                if waiter is not None and not waiter.done() and flow_run.state_type in FINAL_STATE_TYPES:
                    waiter.set_result(flow_run)
            if check_deleted:
                self._fail_deleted_runs(flow_run_ids=set(flow_run_ids) - {flow_run.id for flow_run in flow_runs})

    def _fail_deleted_runs(self, flow_run_ids: set[UUID]) -> None:
        for flow_run_id in flow_run_ids:
            waiter = self._waiters.get(flow_run_id)
            if waiter is not None and not waiter.done():
                waiter.set_exception(
                    WorkflowOrchestrationError(
                        f"The flow run {flow_run_id} was deleted from the task manager before its final state was read, "
                        "so its result is not known."
                    )
                )

    async def _read_runs(self, flow_run_ids: list[UUID], final_only: bool) -> list[FlowRun]:
        state = FlowRunFilterState(type=FlowRunFilterStateType(any_=FINAL_STATE_TYPES)) if final_only else None
        flow_runs: list[FlowRun] = []
        for start in range(0, len(flow_run_ids), READ_PAGE_SIZE):
            flow_runs.extend(
                await self._client.read_flow_runs(
                    flow_run_filter=FlowRunFilter(
                        id=FlowRunFilterId(any_=flow_run_ids[start : start + READ_PAGE_SIZE]),
                        state=state,
                    ),
                    limit=READ_PAGE_SIZE,
                )
            )
        return flow_runs
