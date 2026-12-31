from __future__ import annotations

import asyncio
import threading
import time
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Callable

import pytest

from infrahub.components import ComponentType
from infrahub.services.component import CommandHeartbeatWriter, WorkerHeartbeatReader, WorkerHeartbeatWriter
from infrahub.services.heartbeat import WorkerHeartbeat
from infrahub.worker import WORKER_IDENTITY
from tests.adapters.cache import MemoryCache
from tests.adapters.log import FakeLogger

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub.message_bus.types import KVTTL

ACTIVE_KEY = f"workers:active:git_agent:worker:{WORKER_IDENTITY}"
WORKER_KEY = f"workers:worker:{WORKER_IDENTITY}"
BEAT_INTERVAL = 0.05


class RecordingCache(MemoryCache):
    """A memory cache that records when the heartbeat key is written and whether it was closed."""

    def __init__(self, failures_before_success: int = 0, fail_after_sets: int | None = None) -> None:
        super().__init__()
        self.beat_times: list[float] = []
        self.beat_changed = threading.Condition()
        self.closed = False
        self.failures_before_success = failures_before_success
        self.fail_after_sets = fail_after_sets
        self.set_count = 0

    async def set(
        self, key: str, value: str, expires: KVTTL | int | None = None, not_exists: bool = False
    ) -> bool | None:
        if self.failures_before_success > 0:
            self.failures_before_success -= 1
            raise ConnectionError("cache unreachable")
        if self.fail_after_sets is not None and self.set_count >= self.fail_after_sets:
            raise ConnectionError("connection dropped")
        self.set_count += 1
        if key == ACTIVE_KEY:
            with self.beat_changed:
                self.beat_times.append(time.monotonic())
                self.beat_changed.notify_all()
        return await super().set(key=key, value=value, expires=expires, not_exists=not_exists)

    async def close_connection(self) -> None:
        self.closed = True


class SlowClosingCache(RecordingCache):
    """A cache whose close waits until the test releases it."""

    def __init__(self) -> None:
        super().__init__()
        self.close_started = threading.Event()
        self.allow_close = threading.Event()

    async def close_connection(self) -> None:
        self.close_started.set()
        assert await asyncio.to_thread(self.allow_close.wait, 2)
        self.closed = True


class HangingCache(RecordingCache):
    """A cache whose writes never return, the way a connection black-holed mid-command behaves."""

    async def set(
        self, key: str, value: str, expires: KVTTL | int | None = None, not_exists: bool = False
    ) -> bool | None:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


async def wait_until(condition: Callable[[], bool], timeout_seconds: float = 2.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail("condition not met before timeout")
        await asyncio.sleep(0.01)


def build_heartbeat(cache: RecordingCache, log: FakeLogger | None = None) -> WorkerHeartbeat:
    async def cache_factory() -> RecordingCache:
        return cache

    return WorkerHeartbeat(
        writer=WorkerHeartbeatWriter(component_type=ComponentType.GIT_AGENT),
        cache_factory=cache_factory,
        log=log or FakeLogger(),
        interval_seconds=BEAT_INTERVAL,
    )


def build_command_heartbeat(cache: RecordingCache, first_beat_timeout_seconds: float) -> WorkerHeartbeat:

    async def cache_factory() -> RecordingCache:
        return cache

    return WorkerHeartbeat(
        writer=CommandHeartbeatWriter(),
        cache_factory=cache_factory,
        log=FakeLogger(),
        interval_seconds=BEAT_INTERVAL,
        first_beat_timeout_seconds=first_beat_timeout_seconds,
    )


@asynccontextmanager
async def running(heartbeat: WorkerHeartbeat) -> AsyncGenerator[WorkerHeartbeat]:
    """Run the heartbeat for the duration of the block and stop it afterwards, whatever the block did."""
    heartbeat.start()
    try:
        yield heartbeat
    finally:
        await asyncio.to_thread(heartbeat.stop)


async def test_heartbeat_marks_worker_active_and_closes_cache_on_stop() -> None:
    cache = RecordingCache()
    heartbeat = build_heartbeat(cache=cache)

    async with running(heartbeat):
        await wait_until(lambda: ACTIVE_KEY in cache.storage and WORKER_KEY in cache.storage)
        assert heartbeat.running

    assert not heartbeat.running
    assert cache.closed


async def test_heartbeat_keeps_beating_while_the_main_loop_is_blocked() -> None:
    """The reason the heartbeat has its own thread: a stalled main loop must not stop it."""
    cache = RecordingCache()
    heartbeat = build_heartbeat(cache=cache)

    async with running(heartbeat):
        await wait_until(lambda: len(cache.beat_times) >= 1)
        with cache.beat_changed:
            beats_before = len(cache.beat_times)
            # Blocking this thread models a CPU-bound flow step on the worker's event loop.
            enough_beats = cache.beat_changed.wait_for(lambda: len(cache.beat_times) >= beats_before + 3, timeout=2)

    assert enough_beats


async def test_heartbeat_logs_and_retries_a_failed_refresh() -> None:
    log = FakeLogger()
    cache = RecordingCache(failures_before_success=2)
    heartbeat = build_heartbeat(cache=cache, log=log)

    async with running(heartbeat):
        await wait_until(lambda: ACTIVE_KEY in cache.storage)

    assert log.exception_logs == ["Heartbeat refresh failed"] * 2


async def test_heartbeat_retries_opening_the_cache_connection() -> None:
    log = FakeLogger()
    cache = RecordingCache()
    attempts = 0

    async def flaky_cache_factory() -> RecordingCache:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectionError("cache unreachable")
        return cache

    heartbeat = WorkerHeartbeat(
        writer=WorkerHeartbeatWriter(component_type=ComponentType.GIT_AGENT),
        cache_factory=flaky_cache_factory,
        log=log,
        interval_seconds=BEAT_INTERVAL,
    )

    async with running(heartbeat):
        await wait_until(lambda: ACTIVE_KEY in cache.storage)

    assert attempts == 2
    assert log.exception_logs == ["Heartbeat refresh failed"]
    assert cache.closed


async def test_heartbeat_reconnects_after_a_failed_refresh() -> None:
    """A connection that breaks after it worked is closed and replaced, not retried forever."""
    log = FakeLogger()
    first_cache = RecordingCache(fail_after_sets=2)
    second_cache = RecordingCache()
    caches = iter([first_cache, second_cache])

    async def cache_factory() -> RecordingCache:
        return next(caches)

    heartbeat = WorkerHeartbeat(
        writer=WorkerHeartbeatWriter(component_type=ComponentType.GIT_AGENT),
        cache_factory=cache_factory,
        log=log,
        interval_seconds=BEAT_INTERVAL,
    )

    async with running(heartbeat):
        await wait_until(lambda: ACTIVE_KEY in second_cache.storage)

    assert first_cache.closed
    assert second_cache.closed
    assert log.exception_logs == ["Heartbeat refresh failed"]


async def test_stop_keeps_the_thread_while_it_is_still_finishing() -> None:
    """A stop whose wait times out must not let a later start spawn a second, unstoppable thread."""
    cache = SlowClosingCache()
    heartbeat = build_heartbeat(cache=cache)
    heartbeat.start()
    await wait_until(lambda: ACTIVE_KEY in cache.storage)
    first_thread = heartbeat._thread

    try:
        await asyncio.to_thread(heartbeat.stop, timeout_seconds=0.05)

        assert await asyncio.to_thread(cache.close_started.wait, 2)
        assert heartbeat.running, "the thread is still closing its connection"
        heartbeat.start()
        assert heartbeat._thread is first_thread
    finally:
        cache.allow_close.set()
        await asyncio.to_thread(heartbeat.stop)

    assert cache.closed
    assert heartbeat._thread is None


async def test_heartbeat_start_is_idempotent_and_stop_without_start_is_safe() -> None:
    cache = RecordingCache()
    heartbeat = build_heartbeat(cache=cache)

    await asyncio.to_thread(heartbeat.stop)
    assert not heartbeat.running

    async with running(heartbeat):
        first_thread = heartbeat._thread
        heartbeat.start()
        assert heartbeat._thread is first_thread


async def test_a_beat_that_never_returns_is_abandoned_and_its_connection_replaced() -> None:
    """A connection that stops answering without closing must not hold the thread forever."""
    log = FakeLogger()
    hanging_cache = HangingCache()
    working_cache = RecordingCache()
    caches = iter([hanging_cache, working_cache])

    async def cache_factory() -> RecordingCache:
        return next(caches)

    heartbeat = WorkerHeartbeat(
        writer=WorkerHeartbeatWriter(component_type=ComponentType.GIT_AGENT),
        cache_factory=cache_factory,
        log=log,
        interval_seconds=BEAT_INTERVAL,
    )

    async with running(heartbeat):
        await wait_until(lambda: ACTIVE_KEY in working_cache.storage)

    assert not heartbeat.running, "the stop request ended the thread rather than timing out"
    assert hanging_cache.closed
    assert log.exception_logs == ["Heartbeat refresh failed"]


async def test_beating_runs_the_thread_inside_the_block_after_the_first_beat_and_stops_it_after_the_block() -> None:
    cache = RecordingCache()
    heartbeat = build_command_heartbeat(cache=cache, first_beat_timeout_seconds=2)

    async with heartbeat.beating() as has_beaten:
        is_running_inside_the_block = heartbeat.running
        active_worker_ids = await WorkerHeartbeatReader(cache=cache).list_active_worker_ids()

    assert (has_beaten, is_running_inside_the_block, active_worker_ids) == (True, True, {WORKER_IDENTITY})
    assert not heartbeat.running
    assert cache.closed


async def fail_while_beating(heartbeat: WorkerHeartbeat) -> None:
    async with heartbeat.beating():
        raise RuntimeError("the block failed")


async def test_beating_stops_the_thread_when_the_block_raises() -> None:
    cache = RecordingCache()
    heartbeat = build_command_heartbeat(cache=cache, first_beat_timeout_seconds=2)

    with pytest.raises(RuntimeError, match=r"^the block failed$"):
        await fail_while_beating(heartbeat=heartbeat)

    assert not heartbeat.running
    assert set(cache.storage) == {f"workers:command:active:{WORKER_IDENTITY}"}
    assert cache.closed


async def test_beating_tells_the_block_that_no_heartbeat_was_written_and_waits_for_it_off_the_event_loop() -> None:
    cache = HangingCache()
    heartbeat = build_command_heartbeat(cache=cache, first_beat_timeout_seconds=BEAT_INTERVAL)
    event_loop_ran_during_the_wait = asyncio.Event()

    async def record_that_the_event_loop_ran() -> None:
        event_loop_ran_during_the_wait.set()

    recorder = asyncio.create_task(record_that_the_event_loop_ran())

    async with heartbeat.beating() as has_beaten:
        assert event_loop_ran_during_the_wait.is_set()
        assert heartbeat.running
    await recorder

    assert not has_beaten
    assert not heartbeat.running
    assert cache.storage == {}
