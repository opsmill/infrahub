from __future__ import annotations

import asyncio
import contextvars
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from infrahub import lock
from tests.helpers.constants import LOCK_WAIT_TIMEOUT_SECONDS

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from tests.adapters.lock import LockTimeline


async def wait_until_waiting(timeline: LockTimeline, name: str) -> None:
    """Return once exactly one caller waits for the lock `name`.

    Raises:
        TimeoutError: When no caller waits for the lock within the lock wait limit of the tests.

    """

    async def _poll() -> None:
        while timeline.waiting(name) != 1:  # noqa: ASYNC110
            await asyncio.sleep(0.01)

    await asyncio.wait_for(_poll(), timeout=LOCK_WAIT_TIMEOUT_SECONDS)


@asynccontextmanager
async def graph_lock_held_by_another_task() -> AsyncGenerator[asyncio.Event]:
    """Hold the global graph lock from another task until the caller sets the yielded event, or until the exit."""
    graph_lock_held = asyncio.Event()
    release_graph_lock = asyncio.Event()

    async def hold_graph_lock() -> None:
        async with lock.registry.global_graph_lock():
            graph_lock_held.set()
            await release_graph_lock.wait()

    # A task of its own context, so that the code under test does not share its hold of the lock.
    holder_task = asyncio.create_task(hold_graph_lock(), context=contextvars.Context())
    await asyncio.wait_for(graph_lock_held.wait(), timeout=LOCK_WAIT_TIMEOUT_SECONDS)
    try:
        yield release_graph_lock
    finally:
        release_graph_lock.set()
        await holder_task
