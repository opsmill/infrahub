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
        self._read_source = read
        self._keep = keep
        self._read_shared = cached(cache=self._entries, key=hashkey)(self._read_and_drop_refused)

    async def read(self, key: KeyT) -> ModelT:
        """Return a copy of the model stored under `key`, reading it from the source until `keep` accepts it."""
        model = await self._read_shared(key)
        # A caller may modify the model it receives, which must not leak into later reads.
        return model.model_copy(deep=True)

    async def _read_and_drop_refused(self, key: KeyT) -> ModelT:
        model = await self._read_source(key)
        if not self._keep(model):
            # Dropped by the shared read, not by each waiting caller, which could drop the entry of a newer read.
            self._entries.pop(hashkey(key), None)
        return model
