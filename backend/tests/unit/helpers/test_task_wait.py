from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from infrahub_sdk.task.models import TaskFilter, TaskState

from tests.helpers.task_wait import wait_for_all_tasks_to_be_completed

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient


async def test_task_wait_checks_active_states_before_waiting() -> None:
    filters_seen: list[TaskFilter] = []

    async def count(*, filters: TaskFilter) -> int:
        filters_seen.append(filters)
        return 0

    client = cast("InfrahubClient", SimpleNamespace(task=SimpleNamespace(count=count)))
    await wait_for_all_tasks_to_be_completed(client)

    assert filters_seen == [TaskFilter(state=[TaskState.PENDING, TaskState.RUNNING, TaskState.SCHEDULED])]


async def test_task_wait_times_out_if_tasks_remain_active() -> None:
    async def count(*, filters: TaskFilter) -> int:
        return 1

    client = cast("InfrahubClient", SimpleNamespace(task=SimpleNamespace(count=count)))
    with pytest.raises(TimeoutError):
        await wait_for_all_tasks_to_be_completed(client, timeout_seconds=0.01)


async def test_task_wait_rechecks_until_tasks_complete() -> None:
    counts = iter([1, 0])
    filters_seen: list[TaskFilter] = []

    async def count(*, filters: TaskFilter) -> int:
        filters_seen.append(filters)
        return next(counts)

    client = cast("InfrahubClient", SimpleNamespace(task=SimpleNamespace(count=count)))
    await wait_for_all_tasks_to_be_completed(client, poll_interval_seconds=0)

    assert filters_seen == [TaskFilter(state=[TaskState.PENDING, TaskState.RUNNING, TaskState.SCHEDULED])] * 2
