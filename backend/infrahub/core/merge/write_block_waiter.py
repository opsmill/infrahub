from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.utils import InfrahubStringEnum

from .write_blocker import MergeProtectionState

if TYPE_CHECKING:
    import logging
    from collections.abc import Awaitable, Callable

    from .write_blocker import MergeWriteBlocker

WRITE_BLOCK_POLL_SECONDS: int = 5
WRITE_BLOCK_WAIT_LIMIT_SECONDS: int = 60 * 60


class WriteBlockWaitOutcome(InfrahubStringEnum):
    LIFTED = "lifted"
    MERGE_FAILED = "merge-failed"
    TIME_LIMIT = "time-limit"


class MergeWriteBlockWaiter:
    """Wait until no merge blocks the writes to the default branch."""

    def __init__(
        self,
        merge_write_blocker: MergeWriteBlocker,
        sleep: Callable[[float], Awaitable[None]],
        log: logging.Logger | logging.LoggerAdapter[logging.Logger],
    ) -> None:
        self.merge_write_blocker = merge_write_blocker
        self.sleep = sleep
        self.log = log

    async def wait(self) -> WriteBlockWaitOutcome:
        """Return why the wait ended.

        A read of the write block that fails is logged and tried again until the time limit.
        """
        for _ in range(WRITE_BLOCK_WAIT_LIMIT_SECONDS // WRITE_BLOCK_POLL_SECONDS):
            # Sleeping before the first read keeps a caller that is rejected again and again from looping at full speed.
            await self.sleep(WRITE_BLOCK_POLL_SECONDS)
            try:
                protection = await self.merge_write_blocker.get()
            # Each cache backend raises its own errors, and none of them tells whether a merge still runs.
            except Exception as exc:  # noqa: BLE001
                self.log.warning(f"Unable to read whether a merge blocks the writes, trying again: {exc!r}")
                continue
            if protection is None:
                return WriteBlockWaitOutcome.LIFTED
            if protection.state is MergeProtectionState.MERGE_FAILED:
                return WriteBlockWaitOutcome.MERGE_FAILED
        return WriteBlockWaitOutcome.TIME_LIMIT
