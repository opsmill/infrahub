from __future__ import annotations

from dataclasses import dataclass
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


@dataclass(frozen=True)
class OwnSideNames:
    """The names that the side of an operation had around the schema change that holds the operation."""

    before: SchemaNameLineage
    """Holds the names of the kind and the element of the operation, and the names inside its previous value."""

    after: SchemaNameLineage
    """Holds the names inside the value of the operation."""

    @classmethod
    def around(cls, *, lineage: SchemaNameLineage, schema_change_id: str) -> OwnSideNames:
        """Return the names around one schema change, from the lineage of the side that holds it.

        Raises:
            ValueError: When the lineage does not hold the schema change.

        """
        return cls(
            before=lineage.before(schema_change_id=schema_change_id),
            after=lineage.through(schema_change_id=schema_change_id),
        )


class SchemaOperationNameMover:
    """Rewrites operations to the names that a lineage gave to the kinds and elements they name."""

    def move(
        self,
        *,
        operations: Sequence[SchemaOperation],
        lineage: SchemaNameLineage,
        ancestor_schema: SchemaBranch,
        own_names: OwnSideNames | None = None,
    ) -> list[SchemaOperation]:
        """Return each operation with its kind, its element and the names inside its values as the lineage has them now.

        Without `own_names`, the operations name each kind and element as the schema that the lineage started from
        does. An operation that names nothing the lineage renamed is returned as the same object.

        Args:
            ancestor_schema: The schema that the lineage started from, which gives the generics of each kind.
            own_names: The names of the side that made the operations, when that side renamed kinds or elements too.
                Each kind and element is then found by the name it had in the schema that both lineages started
                from, takes the name of `lineage` when `lineage` renamed it, and keeps the name of the operation
                otherwise.

        """
        generics_by_kind = self._generics_by_kind(ancestor_schema=ancestor_schema)
        return [
            self._move(operation=operation, lineage=lineage, generics_by_kind=generics_by_kind, own_names=own_names)
            for operation in operations
        ]

    def _generics_by_kind(self, *, ancestor_schema: SchemaBranch) -> dict[str, list[str]]:
        generics_by_kind: dict[str, list[str]] = {}
        for generic_name in ancestor_schema.generic_names:
            for kind in ancestor_schema.get_generic(name=generic_name, duplicate=False).used_by:
                generics_by_kind.setdefault(kind, []).append(generic_name)
        return generics_by_kind

    def _move(
        self,
        *,
        operation: SchemaOperation,
        lineage: SchemaNameLineage,
        generics_by_kind: Mapping[str, Sequence[str]],
        own_names: OwnSideNames | None,
    ) -> SchemaOperation:
        names_before = None if own_names is None else own_names.before
        names_after = None if own_names is None else own_names.after
        first_kind = self._first_kind(kind=operation.kind, own=names_before)
        holders = [] if first_kind is None else [first_kind, *generics_by_kind.get(first_kind, [])]
        update: dict[str, JsonValue] = {}
        if operation.operation_type != SchemaOperationType.NODE_ADD:
            kind = self._kind(kind=operation.kind, lineage=lineage, own=names_before)
            if kind != operation.kind:
                update["kind"] = kind
        if (
            operation.operation_type in ELEMENT_OPERATION_TYPES
            and operation.operation_type != SchemaOperationType.ELEMENT_ADD
            and operation.section is not None
            and operation.element_name is not None
        ):
            element_name = self._element_name(
                holders=holders,
                section=operation.section,
                name=operation.element_name,
                lineage=lineage,
                own=names_before,
            )
            if element_name != operation.element_name:
                update["element_name"] = element_name
        if operation.has_value:
            value = self._value(
                operation=operation, value=operation.value, holders=holders, lineage=lineage, own=names_after
            )
            if value != operation.value:
                update["value"] = value
        if operation.has_previous_value:
            previous_value = self._value(
                operation=operation,
                value=operation.previous_value,
                holders=holders,
                lineage=lineage,
                own=names_before,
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
        own: SchemaNameLineage | None,
    ) -> JsonValue:
        is_relationship = operation.section == SchemaOperationSection.RELATIONSHIPS
        match operation.operation_type:
            case SchemaOperationType.NODE_ADD if isinstance(value, dict):
                return self._kind_definition(definition=value, lineage=lineage, own=own)
            case SchemaOperationType.ELEMENT_ADD if is_relationship and isinstance(value, dict):
                return self._relationship_definition(definition=value, lineage=lineage, own=own)
            case SchemaOperationType.NODE_PROPERTY if operation.property_name in SCHEMA_KIND_PROPERTIES_NAMING_KINDS:
                return self._kinds(value=value, lineage=lineage, own=own)
            case SchemaOperationType.NODE_PROPERTY if operation.property_name in SCHEMA_PATH_PROPERTIES:
                return self._paths(value=value, holders=holders, lineage=lineage, own=own)
            case SchemaOperationType.ELEMENT_PROPERTY if (
                is_relationship and operation.property_name in SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS
            ):
                return self._kinds(value=value, lineage=lineage, own=own)
            case _:
                return value

    def _kind_definition(
        self, *, definition: dict[str, JsonValue], lineage: SchemaNameLineage, own: SchemaNameLineage | None
    ) -> dict[str, JsonValue]:
        inherit_from = definition.get(INHERIT_FROM_PROPERTY)
        generics = [
            first_kind
            for item in (inherit_from if isinstance(inherit_from, list) else [])
            if isinstance(item, str) and (first_kind := self._first_kind(kind=item, own=own)) is not None
        ]
        moved = dict(definition)
        for property_name in SCHEMA_KIND_PROPERTIES_NAMING_KINDS:
            if property_name in moved:
                moved[property_name] = self._kinds(value=moved[property_name], lineage=lineage, own=own)
        for property_name in SCHEMA_PATH_PROPERTIES:
            if property_name in moved:
                # An added kind holds no element that the lineage could rename, apart from those of its generics.
                moved[property_name] = self._paths(
                    value=moved[property_name], holders=generics, lineage=lineage, own=own
                )
        relationships = moved.get(RELATIONSHIPS_KEY)
        if isinstance(relationships, list):
            moved[RELATIONSHIPS_KEY] = [
                self._relationship_definition(definition=relationship, lineage=lineage, own=own)
                if isinstance(relationship, dict)
                else relationship
                for relationship in relationships
            ]
        return moved

    def _relationship_definition(
        self, *, definition: dict[str, JsonValue], lineage: SchemaNameLineage, own: SchemaNameLineage | None
    ) -> dict[str, JsonValue]:
        moved = dict(definition)
        for property_name in SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS:
            if property_name in moved:
                moved[property_name] = self._kinds(value=moved[property_name], lineage=lineage, own=own)
        return moved

    def _kinds(self, *, value: JsonValue, lineage: SchemaNameLineage, own: SchemaNameLineage | None) -> JsonValue:
        if isinstance(value, str):
            return self._kind(kind=value, lineage=lineage, own=own)
        if isinstance(value, list):
            return [self._kinds(value=item, lineage=lineage, own=own) for item in value]
        return value

    def _first_kind(self, *, kind: str, own: SchemaNameLineage | None) -> str | None:
        """Return the name that a kind had in the schema that the lineages started from, or `None` when its side added it."""
        if own is None:
            return kind
        origin = own.origin(current=SchemaElementKey(kind=kind, section=None, name=None))
        return None if origin is None else origin.kind

    def _kind(self, *, kind: str, lineage: SchemaNameLineage, own: SchemaNameLineage | None) -> str:
        first_kind = self._first_kind(kind=kind, own=own)
        if first_kind is None:
            return kind
        current = lineage.current(origin=SchemaElementKey(kind=first_kind, section=None, name=None))
        if current is None or current.kind == first_kind:
            return kind
        return current.kind

    def _paths(
        self,
        *,
        value: JsonValue,
        holders: Sequence[str],
        lineage: SchemaNameLineage,
        own: SchemaNameLineage | None,
    ) -> JsonValue:
        if isinstance(value, str):
            field_name, separator, rest = value.partition(SCHEMA_PATH_FIELD_SEPARATOR)
            for section in SchemaOperationSection:
                moved_name = self._element_name(
                    holders=holders, section=section, name=field_name, lineage=lineage, own=own
                )
                if moved_name != field_name:
                    return f"{moved_name}{separator}{rest}"
            return value
        if isinstance(value, list):
            return [self._paths(value=item, holders=holders, lineage=lineage, own=own) for item in value]
        return value

    def _first_element_name(
        self, *, holder: str, section: SchemaOperationSection, name: str, own: SchemaNameLineage | None
    ) -> str | None:
        """Return the name that an element of a kind had in the schema that the lineages started from.

        Args:
            holder: The kind, named as in that schema.
            name: The element, named as its side names it.

        Returns:
            `None` when its side holds no such element of that schema.

        """
        if own is None:
            return name
        holder_now = own.current(origin=SchemaElementKey(kind=holder, section=None, name=None))
        if holder_now is None:
            return None
        origin = own.origin(current=SchemaElementKey(kind=holder_now.kind, section=section, name=name))
        return None if origin is None else origin.name

    def _element_name(
        self,
        *,
        holders: Sequence[str],
        section: SchemaOperationSection,
        name: str,
        lineage: SchemaNameLineage,
        own: SchemaNameLineage | None,
    ) -> str:
        """Return the name now of an element that one of these kinds, a kind then its generics, holds under this name."""
        for holder in holders:
            first_name = self._first_element_name(holder=holder, section=section, name=name, own=own)
            if first_name is None:
                continue
            current = lineage.current(origin=SchemaElementKey(kind=holder, section=section, name=first_name))
            if current is not None and current.name is not None and current.name != first_name:
                return current.name
        return name
