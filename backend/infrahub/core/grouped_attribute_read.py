from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.constants.database import DatabaseType
from infrahub.core.constants import MetadataOptions
from infrahub.core.constants.schema import HFID_ATTRIBUTE_NAME
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.query.node import GROUPED_ATTRIBUTE_FIELDS

if TYPE_CHECKING:
    from collections.abc import Iterable

    from infrahub.core.query.node import NodeToProcess
    from infrahub.core.schema import MainSchemaTypes

NODE_FIELDS_WITHOUT_ATTRIBUTE_READ = frozenset({"id", "__typename"})
NODE_LABEL_FIELDS = frozenset({"display_label", "hfid", HFID_ATTRIBUTE_NAME})
"""Fields that need only the value of a stored label, which every read of attributes returns."""


def get_attribute_selections(fields: dict[str, Any], schema: MainSchemaTypes) -> dict[str, Any]:
    """Return the selections that name neither the identity, a label nor a relationship of the node."""
    other_fields = NODE_FIELDS_WITHOUT_ATTRIBUTE_READ | NODE_LABEL_FIELDS | set(schema.relationship_names)
    return {name: selection for name, selection in fields.items() if name not in other_fields}


class GroupedAttributeReadPolicy:
    """Decides whether a node read can fetch the attributes of each node as one grouped row."""

    def __init__(self, database_type: DatabaseType) -> None:
        self._database_type = database_type

    def applies(
        self,
        fields: dict | None,
        nodes: Iterable[NodeToProcess],
        include_metadata: MetadataQueryOptions | MetadataOptions,
    ) -> bool:
        return (
            self._database_type == DatabaseType.NEO4J
            and self._requests_no_metadata(include_metadata=include_metadata)
            and self._selects_only_grouped_attribute_fields(fields=fields, nodes=nodes)
        )

    @staticmethod
    def _requests_no_metadata(include_metadata: MetadataQueryOptions | MetadataOptions) -> bool:
        if isinstance(include_metadata, MetadataQueryOptions):
            return include_metadata == MetadataQueryOptions()
        return include_metadata == MetadataOptions.NONE

    @staticmethod
    def _selects_only_grouped_attribute_fields(fields: dict | None, nodes: Iterable[NodeToProcess]) -> bool:
        nodes = tuple(nodes)
        if not fields or not fields.keys() - NODE_FIELDS_WITHOUT_ATTRIBUTE_READ or not nodes:
            return False

        if any(node.schema is None for node in nodes):
            return False
        schemas = {node.schema.kind: node.schema for node in nodes if node.schema is not None}

        for schema in schemas.values():
            selections = get_attribute_selections(fields=fields, schema=schema)
            if not selections.keys() <= set(schema.attribute_names):
                return False
            # An empty sub-selection passes the subset check without selecting anything the grouped row holds.
            if not all(
                isinstance(selection, dict) and selection and selection.keys() <= GROUPED_ATTRIBUTE_FIELDS
                for selection in selections.values()
            ):
                return False

        return True
