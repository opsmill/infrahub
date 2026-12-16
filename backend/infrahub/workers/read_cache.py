from __future__ import annotations

from typing import TYPE_CHECKING

from cachetools import TTLCache
from cachetools_async import cached
from pydantic import BaseModel

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Hashable


class ExpiringModelCache[KeyT: Hashable, ModelT: BaseModel]:
    """Serve repeated reads of the same model from memory, reaching the source at most once per key until it expires.

    Concurrent reads of a key share one source read and its result or error. A failed read is not served again:
    the next read of the key retries.
    """

    def __init__(
        self,
        read: Callable[[KeyT], Awaitable[ModelT]],
        ttl_seconds: float,
        max_entries: int,
        clock: Callable[[], float],
    ) -> None:
        self._read = cached(cache=TTLCache(maxsize=max_entries, ttl=ttl_seconds, timer=clock))(read)

    async def read(self, key: KeyT) -> ModelT:
        """Return a copy of the model stored under `key`, reading it from the source when missing or expired."""
        # A caller may modify the model it receives, which must not leak into later reads.
        return (await self._read(key)).model_copy(deep=True)
