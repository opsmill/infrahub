from collections.abc import Sequence
from functools import partial
from typing import TYPE_CHECKING

from infrahub.core.constants import OBJECT_TEMPLATE_RELATIONSHIP_NAME, PROFILES_RELATIONSHIP_NAME, SchemaPathType
from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY, UNIQUENESS_CONSTRAINTS_PROPERTY

from .basenode_schema import (
    DefaultFilterChange,
    RewrittenUniquenessConstraint,
    SchemaPathListChange,
    SchemaPathRewrite,
    UniquenessConstraintsChange,
    schema_path_field_name,
)
from .derivation import (
    SchemaDerivation,
    SchemaValueRef,
    inherit_from_value,
    node_property_value,
    uniqueness_constraint_entry,
)
from .generic_schema import GenericSchema
from .node_schema import NodeSchema
from .order_by import is_metadata_order_by_entry
from .path_rewrite_derivation import path_property_derivations

PROPERTIES_INHERITED_FROM_GENERIC: tuple[str, ...] = (
    "human_friendly_id",
    "display_label",
    "display_labels",
    "default_filter",
    "menu_placement",
    "uniqueness_constraints",
    "icon",
    "order_by",
)

if TYPE_CHECKING:
    from .section import SectionSchema


class NodeInheritanceHandler:
    def inherit_from_interface(self, node: NodeSchema, interface: GenericSchema) -> list[SchemaDerivation]:
        """Extend a node with the attributes, the relationships and the unset properties of a generic.

        Returns the values of the node that it changed: an added attribute or relationship, a copied property, and a
        path property rewritten after a rename on the generic. The record of an added attribute or relationship also
        takes the entry of the generic in `inherit_from` of the node as a source, so that a node that starts to inherit
        from the generic links the element to that change of `inherit_from`.
        """
        derivations: list[SchemaDerivation] = []
        existing_inherited_attributes: dict[str, int] = {
            item.name: idx for idx, item in enumerate(node.attributes) if item.inherited
        }
        existing_inherited_relationships: dict[str, int] = {
            item.name: idx for idx, item in enumerate(node.relationships) if item.inherited
        }

        for prop_name in PROPERTIES_INHERITED_FROM_GENERIC:
            if getattr(interface, prop_name) and not getattr(node, prop_name):
                setattr(node, prop_name, getattr(interface, prop_name))
                derivations.extend(
                    self._copied_property_derivations(node=node, interface=interface, property_name=prop_name)
                )

        # Build a mapping from source_attribute_id to (index, old_name) for existing inherited attributes
        # This allows us to detect renamed attributes by their source ID
        existing_inherited_attr_by_source_id: dict[str, tuple[int, str]] = {
            item.source_attribute_id: (idx, item.name)
            for idx, item in enumerate(node.attributes)
            if item.inherited and item.source_attribute_id
        }

        # Track renamed attributes to update schema properties (uniqueness_constraints, etc.)
        renamed_attrs: dict[str, str] = {}  # old_name -> new_name

        for attribute in interface.attributes:
            if attribute.name in node.valid_local_names:
                continue

            new_attribute = attribute.duplicate()
            new_attribute.id = None
            new_attribute.inherited = True
            # Store the source generic's attribute ID for rename detection
            new_attribute.source_attribute_id = attribute.id

            # Check if this attribute already exists by source_attribute_id (for rename detection)
            # or by name (for regular updates)
            if attribute.id and attribute.id in existing_inherited_attr_by_source_id:
                # Attribute was renamed in the generic - update the existing one
                item_idx, old_name = existing_inherited_attr_by_source_id[attribute.id]
                if old_name != new_attribute.name:
                    renamed_attrs[old_name] = new_attribute.name
                    # Update tracking structures to prevent stale lookups
                    existing_inherited_attributes.pop(old_name, None)
                    existing_inherited_attributes[new_attribute.name] = item_idx
                node.attributes[item_idx].update_from_generic(other=new_attribute)
                node.attributes[item_idx].name = new_attribute.name  # Update name explicitly
                node.attributes[item_idx].source_attribute_id = new_attribute.source_attribute_id
            elif attribute.name not in existing_inherited_attributes:
                # New attribute added on the generic
                node.attributes.append(new_attribute)
                derivations.append(
                    self._added_element_derivation(
                        node=node, interface=interface, path_type=SchemaPathType.ATTRIBUTE, element_name=attribute.name
                    )
                )
            else:
                # Existing inherited attribute that has not been renamed
                # No record, because the schema diff reports a change of an inherited element on the generic only.
                item_idx = existing_inherited_attributes[attribute.name]
                node.attributes[item_idx].update_from_generic(other=new_attribute)
                node.attributes[item_idx].source_attribute_id = new_attribute.source_attribute_id

        for relationship in interface.relationships:
            if relationship.name in node.valid_local_names:
                continue
            if relationship.name in {PROFILES_RELATIONSHIP_NAME, OBJECT_TEMPLATE_RELATIONSHIP_NAME}:
                continue

            new_relationship = relationship.duplicate()
            new_relationship.id = None
            new_relationship.inherited = True

            if relationship.name not in existing_inherited_relationships:
                node.relationships.append(new_relationship)
                derivations.append(
                    self._added_element_derivation(
                        node=node,
                        interface=interface,
                        path_type=SchemaPathType.RELATIONSHIP,
                        element_name=relationship.name,
                    )
                )
            else:
                # No record, because the schema diff reports a change of an inherited element on the generic only.
                item_idx = existing_inherited_relationships[relationship.name]
                node.relationships[item_idx].update_from_generic(other=new_relationship)

        if renamed_attrs:
            rewrite = self._rewrite_paths_for_renamed_attributes(node=node, renamed_attrs=renamed_attrs)
            node.set_rewritten_paths(rewrite=rewrite)
            derivations.extend(
                path_property_derivations(
                    rewrite=rewrite,
                    sources=partial(
                        self._renamed_attribute_sources, node=node, interface=interface, renamed_attrs=renamed_attrs
                    ),
                )
            )
        return derivations

    def inherit_sections(self, node: NodeSchema, interfaces: Sequence[GenericSchema]) -> None:
        """Rebuild the node's sections: the built-in ones, the generics' in `inherit_from` order, then the node's own.

        A node section named like a generic section replaces it in place; the first generic declaring a name wins.
        An inherited section that no generic declares any more stays while an inherited field of the node references
        it, as the fields of a generic removed from `inherit_from` stay on the node.
        """
        own_sections = node.local_sections
        inherited_sections: dict[str, SectionSchema] = {}
        for interface in interfaces:
            for section in interface.local_sections:
                inherited_sections.setdefault(section.name, section.model_copy(update={"inherited": True}))
        referenced_by_inherited_fields = {
            field.section for field in [*node.attributes, *node.relationships] if field.inherited
        }
        for section in node.sections:
            if section.inherited and section.name in referenced_by_inherited_fields:
                inherited_sections.setdefault(section.name, section)
        for name in inherited_sections:
            # Only the first own declaration moves, so a duplicate stays in the list and is refused on validation.
            own_index = next((index for index, own in enumerate(own_sections) if own.name == name), None)
            if own_index is not None:
                inherited_sections[name] = own_sections.pop(own_index)
        builtin_sections = [section for section in node.sections if section.builtin]
        node.sections = [*builtin_sections, *inherited_sections.values(), *own_sections]

    def _rewrite_paths_for_renamed_attributes(
        self, node: NodeSchema, renamed_attrs: dict[str, str]
    ) -> SchemaPathRewrite:
        return SchemaPathRewrite(
            kind=node.kind,
            uniqueness_constraints=self._renamed_uniqueness_constraints(node=node, renamed_attrs=renamed_attrs),
            human_friendly_id=self._renamed_path_list(paths=node.human_friendly_id, renamed_attrs=renamed_attrs),
            display_labels=self._renamed_path_list(paths=node.display_labels, renamed_attrs=renamed_attrs),
            order_by=self._renamed_path_list(paths=node.order_by, renamed_attrs=renamed_attrs),
            default_filter=self._renamed_default_filter(node=node, renamed_attrs=renamed_attrs),
        )

    def _added_element_derivation(
        self, node: NodeSchema, interface: GenericSchema, path_type: SchemaPathType, element_name: str
    ) -> SchemaDerivation:
        return SchemaDerivation(
            derived=SchemaValueRef(kind=node.kind, path_type=path_type, element_name=element_name),
            sources=(
                SchemaValueRef(kind=interface.kind, path_type=path_type, element_name=element_name),
                inherit_from_value(kind=node.kind, generic_kind=interface.kind),
            ),
        )

    def _copied_property_derivations(
        self, node: NodeSchema, interface: GenericSchema, property_name: str
    ) -> list[SchemaDerivation]:
        generic_value = inherit_from_value(kind=node.kind, generic_kind=interface.kind)
        if property_name != UNIQUENESS_CONSTRAINTS_PROPERTY:
            return [
                SchemaDerivation(
                    derived=node_property_value(kind=node.kind, property_name=property_name),
                    sources=(node_property_value(kind=interface.kind, property_name=property_name), generic_value),
                )
            ]
        entries = dict.fromkeys(
            uniqueness_constraint_entry(paths=constraint_paths)
            for constraint_paths in interface.uniqueness_constraints or []
        )
        return [
            SchemaDerivation(
                derived=SchemaValueRef(
                    kind=node.kind, path_type=SchemaPathType.NODE, property_name=property_name, entry=entry
                ),
                sources=(
                    SchemaValueRef(
                        kind=interface.kind, path_type=SchemaPathType.NODE, property_name=property_name, entry=entry
                    ),
                    generic_value,
                ),
            )
            for entry in entries
        ]

    def _renamed_attribute_sources(
        self, paths: list[str], node: NodeSchema, interface: GenericSchema, renamed_attrs: dict[str, str]
    ) -> tuple[SchemaValueRef, ...]:
        named_new_names = [
            new_name
            for old_name, new_name in renamed_attrs.items()
            if any(self._names_attribute(path=path, attribute_name=old_name) for path in paths)
        ]
        return (
            *(
                SchemaValueRef(
                    kind=interface.kind,
                    path_type=SchemaPathType.ATTRIBUTE,
                    element_name=new_name,
                    property_name=SCHEMA_ELEMENT_NAME_PROPERTY,
                )
                for new_name in named_new_names
            ),
            inherit_from_value(kind=node.kind, generic_kind=interface.kind),
        )

    def _renamed_default_filter(self, node: NodeSchema, renamed_attrs: dict[str, str]) -> DefaultFilterChange | None:
        if not node.default_filter:
            return None
        for old_name, new_name in renamed_attrs.items():
            if schema_path_field_name(schema_path=node.default_filter) == old_name:
                return DefaultFilterChange(
                    before=node.default_filter, after=new_name + node.default_filter[len(old_name) :]
                )
        return None

    def _renamed_path_list(self, paths: list[str] | None, renamed_attrs: dict[str, str]) -> SchemaPathListChange | None:
        if not paths:
            return None
        after = self._get_updated_renamed_attrs_data(attr_data=paths, renamed_attrs=renamed_attrs)
        return None if after == paths else SchemaPathListChange(before=paths, after=after)

    def _renamed_uniqueness_constraints(
        self, node: NodeSchema, renamed_attrs: dict[str, str]
    ) -> UniquenessConstraintsChange | None:
        if not node.uniqueness_constraints:
            return None
        rewritten = [
            RewrittenUniquenessConstraint(
                paths=self._get_updated_renamed_attrs_data(attr_data=constraint_paths, renamed_attrs=renamed_attrs),
                made_from=[constraint_paths],
            )
            for constraint_paths in node.uniqueness_constraints
        ]
        if [constraint.paths for constraint in rewritten] == node.uniqueness_constraints:
            return None
        return UniquenessConstraintsChange(before=node.uniqueness_constraints, rewritten=rewritten)

    def _names_attribute(self, path: str, attribute_name: str) -> bool:
        if is_metadata_order_by_entry(path):
            return False
        return schema_path_field_name(schema_path=path) == attribute_name

    def _get_updated_renamed_attrs_data(self, attr_data: list[str], renamed_attrs: dict[str, str]) -> list[str]:
        updated_attrs_data = []
        for data in attr_data:
            updated_attr_data = data
            for old_name, new_name in renamed_attrs.items():
                if self._names_attribute(path=data, attribute_name=old_name):
                    updated_attr_data = new_name + data[len(old_name) :]
                    break
            updated_attrs_data.append(updated_attr_data)
        return updated_attrs_data
