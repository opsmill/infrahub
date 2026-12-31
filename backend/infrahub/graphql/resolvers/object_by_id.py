"""Resolver for a field that names one object by id, such as an attribute's `source` or `owner`."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.database import retry_db_transaction
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.loaders.node import ComputedLabelDataLoader, GetManyParams, NodeDataLoader
from infrahub.graphql.metadata import build_metadata_query_options

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo

    from infrahub.core.branch.models import Branch
    from infrahub.core.node import Node
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase
    from infrahub.graphql.initialization import GraphqlContext


class ObjectByIdResolver:
    """Load the nodes that the fields of one request name by id, together for all nodes of a page.

    Fields with the same branch, time and sub-selection share their reads, so a node that several of these fields name
    is read once. A node whose requested `hfid` or `display_label` has no stored value is read a second time, with all
    its attributes and with the peers that this label uses.
    """

    def __init__(self) -> None:
        self._data_loader_instances: dict[tuple[type[NodeDataLoader], GetManyParams], NodeDataLoader] = {}

    def _get_or_create_loader(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        at: Timestamp | None,
        fields: dict[str, Any],
        loader_class: type[NodeDataLoader] = NodeDataLoader,
    ) -> NodeDataLoader:
        query_params = GetManyParams(
            fields=fields,
            at=at,
            branch=branch,
            include_metadata=build_metadata_query_options(node_fields=fields),
            raise_on_too_many_peers=False,
        )
        key = (loader_class, query_params)
        if key not in self._data_loader_instances:
            self._data_loader_instances[key] = loader_class(db=db, query_params=query_params)
        return self._data_loader_instances[key]

    async def _load(self, graphql_context: GraphqlContext, object_id: str, fields: dict[str, Any]) -> Node | None:
        loader = self._get_or_create_loader(
            db=graphql_context.db, branch=graphql_context.branch, at=graphql_context.at, fields=fields
        )
        obj = await loader.load(object_id)
        if obj is None or not self._computes_requested_label(obj=obj, fields=fields):
            return obj

        # A label without a stored value is computed from attributes that the query does not have to select.
        fields_with_all_attributes = dict.fromkeys(obj.get_schema().attribute_names) | fields
        loader = self._get_or_create_loader(
            db=graphql_context.db,
            branch=graphql_context.branch,
            at=graphql_context.at,
            fields=fields_with_all_attributes,
            loader_class=ComputedLabelDataLoader,
        )
        return await loader.load(object_id)

    @staticmethod
    def _computes_requested_label(obj: Node, fields: dict[str, Any]) -> bool:
        return ("hfid" in fields and obj.hfid_needs_read()) or (
            "display_label" in fields and obj.display_label_needs_read()
        )

    async def resolve(self, parent: dict[str, Any], info: GraphQLResolveInfo) -> dict[str, Any] | None:
        """Resolve a field whose parent dict holds `{"id": ...}` under the field's name, or None."""
        reference = parent.get(info.field_name)
        if not reference or not reference.get("id"):
            return None

        graphql_context: GraphqlContext = info.context
        fields = extract_graphql_fields(info=info)
        if "hfid" in fields:
            fields["human_friendly_id"] = None
        obj = await self._load(graphql_context=graphql_context, object_id=reference["id"], fields=fields)
        if obj is None:
            return None
        async with graphql_context.db.start_session(read_only=True) as db:
            return await obj.to_graphql(db=db, fields=fields, related_node_ids=graphql_context.related_node_ids)


@retry_db_transaction(name="object_by_id_resolver")
async def object_by_id_resolver(parent: dict[str, Any], info: GraphQLResolveInfo) -> dict[str, Any] | None:
    graphql_context: GraphqlContext = info.context
    return await graphql_context.object_by_id_resolver.resolve(parent=parent, info=info)
