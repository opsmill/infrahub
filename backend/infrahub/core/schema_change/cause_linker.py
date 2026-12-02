from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.constants import (
    SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD,
    SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE,
    SCHEMA_UPDATE_NODE_INHERIT_FROM_UPDATE,
    SCHEMA_UPDATE_NODE_RELATIONSHIP_ADD,
    SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE,
    SCHEMA_UPDATE_NODE_REMOVE,
    SchemaOperationCause,
    SchemaPathType,
)
from infrahub.core.constants.schema import (
    INHERIT_FROM_PROPERTY,
    SCHEMA_ELEMENT_NAME_PROPERTY,
    SCHEMA_KIND_NAME_PROPERTIES,
    UNIQUENESS_CONSTRAINTS_PROPERTY,
)
from infrahub.core.models import SchemaItemCause
from infrahub.core.schema.derivation import SchemaValueRef, inherit_from_entry, uniqueness_constraint_entry
from infrahub.core.schema_change.constants import SCHEMA_PROPERTY_PATH_SEPARATOR
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operations import read_kind_name

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import JsonValue

    from infrahub.core.models import SchemaUpdateValidationResult
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema.derivation import SchemaDerivation
    from infrahub.core.schema_change.operations import SchemaOperation

ELEMENT_ITEM_NAMES = frozenset(
    {
        SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD,
        SCHEMA_UPDATE_NODE_RELATIONSHIP_ADD,
        SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE,
        SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE,
    }
)

type _ValueKey = tuple[str, SchemaPathType, str | None, str | None]
type _ElementKey = tuple[str, SchemaOperationSection | None, str | None]


@dataclass(frozen=True)
class _TranslatedOperation:
    position: int
    operation: SchemaOperation
    kind: str
    """The kind of the target after the load."""

    path_type: SchemaPathType | None
    element_name: str | None
    """The name of the target element after the load."""


@dataclass(frozen=True)
class _CauseIndex:
    operations_by_kind: dict[str, list[_TranslatedOperation]]
    derivations_by_value: dict[_ValueKey, list[SchemaDerivation]]


class SchemaCauseLinker:
    """Finds the operations of a schema change that caused each migration and each validation of its candidate schema."""

    def link(
        self,
        *,
        operations: Sequence[SchemaOperation],
        validation: SchemaUpdateValidationResult,
        derivations: Sequence[SchemaDerivation],
    ) -> SchemaUpdateValidationResult:
        """Return a copy of the validation result where each migration and each validation holds its causes."""
        derivations_by_value: dict[_ValueKey, list[SchemaDerivation]] = {}
        for derivation in derivations:
            derivations_by_value.setdefault(self._key(value=derivation.derived), []).append(derivation)
        index = _CauseIndex(
            operations_by_kind=self._translate(operations=operations), derivations_by_value=derivations_by_value
        )

        migrations = [
            migration.model_copy(
                update={
                    "causes": self._causes(
                        target=self._target(item_name=migration.migration_name, path=migration.path), index=index
                    )
                }
            )
            for migration in validation.migrations
        ]
        constraints = [
            constraint.model_copy(
                update={
                    "causes": self._causes(
                        target=self._target(item_name=constraint.constraint_name, path=constraint.path), index=index
                    )
                }
            )
            for constraint in validation.constraints
        ]
        return validation.model_copy(update={"migrations": migrations, "constraints": constraints})

    def _translate(self, operations: Sequence[SchemaOperation]) -> dict[str, list[_TranslatedOperation]]:
        kinds_after: dict[str, str] = {}
        element_names_after: dict[_ElementKey, str] = {}
        for operation in operations:
            if operation.operation_type == SchemaOperationType.NODE_RENAME:
                kind_name = read_kind_name(value=operation.value)
                if kind_name is not None:
                    kinds_after[operation.kind] = kind_name.kind
            elif (
                operation.operation_type == SchemaOperationType.ELEMENT_PROPERTY
                and operation.property_name == SCHEMA_ELEMENT_NAME_PROPERTY
                and isinstance(operation.value, str)
            ):
                element_names_after[operation.kind, operation.section, operation.element_name] = operation.value

        operations_by_kind: dict[str, list[_TranslatedOperation]] = {}
        for position, operation in enumerate(operations):
            # An added kind and an added element hold their names after the load, which another target can have held before it.
            kind = operation.kind
            if operation.operation_type != SchemaOperationType.NODE_ADD:
                kind = kinds_after.get(operation.kind, operation.kind)
            element_name = operation.element_name
            if operation.operation_type in {SchemaOperationType.ELEMENT_PROPERTY, SchemaOperationType.ELEMENT_REMOVE}:
                element_name = element_names_after.get(
                    (operation.kind, operation.section, operation.element_name), operation.element_name
                )
            operations_by_kind.setdefault(kind, []).append(
                _TranslatedOperation(
                    position=position,
                    operation=operation,
                    kind=kind,
                    path_type=self._path_type(section=operation.section),
                    element_name=element_name,
                )
            )
        return operations_by_kind

    def _path_type(self, section: SchemaOperationSection | None) -> SchemaPathType | None:
        match section:
            case None:
                return None
            case SchemaOperationSection.ATTRIBUTES:
                return SchemaPathType.ATTRIBUTE
            case SchemaOperationSection.RELATIONSHIPS:
                return SchemaPathType.RELATIONSHIP

    def _target(self, item_name: str, path: SchemaPath) -> SchemaValueRef:
        # The path of these items names the kind or the element, not the property that they act on.
        if item_name == SCHEMA_UPDATE_NODE_REMOVE:
            return SchemaValueRef(kind=path.schema_kind, path_type=SchemaPathType.NODE)
        if item_name == SCHEMA_UPDATE_NODE_INHERIT_FROM_UPDATE:
            return SchemaValueRef(
                kind=path.schema_kind, path_type=SchemaPathType.NODE, property_name=INHERIT_FROM_PROPERTY
            )
        if item_name in ELEMENT_ITEM_NAMES:
            return SchemaValueRef(kind=path.schema_kind, path_type=path.path_type, element_name=path.field_name)

        if path.path_type == SchemaPathType.NODE:
            return SchemaValueRef(
                kind=path.schema_kind, path_type=SchemaPathType.NODE, property_name=path.property_name
            )
        return SchemaValueRef(
            kind=path.schema_kind,
            path_type=path.path_type,
            element_name=path.field_name,
            property_name=path.property_name,
        )

    def _causes(self, target: SchemaValueRef, index: _CauseIndex) -> list[SchemaItemCause]:
        stated = {
            operation.position
            for operation in index.operations_by_kind.get(target.kind, [])
            if self._reaches(operation=operation, value=target, cause=SchemaOperationCause.STATED)
        }
        positions = stated | self._derived_positions(target=target, index=index)
        return [
            SchemaItemCause(
                operation_position=position,
                cause=SchemaOperationCause.STATED if position in stated else SchemaOperationCause.DERIVED,
            )
            for position in sorted(positions)
        ]

    def _derived_positions(self, target: SchemaValueRef, index: _CauseIndex) -> set[int]:
        positions: set[int] = set()
        visited = {target}
        pending = [target]
        while pending:
            value = pending.pop()
            for derivation in self._derivations_of(value=value, index=index):
                for source in derivation.sources:
                    positions.update(
                        operation.position
                        for operation in index.operations_by_kind.get(source.kind, [])
                        if self._reaches(operation=operation, value=source, cause=SchemaOperationCause.DERIVED)
                    )
                    if source not in visited:
                        visited.add(source)
                        pending.append(source)
        return positions

    def _derivations_of(self, value: SchemaValueRef, index: _CauseIndex) -> list[SchemaDerivation]:
        return [
            derivation
            for derivation in index.derivations_by_value.get(self._key(value=value), [])
            if value.entry is None or derivation.derived.entry is None or derivation.derived.entry == value.entry
        ]

    def _key(self, value: SchemaValueRef) -> _ValueKey:
        return value.kind, value.path_type, value.element_name, value.property_name

    def _reaches(self, operation: _TranslatedOperation, value: SchemaValueRef, cause: SchemaOperationCause) -> bool:
        # An added or removed definition sets every value inside it, but states only the definition itself.
        sets_inside = cause == SchemaOperationCause.DERIVED
        property_name = operation.operation.property_name
        match operation.operation.operation_type:
            case SchemaOperationType.NODE_ADD:
                return sets_inside
            case SchemaOperationType.NODE_REMOVE:
                return sets_inside or (value.path_type == SchemaPathType.NODE and value.property_name is None)
            case SchemaOperationType.NODE_RENAME:
                return value.path_type == SchemaPathType.NODE and value.property_name in SCHEMA_KIND_NAME_PROPERTIES
            case SchemaOperationType.NODE_PROPERTY:
                return (
                    value.path_type == SchemaPathType.NODE
                    and self._covers(property_name=property_name, value=value)
                    and (value.entry is None or self._sets_entry(operation=operation.operation, entry=value.entry))
                )
            case SchemaOperationType.ELEMENT_ADD | SchemaOperationType.ELEMENT_REMOVE:
                return self._same_element(operation=operation, value=value) and (
                    sets_inside or value.property_name is None
                )
            case SchemaOperationType.ELEMENT_PROPERTY:
                return self._same_element(operation=operation, value=value) and self._covers(
                    property_name=property_name, value=value
                )

    def _same_element(self, operation: _TranslatedOperation, value: SchemaValueRef) -> bool:
        return value.path_type == operation.path_type and value.element_name == operation.element_name

    def _covers(self, property_name: str | None, value: SchemaValueRef) -> bool:
        if property_name is None or value.property_name is None:
            return False
        return value.property_name == property_name or value.property_name.startswith(
            f"{property_name}{SCHEMA_PROPERTY_PATH_SEPARATOR}"
        )

    def _sets_entry(self, operation: SchemaOperation, entry: str) -> bool:
        entries = self._entries(property_name=operation.property_name, value=operation.value)
        previous_entries = self._entries(property_name=operation.property_name, value=operation.previous_value)
        if entries is None or previous_entries is None:
            return True
        return (entry in entries) != (entry in previous_entries)

    def _entries(self, property_name: str | None, value: JsonValue) -> set[str] | None:
        if not isinstance(value, list):
            return None
        entries: set[str] = set()
        for item in value:
            entry = self._entry(property_name=property_name, item=item)
            if entry is None:
                return None
            entries.add(entry)
        return entries

    def _entry(self, property_name: str | None, item: JsonValue) -> str | None:
        if property_name == UNIQUENESS_CONSTRAINTS_PROPERTY and isinstance(item, list):
            paths = [path for path in item if isinstance(path, str)]
            return uniqueness_constraint_entry(paths=paths) if len(paths) == len(item) else None
        if property_name == INHERIT_FROM_PROPERTY and isinstance(item, str):
            return inherit_from_entry(generic_kind=item)
        return None
