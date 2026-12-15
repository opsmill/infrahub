from typing import TYPE_CHECKING, Any

from graphql import GraphQLResolveInfo

from infrahub.core.branch.models import Branch
from infrahub.core.constants import (
    BranchSupportType,
    RelationshipHierarchyDirection,
    ValidatorConclusion,
)
from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
from infrahub.core.manager import NodeManager
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.order import AttributeValuePriority, OrderModel
from infrahub.core.query.node import NodeGetHierarchyQuery
from infrahub.core.relationship import Relationship
from infrahub.core.schema.node_schema import NodeSchema
from infrahub.core.schema.relationship_schema import RelationshipSchema
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import ValidationError
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.metadata import build_metadata_query_options, get_metadata_options_from_fields

from ..loaders.peers import PeerRelationshipsDataLoader, QueryPeerParams
from ..order import deserialize_order_input
from ..types import RELATIONS_PROPERTY_MAP, RELATIONS_PROPERTY_MAP_REVERSED
from .peer_filters import build_peer_filters

if TYPE_CHECKING:
    from infrahub.core.schema import MainSchemaTypes

    from ..initialization import GraphqlContext


class ManyRelationshipResolver:
    def __init__(self, grouped_attribute_read_policy: GroupedAttributeReadPolicy) -> None:
        self._grouped_attribute_read_policy = grouped_attribute_read_policy
        self._data_loader_instances: dict[QueryPeerParams, PeerRelationshipsDataLoader] = {}

    async def get_descendant_ids(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        at: Timestamp | None,
        parent_id: str,
        node_schema: NodeSchema,
    ) -> list[str]:
        async with db.start_session(read_only=True) as dbs:
            query = await NodeGetHierarchyQuery.init(
                db=dbs,
                direction=RelationshipHierarchyDirection.DESCENDANTS,
                node_id=parent_id,
                node_schema=node_schema,
                at=at,
                branch=branch,
            )
            await query.execute(db=dbs)
        return list(query.get_peer_ids())

    async def get_peer_count(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        at: Timestamp | None,
        ids: list[str],
        source_kind: str,
        rel_schema: RelationshipSchema,
        filters: dict[str, Any],
    ) -> int:
        async with db.start_session(read_only=True) as dbs:
            return await NodeManager.count_peers(
                db=dbs,
                ids=ids,
                source_kind=source_kind,
                schema=rel_schema,
                filters=filters,
                at=at,
                branch=branch,
                branch_agnostic=rel_schema.branch is BranchSupportType.AGNOSTIC,
            )

    def _build_relationship_meta_response(
        self, relationship: Relationship, metadata_fields: dict[str, Any]
    ) -> dict[str, Any]:
        data: dict[str, Any] = {}
        for meta_field in metadata_fields:
            if meta_field == "created_at":
                created_at = relationship._get_created_at()
                data["created_at"] = created_at.to_datetime() if created_at else None
            elif meta_field == "created_by":
                account_id = relationship._get_created_by()
                data["created_by"] = {"id": account_id} if account_id else None
            elif meta_field == "updated_at":
                updated_at = relationship._get_updated_at()
                data["updated_at"] = updated_at.to_datetime() if updated_at else None
            elif meta_field == "updated_by":
                account_id = relationship._get_updated_by()
                data["updated_by"] = {"id": account_id} if account_id else None
        return data

    def _get_order_model(self, order: dict[str, Any] | None, failed_first: bool) -> OrderModel | None:
        """Resolve explicit ordering or failure priority.

        Raises:
            ValidationError: When failure priority and explicit ordering are both requested.

        """
        order_model = deserialize_order_input(input_data=order)
        if not failed_first:
            return order_model
        if order_model:
            raise ValidationError("failed_first cannot be combined with an explicit order")
        return OrderModel(
            priority=AttributeValuePriority(attribute="conclusion", value=ValidatorConclusion.FAILURE.value)
        )

    async def resolve(
        self,
        parent: dict,
        info: GraphQLResolveInfo,
        include_descendants: bool = False,
        offset: int | None = None,
        limit: int | None = None,
        order: dict[str, Any] | None = None,
        failed_first: bool = False,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Resolver for relationships of cardinality=one for Edged responses.

        This resolver is used for paginated responses and as such we redefined the requested
        fields by only reusing information below the 'node' key.
        """
        # Extract the Infrahub schema by inspecting the GQL Schema

        node_schema: MainSchemaTypes = info.parent_type.graphene_type._meta.schema

        graphql_context: GraphqlContext = info.context

        # Extract the name of the fields in the GQL query
        fields = extract_graphql_fields(info=info)
        edges = fields.get("edges", {})
        # Without a selection of `node`, the read of the peers asks for no attribute: an empty selection reads them all.
        node_fields = edges.get("node") or {"id": None}
        property_fields = edges.get("properties", {})
        metadata_fields = {
            "node_metadata": edges.get("node_metadata", {}),
            "relationship_metadata": edges.get("relationship_metadata", {}),
        }
        for key, value in property_fields.items():
            mapped_name = RELATIONS_PROPERTY_MAP[key]
            node_fields[mapped_name] = value

        filters = build_peer_filters(field_name=info.field_name, arguments=kwargs)

        response: dict[str, Any] = {
            "edges": [],
            "count": None,
            # The edges of descendants hold other keys, so an early read of this key would split their batch.
            "ownership": graphql_context.ownership_resolver.field_reference(
                context=graphql_context,
                schema=node_schema,
                node_id=parent["id"],
                field_name=info.field_name,
                load="ownership" in fields or ("ownership" in edges and not include_descendants),
            ),
            "sources": graphql_context.ownership_resolver.field_sources_reference(
                context=graphql_context,
                schema=node_schema,
                node_id=parent["id"],
                field_name=info.field_name,
                load="sources" in fields or ("sources" in edges and not include_descendants),
            ),
        }

        # Extract the schema of the node on the other end of the relationship from the GQL Schema
        node_rel = node_schema.get_relationship(info.field_name)
        source_kind = node_schema.kind
        ids = [parent["id"]]
        order_model = self._get_order_model(order=order, failed_first=failed_first)
        if isinstance(node_schema, NodeSchema):
            if node_schema.hierarchy:
                source_kind = node_schema.hierarchy

            if include_descendants:
                descendant_ids = await self.get_descendant_ids(
                    db=graphql_context.db,
                    branch=graphql_context.branch,
                    at=graphql_context.at,
                    parent_id=ids[0],
                    node_schema=node_schema,
                )
                ids.extend(descendant_ids)

        if "count" in fields:
            peer_count = await self.get_peer_count(
                db=graphql_context.db,
                branch=graphql_context.branch,
                at=graphql_context.at,
                ids=ids,
                source_kind=source_kind,
                rel_schema=node_rel,
                filters=filters,
            )
            response["count"] = peer_count

        if not edges:
            return response

        schema_branch = graphql_context.db.schema.get_schema_branch(name=graphql_context.branch.name)
        include_metadata = build_metadata_query_options(
            node_metadata_fields=metadata_fields.get("node_metadata"),
            relationship_metadata_fields=metadata_fields.get("relationship_metadata"),
            node_fields=node_fields,
            schema=schema_branch.get(name=node_rel.peer, duplicate=False),
            schema_branch=schema_branch,
        )
        # Add relationship properties metadata to relationship_level
        include_metadata |= MetadataQueryOptions(relationship_level=get_metadata_options_from_fields(property_fields))

        if offset or limit:
            relationships = await self._get_entities_simple(
                db=graphql_context.db,
                branch=graphql_context.branch,
                ids=ids,
                at=graphql_context.at,
                source_kind=source_kind,
                rel_schema=node_rel,
                filters=filters,
                node_fields=node_fields,
                include_metadata=include_metadata,
                offset=offset,
                limit=limit,
                order=order_model,
            )
        else:
            relationships = await self._get_entities_with_data_loader(
                db=graphql_context.db,
                branch=graphql_context.branch,
                ids=ids,
                at=graphql_context.at,
                source_kind=source_kind,
                rel_schema=node_rel,
                filters=filters,
                node_fields=node_fields,
                include_metadata=include_metadata,
                order=order_model,
            )

        if not relationships:
            return response

        entries = []
        async with graphql_context.db.start_session(read_only=True) as db:
            for rel in relationships:
                node = await rel.to_graphql(
                    db=db,
                    fields=node_fields,
                    related_node_ids=graphql_context.related_node_ids,
                )
                # The owners of the field apply to each of its links, and a descendant holds its own links.
                entry: dict[str, Any] = {
                    "node": {},
                    "properties": {},
                    "ownership": response["ownership"] and {**response["ownership"], "node_id": rel.node_id},
                    "sources": response["sources"] and {**response["sources"], "node_id": rel.node_id},
                }
                for key, mapped in RELATIONS_PROPERTY_MAP_REVERSED.items():
                    value = node.pop(key, None)
                    if value:
                        entry["properties"][mapped] = value
                entry["node"] = node

                if metadata_fields.get("node_metadata"):
                    peer = await rel.get_peer(db=db)
                    if peer:
                        entry["node_metadata"] = await peer._build_meta_response("node_metadata", edges)

                if metadata_fields.get("relationship_metadata"):
                    entry["relationship_metadata"] = self._build_relationship_meta_response(
                        relationship=rel,
                        metadata_fields=metadata_fields["relationship_metadata"],
                    )

                entries.append(entry)

        response["edges"] = entries
        return response

    async def _get_entities_simple(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        ids: list[str],
        at: Timestamp | None,
        source_kind: str,
        rel_schema: RelationshipSchema,
        filters: dict[str, Any],
        node_fields: dict[str, Any],
        include_metadata: MetadataQueryOptions,
        offset: int | None = None,
        limit: int | None = None,
        order: OrderModel | None = None,
    ) -> list[Relationship] | None:
        async with db.start_session(read_only=True) as dbs:
            objs = await NodeManager.query_peers(
                db=dbs,
                ids=ids,
                source_kind=source_kind,
                schema=rel_schema,
                filters=filters,
                fields=node_fields,
                offset=offset,
                limit=limit,
                at=at,
                branch=branch,
                branch_agnostic=rel_schema.branch is BranchSupportType.AGNOSTIC,
                fetch_peers=True,
                include_metadata=include_metadata,
                order=order,
                grouped_attribute_read_policy=self._grouped_attribute_read_policy,
            )
            if not objs:
                return None
            return objs

    async def _get_entities_with_data_loader(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        ids: list[str],
        at: Timestamp | None,
        source_kind: str,
        rel_schema: RelationshipSchema,
        filters: dict[str, Any],
        node_fields: dict[str, Any],
        include_metadata: MetadataQueryOptions,
        order: OrderModel | None = None,
    ) -> list[Relationship] | None:
        if node_fields and "hfid" in node_fields:
            node_fields["human_friendly_id"] = None

        query_params = QueryPeerParams(
            branch=branch,
            source_kind=source_kind,
            schema=rel_schema,
            filters=filters,
            fields=node_fields,
            at=at,
            branch_agnostic=rel_schema.branch is BranchSupportType.AGNOSTIC,
            include_metadata=include_metadata,
            order=order,
        )
        if query_params in self._data_loader_instances:
            loader = self._data_loader_instances[query_params]
        else:
            loader = PeerRelationshipsDataLoader(
                db=db, query_params=query_params, grouped_attribute_read_policy=self._grouped_attribute_read_policy
            )
            self._data_loader_instances[query_params] = loader
        all_peer_rels = []
        for node_id in ids:
            node_peer_rels = await loader.load(key=node_id)
            all_peer_rels.extend(node_peer_rels)
        if not all_peer_rels:
            return None
        return all_peer_rels
