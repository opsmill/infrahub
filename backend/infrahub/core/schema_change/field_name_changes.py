from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING

from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY
from infrahub.core.schema.basenode_schema import SCHEMA_PATH_PROPERTIES
from infrahub.core.schema.derivation import SchemaValueRef
from infrahub.core.schema.path_rewrite_derivation import changed_fields_named_by, path_property_derivations
from infrahub.core.schema_change.schema_elements import section_path_type

if TYPE_CHECKING:
    from infrahub.core.constants import SchemaPathType
    from infrahub.core.schema import AttributeSchema, MainSchemaTypes, RelationshipSchema
    from infrahub.core.schema.derivation import SchemaDerivation
    from infrahub.core.schema_change.enums import SchemaOperationSection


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

    def rename(
        self,
        element: AttributeSchema | RelationshipSchema,
        section: SchemaOperationSection,
        old_name: str,
        position: int,
    ) -> None:
        if element.id is None:
            original_name = self._original_name(name=old_name)
        else:
            original_name = self.original_names.setdefault(element.id, old_name)
            self.rename_positions[element.id] = position
        self.renamed[original_name] = element.name
        self.path_types[original_name] = section_path_type(section=section)

    def was_renamed(self, element: AttributeSchema | RelationshipSchema) -> bool:
        return element.id is not None and element.id in self.rename_positions

    def remove(self, element: AttributeSchema | RelationshipSchema, section: SchemaOperationSection) -> None:
        original_name = self._original_name(name=element.name)
        self.renamed.pop(original_name, None)
        self.removed.add(original_name)
        self.path_types[original_name] = section_path_type(section=section)

    def set_property(self, property_name: str) -> None:
        if property_name in SCHEMA_PATH_PROPERTIES:
            self.set_path_properties.add(property_name)

    def rewrite_paths(self, node: MainSchemaTypes) -> list[SchemaDerivation]:
        """Rewrite the path properties that no operation set to the names after the operations, and return the records of the values it changed."""
        rewrite = node.rewrite_schema_paths(
            deleted_field_names=self.removed,
            renamed_field_name_map=self.renamed,
            kept_properties=self.set_path_properties,
        )
        node.set_rewritten_paths(rewrite=rewrite)
        return path_property_derivations(rewrite=rewrite, sources=partial(self._sources, kind=node.kind))

    def _sources(self, paths: list[str], kind: str) -> tuple[SchemaValueRef, ...]:
        named = changed_fields_named_by(paths=paths, changed_field_names=[*self.renamed, *self.removed])
        return (
            *(
                SchemaValueRef(
                    kind=kind,
                    path_type=self.path_types[original_name],
                    element_name=new_name,
                    property_name=SCHEMA_ELEMENT_NAME_PROPERTY,
                )
                for original_name, new_name in self.renamed.items()
                if original_name in named
            ),
            *(
                SchemaValueRef(kind=kind, path_type=self.path_types[name], element_name=name)
                for name in sorted(self.removed)
                if name in named
            ),
        )

    def _original_name(self, name: str) -> str:
        for original_name, new_name in self.renamed.items():
            if new_name == name:
                return original_name
        return name
