from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaOperationType
from infrahub.core.schema_change.operations import read_kind_name

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.protocols import (
        DataChangeChecker,
        ImpactRecordKindReader,
        StagedSchemaChangeReader,
    )
    from infrahub.core.timestamp import Timestamp


class StagedImpactDataChangeReader:
    """Tells whether the branch of a staged impact changed a node of a kind that a record of the impact names, after a time.

    A record names a kind as the staged schema change leaves it, while the nodes of the branch keep the name that the
    schema of the branch holds until the staged schema change is applied, so a renamed kind is read under that name.
    """

    def __init__(
        self,
        record_kinds: ImpactRecordKindReader,
        staged_schema_changes: StagedSchemaChangeReader,
        checker: DataChangeChecker,
    ) -> None:
        self.record_kinds = record_kinds
        self.staged_schema_changes = staged_schema_changes
        self.checker = checker

    async def read(self, *, impact_id: str, branch: str, since: Timestamp) -> bool | None:
        """Return whether the branch changed a node of a kind that a record of the impact names after `since`.

        An impact with no record, or that is not stored, names no kind, and nothing changed for it. Return `None` when
        the checker could not tell.
        """
        kinds_by_impact = await self.record_kinds.list_impact_record_kinds(impact_ids=[impact_id])
        record_kinds = kinds_by_impact.get(impact_id, ())
        if not record_kinds:
            return False
        staged = await self.staged_schema_changes.get_staged_schema_change(branch=branch)
        names_before = self._kind_names_before(operations=staged.operations if staged is not None else ())
        branch_kinds = sorted({names_before.get(kind, kind) for kind in record_kinds})
        return await self.checker.has_changed(branch=branch, kinds=branch_kinds, since=since)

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
