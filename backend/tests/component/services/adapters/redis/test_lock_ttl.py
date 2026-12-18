import asyncio

import pytest
from redis.asyncio.lock import Lock as GlobalLock
from redis.exceptions import LockNotOwnedError

from infrahub.lock import LOCK_PREFIX, InfrahubLockRegistry, RedisLock
from tests.adapters.lock.renewal import GatedWait


async def test_init_lock_auto_expires(redis: dict[int, int] | None) -> None:
    """A global init lock with a TTL is dropped by Redis on its own, even if it is never released."""
    registry = InfrahubLockRegistry(local_only=False)
    lock_obj = registry.get(name="global.init.test", ttl=1)
    redis_key = f"{LOCK_PREFIX}.global.init.test"

    await lock_obj.acquire()
    assert await registry.connection.get(redis_key) is not None

    await asyncio.sleep(1.2)
    # Redis expired the key without anyone releasing the lock, so a crashed holder cannot deadlock startup.
    assert await registry.connection.get(redis_key) is None

    # Releasing a lock that already expired must not raise back to the caller.
    await lock_obj.release()


async def test_lock_without_ttl_persists(redis: dict[int, int] | None) -> None:
    registry = InfrahubLockRegistry(local_only=False)
    lock_obj = registry.get(name="global.persistent.test")
    redis_key = f"{LOCK_PREFIX}.global.persistent.test"

    await lock_obj.acquire()
    try:
        assert await registry.connection.ttl(redis_key) == -1  # -1 means the key has no expiry
    finally:
        await lock_obj.release()
    assert await registry.connection.get(redis_key) is None


async def test_release_reraises_when_lock_lost_without_ttl(redis: dict[int, int] | None) -> None:
    """Without a TTL, losing the lock before release is unexpected and must surface to the caller."""
    registry = InfrahubLockRegistry(local_only=False)
    lock_obj = registry.get(name="global.lost.test")
    redis_key = f"{LOCK_PREFIX}.global.lost.test"

    await lock_obj.acquire()
    # Simulate the key disappearing from Redis under us; with no TTL this is not an expected state.
    await registry.connection.delete(redis_key)

    with pytest.raises(LockNotOwnedError):
        await lock_obj.release()

    assert not lock_obj.is_held_by_current_task()


RENEWED_LOCK_TTL_SECONDS = 60
NEARLY_EXPIRED_MILLISECONDS = 100
RENEWAL_DELAY_SECONDS = 20.0
HOLDER_TOKEN = "2026-03-02T09:00:00.000000Z::worker-1"


async def test_a_renewal_resets_the_time_to_live_of_the_key_while_the_lock_is_held_and_the_release_stops_it(
    redis: dict[int, int] | None,
) -> None:
    registry = InfrahubLockRegistry(local_only=False)
    connection = registry.connection
    assert connection is not None
    redis_key = f"{LOCK_PREFIX}.global.renewed.test"
    wait = GatedWait()
    lock_obj = RedisLock(
        lock=GlobalLock(redis=connection, name=redis_key, timeout=RENEWED_LOCK_TTL_SECONDS),
        renews=True,
        renewal_wait=wait,
    )

    await lock_obj.acquire(token=HOLDER_TOKEN)
    renewal = lock_obj._renewal
    try:
        first_delay = await wait.next_wait()
        await connection.pexpire(redis_key, NEARLY_EXPIRED_MILLISECONDS)
        wait.allow_renewal()
        await wait.next_wait()
        renewed_ttl = await connection.pttl(redis_key)
        held_token = await connection.get(redis_key)
    finally:
        await lock_obj.release()

    assert first_delay == RENEWAL_DELAY_SECONDS
    assert NEARLY_EXPIRED_MILLISECONDS < renewed_ttl <= RENEWED_LOCK_TTL_SECONDS * 1000
    assert held_token == HOLDER_TOKEN.encode()
    assert await connection.get(redis_key) is None
    # A renewal left running after the release raises and logs at each interval, because the lock holds no token.
    assert renewal is not None
    assert renewal.cancelled()


async def test_a_renewal_leaves_alone_the_key_that_another_holder_took(redis: dict[int, int] | None) -> None:
    registry = InfrahubLockRegistry(local_only=False)
    connection = registry.connection
    assert connection is not None
    redis_key = f"{LOCK_PREFIX}.global.renewed.taken.test"
    lock_obj = RedisLock(lock=GlobalLock(redis=connection, name=redis_key, timeout=RENEWED_LOCK_TTL_SECONDS))

    await lock_obj.acquire(token=HOLDER_TOKEN)
    try:
        await connection.set(redis_key, "another-holder")
        with pytest.raises(LockNotOwnedError, match=r"^Cannot renew a lock that is no longer owned$"):
            await lock_obj.renew()
        # -1 means the key has no expiry, so the renewal set none on the key of the other holder.
        ttl_of_other_holder = await connection.ttl(redis_key)
    finally:
        await connection.delete(redis_key)

    assert ttl_of_other_holder == -1
