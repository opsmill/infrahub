from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.merge.write_block_waiter import MergeWriteBlockWaiter
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from tests.adapters.cache import MemoryCache

MERGING_BRANCH = "other-branch"


@dataclass(frozen=True, kw_only=True)
class WaitCase:
    name: str
    states: tuple[MergeProtectionState | None, ...]
    """The state of the write block during each sleep; the last one stays."""
    expected_writable: bool
    expected_waited_seconds: int


WAIT_CASES = [
    WaitCase(
        name="merge_already_ended",
        states=(None,),
        expected_writable=True,
        expected_waited_seconds=5,
    ),
    WaitCase(
        name="merge_ends_during_the_wait",
        states=(MergeProtectionState.MERGING, MergeProtectionState.MERGING, None),
        expected_writable=True,
        expected_waited_seconds=15,
    ),
    WaitCase(
        name="merge_fails_during_the_wait",
        states=(MergeProtectionState.MERGING, MergeProtectionState.MERGE_FAILED),
        expected_writable=False,
        expected_waited_seconds=10,
    ),
    WaitCase(
        name="merge_still_runs_at_the_time_limit",
        states=(MergeProtectionState.MERGING,),
        expected_writable=False,
        expected_waited_seconds=3600,
    ),
]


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
    merge_write_blocker = MergeWriteBlocker(cache=MemoryCache())
    sleep = ScriptedMergeSleep(merge_write_blocker=merge_write_blocker, states=case.states)
    waiter = MergeWriteBlockWaiter(merge_write_blocker=merge_write_blocker, sleep=sleep)

    assert await waiter.wait() is case.expected_writable
    assert sum(sleep.delays) == case.expected_waited_seconds
