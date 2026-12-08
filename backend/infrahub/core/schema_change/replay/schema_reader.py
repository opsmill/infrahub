from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema.attribute_schema import AttributeSchema, get_attribute_schema_class_for_kind
from infrahub.core.schema_change.enums import SchemaOperationSection
from infrahub.core.schema_change.schema_elements import find_element

if TYPE_CHECKING:
    from pydantic import JsonValue

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
    from infrahub.core.schema_change.replay.side_replay import Replay


class ReplaySchemaReader:
    """Reads the kinds and the elements that a schema holds, their definitions, and the names that a side gave them."""

    def holds_kind(self, *, schema: SchemaBranch, kind: str) -> bool:
        return kind in schema.nodes or kind in schema.generics

    def holds(self, *, schema: SchemaBranch, key: SchemaElementKey) -> bool:
        if not self.holds_kind(schema=schema, kind=key.kind):
            return False
        if key.section is None or key.name is None:
            return True
        node = schema.get(name=key.kind, duplicate=False)
        return find_element(node=node, section=key.section, name=key.name) is not None

    def is_named_by_target(self, *, replay: Replay, key: SchemaElementKey, change_index: int) -> bool:
        """Return whether the target side holds this kind or element under a name that it gave after the schema that both sides started from.

        The target side gave the name when it added the kind or the element, or renamed an element to that name. A
        renamed element counts while the source side still holds it after its schema change at `change_index`.
        """
        if not self.holds(schema=replay.target_schema, key=key):
            return False
        origin = replay.target_lineage.origin(current=key)
        if origin is None:
            return True
        if key.name is None or origin.name == key.name:
            return False
        return replay.own_names[change_index].after.current(origin=origin) is not None

    def definition(self, *, schema: SchemaBranch, key: SchemaElementKey) -> dict[str, JsonValue]:
        """Return the processed definition of a kind or an element, empty when the schema does not hold it.

        Each attribute in the definition of a kind has the parameters of its own kind, as a schema read from the
        database holds them: a schema in memory keeps the parameters of the first kind of an attribute whose kind was
        changed.
        """
        if not self.holds_kind(schema=schema, kind=key.kind):
            return {}
        node = schema.get(name=key.kind, duplicate=False)
        if key.section is None or key.name is None:
            definition: dict[str, JsonValue] = node.model_dump(mode="json")
            definition[SchemaOperationSection.ATTRIBUTES.value] = [
                self._attribute_definition(attribute=attribute) for attribute in node.attributes
            ]
            return definition
        element = find_element(node=node, section=key.section, name=key.name)
        if element is None:
            return {}
        return element.model_dump(mode="json")

    def _attribute_definition(self, *, attribute: AttributeSchema) -> dict[str, JsonValue]:
        attribute_class = get_attribute_schema_class_for_kind(kind=attribute.kind)
        return attribute_class.model_validate(attribute.model_dump()).model_dump(mode="json")
