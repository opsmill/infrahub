from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple, assert_never

from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY, SCHEMA_KIND_NAME_PROPERTIES
from infrahub.core.models import SchemaItemCause
from infrahub.core.schema.derivation import SchemaValueRef, property_entries
from infrahub.core.schema_change.constants import SCHEMA_PROPERTY_PATH_SEPARATOR
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operations import read_kind_name
from infrahub.core.schema_change.schema_elements import section_path_type

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.models import SchemaUpdateValidationResult
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema.derivation import SchemaDerivation
    from infrahub.core.schema_change.operations import SchemaOperation


class _ValueKey(NamedTuple):
    """The fields of a value without its entry, so that the records of every entry of a property share a key."""

    kind: str
    path_type: SchemaPathType
    element_name: str | None
    property_name: str | None


class _ElementKey(NamedTuple):
    """An attribute or a relationship of a kind, named as an operation holds it, before the load."""

    kind: str
    section: SchemaOperationSection | None
    element_name: str | None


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
                update={"causes": self._causes(target=self._target(path=migration.target_path), index=index)}
            )
            for migration in validation.migrations
        ]
        constraints = [
            constraint.model_copy(
                update={"causes": self._causes(target=self._target(path=constraint.target_path), index=index)}
            )
            for constraint in validation.constraints
        ]
        return validation.model_copy(update={"migrations": migrations, "constraints": constraints})

    def _translate(self, operations: Sequence[SchemaOperation]) -> dict[str, list[_TranslatedOperation]]:
        """Group the operations by the kind of their target after the load, with the names after the load.

        The kind and the element name of an operation are translated through the renames of the load, except the kind
        of an added kind and the name of an added element: they already hold their names after the load, which another
        target can have held before it.
        """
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
                element_names_after[self._element_key(operation=operation)] = operation.value

        operations_by_kind: dict[str, list[_TranslatedOperation]] = {}
        for position, operation in enumerate(operations):
            kind = operation.kind
            if operation.operation_type != SchemaOperationType.NODE_ADD:
                kind = kinds_after.get(operation.kind, operation.kind)
            element_name = operation.element_name
            if operation.operation_type in {SchemaOperationType.ELEMENT_PROPERTY, SchemaOperationType.ELEMENT_REMOVE}:
                element_name = element_names_after.get(self._element_key(operation=operation), operation.element_name)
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

    def _element_key(self, operation: SchemaOperation) -> _ElementKey:
        return _ElementKey(kind=operation.kind, section=operation.section, element_name=operation.element_name)

    def _path_type(self, section: SchemaOperationSection | None) -> SchemaPathType | None:
        if section is None:
            return None
        return section_path_type(section=section)

    def _target(self, path: SchemaPath) -> SchemaValueRef:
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
        """Return the causes of the target in the order of the operations.

        An operation that is both a stated and a derived cause is kept as stated.
        """
        stated = {
            operation.position
            for operation in index.operations_by_kind.get(target.kind, [])
            if self._states(operation=operation, value=target)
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
        """Return the operations that set a source of a record of the target, or of a record of such a source.

        The search keeps the values it visited, so a loop of records ends.
        """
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
                        if self._sets(operation=operation, value=source)
                    )
                    if source not in visited:
                        visited.add(source)
                        pending.append(source)
        return positions

    def _derivations_of(self, value: SchemaValueRef, index: _CauseIndex) -> list[SchemaDerivation]:
        """Return the records of the value; a value or a record without an entry matches every entry of its property."""
        return [
            derivation
            for derivation in index.derivations_by_value.get(self._key(value=value), [])
            if value.entry is None or derivation.derived.entry is None or derivation.derived.entry == value.entry
        ]

    def _key(self, value: SchemaValueRef) -> _ValueKey:
        return _ValueKey(
            kind=value.kind,
            path_type=value.path_type,
            element_name=value.element_name,
            property_name=value.property_name,
        )

    def _states(self, operation: _TranslatedOperation, value: SchemaValueRef) -> bool:
        """Return whether the operation changes the value itself, or a property that the value is nested in.

        An added kind states nothing, and a removed kind and an added or removed element state only themselves, not
        a value inside them.
        """
        match operation.operation.operation_type:
            case SchemaOperationType.NODE_ADD:
                return False
            case SchemaOperationType.NODE_REMOVE:
                return value.path_type == SchemaPathType.NODE and value.property_name is None
            case SchemaOperationType.NODE_RENAME:
                return value.path_type == SchemaPathType.NODE and value.property_name in SCHEMA_KIND_NAME_PROPERTIES
            case SchemaOperationType.NODE_PROPERTY:
                return value.path_type == SchemaPathType.NODE and self._covers(
                    property_name=operation.operation.property_name, value=value
                )
            case SchemaOperationType.ELEMENT_ADD | SchemaOperationType.ELEMENT_REMOVE:
                return self._same_element(operation=operation, value=value) and value.property_name is None
            case SchemaOperationType.ELEMENT_PROPERTY:
                return self._same_element(operation=operation, value=value) and self._covers(
                    property_name=operation.operation.property_name, value=value
                )
            case _ as unreachable:
                assert_never(unreachable)

    def _sets(self, operation: _TranslatedOperation, value: SchemaValueRef) -> bool:
        """Return whether the operation sets the value, which makes it a derived cause of a record that reads it.

        An operation sets what it states, and an added or removed kind or element also sets every value inside it. Of
        the entries of a list property, an operation on the property sets only those that it adds or removes.
        """
        match operation.operation.operation_type:
            case SchemaOperationType.NODE_ADD | SchemaOperationType.NODE_REMOVE:
                return True
            case SchemaOperationType.ELEMENT_ADD | SchemaOperationType.ELEMENT_REMOVE:
                return self._same_element(operation=operation, value=value)
            case SchemaOperationType.NODE_PROPERTY:
                return self._states(operation=operation, value=value) and (
                    value.entry is None or self._sets_entry(operation=operation.operation, entry=value.entry)
                )
            case SchemaOperationType.NODE_RENAME | SchemaOperationType.ELEMENT_PROPERTY:
                return self._states(operation=operation, value=value)
            case _ as unreachable:
                assert_never(unreachable)

    def _same_element(self, operation: _TranslatedOperation, value: SchemaValueRef) -> bool:
        return value.path_type == operation.path_type and value.element_name == operation.element_name

    def _covers(self, property_name: str | None, value: SchemaValueRef) -> bool:
        """Return whether the value is the property, or a property nested in it.

        A value of a property that holds the property, such as `parameters` for `parameters.regex`, is not covered.
        """
        if property_name is None or value.property_name is None:
            return False
        return value.property_name == property_name or value.property_name.startswith(
            f"{property_name}{SCHEMA_PROPERTY_PATH_SEPARATOR}"
        )

    def _sets_entry(self, operation: SchemaOperation, entry: str) -> bool:
        """Return whether the entry is in exactly one of the value and the previous value of the operation.

        Returns True when either of them is not a list of entries.
        """
        entries = property_entries(property_name=operation.property_name, value=operation.value)
        previous_entries = property_entries(property_name=operation.property_name, value=operation.previous_value)
        if entries is None or previous_entries is None:
            return True
        return (entry in entries) != (entry in previous_entries)
