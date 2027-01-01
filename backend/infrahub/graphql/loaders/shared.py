from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from typing import Any

from aiodataloader import DataLoader

from infrahub.exceptions import SchemaNotFoundError, ValidationError

UNREADABLE_NODE_ERRORS = (KeyError, ValueError, SchemaNotFoundError, ValidationError)
"""Errors that a read raises because of the data of one node, such as a value that its schema no longer allows."""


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
    has only one key. N keys need at most 2N-1 reads. An error of the database fails all keys, so that a retry reads
    them again.
    """

    @abstractmethod
    async def read(self, keys: list[str]) -> Sequence[ResultT | Exception]:
        """Return one result for each key, in the order of the keys.

        An exception as the result of a key is raised for this key only.
        """

    async def read_each(self, keys: Iterable[str]) -> dict[str, ResultT | Exception]:
        """Return the result of each different key, or the error that its own data causes."""
        results: dict[str, ResultT | Exception] = {}
        different_keys = list(dict.fromkeys(keys))
        batches = [different_keys] if different_keys else []
        while batches:
            batch = batches.pop()
            try:
                batch_results = await self.read(keys=batch)
            except UNREADABLE_NODE_ERRORS as exc:
                if len(batch) == 1:
                    results[batch[0]] = exc
                    continue
                middle = len(batch) // 2
                batches.extend((batch[middle:], batch[:middle]))
            else:
                results.update(zip(batch, batch_results, strict=True))
        return results

    async def batch_load_fn(self, keys: list[str]) -> list[Any]:
        results = await self.read_each(keys=keys)
        return [results[key] for key in keys]
