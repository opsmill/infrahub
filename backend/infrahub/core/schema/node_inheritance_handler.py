from functools import partial

from infrahub.core.constants import OBJECT_TEMPLATE_RELATIONSHIP_NAME, PROFILES_RELATIONSHIP_NAME, SchemaPathType
from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY, UNIQUENESS_CONSTRAINTS_PROPERTY

from .derivation import (
    SchemaDerivation,
    SchemaValueRef,
    inherit_from_value,
    node_property_value,
    path_property_derivations,
    uniqueness_constraint_entry,
)
from .generic_schema import GenericSchema
from .node_schema import NodeSchema
from .order_by import is_metadata_order_by_entry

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
            derivations.extend(
                self._update_path_properties_for_renamed_attributes(
                    node=node, interface=interface, renamed_attrs=renamed_attrs
                )
            )
        return derivations

    def _update_path_properties_for_renamed_attributes(
        self, node: NodeSchema, interface: GenericSchema, renamed_attrs: dict[str, str]
    ) -> list[SchemaDerivation]:
        node_before = node.duplicate()
        rewritten_constraints = self._update_uniqueness_constraints_for_renamed_attributes(
            node=node, renamed_attrs=renamed_attrs
        )
        self._update_hfid_for_renamed_attributes(node=node, renamed_attrs=renamed_attrs)
        self._update_order_by_for_renamed_attributes(node=node, renamed_attrs=renamed_attrs)
        self._update_default_filters_for_renamed_attributes(node=node, renamed_attrs=renamed_attrs)
        self._update_display_labels_for_renamed_attributes(node=node, renamed_attrs=renamed_attrs)
        return path_property_derivations(
            before=node_before,
            after=node,
            rewritten_constraints=rewritten_constraints,
            sources=partial(
                self._renamed_attribute_sources, node=node, interface=interface, renamed_attrs=renamed_attrs
            ),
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

    def _update_default_filters_for_renamed_attributes(self, node: NodeSchema, renamed_attrs: dict[str, str]) -> None:
        if not node.default_filter:
            return
        for old_name, new_name in renamed_attrs.items():
            if node.default_filter == old_name or node.default_filter.startswith(f"{old_name}__"):
                node.default_filter = new_name + node.default_filter[len(old_name) :]
                break

    def _update_order_by_for_renamed_attributes(self, node: NodeSchema, renamed_attrs: dict[str, str]) -> None:
        if not node.order_by:
            return
        node.order_by = self._get_updated_renamed_attrs_data(attr_data=node.order_by, renamed_attrs=renamed_attrs)

    def _update_hfid_for_renamed_attributes(self, node: NodeSchema, renamed_attrs: dict[str, str]) -> None:
        if not node.human_friendly_id:
            return
        node.human_friendly_id = self._get_updated_renamed_attrs_data(
            attr_data=node.human_friendly_id, renamed_attrs=renamed_attrs
        )

    def _update_display_labels_for_renamed_attributes(self, node: NodeSchema, renamed_attrs: dict[str, str]) -> None:
        if not node.display_labels:
            return
        node.display_labels = self._get_updated_renamed_attrs_data(
            attr_data=node.display_labels, renamed_attrs=renamed_attrs
        )

    def _update_uniqueness_constraints_for_renamed_attributes(
        self, node: NodeSchema, renamed_attrs: dict[str, str]
    ) -> list[list[str]]:
        if not node.uniqueness_constraints:
            return []
        updated_constraints = [
            self._get_updated_renamed_attrs_data(attr_data=constraint_paths, renamed_attrs=renamed_attrs)
            for constraint_paths in node.uniqueness_constraints
        ]
        node.uniqueness_constraints = updated_constraints
        return updated_constraints

    def _names_attribute(self, path: str, attribute_name: str) -> bool:
        if is_metadata_order_by_entry(path):
            return False
        return path == attribute_name or path.startswith(f"{attribute_name}__")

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
