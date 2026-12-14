from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch


@dataclass(frozen=True)
class StagedSchemaEntry:
    """The schema that the staged schema change of a branch would produce, and what it was built from."""

    schema_hash: str
    """The hash of the schema of the branch that the staged schema change was applied to."""

    schema_change_id: str
    schema: SchemaBranch
    """A copy with a node cache of its own, so a purge of the registry's node cache leaves every kind readable."""


class StagedSchemaCache:
    """The staged schemas that this process built, at most one for each branch.

    An entry is replaced when its branch's staged schema is built again and dropped by `clear`, so the cache holds no
    more entries than there are branches with a staged schema change that this process read.
    """

    def __init__(self) -> None:
        self._entries: dict[str, StagedSchemaEntry] = {}

    def get(self, *, branch: str) -> StagedSchemaEntry | None:
        return self._entries.get(branch)

    def store(self, *, branch: str, entry: StagedSchemaEntry) -> None:
        """Make `entry` the one entry of the branch."""
        self._entries[branch] = entry

    def clear(self, *, branch: str) -> None:
        """Drop the entry of the branch, if it has one."""
        self._entries.pop(branch, None)


@cache
def get_staged_schema_cache() -> StagedSchemaCache:
    """Return the staged schema cache of this process, built on the first call."""
    return StagedSchemaCache()
