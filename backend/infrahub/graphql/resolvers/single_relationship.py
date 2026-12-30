from typing import TYPE_CHECKING, Any

from graphql import GraphQLResolveInfo
from graphql.type.definition import GraphQLNonNull

from infrahub.core.branch.models import Branch
from infrahub.core.constants import BranchSupportType, MetadataOptions
from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.node import Node
from infrahub.core.relationship import Relationship
from infrahub.core.schema.relationship_schema import RelationshipSchema
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.graphql.constants import KIND_GRAPHQL_FIELD_NAME
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.metadata import build_metadata_query_options, get_metadata_options_from_fields

from ..loaders.node import GetManyParams, NodeDataLoader
from ..loaders.peers import PeerRelationshipsDataLoader, QueryPeerParams
from ..types import RELATIONS_PROPERTY_MAP, RELATIONS_PROPERTY_MAP_REVERSED
from .peer_filters import build_peer_filters

if TYPE_CHECKING:
    from infrahub.core.schema.node_schema import NodeSchema

    from ..initialization import GraphqlContext


OWNERSHIP_ONLY_FIELDS = frozenset({"ownership", "sources", "__typename"})


class SingleRelationshipResolver:
    def __init__(self, grouped_attribute_read_policy: GroupedAttributeReadPolicy) -> None:
        self._grouped_attribute_read_policy = grouped_attribute_read_policy
        self._data_loader_instances: dict[GetManyParams, NodeDataLoader] = {}
        self._relationship_loader_instances: dict[QueryPeerParams, PeerRelationshipsDataLoader] = {}

    @staticmethod
    def _field_references(
        graphql_context: "GraphqlContext",
        node_schema: "NodeSchema",
        node_id: str,
        field_name: str,
        fields: dict[str, Any],
    ) -> dict[str, Any]:
        """Return the references that the asked `ownership` and `sources` of the relationship resolve from."""
        resolver = graphql_context.ownership_resolver
        references: dict[str, Any] = {}
        if "ownership" in fields:
            references["ownership"] = resolver.field_reference(
                context=graphql_context, schema=node_schema, node_id=node_id, field_name=field_name, load=True
            )
        if "sources" in fields:
            references["sources"] = resolver.field_sources_reference(
                context=graphql_context, schema=node_schema, node_id=node_id, field_name=field_name, load=True
            )
        return references

    def _build_id_only_node(
        self,
        rel_schema: RelationshipSchema,
        parent: dict[str, Any],
        schema_branch: SchemaBranch,
        node_fields: dict[str, Any],
        property_fields: dict[str, Any],
        metadata_fields: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Build the peer payload for an id-only query straight from the parent's preloaded data.

        The cardinality-one peer ID is already loaded on the parent, so a query
        wanting nothing but that ID can be answered without hydrating the peer.
        Returns None whenever that is not possible and the caller has to hydrate.
        """
        if set(node_fields) != {"id"} or property_fields or any(metadata_fields.values()):
            return None

        try:
            peer_stub = parent[rel_schema.name][0]["node"]
            peer_id = peer_stub["id"]
        except (KeyError, IndexError):
            return None

        if rel_schema.peer not in schema_branch.generics:
            return {"id": peer_id}

        # A generic peer resolves to a GraphQL interface, whose type resolution
        # needs the peer's concrete kind.
        peer_kind = peer_stub.get(KIND_GRAPHQL_FIELD_NAME)
        if not peer_kind:
            return None

        return {"id": peer_id, KIND_GRAPHQL_FIELD_NAME: peer_kind}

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

    async def resolve(self, parent: dict, info: GraphQLResolveInfo, **kwargs: Any) -> dict[str, Any]:
        """Resolver for relationships of cardinality=one for Edged responses.

        This resolver is used for paginated responses and as such we redefined the requested
        fields by only reusing information below the 'node' key.
        """
        # Extract the InfraHub schema by inspecting the GQL Schema

        # :
        node_schema: NodeSchema = (
            info.parent_type.of_type.graphene_type._meta.schema
            if isinstance(info.parent_type, GraphQLNonNull)
            else info.parent_type.graphene_type._meta.schema
        )

        graphql_context: GraphqlContext = info.context

        # Extract the name of the fields in the GQL query
        fields = extract_graphql_fields(info=info)
        node_fields = fields.get("node", {})
        property_fields = fields.get("properties", {})
        metadata_fields = {
            "node_metadata": fields.get("node_metadata", {}),
            "relationship_metadata": fields.get("relationship_metadata", {}),
        }
        for key, value in property_fields.items():
            mapped_name = RELATIONS_PROPERTY_MAP[key]
            node_fields[mapped_name] = value

        metadata_field_names = {prop_name for prop_name in RELATIONS_PROPERTY_MAP if prop_name != "__typename"}
        requires_relationship_properties = bool(set(property_fields.keys()) & metadata_field_names)
        requires_relationship_metadata = bool(metadata_fields["relationship_metadata"])

        # Extract the schema of the node on the other end of the relationship from the GQL Schema
        node_rel = node_schema.get_relationship(info.field_name)

        response: dict[str, Any] = {
            "node": None,
            "properties": {},
            **self._field_references(
                graphql_context=graphql_context,
                node_schema=node_schema,
                node_id=parent["id"],
                field_name=info.field_name,
                fields=fields,
            ),
        }
        # The owners and the sources of the field belong to the parent node, so a query that reads nothing else
        # needs no peer.
        if set(fields) & {"ownership", "sources"} and set(fields) <= OWNERSHIP_ONLY_FIELDS:
            return response

        schema_branch = graphql_context.db.schema.get_schema_branch(name=graphql_context.branch.name)
        id_only_node = self._build_id_only_node(
            rel_schema=node_rel,
            parent=parent,
            schema_branch=schema_branch,
            node_fields=node_fields,
            property_fields=property_fields,
            metadata_fields=metadata_fields,
        )
        if id_only_node is not None:
            response["node"] = id_only_node
            if graphql_context.related_node_ids is not None:
                graphql_context.related_node_ids.add(id_only_node["id"])
            return response

        relationship: Relationship | None = None
        peer_node: Node | None = None
        schema_branch = graphql_context.db.schema.get_schema_branch(name=graphql_context.branch.name)
        peer_schema = schema_branch.get(name=node_rel.peer, duplicate=False)

        if requires_relationship_properties or requires_relationship_metadata:
            include_metadata = build_metadata_query_options(
                node_metadata_fields=metadata_fields.get("node_metadata"),
                relationship_metadata_fields=metadata_fields.get("relationship_metadata"),
                node_fields=node_fields,
                schema=peer_schema,
                schema_branch=schema_branch,
            )
            # Add relationship properties metadata to relationship_level
            include_metadata |= MetadataQueryOptions(
                relationship_level=get_metadata_options_from_fields(property_fields)
            )
            relationship = await self._get_relationship_with_data_loader(
                db=graphql_context.db,
                branch=graphql_context.branch,
                at=graphql_context.at,
                field_name=info.field_name,
                parent_id=parent["id"],
                source_kind=node_schema.kind,
                rel_schema=node_rel,
                node_fields=node_fields,
                include_metadata=include_metadata,
                **kwargs,
            )
        else:
            include_metadata = build_metadata_query_options(
                node_metadata_fields=metadata_fields.get("node_metadata"),
                node_fields=node_fields,
                schema=peer_schema,
                schema_branch=schema_branch,
            )
            peer_node = await self._get_entities_with_data_loader(
                db=graphql_context.db,
                branch=graphql_context.branch,
                at=graphql_context.at,
                rel_schema=node_rel,
                parent=parent,
                node_fields=node_fields,
                include_metadata=include_metadata,
            )

        if not relationship and not peer_node:
            return response

        async with graphql_context.db.start_session(read_only=True) as db:
            if relationship:
                node_graph = await relationship.to_graphql(
                    db=db, fields=node_fields, related_node_ids=graphql_context.related_node_ids
                )
                peer_node = await relationship.get_peer(db=db)
            elif peer_node:
                node_graph = await peer_node.to_graphql(
                    db=db, fields=node_fields, related_node_ids=graphql_context.related_node_ids
                )

            response["node"] = node_graph

            for key, mapped in RELATIONS_PROPERTY_MAP_REVERSED.items():
                value = node_graph.pop(key, None)
                if value:
                    response["properties"][mapped] = value

            if metadata_fields.get("node_metadata") and peer_node:
                response["node_metadata"] = await peer_node._build_meta_response("node_metadata", fields)

            if metadata_fields.get("relationship_metadata") and relationship:
                response["relationship_metadata"] = self._build_relationship_meta_response(
                    relationship=relationship, metadata_fields=metadata_fields["relationship_metadata"]
                )

        return response

    async def _get_relationship_with_data_loader(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        at: Timestamp | None,
        field_name: str,
        parent_id: str,
        source_kind: str,
        rel_schema: RelationshipSchema,
        node_fields: dict[str, Any],
        include_metadata: MetadataQueryOptions,
        **kwargs: Any,
    ) -> Relationship | None:
        if "hfid" in node_fields:
            node_fields = {**node_fields, "human_friendly_id": None}

        query_params = QueryPeerParams(
            branch=branch,
            source_kind=source_kind,
            schema=rel_schema,
            filters=build_peer_filters(field_name=field_name, arguments=kwargs),
            fields=node_fields,
            at=at,
            branch_agnostic=rel_schema.branch is BranchSupportType.AGNOSTIC,
            include_metadata=include_metadata,
        )
        loader = self._relationship_loader_instances.get(query_params)
        if loader is None:
            loader = PeerRelationshipsDataLoader(
                db=db, query_params=query_params, grouped_attribute_read_policy=self._grouped_attribute_read_policy
            )
            self._relationship_loader_instances[query_params] = loader

        relationships = await loader.load(key=parent_id)
        return relationships[0] if relationships else None

    async def _get_entities_with_data_loader(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        at: Timestamp | None,
        rel_schema: RelationshipSchema,
        parent: dict[str, Any],
        node_fields: dict[str, Any],
        include_metadata: MetadataQueryOptions,
    ) -> Node | None:
        try:
            peer_id: str = parent[rel_schema.name][0]["node"]["id"]
        except (KeyError, IndexError):
            return None

        if node_fields and "hfid" in node_fields:
            node_fields["human_friendly_id"] = None

        include_metadata |= MetadataQueryOptions(attribute_level=MetadataOptions.LINKED_NODES)
        query_params = GetManyParams(
            fields=node_fields,
            at=at,
            branch=branch,
            include_metadata=include_metadata,
            prefetch_relationships=False,
            branch_agnostic=rel_schema.branch is BranchSupportType.AGNOSTIC,
        )
        if query_params in self._data_loader_instances:
            loader = self._data_loader_instances[query_params]
        else:
            loader = NodeDataLoader(db=db, query_params=query_params)
            self._data_loader_instances[query_params] = loader
        node = await loader.load(key=peer_id)
        if not node:
            return None
        return node
