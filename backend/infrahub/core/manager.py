from __future__ import annotations

from copy import copy
from typing import TYPE_CHECKING, Any, Literal, TypeVar, overload

from infrahub_sdk.utils import is_valid_uuid

from infrahub import config
from infrahub.core.constants import (
    POOL_TRACKED_ATTRIBUTE_KINDS,
    SYSTEM_USER_ID,
    MetadataOptions,
    RelationshipCardinality,
    RelationshipDirection,
)
from infrahub.core.constants.schema import DISPLAY_LABEL_ATTRIBUTE_NAME
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.node import Node
from infrahub.core.node.delete_validator import NodeDeleteValidator
from infrahub.core.order import OrderModel
from infrahub.core.protocols_base import CoreNode
from infrahub.core.query.node import (
    AttributeFromDB,
    GroupedPeerNodes,
    NodeGetByHFIDQuery,
    NodeGetHierarchyQuery,
    NodeListGetAttributeQuery,
    NodeListGetInfoQuery,
    NodeListGetRelationshipsQuery,
    NodeListGetStoredLabelsQuery,
    NodeStoredLabels,
    NodeToProcess,
)
from infrahub.core.query.node_get_list_builder import NodeGetListQueryBuilder
from infrahub.core.query.relationship import RelationshipGetPeerQuery
from infrahub.core.registry import registry
from infrahub.core.relationship import Relationship
from infrahub.core.relationship.model import PeerWithRelationshipMetadata
from infrahub.core.schema import (
    GenericSchema,
    MainSchemaTypes,
    NodeSchema,
    ProfileSchema,
    RelationshipSchema,
    TemplateSchema,
)
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import NodeNotFoundError, ProcessingError, SchemaNotFoundError, ValidationError
from infrahub.utilities.chunks import chunked

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Collection, Iterable

    from infrahub.core.branch import Branch
    from infrahub.core.constants import RelationshipHierarchyDirection
    from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
    from infrahub.database import InfrahubDatabase

    type BeforeDelete = Callable[[InfrahubDatabase, list[Node]], Awaitable[None]]

SchemaProtocol = TypeVar("SchemaProtocol")


def identify_node_class(node: NodeToProcess) -> type[Node]:
    """Identify the proper class to use to create the NodeObject.

    If there is a class in the registry matching the name Kind, use it
    If there is a class in the registry matching one of the node Parent, use it
    Otherwise use Node
    """
    if node.schema.kind in registry.node:
        return registry.node[node.schema.kind]

    if node.schema.inherit_from:
        for parent in node.schema.inherit_from:
            if parent in registry.node:
                return registry.node[parent]

    return Node


def get_schema[SchemaProtocol](
    db: InfrahubDatabase,
    branch: Branch,
    node_schema: type[SchemaProtocol] | MainSchemaTypes | str,
    duplicate: bool = False,
) -> MainSchemaTypes:
    if isinstance(node_schema, str):
        return db.schema.get(name=node_schema, branch=branch.name, duplicate=duplicate)
    if isinstance(node_schema, type) and issubclass(node_schema, CoreNode):
        return db.schema.get(name=node_schema.__name__, branch=branch.name, duplicate=duplicate)
    if not isinstance(node_schema, (MainSchemaTypes)):
        raise ValueError(f"Invalid schema provided {node_schema}")

    return node_schema


class NodeManager:
    @overload
    @classmethod
    async def query(
        cls,
        db: InfrahubDatabase,
        schema: NodeSchema | GenericSchema | ProfileSchema | TemplateSchema | str,
        filters: dict | None = ...,
        fields: dict | None = ...,
        offset: int | None = ...,
        limit: int | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        partial_match: bool = ...,
        branch_agnostic: bool = ...,
        order: OrderModel | None = ...,
        grouped_attribute_read_policy: GroupedAttributeReadPolicy | None = ...,
    ) -> list[Node]: ...

    @overload
    @classmethod
    async def query(
        cls,
        db: InfrahubDatabase,
        schema: type[SchemaProtocol],
        filters: dict | None = ...,
        fields: dict | None = ...,
        offset: int | None = ...,
        limit: int | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        partial_match: bool = ...,
        branch_agnostic: bool = ...,
        order: OrderModel | None = ...,
        grouped_attribute_read_policy: GroupedAttributeReadPolicy | None = ...,
    ) -> list[SchemaProtocol]: ...

    @classmethod
    async def query(
        cls,
        db: InfrahubDatabase,
        schema: type[SchemaProtocol] | MainSchemaTypes | str,
        filters: dict | None = None,
        fields: dict | None = None,
        offset: int | None = None,
        limit: int | None = None,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
        include_metadata: MetadataQueryOptions | MetadataOptions = MetadataOptions.NONE,
        prefetch_relationships: bool = False,
        partial_match: bool = False,
        branch_agnostic: bool = False,
        order: OrderModel | None = None,
        grouped_attribute_read_policy: GroupedAttributeReadPolicy | None = None,
    ) -> list[Node] | list[SchemaProtocol]:
        """Query one or multiple nodes of a given type based on filter arguments.

        Args:
            schema (NodeSchema or Str): Infrahub Schema or Name of a schema present in the registry.
            filters (dict, optional): filters provided in a dictionary
            fields (dict, optional): List of fields to include in the response.
            limit (int, optional): Maximum numbers of nodes to return. Defaults to 100.
            at (Timestamp or Str, optional): Timestamp for the query. Defaults to None.
            branch (Branch or Str, optional): Branch to query. Defaults to None.

        Returns:
            list[Node]: List of Node object

        """
        branch = await registry.get_branch(branch=branch, db=db)
        at = Timestamp(at)

        node_schema = get_schema(db=db, branch=branch, node_schema=schema)

        if filters and "hfid" in filters:
            node = await cls.get_one_by_hfid(
                db=db,
                hfid=filters["hfid"],
                kind=node_schema.kind,
                fields=fields,
                at=at,
                branch=branch,
                include_metadata=include_metadata,
                prefetch_relationships=prefetch_relationships,
                branch_agnostic=branch_agnostic,
            )
            return [node] if node else []

        # Query the list of nodes matching this Query
        query = await NodeGetListQueryBuilder(db=db).build(
            schema=node_schema,
            branch=branch,
            offset=offset,
            limit=limit,
            filters=filters,
            at=at,
            partial_match=partial_match,
            branch_agnostic=branch_agnostic,
            order=order,
        )
        await query.execute(db=db)
        node_ids = query.get_node_ids()

        response = await cls.get_many(
            ids=node_ids,
            fields=fields,
            branch=branch,
            at=at,
            include_metadata=include_metadata,
            db=db,
            prefetch_relationships=prefetch_relationships,
            branch_agnostic=branch_agnostic,
            grouped_attribute_read_policy=grouped_attribute_read_policy,
        )

        return list(response.values()) if node_ids else []

    @classmethod
    async def count(
        cls,
        db: InfrahubDatabase,
        schema: type[SchemaProtocol] | NodeSchema | GenericSchema | ProfileSchema | TemplateSchema | str,
        filters: dict | None = None,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
        partial_match: bool = False,
        branch_agnostic: bool = False,
        timeout_seconds: float | None = None,
    ) -> int:
        """Return the total number of nodes using a given filter.

        Args:
            schema (NodeSchema): Infrahub Schema or Name of a schema present in the registry.
            filters (dict, optional): filters provided in a dictionary
            at (Timestamp or Str, optional): Timestamp for the query. Defaults to None.
            branch (Branch or Str, optional): Branch to query. Defaults to None.

        Returns:
            int: The number of responses found

        """
        branch = await registry.get_branch(branch=branch, db=db)
        at = Timestamp(at)

        node_schema = get_schema(db=db, branch=branch, node_schema=schema)

        query = await NodeGetListQueryBuilder(db=db).build(
            schema=node_schema,
            branch=branch,
            filters=filters,
            at=at,
            partial_match=partial_match,
            branch_agnostic=branch_agnostic,
            order=OrderModel(disable=True),
        )
        return await query.count(db=db, timeout_seconds=timeout_seconds)

    @classmethod
    async def count_peers(
        cls,
        ids: list[str],
        source_kind: str,
        schema: RelationshipSchema,
        filters: dict,
        db: InfrahubDatabase,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
        branch_agnostic: bool = False,
    ) -> int:
        branch = await registry.get_branch(branch=branch, db=db)
        at = Timestamp(at)

        query = await RelationshipGetPeerQuery.init(
            db=db,
            branch=branch,
            source_ids=ids,
            source_kind=source_kind,
            schema=schema,
            filters=filters,
            rel=Relationship,
            at=at,
            branch_agnostic=branch_agnostic,
        )
        return await query.count(db=db)

    @classmethod
    async def query_peers(
        cls,
        db: InfrahubDatabase,
        ids: list[str],
        source_kind: str,
        schema: RelationshipSchema,
        filters: dict,
        fields: dict | None = None,
        offset: int | None = None,
        limit: int | None = None,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
        branch_agnostic: bool = False,
        fetch_peers: bool = False,
        include_metadata: MetadataQueryOptions | MetadataOptions = MetadataOptions.NONE,
        order: OrderModel | None = None,
        grouped_attribute_read_policy: GroupedAttributeReadPolicy | None = None,
    ) -> list[Relationship]:
        branch = await registry.get_branch(branch=branch, db=db)
        at = Timestamp(at)

        relationship_metadata_options = (
            include_metadata.relationship_level
            if isinstance(include_metadata, MetadataQueryOptions)
            else include_metadata
        )
        query = await RelationshipGetPeerQuery.init(
            db=db,
            branch=branch,
            source_ids=ids,
            source_kind=source_kind,
            schema=schema,
            filters=filters,
            rel=Relationship,
            offset=offset,
            limit=limit,
            at=at,
            branch_agnostic=branch_agnostic,
            include_metadata=relationship_metadata_options,
            requested_order=order,
        )
        await query.execute(db=db)

        peers_info = list(query.get_peers())
        if not peers_info:
            return []

        if fetch_peers:
            peer_ids = [str(peer.peer_id) for peer in peers_info]
            peer_nodes = await cls.get_many(
                db=db,
                ids=peer_ids,
                fields=fields,
                at=at,
                branch=branch,
                branch_agnostic=branch_agnostic,
                include_metadata=include_metadata,
                grouped_attribute_read_policy=grouped_attribute_read_policy,
            )

        results = []
        for peer in peers_info:
            result = Relationship(
                schema=schema,
                branch=branch,
                source_kind=peer.source_kind,
                at=at,
                node_id=str(peer.source_id),
            ).load(
                db=db,
                id=peer.rel_node_id,
                db_id=peer.rel_node_db_id,
                data=peer,
            )
            if fetch_peers:
                result.set_peer(value=peer_nodes[str(peer.peer_id)])
            results.append(result)

        return results

    @classmethod
    async def count_hierarchy(
        cls,
        id: str,
        direction: RelationshipHierarchyDirection,
        node_schema: NodeSchema,
        filters: dict,
        db: InfrahubDatabase,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
    ) -> int:
        branch = await registry.get_branch(branch=branch, db=db)
        at = Timestamp(at)

        query = await NodeGetHierarchyQuery.init(
            db=db,
            direction=direction,
            node_id=id,
            node_schema=node_schema,
            filters=filters,
            at=at,
            branch=branch,
        )

        return await query.count(db=db)

    @classmethod
    async def query_hierarchy(
        cls,
        db: InfrahubDatabase,
        id: str,
        direction: RelationshipHierarchyDirection,
        node_schema: NodeSchema,
        filters: dict,
        include_metadata: MetadataQueryOptions | MetadataOptions = MetadataOptions.LINKED_NODES,
        fields: dict | None = None,
        offset: int | None = None,
        limit: int | None = None,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
        order: OrderModel | None = None,
    ) -> dict[str, Node]:
        branch = await registry.get_branch(branch=branch, db=db)
        at = Timestamp(at)

        query = await NodeGetHierarchyQuery.init(
            db=db,
            direction=direction,
            node_id=id,
            node_schema=node_schema,
            filters=filters,
            offset=offset,
            limit=limit,
            at=at,
            branch=branch,
            order=order,
        )
        await query.execute(db=db)

        peers_ids = list(query.get_peer_ids())

        if not peers_ids:
            return {}

        return await cls.get_many(
            db=db,
            ids=peers_ids,
            fields=fields,
            at=at,
            branch=branch,
            include_metadata=include_metadata,
        )

    @classmethod
    async def query_hierarchies(
        cls,
        db: InfrahubDatabase,
        ids: list[str],
        direction: RelationshipHierarchyDirection,
        node_schema: NodeSchema,
        filters: dict,
        include_metadata: MetadataQueryOptions | MetadataOptions = MetadataOptions.LINKED_NODES,
        fields: dict | None = None,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
        order: OrderModel | None = None,
    ) -> dict[str, list[Node]]:
        """Return the ancestors or the descendants of each of these nodes, read with one query for all of them."""
        branch = await registry.get_branch(branch=branch, db=db)
        at = Timestamp(at)

        query = await NodeGetHierarchyQuery.init(
            db=db,
            direction=direction,
            node_ids=ids,
            node_schema=node_schema,
            filters=filters,
            at=at,
            branch=branch,
            order=order,
        )
        await query.execute(db=db)
        peer_ids_by_source = query.get_peer_ids_by_source()

        all_peer_ids = list(dict.fromkeys(peer_id for peer_ids in peer_ids_by_source.values() for peer_id in peer_ids))
        peers = (
            await cls.get_many(
                db=db, ids=all_peer_ids, fields=fields, at=at, branch=branch, include_metadata=include_metadata
            )
            if all_peer_ids
            else {}
        )
        return {
            source_id: [peers[peer_id] for peer_id in peer_ids if peer_id in peers]
            for source_id, peer_ids in peer_ids_by_source.items()
        }

    @overload
    @classmethod
    async def find_object(
        cls,
        db: InfrahubDatabase,
        kind: type[SchemaProtocol],
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        id: str | None = ...,
        hfid: list[str] | None = ...,
    ) -> SchemaProtocol: ...

    @overload
    @classmethod
    async def find_object(
        cls,
        db: InfrahubDatabase,
        kind: str,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        id: str | None = ...,
        hfid: list[str] | None = ...,
    ) -> Node: ...

    @classmethod
    async def find_object(
        cls,
        db: InfrahubDatabase,
        kind: type[SchemaProtocol] | str,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
        id: str | None = None,
        hfid: list[str] | None = None,
    ) -> Node | SchemaProtocol:
        if id and is_valid_uuid(id):
            return await cls.get_one(
                db=db,
                kind=kind,
                id=id,
                branch=branch,
                at=at,
                include_metadata=MetadataOptions.LINKED_NODES | MetadataOptions.TRACKING_POOL,
                raise_on_error=True,
            )

        if hfid:
            return await cls.get_one_by_hfid(
                db=db,
                kind=kind,
                hfid=hfid,
                branch=branch,
                at=at,
                include_metadata=MetadataOptions.LINKED_NODES | MetadataOptions.TRACKING_POOL,
                raise_on_error=True,
            )

        if id:
            return await cls.get_one_by_default_filter(
                db=db,
                kind=kind,
                id=id,
                branch=branch,
                at=at,
                include_metadata=MetadataOptions.LINKED_NODES | MetadataOptions.TRACKING_POOL,
                raise_on_error=True,
            )

        raise ProcessingError(message="either id or hfid must be provided.")

    @overload
    @classmethod
    async def get_one_by_default_filter(
        cls,
        db: InfrahubDatabase,
        id: str,
        kind: type[SchemaProtocol],
        raise_on_error: Literal[False] = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> SchemaProtocol | None: ...

    @overload
    @classmethod
    async def get_one_by_default_filter(
        cls,
        db: InfrahubDatabase,
        id: str,
        kind: type[SchemaProtocol],
        raise_on_error: Literal[True],
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> SchemaProtocol: ...

    @overload
    @classmethod
    async def get_one_by_default_filter(
        cls,
        db: InfrahubDatabase,
        id: str,
        kind: type[SchemaProtocol],
        raise_on_error: bool,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> SchemaProtocol | None: ...

    @overload
    @classmethod
    async def get_one_by_default_filter(
        cls,
        db: InfrahubDatabase,
        id: str,
        kind: str,
        raise_on_error: Literal[False] = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node | None: ...

    @overload
    @classmethod
    async def get_one_by_default_filter(
        cls,
        db: InfrahubDatabase,
        id: str,
        kind: str,
        raise_on_error: Literal[True] = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node: ...

    @overload
    @classmethod
    async def get_one_by_default_filter(
        cls,
        db: InfrahubDatabase,
        id: str,
        kind: str,
        raise_on_error: bool = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node | None: ...

    @classmethod
    async def get_one_by_default_filter(
        cls,
        db: InfrahubDatabase,
        id: str,
        kind: type[SchemaProtocol] | str,
        raise_on_error: bool = False,
        fields: dict | None = None,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
        include_metadata: MetadataQueryOptions | MetadataOptions = MetadataOptions.NONE,
        prefetch_relationships: bool = False,
        branch_agnostic: bool = False,
    ) -> Node | SchemaProtocol | None:
        branch = await registry.get_branch(branch=branch, db=db)
        at = Timestamp(at)

        node_schema = get_schema(db=db, branch=branch, node_schema=kind)
        kind_str = node_schema.kind

        if not node_schema.default_filter:
            raise NodeNotFoundError(branch_name=branch.name, node_type=kind_str, identifier=id)

        items = await NodeManager.query(
            db=db,
            schema=node_schema,
            fields=fields,
            limit=2,
            filters={node_schema.default_filter: id},
            branch=branch,
            at=at,
            include_metadata=include_metadata,
            prefetch_relationships=prefetch_relationships,
            branch_agnostic=branch_agnostic,
            order=OrderModel(disable=True),
        )

        if len(items) > 1:
            raise NodeNotFoundError(
                branch_name=branch.name,
                node_type=kind_str,
                identifier=id,
                message=f"Unable to find node {id!r}, {len(items)} nodes returned, expected 1",
            )

        if items:
            return items[0]
        if not raise_on_error:
            return None

        raise NodeNotFoundError(
            branch_name=branch.name,
            node_type=kind_str,
            identifier=id,
        )

    @overload
    @classmethod
    async def get_one_by_hfid(
        cls,
        db: InfrahubDatabase,
        hfid: list[str],
        kind: type[SchemaProtocol],
        raise_on_error: Literal[False] = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
    ) -> SchemaProtocol | None: ...

    @overload
    @classmethod
    async def get_one_by_hfid(
        cls,
        db: InfrahubDatabase,
        hfid: list[str],
        kind: type[SchemaProtocol],
        raise_on_error: Literal[True],
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> SchemaProtocol: ...

    @overload
    @classmethod
    async def get_one_by_hfid(
        cls,
        db: InfrahubDatabase,
        hfid: list[str],
        kind: type[SchemaProtocol],
        raise_on_error: bool,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> SchemaProtocol | None: ...

    @overload
    @classmethod
    async def get_one_by_hfid(
        cls,
        db: InfrahubDatabase,
        hfid: list[str],
        kind: str,
        raise_on_error: Literal[True],
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node: ...

    @overload
    @classmethod
    async def get_one_by_hfid(
        cls,
        db: InfrahubDatabase,
        hfid: list[str],
        kind: str,
        raise_on_error: Literal[False],
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node | None: ...

    @overload
    @classmethod
    async def get_one_by_hfid(
        cls,
        db: InfrahubDatabase,
        hfid: list[str],
        kind: str,
        raise_on_error: bool = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node | None: ...

    @classmethod
    async def get_one_by_hfid(
        cls,
        db: InfrahubDatabase,
        hfid: list[str],
        kind: type[SchemaProtocol] | str,
        raise_on_error: bool = False,
        fields: dict | None = None,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
        include_metadata: MetadataQueryOptions | MetadataOptions = MetadataOptions.NONE,
        prefetch_relationships: bool = False,
        branch_agnostic: bool = False,
    ) -> Node | SchemaProtocol | None:
        branch = await registry.get_branch(branch=branch, db=db)
        at = Timestamp(at)
        node_schema = get_schema(db=db, branch=branch, node_schema=kind)
        kind_str = node_schema.kind

        hfid_str = " :: ".join(hfid)

        if not node_schema.human_friendly_id:
            raise NodeNotFoundError(
                branch_name=branch.name,
                node_type=kind_str,
                identifier=hfid_str,
                message=f"Unable to lookup node by HFID, schema '{node_schema.kind}' does not have a HFID defined.",
            )

        if len(node_schema.human_friendly_id) != len(hfid):
            raise NodeNotFoundError(
                branch_name=branch.name,
                node_type=kind_str,
                identifier=hfid_str,
                message=f"Unable to lookup node by HFID, schema '{node_schema.kind}' HFID does not contain the same number of elements as {hfid}",
            )

        query = await NodeGetByHFIDQuery.init(
            db=db, branch=branch, at=at, node_kind=kind_str, hfids=[hfid], branch_agnostic=branch_agnostic
        )
        await query.execute(db=db)
        node_uuids = query.get_node_uuids()

        if len(node_uuids) < 1:
            if raise_on_error:
                raise NodeNotFoundError(branch_name=branch.name, node_type=kind_str, identifier=hfid_str)
            return None

        if len(node_uuids) > 1:
            raise NodeNotFoundError(
                branch_name=branch.name,
                node_type=kind_str,
                identifier=hfid_str,
                message=f"Unable to find node {hfid_str!r}, {len(node_uuids)} nodes returned, expected 1",
            )

        return await cls.get_one(
            id=node_uuids[0],
            db=db,
            kind=kind,
            fields=fields,
            at=at,
            branch=branch,
            include_metadata=include_metadata,
            prefetch_relationships=prefetch_relationships,
            branch_agnostic=branch_agnostic,
        )

    @overload
    @classmethod
    async def get_one_by_id_or_default_filter(
        cls,
        db: InfrahubDatabase,
        id: str,
        kind: type[SchemaProtocol],
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> SchemaProtocol: ...

    @overload
    @classmethod
    async def get_one_by_id_or_default_filter(
        cls,
        db: InfrahubDatabase,
        id: str,
        kind: str,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node: ...

    @classmethod
    async def get_one_by_id_or_default_filter(
        cls,
        db: InfrahubDatabase,
        id: str,
        kind: str | type[SchemaProtocol],
        fields: dict | None = None,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
        include_metadata: MetadataQueryOptions | MetadataOptions = MetadataOptions.NONE,
        prefetch_relationships: bool = False,
        branch_agnostic: bool = False,
    ) -> Node | SchemaProtocol:
        branch = await registry.get_branch(branch=branch, db=db)
        at = Timestamp(at)

        node = await cls.get_one(
            id=id,
            fields=fields,
            at=at,
            branch=branch,
            include_metadata=include_metadata,
            db=db,
            prefetch_relationships=prefetch_relationships,
            branch_agnostic=branch_agnostic,
        )
        if node:
            return node

        return await cls.get_one_by_default_filter(
            db=db,
            id=id,
            kind=kind,
            raise_on_error=True,
            fields=fields,
            at=at,
            branch=branch,
            include_metadata=include_metadata,
            prefetch_relationships=prefetch_relationships,
            branch_agnostic=branch_agnostic,
        )

    @overload
    @classmethod
    async def get_one(
        cls,
        id: str,
        db: InfrahubDatabase,
        kind: type[SchemaProtocol],
        raise_on_error: Literal[False] = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> SchemaProtocol | None: ...

    @overload
    @classmethod
    async def get_one(
        cls,
        id: str,
        db: InfrahubDatabase,
        kind: type[SchemaProtocol],
        raise_on_error: Literal[True],
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> SchemaProtocol: ...

    @overload
    @classmethod
    async def get_one(
        cls,
        id: str,
        db: InfrahubDatabase,
        kind: type[SchemaProtocol],
        raise_on_error: bool,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> SchemaProtocol: ...

    @overload
    @classmethod
    async def get_one(
        cls,
        id: str,
        db: InfrahubDatabase,
        kind: str,
        raise_on_error: Literal[True] = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node: ...

    @overload
    @classmethod
    async def get_one(
        cls,
        id: str,
        db: InfrahubDatabase,
        kind: str,
        raise_on_error: Literal[False] = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node | None: ...

    @overload
    @classmethod
    async def get_one(
        cls,
        id: str,
        db: InfrahubDatabase,
        kind: str,
        raise_on_error: bool = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node | None: ...

    @overload
    @classmethod
    async def get_one(
        cls,
        id: str,
        db: InfrahubDatabase,
        kind: None = ...,
        raise_on_error: Literal[True] = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node: ...

    @overload
    @classmethod
    async def get_one(
        cls,
        id: str,
        db: InfrahubDatabase,
        kind: None = ...,
        raise_on_error: Literal[False] = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node | None: ...

    @overload
    @classmethod
    async def get_one(
        cls,
        id: str,
        db: InfrahubDatabase,
        kind: None = ...,
        raise_on_error: bool = ...,
        fields: dict | None = ...,
        at: Timestamp | str | None = ...,
        branch: Branch | str | None = ...,
        include_metadata: MetadataQueryOptions | MetadataOptions = ...,
        prefetch_relationships: bool = ...,
        branch_agnostic: bool = ...,
    ) -> Node | None: ...

    @classmethod
    async def get_one(
        cls,
        id: str,
        db: InfrahubDatabase,
        kind: str | type[SchemaProtocol] | None = None,
        raise_on_error: bool = False,
        fields: dict | None = None,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
        include_metadata: MetadataQueryOptions | MetadataOptions = MetadataOptions.NONE,
        prefetch_relationships: bool = False,
        branch_agnostic: bool = False,
    ) -> Node | SchemaProtocol | None:
        """Return one node based on its ID.

        Raises:
            NodeNotFoundError: When the node cannot be found and `raise_on_error` is True,
                or when the found node does not match the requested kind.

        """
        branch = await registry.get_branch(branch=branch, db=db)

        result = await cls.get_many(
            ids=[id],
            fields=fields,
            at=at,
            branch=branch,
            include_metadata=include_metadata,
            prefetch_relationships=prefetch_relationships,
            db=db,
            branch_agnostic=branch_agnostic,
        )

        if not result:
            if raise_on_error:
                # Avoid resolving kind via the schema here: it can raise on the not-found path.
                node_kind = kind.__name__ if isinstance(kind, type) else (kind or "Node")
                raise NodeNotFoundError(branch_name=branch.name, node_type=node_kind, identifier=id)
            return None

        node = result[id]
        node_schema = node.get_schema()

        kind_validation = None
        if kind:
            node_schema_validation = get_schema(db=db, branch=branch, node_schema=kind)
            kind_validation = node_schema_validation.kind

        # Temporary list of exception to the validation of the kind
        kind_validation_exceptions = [
            ("CoreChangeThread", "CoreObjectThread"),  # issue/3318
        ]

        if kind_validation and (
            node_schema.kind != kind_validation and kind_validation not in node_schema.inherit_from
        ):
            for item in kind_validation_exceptions:
                if item[0] == kind_validation and item[1] == node.get_kind():
                    return node

            raise NodeNotFoundError(
                branch_name=branch.name,
                node_type=kind_validation,
                identifier=id,
                message=f"Node with id {id} exists, but it is a {node.get_kind()}, not {kind_validation}",
            )

        return node

    @staticmethod
    def _get_attributes_of_computed_fields(nodes: Iterable[NodeToProcess], fields: dict[str, Any]) -> set[str]:
        """Return the attributes that the requested computed fields of these nodes need."""
        nodes_by_kind = {node.schema.kind: node for node in nodes if node.schema is not None}
        return {
            attribute_name
            for node in nodes_by_kind.values()
            for field_name, attribute_names in identify_node_class(node=node).ATTRIBUTES_OF_COMPUTED_FIELDS.items()
            if field_name in fields
            for attribute_name in attribute_names
        }

    @staticmethod
    async def _load_node(
        db: InfrahubDatabase,
        node: NodeToProcess,
        schema: NodeSchema | ProfileSchema | TemplateSchema,
        at: Timestamp,
        data: dict[str, Any],
        attributes_if_valid: Collection[str],
    ) -> Node:
        """Load a node, without `attributes_if_valid` when the schema does not allow one of its values."""
        node_class = identify_node_class(node=node)
        branch = await registry.get_branch(db=db, branch=node.branch)
        item = await node_class.init(schema=schema, branch=branch, at=at, db=db)
        try:
            return await item.load(**data, db=db)
        except ValidationError:
            # A stored display label is loaded without a validation, so it cannot be the cause.
            names_to_leave_out = set(attributes_if_valid) - {DISPLAY_LABEL_ATTRIBUTE_NAME}
            data = {name: value for name, value in data.items() if name not in names_to_leave_out}
        item = await node_class.init(schema=schema, branch=branch, at=at, db=db)
        return await item.load(**data, db=db)

    @staticmethod
    def _pool_tracked_attribute_names(
        schemas: Iterable[NodeSchema | ProfileSchema | TemplateSchema], fields: dict | None
    ) -> frozenset[str]:
        """The attributes a number pool can track among those the read returns, across the nodes' schemas."""
        names = {
            attribute.name
            for schema in schemas
            for attribute in schema.attributes
            if attribute.kind in POOL_TRACKED_ATTRIBUTE_KINDS
        }
        if fields:
            names &= set(fields.keys())
        return frozenset(names)

    @classmethod
    async def get_many(
        cls,
        db: InfrahubDatabase,
        ids: list[str],
        fields: dict | None = None,
        at: Timestamp | str | None = None,
        branch: Branch | str | None = None,
        include_metadata: MetadataQueryOptions | MetadataOptions = MetadataOptions.NONE,
        prefetch_relationships: bool = False,
        branch_agnostic: bool = False,
        grouped_attribute_read_policy: GroupedAttributeReadPolicy | None = None,
        raise_on_too_many_peers: bool = True,
        attributes_if_valid: Collection[str] = (),
    ) -> dict[str, Node]:
        """Return a list of nodes based on their IDs.

        When `fields` is set, `attributes_if_valid` names more attributes to read. A node is loaded without them when its
        schema does not allow one of their values. Without `fields`, all attributes are read and it has no effect.

        Without `raise_on_too_many_peers`, a relationship of cardinality one that has several peers is not loaded.

        Raises:
            SchemaNotFoundError: When the schema associated with one of the nodes cannot be found.
            ValueError: When a relationship of cardinality one has several peers, unless `raise_on_too_many_peers` is
                False.

        """
        branch = await registry.get_branch(branch=branch, db=db)
        at = Timestamp(at)

        if not ids:
            return {}

        # Query all nodes
        node_metadata_options = (
            include_metadata.node_level if isinstance(include_metadata, MetadataQueryOptions) else include_metadata
        )
        query = await NodeListGetInfoQuery.init(
            db=db,
            ids=ids,
            branch=branch,
            at=at,
            branch_agnostic=branch_agnostic,
            include_metadata=node_metadata_options,
        )
        await query.execute(db=db)
        nodes_info_by_id: dict[str, NodeToProcess] = {node.node_uuid: node async for node in query.get_nodes(db=db)}

        # Query list of all Attributes
        attribute_metadata_options = (
            include_metadata.attribute_level if isinstance(include_metadata, MetadataQueryOptions) else include_metadata
        )
        tracking_pool_attribute_names: frozenset[str] | None = None
        if attribute_metadata_options & MetadataOptions.TRACKING_POOL:
            tracking_pool_attribute_names = cls._pool_tracked_attribute_names(
                schemas=[node.schema for node in nodes_info_by_id.values() if node.schema is not None], fields=fields
            )

        fields_to_read = fields
        if fields:
            attributes_if_valid = {
                *attributes_if_valid,
                *cls._get_attributes_of_computed_fields(nodes=nodes_info_by_id.values(), fields=fields),
            }.difference(fields)
            fields_to_read = {name: {"value": None} for name in attributes_if_valid} | fields

        async def build_attribute_query(group_values: bool = False) -> NodeListGetAttributeQuery:
            return await NodeListGetAttributeQuery.init(
                db=db,
                ids=list(nodes_info_by_id.keys()),
                fields=fields_to_read,
                branch=branch,
                include_metadata=attribute_metadata_options,
                tracking_pool_attribute_names=tracking_pool_attribute_names,
                at=at,
                branch_agnostic=branch_agnostic,
                group_values=group_values,
            )

        use_grouped_attributes = grouped_attribute_read_policy is not None and grouped_attribute_read_policy.applies(
            fields=fields_to_read, nodes=nodes_info_by_id.values(), include_metadata=include_metadata
        )

        query = await build_attribute_query(group_values=use_grouped_attributes)
        await query.execute(db=db)
        node_attributes = query.get_grouped_attribute_values() if query.group_values else None
        if node_attributes is None:
            if query.group_values:
                query = await build_attribute_query()
                await query.execute(db=db)
            node_attributes = {node_id: node.attrs for node_id, node in query.get_attributes_group_by_node().items()}

        nodes: dict[str, Node] = {}

        for node_id in ids:
            if node_id not in nodes_info_by_id:
                continue

            node = nodes_info_by_id[node_id]
            new_node_data: dict[str, str | AttributeFromDB] = {
                "db_id": node.node_id,
                "id": node_id,
            }

            if not node.schema:
                raise SchemaNotFoundError(
                    branch_name=branch.name,
                    identifier=node_id,
                    message=f"Unable to find the Schema associated with {node_id}, {node.labels}",
                )

            # --------------------------------------------------------
            # Attributes
            # --------------------------------------------------------
            if node_id in node_attributes:
                new_node_data.update(node_attributes[node_id])

            item = await cls._load_node(
                db=db,
                node=node,
                schema=node.schema,
                at=at,
                data=new_node_data,
                attributes_if_valid=attributes_if_valid if fields else (),
            )
            item._set_created_at(node.created_at)
            item._set_created_by(node.created_by)
            item._set_updated_at(node.updated_at)
            item._set_updated_by(node.updated_by)

            nodes[node_id] = item

        relationships_metadata_options = (
            include_metadata.relationship_level
            if isinstance(include_metadata, MetadataQueryOptions)
            else include_metadata
        )

        await cls._enrich_node_dicts_with_relationships(
            db=db,
            branch=branch,
            at=at,
            nodes_by_id=nodes,
            branch_agnostic=branch_agnostic,
            include_metadata=relationships_metadata_options,
            prefetch_relationships=prefetch_relationships,
            fields=fields,
            raise_on_too_many_peers=raise_on_too_many_peers,
        )

        return nodes

    @classmethod
    async def get_stored_labels(
        cls, db: InfrahubDatabase, ids: list[str], branch: Branch | str | None, label_names: list[str]
    ) -> dict[str, NodeStoredLabels]:
        """Return the labels stored on these nodes, keyed by node id, without instantiating them.

        Only the requested label attributes are read, in batches of ``query_size_limit`` ids. A node
        that is not active on the branch is absent from the result.
        """
        branch = await registry.get_branch(branch=branch, db=db)
        stored_labels: dict[str, NodeStoredLabels] = {}
        for ids_batch in chunked(ids, config.SETTINGS.database.query_size_limit):
            query = await NodeListGetStoredLabelsQuery.init(
                db=db, branch=branch, ids=ids_batch, label_names=label_names
            )
            await query.execute(db=db)
            stored_labels.update(query.get_stored_labels())
        return stored_labels

    @classmethod
    async def prefetch_relationships(
        cls,
        db: InfrahubDatabase,
        nodes: Iterable[Node],
        names: set[str],
        branch: Branch | str | None = None,
        at: Timestamp | str | None = None,
        include_metadata: MetadataOptions = MetadataOptions.NONE,
        branch_agnostic: bool = False,
    ) -> None:
        """Read the named relationships of these nodes, and their peers, in a single query.

        The relationships that are not named are left untouched, to be read on demand.
        """
        nodes_by_id = {node.get_id(): node for node in nodes}
        if not nodes_by_id or not names:
            return

        await cls._enrich_node_dicts_with_relationships(
            db=db,
            branch=await registry.get_branch(branch=branch, db=db),
            at=Timestamp(at),
            nodes_by_id=nodes_by_id,
            branch_agnostic=branch_agnostic,
            include_metadata=include_metadata,
            prefetch_relationships=True,
            fields=None,
            prefetch_relationship_names=names,
        )

    @classmethod
    async def _enrich_node_dicts_with_relationships(
        cls,
        db: InfrahubDatabase,
        branch: Branch,
        at: Timestamp,
        nodes_by_id: dict[str, Node],
        branch_agnostic: bool,
        include_metadata: MetadataOptions,
        prefetch_relationships: bool,
        fields: dict[str, Any] | None,
        prefetch_relationship_names: set[str] | None = None,
        raise_on_too_many_peers: bool = True,
    ) -> None:
        if not prefetch_relationships and not fields:
            return
        cardinality_one_identifiers_by_kind: dict[str, dict[str, RelationshipDirection]] | None = None
        if prefetch_relationships:
            # Only the relationships these schemas declare are kept below, so reading the peers of
            # the other edges pointing at these nodes would be reading them to discard them.
            identifiers_by_direction = _get_relationship_identifiers_by_direction(
                nodes=nodes_by_id.values(), names=prefetch_relationship_names
            )
        else:
            cardinality_one_identifiers_by_kind = _get_cardinality_one_identifiers_by_kind(
                nodes=nodes_by_id.values(), fields=fields or {}
            )
            identifiers_by_direction = _group_identifiers_by_direction(
                identifier_directions=(
                    (identifier, direction)
                    for identifier_direction_map in cardinality_one_identifiers_by_kind.values()
                    for identifier, direction in identifier_direction_map.items()
                )
            )
            if not any(identifiers_by_direction.values()):
                # The requested fields name no relationship, so there is no edge to read.
                return
        query = await NodeListGetRelationshipsQuery.init(
            db=db,
            ids=list(nodes_by_id.keys()),
            outbound_identifiers=list(identifiers_by_direction[RelationshipDirection.OUTBOUND]),
            inbound_identifiers=list(identifiers_by_direction[RelationshipDirection.INBOUND]),
            bidirectional_identifiers=list(identifiers_by_direction[RelationshipDirection.BIDIR]),
            branch=branch,
            at=at,
            branch_agnostic=branch_agnostic,
            include_metadata=include_metadata,
        )
        await query.execute(db=db)
        grouped_peer_nodes = query.get_peers_group_by_node()
        peer_ids = grouped_peer_nodes.get_all_peers()
        # there are no peers to enrich the nodes
        if not peer_ids:
            if prefetch_relationships:
                for node in nodes_by_id.values():
                    node.mark_relationships_as_fetched(names=prefetch_relationship_names)
            return

        missing_peers: dict[str, Node] = {}
        if prefetch_relationships:
            # only query the peers that are not already part of the main list
            missing_peer_ids = peer_ids - set(nodes_by_id.keys())
            missing_peers = await cls.get_many(
                ids=list(missing_peer_ids),
                branch=branch,
                at=at,
                db=db,
                include_metadata=include_metadata,
            )

        nodes_and_peers_by_id = nodes_by_id | missing_peers
        for node in nodes_by_id.values():
            await cls._enrich_one_node_with_relationships(
                db=db,
                node=node,
                grouped_peer_nodes=grouped_peer_nodes,
                nodes_by_id=nodes_and_peers_by_id,
                cardinality_one_identifiers_by_kind=cardinality_one_identifiers_by_kind,
                insert_peer_node=prefetch_relationships,
                prefetch_relationship_names=prefetch_relationship_names,
                raise_on_too_many_peers=raise_on_too_many_peers,
            )

    @classmethod
    async def _enrich_one_node_with_relationships(
        cls,
        db: InfrahubDatabase,
        node: Node,
        grouped_peer_nodes: GroupedPeerNodes,
        nodes_by_id: dict[str, Node],
        cardinality_one_identifiers_by_kind: dict[str, dict[str, RelationshipDirection]] | None,
        insert_peer_node: bool,
        prefetch_relationship_names: set[str] | None = None,
        raise_on_too_many_peers: bool = True,
    ) -> None:
        if not grouped_peer_nodes.has_node(node_id=node.get_id()):
            if insert_peer_node:
                node.mark_relationships_as_fetched(names=prefetch_relationship_names)
            return

        node_schema = node.get_schema()
        for rel_schema in node_schema.relationships:
            if (
                insert_peer_node
                and prefetch_relationship_names is not None
                and rel_schema.name not in prefetch_relationship_names
            ):
                # The query did not cover this relationship, leave it to be read on demand.
                continue
            peer_ids = grouped_peer_nodes.get_peer_ids(
                node_id=node.get_id(),
                rel_name=rel_schema.get_identifier(),
                direction=rel_schema.direction,
            )
            rel_manager = node.get_relationship(rel_schema.name)
            if not peer_ids:
                if insert_peer_node:
                    # The batched query covered every relationship of this node, so an empty result
                    # is authoritative and a later read does not need to ask the database again.
                    rel_manager.has_fetched_relationships = True
                continue

            if insert_peer_node:
                rel_peers: list[Node | str] = []
                for peer_id in peer_ids:
                    peer_node = nodes_by_id.get(peer_id)
                    if peer_node:
                        rel_peers.append(peer_node)
            # if only getting some relationships, make sure we want THIS relationship for THIS node schema
            elif cardinality_one_identifiers_by_kind:
                required_direction = cardinality_one_identifiers_by_kind.get(node_schema.kind, {}).get(
                    rel_schema.get_identifier()
                )
                if required_direction is not rel_schema.direction:
                    continue
                rel_peers = list(peer_ids)
            else:
                continue
            if rel_schema.cardinality is RelationshipCardinality.ONE and len(rel_peers) > 1:
                if not raise_on_too_many_peers:
                    continue
                raise ValueError("At most, one relationship expected")

            rel_peers_with_metadata: list[PeerWithRelationshipMetadata] = []
            for peer in rel_peers:
                peer_id = peer.get_id() if isinstance(peer, Node) else peer
                metadata_map = grouped_peer_nodes.get_metadata_map(
                    node_id=node.get_id(),
                    rel_name=rel_schema.get_identifier(),
                    direction=rel_schema.direction,
                    peer_id=peer_id,
                )
                peer_with_metadata = PeerWithRelationshipMetadata(
                    peer=peer, peer_kind=grouped_peer_nodes.get_peer_kind(peer_id=peer_id)
                )
                if not metadata_map:
                    rel_peers_with_metadata.append(peer_with_metadata)
                    continue
                peer_with_metadata.created_at = metadata_map.get(MetadataOptions.CREATED_AT)
                peer_with_metadata.created_by = metadata_map.get(MetadataOptions.CREATED_BY)
                peer_with_metadata.updated_at = metadata_map.get(MetadataOptions.UPDATED_AT)
                peer_with_metadata.updated_by = metadata_map.get(MetadataOptions.UPDATED_BY)
                peer_with_metadata.source_id = metadata_map.get(MetadataOptions.SOURCE)
                peer_with_metadata.is_protected = metadata_map.get(MetadataOptions.IS_PROTECTED)
                rel_peers_with_metadata.append(peer_with_metadata)

            rel_manager.has_fetched_relationships = True
            await rel_manager.update(db=db, data=rel_peers_with_metadata)

    @classmethod
    async def delete(
        cls,
        db: InfrahubDatabase,
        nodes: list[Node],
        branch: Branch | str | None = None,
        at: Timestamp | None = None,
        cascade_delete: bool = True,
        user_id: str = SYSTEM_USER_ID,
        before_delete: BeforeDelete | None = None,
    ) -> list[Node]:
        """Returns list of deleted nodes because of cascading deletes.

        `before_delete` gets the database handle and every node that the delete removes, before the first node is
        deleted.
        """
        branch = await registry.get_branch(branch=branch, db=db)
        nodes_to_delete = copy(nodes)
        if cascade_delete:
            node_delete_validator = NodeDeleteValidator(db=db, branch=branch)
            ids_to_delete = await node_delete_validator.get_ids_to_delete(nodes=nodes, at=at)
            node_ids = {node.get_id() for node in nodes}
            missing_ids_to_delete = ids_to_delete - node_ids
            if missing_ids_to_delete:
                node_map = await cls.get_many(db=db, ids=list(missing_ids_to_delete), branch=branch, at=at)
                nodes_to_delete += list(node_map.values())

        if before_delete:
            await before_delete(db, nodes_to_delete)
        for node in nodes_to_delete:
            await node.delete(db=db, at=at, user_id=user_id)

        return nodes_to_delete


def _group_identifiers_by_direction(
    identifier_directions: Iterable[tuple[str, RelationshipDirection]],
) -> dict[RelationshipDirection, set[str]]:
    grouped: dict[RelationshipDirection, set[str]] = {
        RelationshipDirection.OUTBOUND: set(),
        RelationshipDirection.INBOUND: set(),
        RelationshipDirection.BIDIR: set(),
    }
    for identifier, direction in identifier_directions:
        grouped[direction].add(identifier)
    return grouped


def _get_relationship_identifiers_by_direction(
    nodes: Iterable[Node], names: set[str] | None = None
) -> dict[RelationshipDirection, set[str]]:
    """Return the identifiers of the relationships the schemas of these nodes declare, per direction.

    `names` restricts the result to the relationships bearing one of these names.
    """
    seen_kinds: set[str] = set()
    identifier_directions: list[tuple[str, RelationshipDirection]] = []
    for node in nodes:
        node_schema = node.get_schema()
        if not node_schema or node_schema.kind in seen_kinds:
            continue
        seen_kinds.add(node_schema.kind)
        identifier_directions.extend(
            (rel_schema.get_identifier(), rel_schema.direction)
            for rel_schema in node_schema.relationships
            if names is None or rel_schema.name in names
        )
    return _group_identifiers_by_direction(identifier_directions=identifier_directions)


def _get_cardinality_one_identifiers_by_kind(
    nodes: Iterable[Node],
    fields: dict[str, Any],
) -> dict[str, dict[str, RelationshipDirection]]:
    # {kind: {relationship_identifier, ...}}
    cardinality_one_fields_by_kind = {}
    field_names_set = set(fields.keys())
    for node in nodes:
        node_schema = node.get_schema()
        if not node_schema:
            continue
        # already handled this schema
        if node_schema.kind in cardinality_one_fields_by_kind:
            continue
        cardinality_one_rel_identifiers_in_fields = {
            rel_schema.get_identifier(): rel_schema.direction
            for rel_schema in node_schema.relationships
            if rel_schema.cardinality is RelationshipCardinality.ONE and rel_schema.name in field_names_set
        }
        cardinality_one_fields_by_kind[node_schema.kind] = cardinality_one_rel_identifiers_in_fields
    return cardinality_one_fields_by_kind


registry.manager = NodeManager
