from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

from infrahub.core.merge.source_write_lock import MergeSourceWriteLock
from infrahub.exceptions import MergeRefusedError
from infrahub.lock import InfrahubLockRegistry, InfrahubSharedLock
from tests.adapters.lock import LockAction, LockTimeline, RecordingLockRegistry

if TYPE_CHECKING:
    from collections.abc import Callable

BRANCH_NAME = "feature"
SHARED = f"merge_source_write.{BRANCH_NAME}:shared"
EXCLUSIVE = f"merge_source_write.{BRANCH_NAME}:exclusive"
# Bounds a wait that a regression would turn into a hang.
DEADLINE_SECONDS = 5


class NoWaitLockRegistry(InfrahubLockRegistry):
    """Local-only lock registry whose shared locks give up an exclusive request as soon as a holder is found."""

    def __init__(self) -> None:
        super().__init__(local_only=True)

    def _create_shared_lock(self, name: str) -> InfrahubSharedLock:
        return InfrahubSharedLock(
            name=name, mutex=self.get(name=name), store=self.shared_holder_store, ttl_seconds=60, wait_seconds=0
        )


async def _wait_until(condition: Callable[[], bool]) -> None:
    async def _poll() -> None:
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.01)

    await asyncio.wait_for(_poll(), timeout=DEADLINE_SECONDS)


def _seq(timeline: LockTimeline, name: str, action: LockAction) -> int:
    [seq] = [event.seq for event in timeline.events if event.name == name and event.action == action]
    return seq


class WriteInProgress:
    """A write that holds the branch from its own task, as a flow run does, until the test ends it."""

    def __init__(self, write_lock: MergeSourceWriteLock) -> None:
        self.write_lock = write_lock
        self._holding = asyncio.Event()
        self._end = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    async def begin(self) -> None:
        self._task = asyncio.create_task(self._write())
        await asyncio.wait_for(self._holding.wait(), timeout=DEADLINE_SECONDS)

    async def end(self) -> None:
        assert self._task is not None
        self._end.set()
        await asyncio.wait_for(self._task, timeout=DEADLINE_SECONDS)

    async def _write(self) -> None:
        async with self.write_lock.writing(branch_name=BRANCH_NAME):
            self._holding.set()
            await asyncio.wait_for(self._end.wait(), timeout=DEADLINE_SECONDS)


async def test_a_merge_waits_for_the_write_in_progress_on_its_branch() -> None:
    timeline = LockTimeline()
    write_lock = MergeSourceWriteLock(lock_registry=RecordingLockRegistry(timeline=timeline))
    write = WriteInProgress(write_lock=write_lock)
    await write.begin()

    merge = asyncio.create_task(write_lock.wait_for_writes(branch_name=BRANCH_NAME))
    await _wait_until(lambda: timeline.waiting(EXCLUSIVE) == 1)
    held_while_the_merge_waits = timeline.held_at(timeline.checkpoint("merge waits"))
    await write.end()
    await asyncio.wait_for(merge, timeout=DEADLINE_SECONDS)

    assert SHARED in held_while_the_merge_waits
    assert EXCLUSIVE not in held_while_the_merge_waits
    assert _seq(timeline, SHARED, LockAction.RELEASE) < _seq(timeline, EXCLUSIVE, LockAction.ACQUIRE)


async def test_a_merge_does_not_wait_for_a_write_on_another_branch() -> None:
    write_lock = MergeSourceWriteLock(lock_registry=InfrahubLockRegistry(local_only=True))

    async with write_lock.writing(branch_name="another-branch"):
        await asyncio.wait_for(write_lock.wait_for_writes(branch_name=BRANCH_NAME), timeout=DEADLINE_SECONDS)


async def test_two_writes_hold_the_same_branch_at_once() -> None:
    write_lock = MergeSourceWriteLock(lock_registry=InfrahubLockRegistry(local_only=True))
    both_inside = asyncio.Barrier(2)

    async def write() -> None:
        async with write_lock.writing(branch_name=BRANCH_NAME):
            await asyncio.wait_for(both_inside.wait(), timeout=DEADLINE_SECONDS)

    await asyncio.gather(write(), write())


async def test_a_write_holds_the_branch_again_once_the_merge_has_waited() -> None:
    timeline = LockTimeline()
    write_lock = MergeSourceWriteLock(lock_registry=RecordingLockRegistry(timeline=timeline))

    await write_lock.wait_for_writes(branch_name=BRANCH_NAME)

    async with asyncio.timeout(DEADLINE_SECONDS), write_lock.writing(branch_name=BRANCH_NAME):
        assert timeline.currently_held() == {SHARED}


async def test_a_merge_is_refused_when_a_write_outlasts_the_wait_limit() -> None:
    write_lock = MergeSourceWriteLock(lock_registry=NoWaitLockRegistry())
    write = WriteInProgress(write_lock=write_lock)
    await write.begin()

    with pytest.raises(
        MergeRefusedError,
        match=(
            r"^Cannot merge\. Writes to branch 'feature' that began before the merge are still in progress: "
            r"retry the merge\.$"
        ),
    ):
        await write_lock.wait_for_writes(branch_name=BRANCH_NAME)

    # The refused merge left the branch free: the next one passes once the write has ended.
    await write.end()
    await asyncio.wait_for(write_lock.wait_for_writes(branch_name=BRANCH_NAME), timeout=DEADLINE_SECONDS)
