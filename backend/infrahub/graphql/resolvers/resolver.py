from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from graphql import GraphQLError
from graphql.type.definition import GraphQLNonNull
from opentelemetry import trace

from infrahub.core.constants import BranchSupportType, InfrahubKind, MetadataOptions, RelationshipHierarchyDirection
from infrahub.core.manager import NodeManager
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.order import OrderModel
from infrahub.database import retry_db_transaction
from infrahub.exceptions import NodeNotFoundError
from infrahub.graphql.constants import KIND_GRAPHQL_FIELD_NAME
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.loaders.hierarchy import QueryHierarchyParams
from infrahub.graphql.metadata import build_metadata_query_options

from ..order import deserialize_order_input
from ..parser import extract_selection
from ..permissions import get_permissions
from .node_page_reader import NodeIdentityLoader, NodeLoader, NodePageReader, NodePageRequest
from .peer_filters import build_peer_filters

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo

    from infrahub.core.node import Node
    from infrahub.core.schema import MainSchemaTypes, NodeSchema
    from infrahub.graphql.initialization import GraphqlContext


IDENTITY_FIELDS = frozenset({"id", "__typename"})


@trace.get_tracer(__name__).start_as_current_span("account_resolver")
@retry_db_transaction(name="account_resolver")
async def account_resolver(
    root: dict,  # noqa: ARG001
    info: GraphQLResolveInfo,
) -> dict:
    fields = extract_graphql_fields(info=info)
    graphql_context: GraphqlContext = info.context

    async with graphql_context.db.start_session(read_only=True) as db:
        results = await NodeManager.query(
            schema=InfrahubKind.GENERICACCOUNT,
            filters={"ids": [graphql_context.account_session.account_id]},
            fields=fields,
            db=db,
            order=OrderModel(disable=True),
        )
        if results:
            return await results[0].to_graphql(db=db, fields=fields)

        raise NodeNotFoundError(
            node_type=InfrahubKind.GENERICACCOUNT, identifier=graphql_context.account_session.account_id
        )


@trace.get_tracer(__name__).start_as_current_span("is_externally_managed_resolver")
@retry_db_transaction(name="is_externally_managed_resolver")
async def is_externally_managed_resolver(parent: dict, info: GraphQLResolveInfo) -> bool:
    """Return True when the parent account has at least one linked external identity."""
    account_id = parent.get("id")
    if not account_id:
        return False
    graphql_context: GraphqlContext = info.context
    async with graphql_context.db.start_session(read_only=True) as db:
        identities = await NodeManager.query(
            schema=InfrahubKind.EXTERNALIDENTITY,
            filters={"account__ids": [account_id]},
            db=db,
            at=graphql_context.at,
            branch=graphql_context.branch,
            limit=1,
        )
    return bool(identities)


@trace.get_tracer(__name__).start_as_current_span("default_resolver")
@retry_db_transaction(name="default_resolver")
async def default_resolver(*args: Any, **kwargs: Any) -> dict | list[dict] | None:
    """Not sure why but the default resolver returns sometime 4 positional args and sometime 2.

    When it returns 4, they are organized as follow
        - field name
        - ???
        - parent
        - info
    When it returns 2, they are organized as follow
        - parent
        - info

    Raises:
        ValueError: When the resolver is called with an unexpected number of positional arguments.

    """
    parent = None
    info = None
    field_name = None

    if len(args) == 4:
        parent = args[2]
        info = args[3]
        field_name = args[0]
    elif len(args) == 2:
        parent = args[0]
        info = args[1]
        field_name = info.field_name
    else:
        raise ValueError(f"expected either 2 or 4 args for default_resolver, got {len(args)}")

    # Extract the InfraHub schema by inspecting the GQL Schema
    node_schema: NodeSchema = (
        info.parent_type.of_type.graphene_type._meta.schema
        if isinstance(info.parent_type, GraphQLNonNull)
        else info.parent_type.graphene_type._meta.schema
    )

    # If the field is an attribute, return its value directly
    if field_name not in node_schema.relationship_names:
        return parent.get(field_name, None)

    # Extract the contextual information from the request context
    graphql_context: GraphqlContext = info.context

    # Extract the name of the fields in the GQL query
    fields = extract_graphql_fields(info=info)

    # Extract the schema of the node on the other end of the relationship from the GQL Schema
    node_rel = node_schema.get_relationship(info.field_name)

    # Extract only the filters from the kwargs and prepend the name of the field to the filters
    filters = build_peer_filters(field_name=info.field_name, arguments=kwargs)

    async with graphql_context.db.start_session(read_only=True) as db:
        objs = await NodeManager.query_peers(
            db=db,
            ids=[parent["id"]],
            source_kind=node_schema.kind,
            schema=node_rel,
            filters=filters,
            fields=fields,
            at=graphql_context.at,
            branch=graphql_context.branch,
            branch_agnostic=node_rel.branch is BranchSupportType.AGNOSTIC,
            fetch_peers=True,
        )

        if node_rel.cardinality == "many":
            return [
                await obj.to_graphql(db=db, fields=fields, related_node_ids=graphql_context.related_node_ids)
                for obj in objs
            ]

        # If cardinality is one
        if not objs:
            return None

        return await objs[0].to_graphql(db=db, fields=fields, related_node_ids=graphql_context.related_node_ids)


@trace.get_tracer(__name__).start_as_current_span("parent_field_name_resolver")
async def parent_field_name_resolver(parent: dict[str, dict], info: GraphQLResolveInfo) -> dict:
    """This resolver gets used when we know that the parent resolver has already gathered the required information.

    An example of this is the permissions field at the top level within default_paginated_list_resolver()
    """
    return parent[info.field_name]


def _transform_metadata_day_filters(filters: dict[str, Any]) -> dict[str, Any]:
    """Transform metadata datetime filters with 00:00:00 time into day range filters.

    When a filter like `node_metadata__created_at="2025-02-03T00:00:00"` has a time
    of exactly midnight, transform it into __after and __before filters to match
    the entire day (inclusive of midnight).

    If __after or __before filters are already explicitly defined, they will not be
    overwritten by the generated day range filters.
    """
    result = dict(filters)
    metadata_datetime_fields = ("node_metadata__created_at", "node_metadata__updated_at")

    for field in metadata_datetime_fields:
        if field not in result:
            continue
        value = result[field]
        if not isinstance(value, datetime):
            continue
        # Check if time is midnight (00:00:00)
        if value.hour == 0 and value.minute == 0 and value.second == 0 and value.microsecond == 0:
            # Remove the exact match filter
            del result[field]
            # Add __after filter with one microsecond before midnight to include objects at exactly midnight
            # Skip if __after is already explicitly defined
            after_key = f"{field}__after"
            if after_key not in result:
                one_microsecond_before = value - timedelta(microseconds=1)
                result[after_key] = one_microsecond_before
            # Add __before filter with next day (exclusive: <)
            # Skip if __before is already explicitly defined
            before_key = f"{field}__before"
            if before_key not in result:
                next_day = value + timedelta(days=1)
                result[before_key] = next_day

    return result


def validate_offset_and_limit(offset: int | None, limit: int | None) -> None:
    if limit is not None and limit < 0:
        raise GraphQLError("limit must be a non-negative integer")
    if offset is not None and offset < 0:
        raise GraphQLError("offset must be a non-negative integer")


def _selects_only_identity(edges: dict[str, Any]) -> bool:
    """Whether the rows of the list query, which hold the id and the kind of each node, answer the selection."""
    node_fields = edges.get("node")
    return bool(node_fields) and not edges.keys() - {"node", "__typename"} and not node_fields.keys() - IDENTITY_FIELDS


@trace.get_tracer(__name__).start_as_current_span("default_paginated_list_resolver")
@retry_db_transaction(name="default_paginated_list_resolver")
async def default_paginated_list_resolver(
    root: dict,  # noqa: ARG001
    info: GraphQLResolveInfo,
    offset: int | None = None,
    limit: int | None = None,
    order: dict | None = None,
    partial_match: bool = False,
    **kwargs: Any,
) -> dict[str, Any]:
    validate_offset_and_limit(offset, limit)
    schema: MainSchemaTypes = (
        info.return_type.of_type.graphene_type._meta.schema
        if isinstance(info.return_type, GraphQLNonNull)
        else info.return_type.graphene_type._meta.schema
    )

    order_model = deserialize_order_input(input_data=order)

    fields = await extract_selection(info=info, schema=schema)

    graphql_context: GraphqlContext = info.context
    async with graphql_context.db.start_session(read_only=True) as db:
        response: dict[str, Any] = {"edges": []}
        filters = {
            key: value for key, value in kwargs.items() if ("__" in key and value is not None) or key in ("ids", "hfid")
        }
        filters = _transform_metadata_day_filters(filters)

        edges: dict[str, Any] = fields.get("edges", {})
        node_fields = edges.get("node", {})
        node_metadata_fields: dict[str, Any] = edges.get("node_metadata", {})
        include_metadata = build_metadata_query_options(
            node_metadata_fields=node_metadata_fields,
            node_fields=node_fields,
            schema=schema,
            schema_branch=graphql_context.db.schema.get_schema_branch(name=graphql_context.branch.name),
        )
        if "hfid" in node_fields:
            node_fields["human_friendly_id"] = None

        permission_set: dict[str, Any] | None = None
        permissions = (
            await get_permissions(schema=schema, graphql_context=graphql_context)
            if graphql_context.permissions
            else None
        )
        if fields.get("permissions"):
            response["permissions"] = permissions

        if permissions:
            for edge in permissions["edges"]:
                if edge["node"]["kind"] == schema.kind:
                    permission_set = edge["node"]

        request = NodePageRequest(
            schema=schema,
            branch=graphql_context.branch,
            at=graphql_context.at,
            filters=filters,
            fields=node_fields,
            include_metadata=include_metadata,
            offset=offset,
            limit=limit,
            order=order_model,
            partial_match=partial_match,
        )
        page_reader = NodePageReader(
            db=db,
            node_manager=NodeManager,
            loader=NodeLoader(
                node_manager=NodeManager,
                grouped_attribute_read_policy=graphql_context.grouped_attribute_read_policy,
            ),
        )
        objs: list[Node] = []
        reads_nodes = bool(edges) or "hfid" in filters
        if _selects_only_identity(edges=edges) and "hfid" not in filters:
            identity_reader = NodePageReader(
                db=db, node_manager=NodeManager, loader=NodeIdentityLoader(node_manager=NodeManager)
            )
            if "count" in fields:
                counted_identities = await identity_reader.read_with_total(request=request)
                identities = counted_identities.nodes
                response["count"] = counted_identities.total
            else:
                identities = await identity_reader.read(request=request)
            response["edges"] = [
                {"node": {"id": identity.uuid, KIND_GRAPHQL_FIELD_NAME: identity.kind}, "node_metadata": {}}
                for identity in identities
            ]
            if graphql_context.related_node_ids is not None:
                graphql_context.related_node_ids.update(identity.uuid for identity in identities)
        elif reads_nodes and "count" in fields:
            counted_page = await page_reader.read_with_total(request=request)
            objs = counted_page.nodes
            response["count"] = counted_page.total
        elif reads_nodes:
            objs = await page_reader.read(request=request)
        elif "count" in fields:
            response["count"] = await page_reader.count(request=request)

        # get peer IDs for relationships
        if objs:
            objects = [
                {
                    "node": await obj.to_graphql(
                        db=db,
                        fields=node_fields,
                        related_node_ids=graphql_context.related_node_ids,
                        permissions=permission_set,
                    ),
                    "node_metadata": await obj._build_meta_response("node_metadata", edges),
                }
                for obj in objs
            ]
            response["edges"] = objects

        return response


@trace.get_tracer(__name__).start_as_current_span("single_relationship_resolver")
@retry_db_transaction(name="single_relationship_resolver")
async def single_relationship_resolver(parent: dict, info: GraphQLResolveInfo, **kwargs: Any) -> dict[str, Any]:
    graphql_context: GraphqlContext = info.context
    resolver = graphql_context.single_relationship_resolver
    return await resolver.resolve(parent=parent, info=info, **kwargs)


@trace.get_tracer(__name__).start_as_current_span("many_relationship_resolver")
@retry_db_transaction(name="many_relationship_resolver")
async def many_relationship_resolver(
    parent: dict, info: GraphQLResolveInfo, include_descendants: bool | None = False, **kwargs: Any
) -> dict[str, Any]:
    graphql_context: GraphqlContext = info.context
    resolver = graphql_context.many_relationship_resolver
    return await resolver.resolve(parent=parent, info=info, include_descendants=include_descendants, **kwargs)


async def ancestors_resolver(parent: dict, info: GraphQLResolveInfo, **kwargs: Any) -> dict[str, Any]:
    return await hierarchy_resolver(
        direction=RelationshipHierarchyDirection.ANCESTORS, parent=parent, info=info, **kwargs
    )


async def descendants_resolver(parent: dict, info: GraphQLResolveInfo, **kwargs: Any) -> dict[str, Any]:
    return await hierarchy_resolver(
        direction=RelationshipHierarchyDirection.DESCENDANTS, parent=parent, info=info, **kwargs
    )


@trace.get_tracer(__name__).start_as_current_span("hierarchy_resolver")
@retry_db_transaction(name="hierarchy_resolver")
async def hierarchy_resolver(
    direction: RelationshipHierarchyDirection, parent: dict, info: GraphQLResolveInfo, **kwargs: Any
) -> dict[str, Any]:
    """Resolver for ancestors and dependants for Hierarchical nodes.

    This resolver is used for paginated responses and as such we redefined the requested
    fields by only reusing information below the 'node' key.
    """
    # Extract the InfraHub schema by inspecting the GQL Schema
    node_schema: NodeSchema = (
        info.parent_type.of_type.graphene_type._meta.schema
        if isinstance(info.parent_type, GraphQLNonNull)
        else info.parent_type.graphene_type._meta.schema
    )

    graphql_context: GraphqlContext = info.context

    # Extract the name of the fields in the GQL query
    fields = extract_graphql_fields(info=info)
    edges = fields.get("edges", {})
    node_fields = edges.get("node", {})
    node_metadata_fields = edges.get("node_metadata", {})

    # Extract only the filters from the kwargs and prepend the name of the field to the filters
    offset = kwargs.pop("offset", None)
    limit = kwargs.pop("limit", None)
    order = kwargs.pop("order", None)

    filters = build_peer_filters(field_name=info.field_name, arguments=kwargs)

    order_model = deserialize_order_input(input_data=order)

    if "hfid" in node_fields:
        node_fields["human_friendly_id"] = None

    response: dict[str, Any] = {"edges": [], "count": None}

    # The nodes read may be of any kind in the hierarchy, so the metadata is built against its generic.
    schema_branch = graphql_context.db.schema.get_schema_branch(name=graphql_context.branch.name)
    hierarchy_schema = (
        schema_branch.get(name=node_schema.hierarchy, duplicate=False) if node_schema.hierarchy else node_schema
    )
    include_metadata = build_metadata_query_options(
        node_metadata_fields=node_metadata_fields,
        node_fields=node_fields,
        schema=hierarchy_schema,
        schema_branch=schema_branch,
    ) | MetadataQueryOptions.at_every_level(MetadataOptions.LINKED_NODES)

    objs: list[Node] = []
    if node_fields and not (offset or limit):
        # A query per node of a large response exhausts the connection pool, and the loader groups only the reads
        # requested before the resolvers wait on anything else, so this read comes before any other query.
        objs = await graphql_context.hierarchy_resolver.load(
            db=graphql_context.db,
            node_id=parent["id"],
            query_params=QueryHierarchyParams(
                branch=graphql_context.branch,
                direction=direction,
                node_schema=node_schema,
                filters=filters,
                fields=node_fields,
                at=graphql_context.at,
                include_metadata=include_metadata,
                order=order_model,
            ),
        )

    async with graphql_context.db.start_session(read_only=True) as db:
        if "count" in fields:
            response["count"] = await NodeManager.count_hierarchy(
                db=db,
                id=parent["id"],
                direction=direction,
                node_schema=node_schema,
                filters=filters,
                at=graphql_context.at,
                branch=graphql_context.branch,
            )

        if not node_fields:
            return response

        if offset or limit:
            objs = list(
                (
                    await NodeManager.query_hierarchy(
                        db=db,
                        id=parent["id"],
                        direction=direction,
                        node_schema=node_schema,
                        filters=filters,
                        include_metadata=include_metadata,
                        fields=node_fields,
                        offset=offset,
                        limit=limit,
                        at=graphql_context.at,
                        branch=graphql_context.branch,
                        order=order_model,
                    )
                ).values()
            )

        if not objs:
            return response

        entries = []
        for obj in objs:
            entry: dict[str, Any] = {"node": await obj.to_graphql(db=db, fields=node_fields), "properties": {}}
            if node_metadata_fields:
                entry["node_metadata"] = await obj._build_meta_response("node_metadata", edges)
            entries.append(entry)
        response["edges"] = entries

        return response
