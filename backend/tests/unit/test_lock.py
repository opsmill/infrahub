import contextvars
import operator
import re
from asyncio import CancelledError, Event, create_task, gather, sleep, wait, wait_for
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from redis.exceptions import LockNotOwnedError, RedisError

from infrahub import config, lock
from infrahub.config import CacheSettings
from infrahub.core.timestamp import current_timestamp
from infrahub.exceptions import InitializationError
from infrahub.lock import (
    GLOBAL_SCHEMA_LOCK,
    GLOBAL_TASKMGR_INIT_LOCK,
    GLOBAL_WORKER_TASKMGR_INIT_LOCK,
    LOCK_ACQUIRE_TIME_METRICS,
    LOCK_RESERVE_TIME_METRICS,
    InfrahubLock,
    InfrahubLockRegistry,
    InfrahubMultiLock,
    UninitializedLockRegistry,
    get_lock_cache_key,
    get_requested_at_from_lock_token,
    get_worker_id_from_lock_token,
    initialize_lock,
    renew_until_cancelled,
)
from tests.adapters.lock.renewal import RENEW, WAIT, CancellingWait, FailingRenewal, RecordingRenewal
from tests.helpers.log import find_logged_events
from tests.helpers.metrics import bucket_bounds


@dataclass
class LockTokenCase:
    name: str
    token: str | None
    expected: str | None


LOCK_TOKEN_CASES = [
    LockTokenCase(name="valid", token="2026-01-01T00:00:00.000000Z::worker-7", expected="worker-7"),
    LockTokenCase(name="none", token=None, expected=None),
    LockTokenCase(name="empty", token="", expected=None),
    LockTokenCase(name="no-separator", token="no-separator", expected=None),
    LockTokenCase(name="empty-worker-id", token="2026-01-01T00:00:00.000000Z::", expected=None),
]


@pytest.mark.parametrize("case", LOCK_TOKEN_CASES, ids=[c.name for c in LOCK_TOKEN_CASES])
def test_get_worker_id_from_lock_token(case: LockTokenCase) -> None:
    assert get_worker_id_from_lock_token(case.token) == case.expected


@dataclass
class LockRequestedAtCase:
    name: str
    token: str | None
    expected: datetime | None


LOCK_REQUESTED_AT_CASES = [
    LockRequestedAtCase(
        name="valid",
        token="2026-01-01T10:20:30.123456Z::worker-7",
        expected=datetime(2026, 1, 1, 10, 20, 30, 123456, tzinfo=UTC),
    ),
    LockRequestedAtCase(name="none", token=None, expected=None),
    LockRequestedAtCase(name="empty", token="", expected=None),
    LockRequestedAtCase(name="no-separator", token="2026-01-01T10:20:30.123456Z", expected=None),
    LockRequestedAtCase(name="not-a-timestamp", token="yesterday::worker-7", expected=None),
    LockRequestedAtCase(name="no-offset", token="2026-01-01T10:20:30.123456::worker-7", expected=None),
    LockRequestedAtCase(name="empty-worker-id", token="2026-01-01T10:20:30.123456Z::", expected=None),
]


@pytest.mark.parametrize("case", LOCK_REQUESTED_AT_CASES, ids=[c.name for c in LOCK_REQUESTED_AT_CASES])
def test_get_requested_at_from_lock_token(case: LockRequestedAtCase) -> None:
    assert get_requested_at_from_lock_token(case.token) == case.expected


def test_the_request_time_of_a_token_written_by_a_lock_is_read_back() -> None:
    before = datetime.now(tz=UTC)

    requested_at = get_requested_at_from_lock_token(f"{current_timestamp()}::worker-7")

    assert requested_at is not None
    assert before <= requested_at <= datetime.now(tz=UTC)


def test_lock_cache_key_names_the_key_a_held_lock_is_stored_under() -> None:
    assert get_lock_cache_key(name="my-repository", namespace="repository") == "lock.repository.my-repository"


def test_lock_cache_key_matches_the_key_of_a_registry_lock() -> None:
    """The key is read by a process that does not hold the lock, so it must name what the lock writes."""
    held = InfrahubLockRegistry().get(name="my-repository", namespace="repository")

    assert held.remote.name == get_lock_cache_key(name="my-repository", namespace="repository")


async def assert_exclusive_lock(make_lock: Callable[[], InfrahubLock | InfrahubMultiLock]) -> None:
    events: list[str] = []
    first_held = Event()
    second_trying = Event()
    release_first = Event()

    async def hold_first() -> None:
        async with make_lock():
            events.append("first acquired")
            first_held.set()
            await release_first.wait()
            events.append("first releasing")

    async def take_second() -> None:
        await first_held.wait()
        second_trying.set()
        async with make_lock():
            events.append("second acquired")

    holder = create_task(hold_first())
    taker = create_task(take_second())
    try:
        await wait_for(second_trying.wait(), timeout=10)
    finally:
        release_first.set()
        await wait_for(gather(holder, taker), timeout=10)

    assert events == ["first acquired", "first releasing", "second acquired"]


@pytest.mark.usefixtures("without_registry")
async def test_simple_infrahub_lock() -> None:
    lock.initialize_lock(local_only=True)

    await assert_exclusive_lock(lambda: lock.registry.get(name="test1"))


@pytest.mark.usefixtures("without_registry")
async def test_multi_global_graph_lock() -> None:
    lock.initialize_lock(local_only=True)

    await assert_exclusive_lock(lock.registry.global_graph_lock)


@pytest.mark.usefixtures("without_registry")
async def test_global_lock_holder_takes_local_schema_lock_while_a_schema_update_waits() -> None:
    lock.initialize_lock(local_only=True)
    events: list[str] = []
    graph_lock_held = Event()

    async def update_registry_under_graph_lock() -> None:
        async with lock.registry.global_graph_lock():
            graph_lock_held.set()
            # Yields once so the schema update queues on the global schema lock first.
            await sleep(0)
            async with lock.registry.local_schema_lock():
                events.append("registry updated")

    async def update_schema() -> None:
        await graph_lock_held.wait()
        async with lock.registry.global_schema_lock():
            events.append("schema updated")

    await wait_for(gather(update_registry_under_graph_lock(), update_schema()), timeout=10)

    assert events == ["registry updated", "schema updated"]


@pytest.mark.usefixtures("without_registry")
async def test_multi_lock_releases_what_it_acquired_when_cancelled_while_acquiring() -> None:
    lock.initialize_lock(local_only=True)
    local_lock_held = Event()
    release_local_lock = Event()

    async def hold_local_schema_lock() -> None:
        async with lock.registry.local_schema_lock():
            local_lock_held.set()
            await release_local_lock.wait()

    async def update_schema() -> None:
        async with lock.registry.global_schema_lock():
            pass

    holder = create_task(hold_local_schema_lock())
    try:
        await wait_for(local_lock_held.wait(), timeout=10)
        waiter = create_task(update_schema())
        # Yields once so the schema update takes the global schema lock and queues on the local one.
        await sleep(0)
        assert await lock.registry.get(name=GLOBAL_SCHEMA_LOCK).locked()

        waiter.cancel()
        done, _ = await wait([waiter], timeout=10)

        assert waiter in done
        assert waiter.cancelled()
        assert not await lock.registry.get(name=GLOBAL_SCHEMA_LOCK).locked()
    finally:
        release_local_lock.set()
        await wait_for(holder, timeout=10)


class ReleaseFailingLock(InfrahubLock):
    """A local lock whose release fails the way it does when Redis does not answer."""

    async def release(self) -> None:
        raise RedisError("Redis did not answer")


class ReleaseFailingLockRegistry(InfrahubLockRegistry):
    """Local lock registry whose lock of the given name fails to release."""

    def __init__(self, failing_lock_name: str) -> None:
        super().__init__(local_only=True)
        self.failing_lock_name = failing_lock_name

    def _create_lock(self, name: str, in_multi: bool, metrics: bool, ttl: int | None, renew: bool) -> InfrahubLock:
        if name == self.failing_lock_name:
            return ReleaseFailingLock(name=name, in_multi=in_multi, metrics=metrics, ttl=ttl, renew=renew)
        return super()._create_lock(name=name, in_multi=in_multi, metrics=metrics, ttl=ttl, renew=renew)


async def test_multi_lock_releases_every_lock_it_took_when_one_fails_to_release(
    caplog: pytest.LogCaptureFixture,
) -> None:
    lock_registry = ReleaseFailingLockRegistry(failing_lock_name="second")
    third_lock_held = Event()
    release_third_lock = Event()

    async def hold_third_lock() -> None:
        async with lock_registry.get(name="third"):
            third_lock_held.set()
            await release_third_lock.wait()

    async def take_all_locks() -> None:
        async with InfrahubMultiLock(lock_registry=lock_registry, locks=["first", "second", "third"]):
            pass

    # Held here so the registry keeps handing out this lock and the checks below look at the one the multi-lock took.
    first_lock = lock_registry.get(name="first")
    holder = create_task(hold_third_lock())
    try:
        await wait_for(third_lock_held.wait(), timeout=10)
        waiter = create_task(take_all_locks())
        # Yields once so the multi-lock takes the first two locks and queues on the third.
        await sleep(0)
        assert await first_lock.locked()

        with caplog.at_level("ERROR", logger="infrahub"):
            waiter.cancel()
            done, _ = await wait([waiter], timeout=10)

        assert waiter in done
        assert waiter.cancelled()
        assert not await first_lock.locked()
        failures = find_logged_events(
            caplog, event="Could not release a lock after a multi-lock failed to acquire", lock="second"
        )
        assert len(failures) == 1
        assert failures[0]["exc_info"]
    finally:
        release_third_lock.set()
        await wait_for(holder, timeout=10)


async def test_registry_keeps_no_lock_after_its_holders_released_it() -> None:
    lock_registry = InfrahubLockRegistry(local_only=True)

    for index in range(3):
        async with lock_registry.get(name=f"object.single.{index}"):
            assert lock_registry.get_existing(name=f"object.single.{index}", namespace=None) is not None
        async with InfrahubMultiLock(
            lock_registry=lock_registry, locks=[f"object.first.{index}", f"object.second.{index}"], metrics=False
        ):
            assert lock_registry.get_existing(name=f"object.first.{index}", namespace=None) is not None

    assert dict(lock_registry.locks) == {}


async def test_multi_lock_excludes_a_second_holder_until_it_releases() -> None:
    lock_registry = InfrahubLockRegistry(local_only=True)
    events: list[str] = []
    first_held = Event()
    second_trying = Event()
    release_first = Event()

    async def hold_first() -> None:
        async with InfrahubMultiLock(lock_registry=lock_registry, locks=["object.a", "object.b"], metrics=False):
            events.append("first acquired")
            first_held.set()
            await release_first.wait()
            events.append("first releasing")

    async def take_second() -> None:
        await first_held.wait()
        # Nothing awaits between setting the event and queueing on the held lock, so the holder releases only after.
        second_trying.set()
        async with InfrahubMultiLock(lock_registry=lock_registry, locks=["object.a", "object.b"], metrics=False):
            events.append("second acquired")

    holder = create_task(hold_first())
    taker = create_task(take_second())
    await wait_for(second_trying.wait(), timeout=10)
    release_first.set()
    await wait_for(gather(holder, taker), timeout=10)

    assert events == ["first acquired", "first releasing", "second acquired"]
    assert dict(lock_registry.locks) == {}


async def test_multi_lock_entered_twice_releases_its_locks_on_the_outer_exit() -> None:
    lock_registry = InfrahubLockRegistry(local_only=True)
    multi_lock = InfrahubMultiLock(lock_registry=lock_registry, locks=["object.a", "object.b"])
    lock_a = lock_registry.get(name="object.a")

    async with multi_lock:
        async with multi_lock:
            pass
        assert await lock_a.locked()

    assert not await lock_a.locked()


async def test_local_schema_wait_returns_once_the_schema_lock_was_released() -> None:
    lock_registry = InfrahubLockRegistry(local_only=True)

    async with lock_registry.local_schema_lock():
        pass

    await wait_for(lock_registry.local_schema_wait(), timeout=10)


def test_generate_name() -> None:
    generate_name = lock.LockNameGenerator().generate_name

    assert generate_name("simple") == "simple"
    assert generate_name("simple.name") == "simple.name"
    assert generate_name("simple.name.test") == "simple.name.test"
    assert generate_name("simple.name", local=True) == "local.simple.name"
    assert generate_name("simple.name", namespace="other") == "other.simple.name"
    assert generate_name("simple", namespace="other", local=True) == "local.other.simple"
    assert generate_name("simple", namespace="other", local=False) == "global.other.simple"


def test_unpack_name() -> None:
    unpack_name = lock.LockNameGenerator().unpack_name

    assert unpack_name("simple") == ("simple", None, None)
    assert unpack_name("repository.simple") == ("simple", "repository", None)
    assert unpack_name("repository.simple-test") == ("simple-test", "repository", None)
    assert unpack_name("repository.simple-test.long-name") == ("simple-test.long-name", "repository", None)
    assert unpack_name("local.repository.simple") == ("simple", "repository", True)
    assert unpack_name("global.repository.simple") == ("simple", "repository", False)


def test_init_lock_ttl_defaults_to_twenty_minutes() -> None:
    assert CacheSettings.model_fields["init_lock_ttl_mins"].default == 20


async def test_init_locks_carry_configured_ttl() -> None:
    registry = InfrahubLockRegistry(local_only=False)
    expected_ttl = config.SETTINGS.cache.init_lock_ttl_mins * 60

    init_locks = [
        registry.initialization(),
        registry.get(name=GLOBAL_TASKMGR_INIT_LOCK),
        registry.get(name=GLOBAL_WORKER_TASKMGR_INIT_LOCK),
    ]

    for init_lock in init_locks:
        assert init_lock.ttl == expected_ttl
        assert init_lock.remote.ttl == expected_ttl


async def test_regular_locks_have_no_ttl() -> None:
    registry = InfrahubLockRegistry(local_only=False)
    regular_lock = registry.get(name="repo-a", namespace="repository")

    assert regular_lock.ttl is None
    assert regular_lock.remote.ttl is None


def test_a_lock_without_a_time_to_live_cannot_be_renewed() -> None:
    registry = InfrahubLockRegistry(local_only=False)

    with pytest.raises(ValueError, match=r"^The lock renewed\.test is renewed but has no time to live$"):
        registry.get(name="renewed.test", renew=True)


RENEWED_TTL_SECONDS = 30
RENEWAL_DELAY_SECONDS = 10.0


async def test_renewal_renews_three_times_per_time_to_live_until_cancelled() -> None:
    journal: list[str] = []
    wait = CancellingWait(journal=journal, cancel_at=3)

    with pytest.raises(CancelledError):
        await renew_until_cancelled(
            renew=RecordingRenewal(journal=journal), ttl_seconds=RENEWED_TTL_SECONDS, lock_name="renewed", wait=wait
        )

    assert journal == [WAIT, RENEW, WAIT, RENEW, WAIT]
    assert wait.delays == [RENEWAL_DELAY_SECONDS] * 3


async def test_renewal_stops_once_the_lock_is_no_longer_owned(caplog: pytest.LogCaptureFixture) -> None:
    journal: list[str] = []
    renew = FailingRenewal(journal=journal, error=LockNotOwnedError("Cannot renew a lock that is no longer owned"))

    with caplog.at_level("WARNING", logger="infrahub"):
        await renew_until_cancelled(
            renew=renew,
            ttl_seconds=RENEWED_TTL_SECONDS,
            lock_name="renewed",
            wait=CancellingWait(journal=journal, cancel_at=3),
        )

    assert journal == [WAIT, RENEW]
    assert (
        len(
            find_logged_events(
                caplog,
                event="The lock expired or was taken by another holder before it was renewed",
                lock="renewed",
            )
        )
        == 1
    )


async def test_renewal_that_fails_is_logged_and_tried_again_after_the_next_wait(
    caplog: pytest.LogCaptureFixture,
) -> None:
    journal: list[str] = []
    renew = FailingRenewal(journal=journal, error=RedisError("Connection reset by peer"))

    with caplog.at_level("ERROR", logger="infrahub"), pytest.raises(CancelledError):
        await renew_until_cancelled(
            renew=renew,
            ttl_seconds=RENEWED_TTL_SECONDS,
            lock_name="renewed",
            wait=CancellingWait(journal=journal, cancel_at=3),
        )

    assert journal == [WAIT, RENEW, WAIT, RENEW, WAIT]
    assert len(find_logged_events(caplog, event="Failed to renew a lock", lock="renewed")) == 2


@dataclass
class ExistingLockRequestCase:
    name: str
    ttl: int | None
    renew: bool
    expected_error: str


EXISTING_LOCK_REQUEST_CASES: list[ExistingLockRequestCase] = [
    ExistingLockRequestCase(
        name="another-time-to-live",
        ttl=60,
        renew=True,
        expected_error=(
            "The lock renewed.test exists with the time to live 30 and renew True, "
            "but was requested with the time to live 60 and renew True"
        ),
    ),
    ExistingLockRequestCase(
        name="no-time-to-live",
        ttl=None,
        renew=False,
        expected_error=(
            "The lock renewed.test exists with the time to live 30 and renew True, "
            "but was requested with the time to live None and renew False"
        ),
    ),
    ExistingLockRequestCase(
        name="without-renewal",
        ttl=30,
        renew=False,
        expected_error=(
            "The lock renewed.test exists with the time to live 30 and renew True, "
            "but was requested with the time to live 30 and renew False"
        ),
    ),
]


@pytest.mark.parametrize("case", EXISTING_LOCK_REQUEST_CASES, ids=operator.attrgetter("name"))
def test_getting_an_existing_lock_with_another_time_to_live_or_renewal_raises(case: ExistingLockRequestCase) -> None:
    registry = InfrahubLockRegistry(local_only=True)
    existing = registry.get(name="renewed.test", ttl=30, renew=True)

    with pytest.raises(ValueError, match=f"^{re.escape(case.expected_error)}$"):
        registry.get(name="renewed.test", ttl=case.ttl, renew=case.renew)

    assert registry.get(name="renewed.test", ttl=30, renew=True) is existing


@pytest.mark.usefixtures("without_registry")
async def test_reentrant_lock_allows_nested_acquisitions() -> None:
    lock.initialize_lock(local_only=True)

    events: list[str] = []
    inner_held = Event()
    waiter_trying = Event()

    async def reentrant_task() -> None:
        async with lock.registry.get(name="resource_pool.test"):
            events.append("outer acquired")
            async with lock.registry.get(name="resource_pool.test"):
                events.append("inner acquired")
                inner_held.set()
                await waiter_trying.wait()
            events.append("inner released")
            await sleep(0)
            assert await lock.registry.get(name="resource_pool.test").locked()
            assert events == ["outer acquired", "inner acquired", "inner released"]
        events.append("outer released")

    async def waiting_task() -> None:
        await inner_held.wait()
        waiter_trying.set()
        async with lock.registry.get(name="resource_pool.test"):
            events.append("waiter acquired")

    await wait_for(gather(reentrant_task(), waiting_task()), timeout=10)

    assert events == [
        "outer acquired",
        "inner acquired",
        "inner released",
        "outer released",
        "waiter acquired",
    ]


async def test_lock_is_held_by_the_task_that_holds_it_and_the_tasks_that_copy_its_context() -> None:
    registry = InfrahubLockRegistry(local_only=True)
    held = registry.get(name="schema-change-staged-apply.device-serials")

    async def is_held() -> bool:
        return held.is_held_by_current_task()

    before = held.is_held_by_current_task()
    async with held:
        while_held = (
            held.is_held_by_current_task(),
            await create_task(is_held()),
            await create_task(is_held(), context=contextvars.Context()),
        )
    after = held.is_held_by_current_task()

    assert (before, while_held, after) == (False, (True, True, False), False)


BOUNDS_PROBE_LABELS = {"lock": "bucket_bounds_probe", "type": "local"}


def test_lock_acquire_time_is_recorded_up_to_five_minutes() -> None:
    LOCK_ACQUIRE_TIME_METRICS.labels(**BOUNDS_PROBE_LABELS).observe(0)

    assert bucket_bounds(LOCK_ACQUIRE_TIME_METRICS, labels=BOUNDS_PROBE_LABELS) == [
        "0.0005",
        "0.25",
        "0.5",
        "1.0",
        "5.0",
        "30.0",
        "60.0",
        "120.0",
        "300.0",
    ]


def test_lock_reserved_time_is_recorded_up_to_five_minutes() -> None:
    LOCK_RESERVE_TIME_METRICS.labels(**BOUNDS_PROBE_LABELS).observe(0)

    assert bucket_bounds(LOCK_RESERVE_TIME_METRICS, labels=BOUNDS_PROBE_LABELS) == [
        "0.001",
        "0.5",
        "1.0",
        "5.0",
        "10.0",
        "30.0",
        "60.0",
        "120.0",
        "300.0",
    ]


@pytest.fixture
def without_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lock, "registry", UninitializedLockRegistry())


@pytest.mark.usefixtures("without_registry")
def test_initialize_lock_keeps_a_redis_registry_built_from_the_same_arguments() -> None:
    initialize_lock()
    first = lock.registry

    initialize_lock()

    assert lock.registry is first


@pytest.mark.usefixtures("without_registry")
def test_initialize_lock_replaces_a_redis_registry_with_a_local_one() -> None:
    initialize_lock()
    redis_registry = lock.registry

    initialize_lock(local_only=True)

    assert lock.registry is not redis_registry
    assert lock.registry.connection is None


@pytest.mark.usefixtures("without_registry")
def test_initialize_lock_rebuilds_a_local_registry() -> None:
    """Fixtures call it to start from fresh locks, which a kept registry would not give them."""
    initialize_lock(local_only=True)
    first = lock.registry

    initialize_lock(local_only=True)

    assert lock.registry is not first


@pytest.mark.usefixtures("without_registry")
def test_initialize_lock_rebuilds_a_redis_registry_when_the_cache_settings_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    initialize_lock()
    first = lock.registry

    monkeypatch.setattr(config.SETTINGS.cache, "address", "other-cache")
    initialize_lock()

    assert lock.registry is not first
    assert lock.registry.connection_url != first.connection_url


@pytest.mark.usefixtures("without_registry")
def test_initialize_lock_rebuilds_a_redis_registry_when_the_pool_size_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cache URL stays the same, so only the pool size tells that the settings changed."""
    initialize_lock()
    first = lock.registry

    monkeypatch.setattr(config.SETTINGS.cache, "max_connections", 250)
    initialize_lock()

    assert lock.registry is not first
    assert lock.registry.connection is not None
    assert lock.registry.connection.connection_pool.max_connections == 250


@pytest.mark.usefixtures("without_registry")
def test_getting_a_lock_before_initialization_raises() -> None:
    assert not lock.is_initialized()

    with pytest.raises(InitializationError, match="lock registry has not been initialized"):
        lock.registry.get(name="my-repository", namespace="repository")


@pytest.mark.usefixtures("without_registry")
def test_looking_up_an_existing_lock_before_initialization_raises() -> None:
    with pytest.raises(InitializationError, match="lock registry has not been initialized"):
        lock.registry.get_existing(name="my-repository", namespace="repository")


@pytest.mark.usefixtures("without_registry")
async def test_acquiring_the_global_graph_lock_before_initialization_raises() -> None:
    with pytest.raises(InitializationError, match="lock registry has not been initialized"):
        await lock.registry.global_graph_lock().acquire()


@pytest.mark.usefixtures("without_registry")
def test_creating_a_lock_before_initialization_raises() -> None:
    with pytest.raises(InitializationError, match="lock registry has not been initialized"):
        lock.registry._create_lock(name="repository.my-repository", in_multi=False, metrics=True, ttl=None, renew=False)


@pytest.mark.usefixtures("without_registry")
def test_registry_is_initialized_after_initialize_lock() -> None:
    initialize_lock(local_only=True)

    assert lock.is_initialized()
    assert lock.registry.get(name="my-repository", namespace="repository").name == "repository.my-repository"


class LostLock(InfrahubLock):
    """A local lock whose release fails the way it does when another worker deleted the key of the lock."""

    async def release(self) -> None:
        raise LockNotOwnedError("Cannot release a lock that's no longer owned")


class LostLockRegistry(InfrahubLockRegistry):
    """Local lock registry whose lock of the given name is lost while it is held."""

    def __init__(self, lost_lock_name: str) -> None:
        super().__init__(local_only=True)
        self.lost_lock_name = lost_lock_name

    def _create_lock(self, name: str, in_multi: bool, metrics: bool, ttl: int | None, renew: bool) -> InfrahubLock:
        if name == self.lost_lock_name:
            return LostLock(name=name, in_multi=in_multi, metrics=metrics, ttl=ttl, renew=renew)
        return super()._create_lock(name=name, in_multi=in_multi, metrics=metrics, ttl=ttl, renew=renew)


async def test_multi_lock_releases_its_other_locks_when_one_was_lost_and_reports_the_lost_one() -> None:
    lock_registry = LostLockRegistry(lost_lock_name="second")
    # Held here so the registry keeps handing out the locks that the multi-lock takes.
    first_lock = lock_registry.get(name="first")
    third_lock = lock_registry.get(name="third")
    multi_lock = InfrahubMultiLock(lock_registry=lock_registry, locks=["first", "second", "third"])
    await multi_lock.acquire()
    assert await first_lock.locked()

    with pytest.raises(LockNotOwnedError, match=r"^Cannot release a lock that's no longer owned$"):
        await multi_lock.release()

    assert not await third_lock.locked()
    assert not await first_lock.locked()
