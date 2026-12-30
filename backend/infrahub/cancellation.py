from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING, Any

import anyio

from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Coroutine

log = get_logger()


async def finish_despite_cancellation[T](work: Coroutine[Any, Any, T], *, failure_event: str, **log_fields: str) -> T:
    """Run `work` in a task that a cancellation of the caller does not cancel, and raise the cancellation once it ends.

    When the caller was cancelled and `work` raised, the caller receives the cancellation, so the error is logged as
    `failure_event` with `log_fields`.

    Raises:
        CancelledError: When the caller is cancelled, after `work` ended.

    """
    task = asyncio.create_task(work)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # An anyio 4 cancel scope cancels again at every await; the shield stops that from waking this loop each time.
        with anyio.CancelScope(shield=True):
            while not task.done():
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.wait({task})
        error = task.exception()
        if error is not None:
            log.error(failure_event, exc_info=error, **log_fields)
        raise
