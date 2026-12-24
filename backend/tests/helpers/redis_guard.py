from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, NoReturn

import pytest
from redis.asyncio.connection import ConnectionPool

if TYPE_CHECKING:
    from collections.abc import Generator

REDIS_NOT_REQUESTED = (
    "The code under test used Redis, which does not run for this test. Request the `memory_cache` fixture to give "
    "the code a cache in memory, or the `redis` fixture to start a real Redis."
)


@contextmanager
def redis_refused_unless_requested(item: pytest.Item) -> Generator[None]:
    """Fail a test at its first Redis command unless it requests the `redis` fixture.

    Without that fixture no Redis runs for the test, and each command is retried for seconds before it fails.
    The block fails again at its end when the code under test handled the first failure.

    Raises:
        pytest.fail.Exception: When the test sends a Redis command without the fixture.

    """
    if isinstance(item, pytest.Function) and "redis" in item.fixturenames:
        yield
        return

    refused = False

    async def refuse_connection(*_: Any, **__: Any) -> NoReturn:
        nonlocal refused
        refused = True
        pytest.fail(REDIS_NOT_REQUESTED)

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(ConnectionPool, "get_connection", refuse_connection)
        yield

    if refused:
        pytest.fail(REDIS_NOT_REQUESTED)
