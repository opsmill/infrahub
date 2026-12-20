from __future__ import annotations

from collections.abc import Hashable
from typing import TYPE_CHECKING

from cachetools.keys import hashkey
from cachetools_async import cached
from pydantic import BaseModel

if TYPE_CHECKING:
    from asyncio import Future
    from collections.abc import Awaitable, Callable


class ModelReadCache[KeyT: Hashable, ModelT: BaseModel]:
    """Serve repeated reads of the same model from memory, reaching the source once per key.

    Only a model that `keep` accepts is served again. Concurrent reads of a key share one source read and its result
    or error. A failed read, or a model that `keep` refuses, is not served again: the next read of the key retries.
    """

    def __init__(self, read: Callable[[KeyT], Awaitable[ModelT]], keep: Callable[[ModelT], bool]) -> None:
        self._entries: dict[tuple[Hashable, ...], Future[ModelT]] = {}
        self._read = cached(cache=self._entries, key=hashkey)(read)
        self._keep = keep

    async def read(self, key: KeyT) -> ModelT:
        """Return a copy of the model stored under `key`, reading it from the source until `keep` accepts it."""
        model = await self._read(key)
        if not self._keep(model):
            # Dropped once the read is done rather than never stored, so that concurrent reads of the key share it.
            self._entries.pop(hashkey(key), None)
        # A caller may modify the model it receives, which must not leak into later reads.
        return model.model_copy(deep=True)
