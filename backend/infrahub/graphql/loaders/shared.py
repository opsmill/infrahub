from abc import ABC, abstractmethod
from collections.abc import Sequence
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

    When the data behind a key makes the read fail, each half of the keys is read separately, until the read that fails
    has only one key. An error of the database fails all keys, so that a retry reads them again.
    """

    @abstractmethod
    async def read(self, keys: list[str]) -> Sequence[ResultT | Exception]:
        """Return one result for each key, in the order of the keys.

        An exception as the result of a key is raised for this key only.
        """

    async def batch_load_fn(self, keys: list[str]) -> list[Any]:
        try:
            return list(await self.read(keys=keys))
        except UNREADABLE_NODE_ERRORS:
            if len(keys) == 1:
                raise

        middle = len(keys) // 2
        results: list[Any] = []
        for half in (keys[:middle], keys[middle:]):
            try:
                results.extend(await self.batch_load_fn(half))
            except UNREADABLE_NODE_ERRORS as exc:
                # Only a read of one key raises one of these errors, so the exception takes the place of one result.
                results.append(exc)
        return results
