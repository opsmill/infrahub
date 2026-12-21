from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import SchemaPathType
from infrahub.core.schema.attribute_parameters import NumberPoolParameters
from infrahub.core.schema.cleared_fields import CLEARABLE_FIELDS, DEPRECATED_PARAMETER_FIELDS, PARAMETERS_FIELD

if TYPE_CHECKING:
    from infrahub.core.schema import AttributeSchema, RelationshipSchema
    from infrahub.core.schema.schema_branch import SchemaBranch


class ClearedValueResolver:
    """Gives each clearable field of a merge candidate the value of the only branch that changed it."""

    def resolve(
        self, candidate: SchemaBranch, source: SchemaBranch, destination: SchemaBranch, common_ancestor: SchemaBranch
    ) -> None:
        """Set each clearable field of `candidate` to the value of the only branch that changed it from the common ancestor.

        Updating the destination with the source keeps the destination's value wherever the source holds None, which
        loses a value cleared on the source, and takes the source's value wherever it holds one, which undoes a change
        made on the destination after the source branch was created. A field that both branches changed keeps the
        updated value. `parameters` is compared and copied as one value; the deprecated top-level `regex`, `min_length`
        and `max_length`, which some attribute kinds still read, are resolved as separate fields.
        """
        for kind in candidate.all_names:
            if not (source.has(name=kind) and destination.has(name=kind) and common_ancestor.has(name=kind)):
                continue
            node = candidate.get(name=kind, duplicate=False)
            nodes = (
                source.get(name=kind, duplicate=False),
                destination.get(name=kind, duplicate=False),
                common_ancestor.get(name=kind, duplicate=False),
            )
            attribute_changes = {
                attribute.name: changes
                for attribute in node.attributes
                if (
                    changes := self._changed_values(
                        element=attribute,
                        others=[other.get_attribute_or_none(name=attribute.name) for other in nodes],
                        field_names=self._attribute_fields(attribute=attribute),
                    )
                )
            }
            relationship_changes = {
                relationship.name: changes
                for relationship in node.relationships
                if (
                    changes := self._changed_values(
                        element=relationship,
                        others=[other.get_relationship_or_none(name=relationship.name) for other in nodes],
                        field_names=CLEARABLE_FIELDS[SchemaPathType.RELATIONSHIP],
                    )
                )
            }
            if not attribute_changes and not relationship_changes:
                continue
            node = node.duplicate()
            for name, changes in attribute_changes.items():
                self._apply(element=node.get_attribute(name=name), changes=changes)
            for name, changes in relationship_changes.items():
                self._apply(element=node.get_relationship(name=name), changes=changes)
            candidate.set(name=kind, schema=node)

    def _attribute_fields(self, attribute: AttributeSchema) -> frozenset[str]:
        if isinstance(attribute.parameters, NumberPoolParameters):
            return CLEARABLE_FIELDS[SchemaPathType.ATTRIBUTE] - {PARAMETERS_FIELD}
        return CLEARABLE_FIELDS[SchemaPathType.ATTRIBUTE] | set(DEPRECATED_PARAMETER_FIELDS)

    def _changed_values(
        self,
        element: AttributeSchema | RelationshipSchema,
        others: list[AttributeSchema | None] | list[RelationshipSchema | None],
        field_names: frozenset[str],
    ) -> dict[str, Any]:
        source_element, destination_element, ancestor_element = others
        if source_element is None or destination_element is None or ancestor_element is None:
            return {}
        changes: dict[str, Any] = {}
        for field_name in sorted(field_names):
            source_value = getattr(source_element, field_name)
            destination_value = getattr(destination_element, field_name)
            ancestor_value = getattr(ancestor_element, field_name)
            if destination_value == ancestor_value:
                value = source_value
            elif source_value == ancestor_value:
                value = destination_value
            else:
                continue
            if getattr(element, field_name) == value:
                continue
            changes[field_name] = value
        return changes

    @staticmethod
    def _apply(element: AttributeSchema | RelationshipSchema, changes: dict[str, Any]) -> None:
        for field_name, value in changes.items():
            setattr(element, field_name, deepcopy(value))
