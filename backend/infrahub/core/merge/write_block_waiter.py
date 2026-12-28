from __future__ import annotations

from typing import TYPE_CHECKING

from .write_blocker import MergeProtectionState

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from .write_blocker import MergeWriteBlocker

WRITE_BLOCK_POLL_SECONDS: int = 5
WRITE_BLOCK_WAIT_LIMIT_SECONDS: int = 60 * 60


class MergeWriteBlockWaiter:
    """Wait until no merge blocks the writes to the default branch."""

    def __init__(self, merge_write_blocker: MergeWriteBlocker, sleep: Callable[[float], Awaitable[None]]) -> None:
        self.merge_write_blocker = merge_write_blocker
        self.sleep = sleep

    async def wait(self) -> bool:
        """Return whether the writes are allowed again.

        They are not when the merge failed and waits for its recovery, or when a merge still runs at the time limit.
        """
        for _ in range(WRITE_BLOCK_WAIT_LIMIT_SECONDS // WRITE_BLOCK_POLL_SECONDS):
            # Sleeping before the first check keeps a caller that is rejected again and again from looping at full speed.
            await self.sleep(WRITE_BLOCK_POLL_SECONDS)
            protection = await self.merge_write_blocker.get()
            if protection is None:
                return True
            if protection.state is MergeProtectionState.MERGE_FAILED:
                return False
        return False
