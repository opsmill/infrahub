from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from redis.exceptions import LockNotOwnedError

from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub.lock import InfrahubLock, InfrahubMultiLock

log = get_logger()


@asynccontextmanager
async def hold_lock(*, lock: InfrahubLock | InfrahubMultiLock, description: str) -> AsyncGenerator[None]:
    """Hold the lock for the block, and log a warning when the lock was lost before its release.

    A worker that misses its heartbeats can lose a lock that it holds. The release then raises nothing, so the result or
    the error of the block reaches the caller.

    Args:
        description: What the lock protects, for the warning.

    """
    await lock.acquire()
    try:
        yield
    finally:
        try:
            await lock.release()
        except LockNotOwnedError:
            log.warning("A lock was lost before its holder released it", lock=description)
