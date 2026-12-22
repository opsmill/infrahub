from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.models import StagedOperationProblem


@dataclass(frozen=True)
class StagedSchemaBuild:
    """What a build of the staged schema of a branch was built from."""

    schema_hash: str
    """The hash of the schema of the branch that the staged schema change was applied to."""

    default_branch_schema_hash: str
    """The hash of the schema of the default branch that the staged schema was processed with."""

    schema_change_id: str


@dataclass(frozen=True)
class StagedSchemaEntry(StagedSchemaBuild):
    """The schema that the staged schema change of a branch would produce, and what it was built from."""

    schema: SchemaBranch
    """A copy with a node cache of its own, which holds only the node schemas of its kinds.

    A purge of the registry's node cache leaves every kind of the copy readable.
    """


@dataclass(frozen=True)
class StagedSchemaRefusal(StagedSchemaBuild):
    """The refusal of the operations of the staged schema change of a branch, and what it was built from.

    It holds what the error says rather than the error, because raising one stored error again adds to its traceback.
    """

    invalid_operations: tuple[StagedOperationProblem, ...]
    schema_error: str | None


class StagedSchemaCache:
    """The staged schemas, or their refusals, that this process built, at most one for each branch.

    An entry is replaced when its branch's staged schema is built again, and dropped by `clear`. The cache holds no more
    entries than there are branches whose staged schema this process built.
    """

    def __init__(self) -> None:
        self._entries: dict[str, StagedSchemaEntry | StagedSchemaRefusal] = {}

    def get(self, *, branch: str) -> StagedSchemaEntry | StagedSchemaRefusal | None:
        return self._entries.get(branch)

    def store(self, *, branch: str, entry: StagedSchemaEntry | StagedSchemaRefusal) -> None:
        """Make `entry` the one entry of the branch."""
        self._entries[branch] = entry

    def clear(self, *, branch: str) -> None:
        """Drop the entry of the branch, if it has one."""
        self._entries.pop(branch, None)
