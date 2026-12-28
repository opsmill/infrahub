from __future__ import annotations

import logging
from dataclasses import dataclass

import pytest

from infrahub.core.merge.write_block_waiter import MergeWriteBlockWaiter, WriteBlockWaitOutcome
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from tests.adapters.cache import MemoryCache

MERGING_BRANCH = "other-branch"


@dataclass(frozen=True, kw_only=True)
class WaitCase:
    name: str
    states: tuple[MergeProtectionState | None, ...]
    """The state of the write block during each sleep; the last one stays."""
    failed_reads: int = 0
    """How many reads of the write block fail before one succeeds."""
    expected_outcome: WriteBlockWaitOutcome
    expected_waited_seconds: int


WAIT_CASES = [
    WaitCase(
        name="merge_already_ended",
        states=(None,),
        expected_outcome=WriteBlockWaitOutcome.LIFTED,
        expected_waited_seconds=5,
    ),
    WaitCase(
        name="merge_ends_during_the_wait",
        states=(MergeProtectionState.MERGING, MergeProtectionState.MERGING, None),
        expected_outcome=WriteBlockWaitOutcome.LIFTED,
        expected_waited_seconds=15,
    ),
    WaitCase(
        name="merge_fails_during_the_wait",
        states=(MergeProtectionState.MERGING, MergeProtectionState.MERGE_FAILED),
        expected_outcome=WriteBlockWaitOutcome.MERGE_FAILED,
        expected_waited_seconds=10,
    ),
    WaitCase(
        name="merge_still_runs_at_the_time_limit",
        states=(MergeProtectionState.MERGING,),
        expected_outcome=WriteBlockWaitOutcome.TIME_LIMIT,
        expected_waited_seconds=3600,
    ),
    WaitCase(
        name="failed_read_is_tried_again",
        states=(MergeProtectionState.MERGING, None),
        failed_reads=1,
        expected_outcome=WriteBlockWaitOutcome.LIFTED,
        expected_waited_seconds=10,
    ),
    WaitCase(
        name="write_block_cannot_be_read_until_the_time_limit",
        states=(None,),
        failed_reads=720,
        expected_outcome=WriteBlockWaitOutcome.TIME_LIMIT,
        expected_waited_seconds=3600,
    ),
]


class FailingReadsCache(MemoryCache):
    """A memory cache whose first reads time out."""

    def __init__(self, failed_reads: int) -> None:
        super().__init__()
        self.remaining_failures = failed_reads

    async def get(self, key: str) -> str | None:
        if self.remaining_failures:
            self.remaining_failures -= 1
            raise TimeoutError("cache read timed out")
        return await super().get(key=key)


class ScriptedMergeSleep:
    """Return at once, and move the write block to its next state on each call."""

    def __init__(self, merge_write_blocker: MergeWriteBlocker, states: tuple[MergeProtectionState | None, ...]) -> None:
        self.merge_write_blocker = merge_write_blocker
        self.states = states
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        state = self.states[min(len(self.delays), len(self.states) - 1)]
        self.delays.append(delay)
        if state is None:
            await self.merge_write_blocker.delete()
        else:
            await self.merge_write_blocker.set(branch=MERGING_BRANCH, state=state)


@pytest.mark.parametrize("case", WAIT_CASES, ids=lambda case: case.name)
async def test_wait_ends_with_the_write_block(case: WaitCase) -> None:
    merge_write_blocker = MergeWriteBlocker(cache=FailingReadsCache(failed_reads=case.failed_reads))
    sleep = ScriptedMergeSleep(merge_write_blocker=merge_write_blocker, states=case.states)
    waiter = MergeWriteBlockWaiter(merge_write_blocker=merge_write_blocker, sleep=sleep, log=logging.getLogger("test"))

    assert await waiter.wait() is case.expected_outcome
    assert sum(sleep.delays) == case.expected_waited_seconds
