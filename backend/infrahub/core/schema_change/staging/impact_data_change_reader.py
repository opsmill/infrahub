from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaOperationType
from infrahub.core.schema_change.operations import read_kind_name

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.protocols import (
        DataChangeCounter,
        ImpactRecordKindReader,
        StagedSchemaChangeReader,
    )
    from infrahub.core.timestamp import Timestamp


@dataclass(frozen=True)
class KindDataChange:
    kind: str
    """The kind as a record of the impact names it, which is its new name when the staged schema change renames it."""

    count: int
    """The number of nodes of the kind that the branch changed."""


@dataclass(frozen=True)
class ImpactDataChanges:
    kinds: tuple[KindDataChange, ...]
    """One entry for each kind that a record of the impact names, in alphabetical order."""

    limit_reached: bool
    """Whether the read stopped at its limit of changed edges; each count is then a lower bound."""


class StagedImpactDataChangeReader:
    """Counts, for each kind that a record of a staged impact names, the nodes that its branch changed after a time.

    A record names a kind as the staged schema change leaves it, while the nodes of the branch keep the name that the
    schema of the branch holds until the staged schema change is applied, so a renamed kind is counted under that name.
    """

    def __init__(
        self,
        record_kinds: ImpactRecordKindReader,
        staged_schema_changes: StagedSchemaChangeReader,
        counter: DataChangeCounter,
    ) -> None:
        self.record_kinds = record_kinds
        self.staged_schema_changes = staged_schema_changes
        self.counter = counter

    async def read(self, *, impact_id: str, branch: str, since: Timestamp) -> ImpactDataChanges:
        """Return how many nodes of each kind that a record of the impact names the branch changed after `since`.

        An impact with no record, or that is not stored, has no entry.
        """
        kinds_by_impact = await self.record_kinds.list_impact_record_kinds(impact_ids=[impact_id])
        record_kinds = kinds_by_impact.get(impact_id, ())
        if not record_kinds:
            return ImpactDataChanges(kinds=(), limit_reached=False)
        staged = await self.staged_schema_changes.get_staged_schema_change(branch=branch)
        names_before = self._kind_names_before(operations=staged.operations if staged is not None else ())
        branch_kinds = {kind: names_before.get(kind, kind) for kind in record_kinds}
        counts = await self.counter.count(branch=branch, kinds=sorted(set(branch_kinds.values())), since=since)
        return ImpactDataChanges(
            kinds=tuple(
                KindDataChange(kind=kind, count=counts.counts.get(branch_kinds[kind], 0)) for kind in record_kinds
            ),
            limit_reached=counts.limit_reached,
        )

    def _kind_names_before(self, operations: Sequence[SchemaOperation]) -> dict[str, str]:
        """Return the name before the operations of each kind that they rename, by its name after them."""
        names_before: dict[str, str] = {}
        for operation in operations:
            if operation.operation_type != SchemaOperationType.NODE_RENAME:
                continue
            kind_name = read_kind_name(value=operation.value)
            if kind_name is not None:
                names_before[kind_name.kind] = operation.kind
        return names_before
