import asyncio

import pytest
from redis.exceptions import LockNotOwnedError

from infrahub.lock import LOCK_PREFIX, InfrahubLockRegistry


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

    assert not lock_obj.held_by_current_task()


RENEWED_LOCK_TTL_SECONDS = 1


async def test_a_renewed_lock_keeps_its_key_past_its_time_to_live_while_it_is_held(
    redis: dict[int, int] | None,
) -> None:
    registry = InfrahubLockRegistry(local_only=False)
    connection = registry.connection
    assert connection is not None
    lock_obj = registry.get(name="global.renewed.test", ttl=RENEWED_LOCK_TTL_SECONDS, renew=True)
    redis_key = f"{LOCK_PREFIX}.global.renewed.test"

    await lock_obj.acquire()
    try:
        token = await connection.get(redis_key)
        await asyncio.sleep(RENEWED_LOCK_TTL_SECONDS * 2)
        held_token = await connection.get(redis_key)
    finally:
        await lock_obj.release()

    assert token is not None
    assert held_token == token
    assert await connection.get(redis_key) is None


async def test_a_renewed_lock_leaves_alone_the_key_that_another_holder_took_after_it_expired(
    redis: dict[int, int] | None,
) -> None:
    registry = InfrahubLockRegistry(local_only=False)
    connection = registry.connection
    assert connection is not None
    lock_obj = registry.get(name="global.renewed.taken.test", ttl=RENEWED_LOCK_TTL_SECONDS, renew=True)
    redis_key = f"{LOCK_PREFIX}.global.renewed.taken.test"

    await lock_obj.acquire()
    try:
        await connection.set(redis_key, "another-holder")
        await asyncio.sleep(RENEWED_LOCK_TTL_SECONDS)
        ttl_while_held = await connection.ttl(redis_key)
    finally:
        await lock_obj.release()

    # -1 means the key has no expiry, so no renewal of the first holder set one on the key of the second.
    assert ttl_while_held == -1
    assert await connection.get(redis_key) == b"another-holder"
    await connection.delete(redis_key)
