from __future__ import annotations

import pytest
from redis.exceptions import LockNotOwnedError, RedisError
from structlog.testing import capture_logs

from infrahub.core.rebase.held_lock import hold_lock
from infrahub.lock import InfrahubLock

LOST_LOCK_WARNING = "A lock was lost before its holder released it"


class FailingReleaseLock(InfrahubLock):
    """A local lock whose release raises the error that it was built with."""

    def __init__(self, *, error: Exception) -> None:
        super().__init__(name="branch-rebase.device-serials", local=True)
        self.error = error

    async def release(self) -> None:
        raise self.error


async def return_under_a_lock(*, lock: InfrahubLock) -> str:
    async with hold_lock(lock=lock, description="rebase of branch 'device-serials'"):
        assert await lock.locked()
        return "rebased"


async def test_lock_is_held_for_the_block_and_released_after_it() -> None:
    lock = InfrahubLock(name="branch-rebase.device-serials", local=True)

    assert await return_under_a_lock(lock=lock) == "rebased"

    assert not await lock.locked()


async def test_block_returns_its_result_when_the_lock_was_lost() -> None:
    lock = FailingReleaseLock(error=LockNotOwnedError("Cannot release a lock that's no longer owned"))

    with capture_logs() as records:
        result = await return_under_a_lock(lock=lock)

    assert result == "rebased"
    assert [(record["event"], record["lock"]) for record in records] == [
        (LOST_LOCK_WARNING, "rebase of branch 'device-serials'")
    ]


async def test_block_raises_its_own_error_when_the_lock_was_lost() -> None:
    lock = FailingReleaseLock(error=LockNotOwnedError("Cannot release a lock that's no longer owned"))

    with pytest.raises(ValueError, match=r"^The rebase was refused$"):
        async with hold_lock(lock=lock, description="rebase of branch 'device-serials'"):
            raise ValueError("The rebase was refused")


async def test_another_error_of_the_release_reaches_the_caller() -> None:
    lock = FailingReleaseLock(error=RedisError("Redis did not answer"))

    with pytest.raises(RedisError, match=r"^Redis did not answer$"):
        await return_under_a_lock(lock=lock)
