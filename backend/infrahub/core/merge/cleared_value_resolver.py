from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING

from infrahub.core.constants import SchemaPathType
from infrahub.core.schema.attribute_parameters import NumberPoolParameters
from infrahub.core.schema.cleared_fields import CLEARABLE_FIELDS, PARAMETERS_FIELD

if TYPE_CHECKING:
    from infrahub.core.schema import AttributeSchema, RelationshipSchema
    from infrahub.core.schema.schema_branch import SchemaBranch


class ClearedValueResolver:
    """Gives a merge candidate the source branch's value of each clearable field that the destination left unchanged."""

    def resolve(
        self, candidate: SchemaBranch, source: SchemaBranch, destination: SchemaBranch, common_ancestor: SchemaBranch
    ) -> None:
        """Set each clearable field of `candidate` to the source's value where the destination equals the common ancestor.

        Updating the destination with the source keeps the destination's value wherever the source holds None, so a
        value cleared on the source branch is otherwise lost. `parameters` is compared and copied as one value.
        """
        for kind in candidate.all_names:
            if not (source.has(name=kind) and destination.has(name=kind) and common_ancestor.has(name=kind)):
                continue
            node = candidate.get(name=kind)
            nodes = (
                source.get(name=kind, duplicate=False),
                destination.get(name=kind, duplicate=False),
                common_ancestor.get(name=kind, duplicate=False),
            )
            changed = False
            for attribute in node.attributes:
                changed |= self._resolve_element(
                    element=attribute,
                    others=[other.get_attribute_or_none(name=attribute.name) for other in nodes],
                    field_names=self._attribute_fields(attribute=attribute),
                )
            for relationship in node.relationships:
                changed |= self._resolve_element(
                    element=relationship,
                    others=[other.get_relationship_or_none(name=relationship.name) for other in nodes],
                    field_names=CLEARABLE_FIELDS[SchemaPathType.RELATIONSHIP],
                )
            if changed:
                candidate.set(name=kind, schema=node)

    def _attribute_fields(self, attribute: AttributeSchema) -> frozenset[str]:
        if isinstance(attribute.parameters, NumberPoolParameters):
            return CLEARABLE_FIELDS[SchemaPathType.ATTRIBUTE] - {PARAMETERS_FIELD}
        return CLEARABLE_FIELDS[SchemaPathType.ATTRIBUTE]

    def _resolve_element(
        self,
        element: AttributeSchema | RelationshipSchema,
        others: list[AttributeSchema | None] | list[RelationshipSchema | None],
        field_names: frozenset[str],
    ) -> bool:
        source_element, destination_element, ancestor_element = others
        if source_element is None or destination_element is None or ancestor_element is None:
            return False
        changed = False
        for field_name in sorted(field_names):
            source_value = getattr(source_element, field_name)
            if getattr(destination_element, field_name) != getattr(ancestor_element, field_name):
                continue
            if getattr(element, field_name) == source_value:
                continue
            setattr(element, field_name, deepcopy(source_value))
            changed = True
        return changed
