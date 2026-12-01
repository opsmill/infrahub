from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from infrahub.core.constants import SchemaPathType
from infrahub.core.schema import RelationshipSchema
from infrahub.core.schema.basenode_schema import SCHEMA_PATH_PROPERTIES
from infrahub.core.schema.derivation import (
    UNIQUENESS_CONSTRAINTS_PROPERTY,
    SchemaDerivation,
    SchemaValueRef,
    uniqueness_constraints_derivations,
)
from infrahub.core.schema_change.constants import SCHEMA_ELEMENT_NAME_PROPERTY

if TYPE_CHECKING:
    from infrahub.core.schema import AttributeSchema, MainSchemaTypes

SCHEMA_PATH_FIELD_SEPARATOR = "__"
"""The separator after the name of the attribute or the relationship that a schema path starts with."""


@dataclass
class FieldNameChanges:
    """The attribute and relationship names that the operations removed or renamed on one kind, by name before the change.

    The path properties of the kind, such as its human-friendly ID, start with these names. A path property that no
    operation set still uses the names before the operations, and a path property that an operation set already
    uses the names after them, so only the first kind is rewritten.
    """

    removed: set[str] = field(default_factory=set)
    renamed: dict[str, str] = field(default_factory=dict)
    path_types: dict[str, SchemaPathType] = field(default_factory=dict)
    """Whether each removed or renamed element is an attribute or a relationship, by name before the change."""

    rename_positions: dict[str, int] = field(default_factory=dict)
    """The position of the operation that renamed each element, by the ID of the element."""

    original_names: dict[str, str] = field(default_factory=dict)
    """The name of each renamed element before the operations, by the ID of the element."""

    set_path_properties: set[str] = field(default_factory=set)

    def rename(self, element: AttributeSchema | RelationshipSchema, old_name: str, position: int) -> None:
        if element.id is None:
            original_name = self._original_name(name=old_name)
        else:
            original_name = self.original_names.setdefault(element.id, old_name)
            self.rename_positions[element.id] = position
        self.renamed[original_name] = element.name
        self.path_types[original_name] = self._path_type(element=element)

    def was_renamed(self, element: AttributeSchema | RelationshipSchema) -> bool:
        return element.id is not None and element.id in self.rename_positions

    def remove(self, element: AttributeSchema | RelationshipSchema) -> None:
        original_name = self._original_name(name=element.name)
        self.renamed.pop(original_name, None)
        self.removed.add(original_name)
        self.path_types[original_name] = self._path_type(element=element)

    def set_property(self, property_name: str) -> None:
        if property_name in SCHEMA_PATH_PROPERTIES:
            self.set_path_properties.add(property_name)

    def rewrite_paths(self, node: MainSchemaTypes) -> list[SchemaDerivation]:
        """Rewrite the path properties of the kind to the names after the operations, except the ones an operation set.

        Returns one record for each path property that the rewrite changed, and one for each uniqueness constraint
        that is in only one of the lists before and after. The sources of a record are `name` of each renamed element
        and each removed element that the value before named.
        """
        values_before = {
            property_name: copy.deepcopy(getattr(node, property_name)) for property_name in SCHEMA_PATH_PROPERTIES
        }
        node.apply_schema_path_updates(
            deleted_field_names=self.removed,
            renamed_field_name_map=self.renamed,
            kept_properties=self.set_path_properties,
        )

        derivations: list[SchemaDerivation] = []
        for property_name, value_before in values_before.items():
            value_after = getattr(node, property_name)
            if value_after == value_before:
                continue
            sources = self._sources(kind=node.kind, paths=self._paths(value=value_before))
            if property_name == UNIQUENESS_CONSTRAINTS_PROPERTY:
                derivations.extend(
                    uniqueness_constraints_derivations(
                        kind=node.kind, before=value_before, after=value_after, sources=sources
                    )
                )
            else:
                derivations.append(
                    SchemaDerivation(
                        derived=SchemaValueRef(
                            kind=node.kind, path_type=SchemaPathType.NODE, property_name=property_name
                        ),
                        sources=sources,
                    )
                )
        return derivations

    def _sources(self, kind: str, paths: list[str]) -> tuple[SchemaValueRef, ...]:
        named = {path.split(SCHEMA_PATH_FIELD_SEPARATOR, maxsplit=1)[0] for path in paths}
        renamed = [
            (original_name, new_name) for original_name, new_name in self.renamed.items() if original_name in named
        ]
        removed = sorted(name for name in self.removed if name in named)
        if not renamed and not removed:
            # Only the removal of a duplicate uniqueness constraint changes a value that names no changed element.
            renamed = list(self.renamed.items())
            removed = sorted(self.removed)
        return (
            *(
                SchemaValueRef(
                    kind=kind,
                    path_type=self.path_types[original_name],
                    element_name=new_name,
                    property_name=SCHEMA_ELEMENT_NAME_PROPERTY,
                )
                for original_name, new_name in renamed
            ),
            *(SchemaValueRef(kind=kind, path_type=self.path_types[name], element_name=name) for name in removed),
        )

    def _paths(self, value: list[list[str]] | list[str] | str | None) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return [path for item in value for path in ([item] if isinstance(item, str) else item)]

    def _path_type(self, element: AttributeSchema | RelationshipSchema) -> SchemaPathType:
        if isinstance(element, RelationshipSchema):
            return SchemaPathType.RELATIONSHIP
        return SchemaPathType.ATTRIBUTE

    def _original_name(self, name: str) -> str:
        for original_name, new_name in self.renamed.items():
            if new_name == name:
                return original_name
        return name
