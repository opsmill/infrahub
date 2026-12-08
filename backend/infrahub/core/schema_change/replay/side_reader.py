from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from infrahub.core.schema_change.enums import SchemaChangeStepDirection, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operations import read_kind_name
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.name_mover import OwnSideNames
from infrahub.core.schema_change.replay.side_replay import AddedKey, Identity, Replay, SideOperation

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
    from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineage, SchemaNameLineageBuilder
    from infrahub.core.schema_change.replay.planner import StoredSchemaChange
    from infrahub.core.schema_change.replay.schema_reader import ReplaySchemaReader

DIRECTION_SIDES: dict[SchemaChangeStepDirection, tuple[ConflictSide, ConflictSide]] = {
    SchemaChangeStepDirection.DEFAULT_ON_BRANCH: (ConflictSide.DEFAULT_BRANCH, ConflictSide.BRANCH),
    SchemaChangeStepDirection.BRANCH_ON_DEFAULT: (ConflictSide.BRANCH, ConflictSide.DEFAULT_BRANCH),
    SchemaChangeStepDirection.DIRECT: (ConflictSide.BRANCH, ConflictSide.DEFAULT_BRANCH),
}
"""The side that made the schema changes of a direction, then the side whose schema they are applied to."""


class _ElementName(NamedTuple):
    """The name that an element has on a side at one moment, on a kind that keeps its identity through its renames."""

    kind: Identity
    section: SchemaOperationSection
    name: str


class SchemaReplaySideReader:
    """Reads the schema changes of one side, the kind and the element that each operation acts on, and what both sides renamed."""

    def __init__(self, lineage_builder: SchemaNameLineageBuilder, schema_reader: ReplaySchemaReader) -> None:
        self.lineage_builder = lineage_builder
        self.schema_reader = schema_reader

    def read(
        self,
        *,
        direction: SchemaChangeStepDirection,
        base_schema: SchemaBranch,
        target_schema: SchemaBranch,
        target_changes: Sequence[StoredSchemaChange],
        changes: Sequence[StoredSchemaChange],
        resolutions: SchemaConflictResolutions,
    ) -> Replay:
        """Return the replay of `changes` on the target side, the schema changes in version order.

        Args:
            direction: With the direction `direct`, the schema changes are read as those of the branch and the
                schema as that of the default branch.
            base_schema: The schema that both sides started from.
            target_schema: The schema now of the side that the schema changes are applied to.
            target_changes: The schema changes that this side applied after `base_schema`.

        """
        ordered = tuple(sorted(changes, key=lambda schema_change: schema_change.version))
        source_lineage = self.lineage_builder.build(schema_changes=ordered)
        names_before = [
            source_lineage.before(schema_change_id=schema_change.schema_change_id) for schema_change in ordered
        ]
        names_after = [*names_before[1:], source_lineage] if ordered else []
        source_side, target_side = DIRECTION_SIDES[direction]
        return Replay(
            direction=direction,
            source_side=source_side,
            target_side=target_side,
            base_schema=base_schema,
            target_schema=target_schema,
            changes=ordered,
            own_names=tuple(
                OwnSideNames(before=before, after=after)
                for before, after in zip(names_before, names_after, strict=True)
            ),
            source_lineage=source_lineage,
            target_lineage=self.lineage_builder.build(schema_changes=target_changes),
            operations=self._side_operations(changes=ordered, names_before=names_before, base_schema=base_schema),
            resolutions=resolutions,
        )

    def _side_operations(
        self,
        *,
        changes: Sequence[StoredSchemaChange],
        names_before: Sequence[SchemaNameLineage],
        base_schema: SchemaBranch,
    ) -> tuple[SideOperation, ...]:
        operations: list[SideOperation] = []
        added_kinds: dict[str, AddedKey] = {}
        added_elements: dict[_ElementName, AddedKey] = {}
        for change_index, schema_change in enumerate(changes):
            # An operation names its kind and its element as they were before its schema change.
            kinds_before = dict(added_kinds)
            elements_before = dict(added_elements)
            of_schema_change: list[SideOperation] = []
            for position, operation in enumerate(schema_change.operations):
                added = AddedKey(change_index=change_index, position=position)
                kind = self._kind_identity(
                    operation=operation,
                    added=added,
                    names_before=names_before[change_index],
                    base_schema=base_schema,
                    kinds_before=kinds_before,
                    added_kinds=added_kinds,
                )
                element = self._element_identity(
                    operation=operation,
                    kind=kind,
                    added=added,
                    names_before=names_before[change_index],
                    base_schema=base_schema,
                    elements_before=elements_before,
                    added_elements=added_elements,
                )
                if operation.operation_type == SchemaOperationType.NODE_ADD:
                    added_kinds[operation.kind] = added
                elif (
                    operation.operation_type == SchemaOperationType.ELEMENT_ADD
                    and kind is not None
                    and operation.section is not None
                    and operation.element_name is not None
                ):
                    added_elements[_ElementName(kind=kind, section=operation.section, name=operation.element_name)] = (
                        added
                    )
                of_schema_change.append(
                    SideOperation(
                        change_index=change_index, position=position, operation=operation, kind=kind, element=element
                    )
                )
            added_kinds = self._added_kinds_after(added_kinds=added_kinds, operations=of_schema_change)
            added_elements = self._added_elements_after(added_elements=added_elements, operations=of_schema_change)
            operations.extend(of_schema_change)
        return tuple(operations)

    def _kind_identity(
        self,
        *,
        operation: SchemaOperation,
        added: AddedKey,
        names_before: SchemaNameLineage,
        base_schema: SchemaBranch,
        kinds_before: Mapping[str, AddedKey],
        added_kinds: Mapping[str, AddedKey],
    ) -> Identity | None:
        if operation.operation_type == SchemaOperationType.NODE_ADD:
            return added
        if operation.kind in kinds_before:
            return kinds_before[operation.kind]
        origin = names_before.origin(current=SchemaElementKey(kind=operation.kind, section=None, name=None))
        if origin is not None and self.schema_reader.holds_kind(schema=base_schema, kind=origin.kind):
            return origin
        return added_kinds.get(operation.kind)

    def _element_identity(
        self,
        *,
        operation: SchemaOperation,
        kind: Identity | None,
        added: AddedKey,
        names_before: SchemaNameLineage,
        base_schema: SchemaBranch,
        elements_before: Mapping[_ElementName, AddedKey],
        added_elements: Mapping[_ElementName, AddedKey],
    ) -> Identity | None:
        if operation.section is None or operation.element_name is None:
            return None
        if operation.operation_type == SchemaOperationType.ELEMENT_ADD:
            return added
        if kind is None:
            return None
        element_name = _ElementName(kind=kind, section=operation.section, name=operation.element_name)
        if element_name in elements_before:
            return elements_before[element_name]
        if isinstance(kind, SchemaElementKey):
            origin = names_before.origin(
                current=SchemaElementKey(kind=operation.kind, section=operation.section, name=operation.element_name)
            )
            if origin is not None and self.schema_reader.holds(schema=base_schema, key=origin):
                return origin
        return added_elements.get(element_name)

    def _added_kinds_after(
        self, *, added_kinds: Mapping[str, AddedKey], operations: Sequence[SideOperation]
    ) -> dict[str, AddedKey]:
        after = dict(added_kinds)
        for operation in operations:
            operation_type = operation.operation.operation_type
            if not isinstance(operation.kind, AddedKey) or operation_type not in {
                SchemaOperationType.NODE_REMOVE,
                SchemaOperationType.NODE_RENAME,
            }:
                continue
            after = {name: added for name, added in after.items() if added != operation.kind}
            kind_name = read_kind_name(value=operation.operation.value)
            if operation_type == SchemaOperationType.NODE_RENAME and kind_name is not None:
                after[kind_name.kind] = operation.kind
        return after

    def _added_elements_after(
        self, *, added_elements: Mapping[_ElementName, AddedKey], operations: Sequence[SideOperation]
    ) -> dict[_ElementName, AddedKey]:
        after = dict(added_elements)
        for operation in operations:
            is_removal = operation.operation.operation_type == SchemaOperationType.ELEMENT_REMOVE
            if (
                not isinstance(operation.element, AddedKey)
                or operation.kind is None
                or operation.operation.section is None
                or not (is_removal or operation.operation.is_rename)
            ):
                continue
            after = {name: added for name, added in after.items() if added != operation.element}
            new_name = operation.operation.value
            if not is_removal and isinstance(new_name, str):
                after[_ElementName(kind=operation.kind, section=operation.operation.section, name=new_name)] = (
                    operation.element
                )
        return after
