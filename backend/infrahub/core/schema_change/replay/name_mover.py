from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.constants.schema import (
    INHERIT_FROM_PROPERTY,
    SCHEMA_KIND_PROPERTIES_NAMING_KINDS,
    SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS,
)
from infrahub.core.schema.basenode_schema import SCHEMA_PATH_FIELD_SEPARATOR, SCHEMA_PATH_PROPERTIES
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operations import ELEMENT_OPERATION_TYPES
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineage

RELATIONSHIPS_KEY = SchemaOperationSection.RELATIONSHIPS.value


class SchemaOperationNameMover:
    """Rewrites operations to the names that a lineage gave to the kinds and elements they name."""

    def move(
        self,
        *,
        operations: Sequence[SchemaOperation],
        lineage: SchemaNameLineage,
        ancestor_schema: SchemaBranch,
    ) -> list[SchemaOperation]:
        """Return each operation with its kind, its element and the names inside its values as the lineage has them now.

        The operations name each kind and element as the schema that the lineage started from does. An operation
        that names nothing the lineage renamed is returned as the same object.

        Args:
            ancestor_schema: The schema that the lineage started from, which gives the generics of each kind.

        """
        generics_by_kind = self._generics_by_kind(ancestor_schema=ancestor_schema)
        return [
            self._move(operation=operation, lineage=lineage, generics_by_kind=generics_by_kind)
            for operation in operations
        ]

    def _generics_by_kind(self, *, ancestor_schema: SchemaBranch) -> dict[str, list[str]]:
        generics_by_kind: dict[str, list[str]] = {}
        for generic_name in ancestor_schema.generic_names:
            for kind in ancestor_schema.get_generic(name=generic_name, duplicate=False).used_by:
                generics_by_kind.setdefault(kind, []).append(generic_name)
        return generics_by_kind

    def _move(
        self, *, operation: SchemaOperation, lineage: SchemaNameLineage, generics_by_kind: Mapping[str, Sequence[str]]
    ) -> SchemaOperation:
        holders = [operation.kind, *generics_by_kind.get(operation.kind, [])]
        update: dict[str, JsonValue] = {}
        if operation.operation_type != SchemaOperationType.NODE_ADD:
            kind = self._kind(kind=operation.kind, lineage=lineage)
            if kind != operation.kind:
                update["kind"] = kind
        if (
            operation.operation_type in ELEMENT_OPERATION_TYPES
            and operation.operation_type != SchemaOperationType.ELEMENT_ADD
            and operation.section is not None
            and operation.element_name is not None
        ):
            element_name = self._element_name(
                holders=holders, section=operation.section, name=operation.element_name, lineage=lineage
            )
            if element_name != operation.element_name:
                update["element_name"] = element_name
        if operation.has_value:
            value = self._value(operation=operation, value=operation.value, holders=holders, lineage=lineage)
            if value != operation.value:
                update["value"] = value
        if operation.has_previous_value:
            previous_value = self._value(
                operation=operation, value=operation.previous_value, holders=holders, lineage=lineage
            )
            if previous_value != operation.previous_value:
                update["previous_value"] = previous_value
        if not update:
            return operation
        return operation.model_copy(update=update)

    def _value(
        self,
        *,
        operation: SchemaOperation,
        value: JsonValue,
        holders: Sequence[str],
        lineage: SchemaNameLineage,
    ) -> JsonValue:
        is_relationship = operation.section == SchemaOperationSection.RELATIONSHIPS
        match operation.operation_type:
            case SchemaOperationType.NODE_ADD if isinstance(value, dict):
                return self._kind_definition(definition=value, lineage=lineage)
            case SchemaOperationType.ELEMENT_ADD if is_relationship and isinstance(value, dict):
                return self._relationship_definition(definition=value, lineage=lineage)
            case SchemaOperationType.NODE_PROPERTY if operation.property_name in SCHEMA_KIND_PROPERTIES_NAMING_KINDS:
                return self._kinds(value=value, lineage=lineage)
            case SchemaOperationType.NODE_PROPERTY if operation.property_name in SCHEMA_PATH_PROPERTIES:
                return self._paths(value=value, holders=holders, lineage=lineage)
            case SchemaOperationType.ELEMENT_PROPERTY if (
                is_relationship and operation.property_name in SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS
            ):
                return self._kinds(value=value, lineage=lineage)
            case _:
                return value

    def _kind_definition(self, *, definition: dict[str, JsonValue], lineage: SchemaNameLineage) -> dict[str, JsonValue]:
        inherit_from = definition.get(INHERIT_FROM_PROPERTY)
        generics = [item for item in inherit_from if isinstance(item, str)] if isinstance(inherit_from, list) else []
        moved = dict(definition)
        for property_name in SCHEMA_KIND_PROPERTIES_NAMING_KINDS:
            if property_name in moved:
                moved[property_name] = self._kinds(value=moved[property_name], lineage=lineage)
        for property_name in SCHEMA_PATH_PROPERTIES:
            if property_name in moved:
                # An added kind holds no element that the lineage could rename, apart from those of its generics.
                moved[property_name] = self._paths(value=moved[property_name], holders=generics, lineage=lineage)
        relationships = moved.get(RELATIONSHIPS_KEY)
        if isinstance(relationships, list):
            moved[RELATIONSHIPS_KEY] = [
                self._relationship_definition(definition=relationship, lineage=lineage)
                if isinstance(relationship, dict)
                else relationship
                for relationship in relationships
            ]
        return moved

    def _relationship_definition(
        self, *, definition: dict[str, JsonValue], lineage: SchemaNameLineage
    ) -> dict[str, JsonValue]:
        moved = dict(definition)
        for property_name in SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS:
            if property_name in moved:
                moved[property_name] = self._kinds(value=moved[property_name], lineage=lineage)
        return moved

    def _kinds(self, *, value: JsonValue, lineage: SchemaNameLineage) -> JsonValue:
        if isinstance(value, str):
            return self._kind(kind=value, lineage=lineage)
        if isinstance(value, list):
            return [self._kinds(value=item, lineage=lineage) for item in value]
        return value

    def _kind(self, *, kind: str, lineage: SchemaNameLineage) -> str:
        current = lineage.current(origin=SchemaElementKey(kind=kind, section=None, name=None))
        return kind if current is None else current.kind

    def _paths(self, *, value: JsonValue, holders: Sequence[str], lineage: SchemaNameLineage) -> JsonValue:
        if isinstance(value, str):
            field_name, separator, rest = value.partition(SCHEMA_PATH_FIELD_SEPARATOR)
            for section in SchemaOperationSection:
                moved_name = self._element_name(holders=holders, section=section, name=field_name, lineage=lineage)
                if moved_name != field_name:
                    return f"{moved_name}{separator}{rest}"
            return value
        if isinstance(value, list):
            return [self._paths(value=item, holders=holders, lineage=lineage) for item in value]
        return value

    def _element_name(
        self, *, holders: Sequence[str], section: SchemaOperationSection, name: str, lineage: SchemaNameLineage
    ) -> str:
        """Return the name now of an element that one of these kinds, a kind then its generics, holds under this name."""
        for holder in holders:
            current = lineage.current(origin=SchemaElementKey(kind=holder, section=section, name=name))
            if current is not None and current.name is not None and current.name != name:
                return current.name
        return name
