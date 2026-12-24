from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.constants.database import DatabaseType
from infrahub.core.constants import MetadataOptions
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.query.node import GROUPED_ATTRIBUTE_FIELDS

if TYPE_CHECKING:
    from collections.abc import Iterable

    from infrahub.core.query.node import NodeToProcess

NODE_FIELDS_WITHOUT_ATTRIBUTE_READ = frozenset({"id", "__typename"})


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
        selected = {
            name: selection
            for name, selection in (fields or {}).items()
            if name not in NODE_FIELDS_WITHOUT_ATTRIBUTE_READ
        }
        nodes = tuple(nodes)
        if fields is None:
            return bool(nodes) and all(node.schema is not None for node in nodes)
        if not selected or not nodes:
            return False

        # An empty sub-selection passes the subset check without selecting anything the grouped row holds.
        if not all(
            isinstance(selection, dict) and selection and selection.keys() <= GROUPED_ATTRIBUTE_FIELDS
            for selection in selected.values()
        ):
            return False

        return all(node.schema is not None and selected.keys() <= set(node.schema.attribute_names) for node in nodes)
