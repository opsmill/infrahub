from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from infrahub_sdk.task.models import TaskFilter, TaskState

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

TASK_WAIT_TIMEOUT_SECONDS = 120
TASK_POLL_INTERVAL_SECONDS = 1


async def wait_for_all_tasks_to_be_completed(
    client: InfrahubClient,
    *,
    timeout_seconds: float = TASK_WAIT_TIMEOUT_SECONDS,
    poll_interval_seconds: float = TASK_POLL_INTERVAL_SECONDS,
) -> None:
    async with asyncio.timeout(timeout_seconds):
        while (  # noqa: ASYNC110
            await client.task.count(
                filters=TaskFilter(state=[TaskState.PENDING, TaskState.RUNNING, TaskState.SCHEDULED])
            )
            > 0
        ):
            await asyncio.sleep(poll_interval_seconds)
