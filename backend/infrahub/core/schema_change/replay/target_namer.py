from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY
from infrahub.core.schema.basenode_schema import SCHEMA_PATH_FIELD_SEPARATOR, SCHEMA_PATH_PROPERTIES
from infrahub.core.schema_change.enums import SchemaOperationType
from infrahub.core.schema_change.replay.side_replay import AddedKey

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

    from infrahub.core.schema_change.operations import KindName, SchemaOperation
    from infrahub.core.schema_change.replay.name_mover import SchemaOperationNameMover
    from infrahub.core.schema_change.replay.side_replay import Replay, SideOperation


class SchemaReplayTargetNamer:
    """Names a stored operation of a side as the schema of the other side names its kind and its element."""

    def __init__(self, name_mover: SchemaOperationNameMover) -> None:
        self.name_mover = name_mover

    def on_target_names(
        self,
        *,
        replay: Replay,
        operation: SideOperation,
        last_kind_names: Mapping[AddedKey, KindName],
        last_element_names: Mapping[AddedKey, str],
        path_element_names: Mapping[str, str],
    ) -> SchemaOperation:
        """Return a stored operation in the names of the schema that it is applied to.

        Args:
            path_element_names: The element names to replace in the paths that the operation sets and in the paths
                that it replaces.

        """
        (moved,) = self.name_mover.move(
            operations=[operation.operation],
            lineage=replay.target_lineage,
            ancestor_schema=replay.base_schema,
            own_names=replay.own_names[operation.change_index],
        )
        update: dict[str, JsonValue] = {}
        kind_name = last_kind_names.get(operation.kind) if isinstance(operation.kind, AddedKey) else None
        if kind_name is not None:
            update["kind"] = kind_name.kind
            if moved.operation_type == SchemaOperationType.NODE_ADD and isinstance(moved.value, dict):
                update["value"] = {**moved.value, **kind_name.to_value()}
        element_name = last_element_names.get(operation.element) if isinstance(operation.element, AddedKey) else None
        if element_name is not None:
            update["element_name"] = element_name
            if moved.operation_type == SchemaOperationType.ELEMENT_ADD and isinstance(moved.value, dict):
                update["value"] = {**moved.value, SCHEMA_ELEMENT_NAME_PROPERTY: element_name}
        if (
            path_element_names
            and moved.operation_type == SchemaOperationType.NODE_PROPERTY
            and moved.property_name in SCHEMA_PATH_PROPERTIES
        ):
            update["value"] = self._paths(value=moved.value, element_names=path_element_names)
            update["previous_value"] = self._paths(value=moved.previous_value, element_names=path_element_names)
        return moved.model_copy(update=update) if update else moved

    def _paths(self, *, value: JsonValue, element_names: Mapping[str, str]) -> JsonValue:
        if isinstance(value, str):
            field_name, separator, rest = value.partition(SCHEMA_PATH_FIELD_SEPARATOR)
            return f"{element_names.get(field_name, field_name)}{separator}{rest}"
        if isinstance(value, list):
            return [self._paths(value=item, element_names=element_names) for item in value]
        return value
