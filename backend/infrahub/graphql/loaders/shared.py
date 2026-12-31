from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Sequence
from typing import Any

from aiodataloader import DataLoader

from infrahub.exceptions import SchemaNotFoundError, ValidationError

UNREADABLE_NODE_ERRORS = (KeyError, ValueError, SchemaNotFoundError, ValidationError)
"""Errors that a read raises because of the data of one node, such as a value that its schema no longer allows."""

MAX_READS_OF_ONE_PASS = 50
"""Enough to find one node that cannot be read on a page of any size, and every such node on a page of 25 nodes."""


def to_frozen_set(to_freeze: dict[str, Any]) -> frozenset:
    freezing_dict = {}
    for k, v in to_freeze.items():
        if isinstance(v, dict):
            freezing_dict[k] = to_frozen_set(v)
        elif isinstance(v, list | set):
            freezing_dict[k] = frozenset(v)
        else:
            freezing_dict[k] = v
    return frozenset(freezing_dict)


class ErrorIsolatingDataLoader[ResultT](DataLoader[str, ResultT], ABC):
    """Read all keys requested in the same pass together, and raise an error only for the keys that cause it.

    When the data behind a key makes the read fail, each half of the keys is read separately, until each read that fails
    has only one key. After `MAX_READS_OF_ONE_PASS`, the keys that are not separated yet get the error of the last read
    that included them, also when their own data is valid. An error of the database fails all keys, so that a retry reads
    them again.
    """

    @abstractmethod
    async def read(self, keys: list[str]) -> Sequence[ResultT | Exception]:
        """Return one result for each key, in the order of the keys.

        An exception as the result of a key is raised for this key only.
        """

    async def batch_load_fn(self, keys: list[str]) -> list[Any]:
        results: dict[str, ResultT | Exception] = {}
        batches = deque([keys])
        for _ in range(MAX_READS_OF_ONE_PASS):
            if not batches:
                break
            batch = batches.popleft()
            try:
                results_of_batch = await self.read(keys=batch)
            except UNREADABLE_NODE_ERRORS as exc:
                results_of_batch = [exc] * len(batch)
                if len(batch) > 1:
                    middle = len(batch) // 2
                    batches.extend((batch[:middle], batch[middle:]))
            results.update(zip(batch, results_of_batch, strict=True))
        return [results[key] for key in keys]
