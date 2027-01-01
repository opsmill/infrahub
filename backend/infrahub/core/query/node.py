from __future__ import annotations

import contextlib
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import TYPE_CHECKING, Any

import ujson

from infrahub import config
from infrahub.constants.database import Neo4jRuntime
from infrahub.constants.enums import OrderDirection
from infrahub.core import registry
from infrahub.core.constants import (
    DISPLAY_LABEL_ATTRIBUTE_NAME,
    GLOBAL_BRANCH_NAME,
    HFID_ATTRIBUTE_NAME,
    NULL_VALUE,
    AttributeDBNodeType,
    InfrahubKind,
    MetadataOptions,
    PoolRecordProvenance,
    RelationshipDirection,
    RelationshipHierarchyDirection,
    RelationshipStatus,
)
from infrahub.core.constants import (
    NODE_METADATA_PREFIX as _NODE_METADATA_PREFIX,
)
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.graph.schema import GraphAttributeValueIndexedNode, GraphAttributeValueNode
from infrahub.core.order import (
    METADATA_CREATED_AT,
    METADATA_CREATED_BY,
    METADATA_UPDATED_AT,
    METADATA_UPDATED_BY,
    OrderModel,
)
from infrahub.core.ownership.constants import SOURCES_IDS_FILTER
from infrahub.core.ownership.filter import OWNERSHIP_FILTERS, OwnerFilter, has_owner_filter, has_ownership_filter
from infrahub.core.ownership.sources import SourceFilter
from infrahub.core.query import Query, QueryRel, QueryResult, QueryType
from infrahub.core.query.index_start import PEER_PATH_DIRECTIONS
from infrahub.core.query.node_get_list_filters import (
    NODE_METADATA_PREFIX,
    FieldAttributeRequirement,
    FieldAttributeRequirementType,
    get_filter_requirements,
)
from infrahub.core.query.resource_manager import TrackingPool
from infrahub.core.query.subquery import (
    build_subquery_filter,
    build_subquery_order,
    build_subquery_order_metadata,
    ranks_latest_value,
)
from infrahub.core.query.utils import find_node_schema
from infrahub.core.query.vertex_metadata import stamp_vertex_metadata
from infrahub.core.schema.attribute_schema import AttributeSchema
from infrahub.core.schema.order_by import (
    OrderByMetadataField,
    OrderByTargetKind,
    ParsedAttributeOrderBy,
    ParsedMetadataOrderBy,
    ParsedOrderByEntry,
    ParsedRelationshipAttributeOrderBy,
    parse_order_by_entry,
    parse_order_by_path,
)
from infrahub.core.schema.relationship_schema import RelationshipSchema
from infrahub.core.timestamp import Timestamp
from infrahub.core.utils import build_regex_attrs, extract_field_filters
from infrahub.exceptions import QueryError
from infrahub.types import is_large_attribute_type

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Generator, Iterable

    from neo4j.graph import Node as Neo4jNode

    from infrahub.core.attribute import AttributeCreateData, BaseAttribute
    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.query.index_start import IndexStart
    from infrahub.core.relationship import RelationshipCreateData, RelationshipManager
    from infrahub.core.schema import GenericSchema, MainSchemaTypes, NodeSchema
    from infrahub.core.schema.profile_schema import ProfileSchema
    from infrahub.core.schema.template_schema import TemplateSchema
    from infrahub.database import InfrahubDatabase


# Grouped constants for validation/iteration
METADATA_CREATED_FIELDS = (METADATA_CREATED_AT, METADATA_CREATED_BY)
METADATA_UPDATED_FIELDS = (METADATA_UPDATED_AT, METADATA_UPDATED_BY)
PEER_ORDER_PROPERTIES = frozenset({"value", "binary_address", "prefixlen"})
"""Properties of a peer attribute that order a list by the value of that attribute."""


@dataclass
class NodeToProcess:
    schema: NodeSchema | ProfileSchema | TemplateSchema | None

    labels: list[str]
    node_id: str
    node_uuid: str
    branch: str

    created_at: Timestamp | None = None
    created_by: str | None = None
    updated_at: Timestamp | None = None
    updated_by: str | None = None


@dataclass
class AttributeNodePropertyFromDB:
    uuid: str
    labels: list[str]


@dataclass
class AttributeFromDB:
    name: str

    attr_labels: list[str]
    attr_id: str
    attr_uuid: str

    attr_value_id: str
    attr_value_uuid: str | None

    value: Any
    content: Any

    branch: str

    is_default: bool
    is_from_profile: bool = dataclass_field(default=False)
    tracking_pool: TrackingPool | None = None
    tracking_pool_loaded: bool = False

    updated_at: Timestamp | None = None
    updated_by: str | None = None
    created_at: Timestamp | None = None
    created_by: str | None = None

    node_properties: dict[str, AttributeNodePropertyFromDB] = dataclass_field(default_factory=dict)
    flag_properties: dict[str, bool] = dataclass_field(default_factory=dict)


@dataclass
class NodeAttributesFromDB:
    node: Neo4jNode
    attrs: dict[str, AttributeFromDB] = dataclass_field(default_factory=dict)


@dataclass
class PeerInfo:
    uuid: str
    kind: str
    db_id: str


class NodeQuery(Query):
    def __init__(
        self,
        node: Node | None = None,
        node_id: str | None = None,
        node_db_id: int | None = None,
        id: str | None = None,
        branch: Branch | None = None,
        **kwargs: Any,
    ) -> None:
        self.node = node
        self.node_id = node_id or id
        self.node_db_id = node_db_id

        if not self.node_id and self.node:
            self.node_id = self.node.id

        if not self.node_db_id and self.node:
            self.node_db_id = self.node.db_id

        self.branch = branch or self.node.get_branch_based_on_support_type()

        super().__init__(**kwargs)


class NodeCreateAllQuery(NodeQuery):
    name = "node_create_all"
    type = QueryType.WRITE

    raise_error_if_empty: bool = True

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002, PLR0915
        at = self.at or self.node._at
        self.params["user_id"] = self.user_id
        self.params["uuid"] = self.node.id
        self.params["branch"] = self.branch.name
        self.params["branch_level"] = self.branch.hierarchy_level
        self.params["kind"] = self.node.get_kind()
        self.params["branch_support"] = self.node._schema.branch

        attributes: list[AttributeCreateData] = []
        attributes_iphost: list[AttributeCreateData] = []
        attributes_ipnetwork: list[AttributeCreateData] = []
        attributes_indexed: list[AttributeCreateData] = []

        if self.node.has_display_label():
            attributes_indexed.append(
                self.node._display_label.get_node_attribute(node=self.node, at=at).get_create_data(
                    node_schema=self.node.get_schema()
                )
            )
        if self.node.has_human_friendly_id():
            hfid_attr = self.node._human_friendly_id.get_node_attribute(node=self.node, at=at)
            hfid_data = hfid_attr.get_create_data(node_schema=self.node.get_schema())
            if AttributeDBNodeType.INDEXED in hfid_attr.get_db_node_type():
                attributes_indexed.append(hfid_data)
            else:
                attributes.append(hfid_data)

        for attr_name in self.node._attributes:
            attr: BaseAttribute = getattr(self.node, attr_name)
            attr_data = attr.get_create_data(node_schema=self.node.get_schema())
            node_type = attr.get_db_node_type()

            if AttributeDBNodeType.IPHOST in node_type:
                attributes_iphost.append(attr_data)
            elif AttributeDBNodeType.IPNETWORK in node_type:
                attributes_ipnetwork.append(attr_data)
            elif AttributeDBNodeType.INDEXED in node_type:
                attributes_indexed.append(attr_data)
            else:
                attributes.append(attr_data)

        deepest_branch_name = self.branch.name
        deepest_branch_level = self.branch.hierarchy_level
        relationships: list[RelationshipCreateData] = []
        for rel_name in self.node._relationships:
            rel_manager: RelationshipManager = getattr(self.node, rel_name)
            # This is a create query, so the node has no relationships in the database yet: only the
            # locally-set relationships are written. Their peers are read in one call, and a peer the
            # caller handed over as a node is not read back.
            if rel_manager.schema.cardinality == "many":
                await rel_manager.read_peers_not_in_hand(db=db, branch_agnostic=self.branch_agnostic)

            for rel in rel_manager._relationships:
                rel_create_data = await rel.get_create_data(db=db, at=at)
                if rel_create_data.peer_branch_level > deepest_branch_level or (
                    deepest_branch_name == GLOBAL_BRANCH_NAME and rel_create_data.peer_branch == registry.default_branch
                ):
                    deepest_branch_name = rel_create_data.peer_branch
                    deepest_branch_level = rel_create_data.peer_branch_level
                relationships.append(rel_create_data)

        self.params["attrs"] = [attr.model_dump() for attr in attributes]
        self.params["attrs_indexed"] = [attr.model_dump() for attr in attributes_indexed]
        self.params["attrs_iphost"] = [attr.model_dump() for attr in attributes_iphost]
        self.params["attrs_ipnetwork"] = [attr.model_dump() for attr in attributes_ipnetwork]
        self.params["rels_bidir"] = [
            rel.model_dump() for rel in relationships if rel.direction == RelationshipDirection.BIDIR.value
        ]
        self.params["rels_out"] = [
            rel.model_dump() for rel in relationships if rel.direction == RelationshipDirection.OUTBOUND.value
        ]
        self.params["rels_in"] = [
            rel.model_dump() for rel in relationships if rel.direction == RelationshipDirection.INBOUND.value
        ]

        self.params["node_prop"] = {
            "uuid": self.node.id,
            "kind": self.node.get_kind(),
            "namespace": self.node._schema.namespace,
            "branch_support": self.node._schema.branch,
        }
        if self.branch.is_default or self.branch.is_global:
            self.params["node_prop"].update(
                {
                    "created_at": at.to_string(),
                    "created_by": self.user_id,
                    "updated_at": at.to_string(),
                    "updated_by": self.user_id,
                }
            )
        self.params["node_branch_prop"] = {
            "branch": self.branch.name,
            "branch_level": self.branch.hierarchy_level,
            "status": RelationshipStatus.ACTIVE.value,
            "from": at.to_string(),
            "from_user_id": self.user_id,
        }

        # set all the property strings that we reuse
        # include the create/updated_at/by metadata if on default or global branch
        attr_edge_prop_str = "{ branch: attr.branch, branch_level: attr.branch_level, status: attr.status, from: $at, from_user_id: $user_id }"
        attr_vertex_prop_str = "{ uuid: attr.uuid, name: attr.name, branch_support: attr.branch_support"
        if self.branch.is_default or self.branch.is_global:
            attr_vertex_prop_str += ", created_at: $at, created_by: $user_id, updated_at: $at, updated_by: $user_id"
        attr_vertex_prop_str += " }"

        rel_edge_prop_str = "{ branch: rel.branch, branch_level: rel.branch_level, status: rel.status, from: $at, from_user_id: $user_id }"
        rel_edge_prop_str_hierarchy = (
            "{ branch: rel.branch, branch_level: rel.branch_level, "
            "status: rel.status, hierarchy: rel.hierarchical, from: $at, from_user_id: $user_id }"
        )
        has_pool_reservation = any(
            attr.pool_prop for attr in attributes + attributes_indexed + attributes_iphost + attributes_ipnetwork
        )
        # The index hint of this step warns when the uuid index does not exist yet, as when a new database loads its
        # first data, so a node without a pool reservation leaves the step out.
        pool_reservation_subquery = ""
        if has_pool_reservation:
            # A number pool's reservation record lives on the global branch.
            global_branch = registry.get_global_branch()
            self.params["pool_rel_prop"] = {
                "branch": global_branch.name,
                "branch_level": global_branch.hierarchy_level,
                "status": RelationshipStatus.ACTIVE.value,
                "from": at.to_string(),
                "from_user_id": self.user_id,
                "identifier": self.node.id,
            }
            stamp_pool, stamp_params = stamp_vertex_metadata("pool", at=at, operation_ats=self.operation_ats)
            self.params.update(stamp_params)
            pool_reservation_subquery = """
            WITH *
            CALL (a, attr) {
                UNWIND attr.pool_prop AS prop
                // Without the hint, Neo4j can plan a read of the whole uuid index instead of a seek
                MATCH (pool:Node:%(number_pool)s { uuid: prop.peer_id })
                USING INDEX SEEK pool:Node(uuid)
                // -------------------
                // Lock the NumberPool vertex, so concurrent writes do not deadlock adding IS_RESERVED
                // -------------------
                SET pool._number_pool_lock = TRUE
                REMOVE pool._number_pool_lock
                CREATE (pool)-[reserved:IS_RESERVED $pool_rel_prop]->(a)
                SET reserved.allocated_values = CASE WHEN prop.allocated_value IS NULL THEN [] ELSE [prop.allocated_value] END
                %(stamp_pool)s
            }""" % {"number_pool": InfrahubKind.NUMBERPOOL, "stamp_pool": stamp_pool}

        rel_vertex_prop_str = "{ uuid: rel.uuid, name: rel.name, branch_support: rel.branch_support"
        if self.branch.is_default or self.branch.is_global:
            rel_vertex_prop_str += ", created_at: $at, created_by: $user_id, updated_at: $at, updated_by: $user_id"
        rel_vertex_prop_str += " }"

        iphost_prop = {
            "value": "attr.content.value",
            "is_default": "attr.content.is_default",
            "binary_address": "attr.content.binary_address",
            "version": "attr.content.version",
            "prefixlen": "attr.content.prefixlen",
        }
        iphost_prop_list = [f"{key}: {value}" for key, value in iphost_prop.items()]

        ipnetwork_prop = {
            "value": "attr.content.value",
            "is_default": "attr.content.is_default",
            "binary_address": "attr.content.binary_address",
            "version": "attr.content.version",
            "prefixlen": "attr.content.prefixlen",
        }
        ipnetwork_prop_list = [f"{key}: {value}" for key, value in ipnetwork_prop.items()]

        attrs_nonindexed_query = """
        WITH DISTINCT n
        UNWIND $attrs AS attr
        // One seek of the key index per value, as two seeks in one query can fail on Neo4j 2026.05 enterprise
        CALL (attr) {
            MERGE (av:AttributeValue {
                value_key: attr.content.value_key, value: attr.content.value, is_default: attr.content.is_default
            })
            RETURN av
            LIMIT 1
        }
        CALL (n, attr, av) {
            CREATE (a:Attribute %(attr_vertex)s)
            CREATE (n)-[:HAS_ATTRIBUTE %(attr_edge)s]->(a)
            CREATE (a)-[:HAS_VALUE %(attr_edge)s]->(av)
            MERGE (ip:Boolean { value: attr.is_protected })
            WITH a, ip
            LIMIT 1
            CREATE (a)-[:IS_PROTECTED %(attr_edge)s]->(ip)
            FOREACH ( prop IN attr.source_prop |
                MERGE (peer:Node { uuid: prop.peer_id })
                CREATE (a)-[:HAS_SOURCE %(attr_edge)s]->(peer)
            )
            FOREACH ( prop IN attr.owner_prop |
                MERGE (peer:Node { uuid: prop.peer_id })
                CREATE (a)-[:HAS_OWNER %(attr_edge)s]->(peer)
            )
%(pool_reservation)s
        }""" % {
            "attr_edge": attr_edge_prop_str,
            "attr_vertex": attr_vertex_prop_str,
            "pool_reservation": pool_reservation_subquery,
        }

        attrs_indexed_query = """
        WITH distinct n
        UNWIND $attrs_indexed AS attr
        CALL (n, attr) {
            CREATE (a:Attribute %(attr_vertex)s)
            CREATE (n)-[:HAS_ATTRIBUTE %(attr_edge)s]->(a)
            MERGE (av:AttributeValue:AttributeValueIndexed { value: attr.content.value, is_default: attr.content.is_default })
            WITH av, a
            LIMIT 1
            CREATE (a)-[:HAS_VALUE %(attr_edge)s]->(av)
            MERGE (ip:Boolean { value: attr.is_protected })
            CREATE (a)-[:IS_PROTECTED %(attr_edge)s]->(ip)
            FOREACH ( prop IN attr.source_prop |
                MERGE (peer:Node { uuid: prop.peer_id })
                CREATE (a)-[:HAS_SOURCE %(attr_edge)s]->(peer)
            )
            FOREACH ( prop IN attr.owner_prop |
                MERGE (peer:Node { uuid: prop.peer_id })
                CREATE (a)-[:HAS_OWNER %(attr_edge)s]->(peer)
            )
%(pool_reservation)s
        }""" % {
            "attr_edge": attr_edge_prop_str,
            "attr_vertex": attr_vertex_prop_str,
            "pool_reservation": pool_reservation_subquery,
        }

        attrs_iphost_query = """
        WITH distinct n
        UNWIND $attrs_iphost AS attr
        CALL (n, attr) {
            CREATE (a:Attribute %(attr_vertex)s)
            CREATE (n)-[:HAS_ATTRIBUTE %(attr_edge)s]->(a)
            MERGE (av:AttributeValue:AttributeValueIndexed:AttributeIPHost { %(iphost_prop)s })
            WITH attr, av, a
            LIMIT 1
            CREATE (a)-[:HAS_VALUE %(attr_edge)s]->(av)
            MERGE (ip:Boolean { value: attr.is_protected })
            WITH a, ip
            LIMIT 1
            CREATE (a)-[:IS_PROTECTED %(attr_edge)s]->(ip)
            FOREACH ( prop IN attr.source_prop |
                MERGE (peer:Node { uuid: prop.peer_id })
                CREATE (a)-[:HAS_SOURCE %(attr_edge)s]->(peer)
            )
            FOREACH ( prop IN attr.owner_prop |
                MERGE (peer:Node { uuid: prop.peer_id })
                CREATE (a)-[:HAS_OWNER %(attr_edge)s]->(peer)
            )
%(pool_reservation)s
        }
        """ % {
            "iphost_prop": ", ".join(iphost_prop_list),
            "attr_edge": attr_edge_prop_str,
            "attr_vertex": attr_vertex_prop_str,
            "pool_reservation": pool_reservation_subquery,
        }

        attrs_ipnetwork_query = """
        WITH distinct n
        UNWIND $attrs_ipnetwork AS attr
        CALL (n, attr) {
            CREATE (a:Attribute %(attr_vertex)s)
            CREATE (n)-[:HAS_ATTRIBUTE %(attr_edge)s]->(a)
            MERGE (av:AttributeValue:AttributeValueIndexed:AttributeIPNetwork { %(ipnetwork_prop)s })
            WITH attr, av, a
            LIMIT 1
            CREATE (a)-[:HAS_VALUE %(attr_edge)s]->(av)
            MERGE (ip:Boolean { value: attr.is_protected })
            WITH a, ip
            LIMIT 1
            CREATE (a)-[:IS_PROTECTED %(attr_edge)s]->(ip)
            FOREACH ( prop IN attr.source_prop |
                MERGE (peer:Node { uuid: prop.peer_id })
                CREATE (a)-[:HAS_SOURCE %(attr_edge)s]->(peer)
            )
            FOREACH ( prop IN attr.owner_prop |
                MERGE (peer:Node { uuid: prop.peer_id })
                CREATE (a)-[:HAS_OWNER %(attr_edge)s]->(peer)
            )
%(pool_reservation)s
        }
        """ % {
            "ipnetwork_prop": ", ".join(ipnetwork_prop_list),
            "attr_edge": attr_edge_prop_str,
            "attr_vertex": attr_vertex_prop_str,
            "pool_reservation": pool_reservation_subquery,
        }

        deepest_branch = await registry.get_branch(db=db, branch=deepest_branch_name)
        branch_filter, branch_params = deepest_branch.get_query_filter_path(at=self.at)
        self.params.update(branch_params)
        self.params["global_branch_name"] = GLOBAL_BRANCH_NAME
        self.params["default_branch_name"] = registry.default_branch

        dest_node_subquery = """
        CALL (rel) {
            MATCH (dest_node:Node { uuid: rel.destination_id })-[r:IS_PART_OF]->(root:Root)
            WHERE (
                // if the relationship is on a branch, use the regular filter
                (rel.peer_branch_level = 2 AND %(branch_filter)s)
                // simplified filter for the global branch
                OR (
                    rel.peer_branch_level = 1
                    AND rel.peer_branch = $global_branch_name
                    AND r.branch = $global_branch_name
                    AND r.from <= $at AND (r.to IS NULL or r.to > $at)
                )
                // simplified filter for the default branch
                OR (
                    rel.peer_branch_level = 1 AND
                    rel.peer_branch = $default_branch_name AND
                    r.branch IN [$default_branch_name, $global_branch_name]
                    AND r.from <= $at AND (r.to IS NULL or r.to > $at)
                )
            )
            // r.status is a tie-breaker when there are nodes with the same UUID added/deleted at the same time
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            WITH dest_node, r
            LIMIT 1
            WITH dest_node, r
            WHERE r.status = "active"
            RETURN dest_node
        }
        """ % {"branch_filter": branch_filter}

        rels_bidir_query = """
        WITH distinct n
        UNWIND $rels_bidir AS rel
        %(dest_node_subquery)s
        CALL (n, rel, dest_node) {
            CREATE (rl:Relationship %(rel_vertex)s)
            CREATE (n)-[:IS_RELATED %(rel_edge_hierarchy)s ]->(rl)
            CREATE (dest_node)-[:IS_RELATED %(rel_edge_hierarchy)s ]->(rl)
            MERGE (ip:Boolean { value: rel.is_protected })
            WITH rl, ip
            LIMIT 1
            CREATE (rl)-[:IS_PROTECTED %(rel_edge)s]->(ip)
            FOREACH ( prop IN rel.source_prop |
                MERGE (peer:Node { uuid: prop.peer_id })
                CREATE (rl)-[:HAS_SOURCE %(rel_edge)s]->(peer)
            )
        }
        """ % {
            "rel_edge": rel_edge_prop_str,
            "rel_edge_hierarchy": rel_edge_prop_str_hierarchy,
            "rel_vertex": rel_vertex_prop_str,
            "dest_node_subquery": dest_node_subquery,
        }

        rels_out_query = """
        WITH distinct n
        UNWIND $rels_out AS rel
        %(dest_node_subquery)s
        CALL (n, rel, dest_node) {
            CREATE (rl:Relationship %(rel_vertex)s)
            CREATE (n)-[:IS_RELATED %(rel_edge_hierarchy)s ]->(rl)
            CREATE (dest_node)<-[:IS_RELATED %(rel_edge_hierarchy)s ]-(rl)
            MERGE (ip:Boolean { value: rel.is_protected })
            WITH rl, ip
            LIMIT 1
            CREATE (rl)-[:IS_PROTECTED %(rel_edge)s]->(ip)
            FOREACH ( prop IN rel.source_prop |
                MERGE (peer:Node { uuid: prop.peer_id })
                CREATE (rl)-[:HAS_SOURCE %(rel_edge)s]->(peer)
            )
        }
        """ % {
            "rel_edge": rel_edge_prop_str,
            "rel_edge_hierarchy": rel_edge_prop_str_hierarchy,
            "rel_vertex": rel_vertex_prop_str,
            "dest_node_subquery": dest_node_subquery,
        }

        rels_in_query = """
        WITH distinct n
        UNWIND $rels_in AS rel
        %(dest_node_subquery)s
        CALL (n, rel, dest_node) {
            CREATE (rl:Relationship %(rel_vertex)s)
            CREATE (n)<-[:IS_RELATED %(rel_edge_hierarchy)s ]-(rl)
            CREATE (dest_node)-[:IS_RELATED %(rel_edge_hierarchy)s ]->(rl)
            MERGE (ip:Boolean { value: rel.is_protected })
            WITH rl, ip
            LIMIT 1
            CREATE (rl)-[:IS_PROTECTED %(rel_edge)s]->(ip)
            FOREACH ( prop IN rel.source_prop |
                MERGE (peer:Node { uuid: prop.peer_id })
                CREATE (rl)-[:HAS_SOURCE %(rel_edge)s]->(peer)
            )
        }
        """ % {
            "rel_edge": rel_edge_prop_str,
            "rel_edge_hierarchy": rel_edge_prop_str_hierarchy,
            "rel_vertex": rel_vertex_prop_str,
            "dest_node_subquery": dest_node_subquery,
        }

        labels = ":".join(self.node.get_labels())
        query = f"""
        MATCH (root:Root)
        CREATE (n:Node:{labels} $node_prop )
        CREATE (n)-[r:IS_PART_OF $node_branch_prop ]->(root)
        {attrs_nonindexed_query if self.params["attrs"] else ""}
        {attrs_indexed_query if self.params["attrs_indexed"] else ""}
        {attrs_iphost_query if self.params["attrs_iphost"] else ""}
        {attrs_ipnetwork_query if self.params["attrs_ipnetwork"] else ""}
        {rels_bidir_query if self.params["rels_bidir"] else ""}
        {rels_out_query if self.params["rels_out"] else ""}
        {rels_in_query if self.params["rels_in"] else ""}
        WITH distinct n
        MATCH (n)-[:HAS_ATTRIBUTE|IS_RELATED]-(rn)-[:HAS_VALUE|IS_RELATED]-(rv)
        """

        self.params["at"] = at.to_string()

        self.add_to_query(query)
        self.return_labels = ["n", "rn", "rv"]

    def get_self_ids(self) -> tuple[str, str]:
        result = self.get_result()
        node = result.get_optional_node("n") if result else None

        if node is None:
            rendered = self.render()
            raise QueryError(query=rendered.text, params=rendered.params)

        return node["uuid"], node.element_id

    def get_ids(self) -> dict[str, tuple[str, str]]:
        data = {}
        for result in self.get_results():
            node = result.get_node("rn")
            if "Relationship" in node.labels:
                peer = result.get_node("rv")
                name = f"{node.get('name')}::{peer.get('uuid')}"
            elif "Attribute" in node.labels:
                name = node.get("name")
            data[name] = (node["uuid"], node.element_id)

        return data


class NodeDeleteQuery(NodeQuery):
    name = "node_delete"
    type: QueryType = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.params["user_id"] = self.user_id
        self.params["uuid"] = self.node_id
        self.params["branch"] = self.branch.name
        self.params["branch_level"] = self.branch.hierarchy_level
        self.params["at"] = self.at.to_string()

        if self.branch.is_global or self.branch.is_default:
            # update the updated_at/by metadata on the Node if we're on the global or default branch
            node_query_match = """
MATCH (n:Node { uuid: $uuid })-[r:IS_PART_OF { branch_level: 1, status: "active" }]->(:Root)
WHERE r.to IS NULL
OPTIONAL MATCH (n)-[delete_edge:IS_PART_OF {status: "deleted", branch: $branch}]->(:Root)
WHERE delete_edge.from <= $at
WITH n, r
WHERE delete_edge IS NULL
SET n.updated_at = $at, n.updated_by = $user_id
WITH n, r
            """
        else:
            node_filter, node_filter_params = self.branch.get_query_filter_path(at=self.at, variable_name="r")
            node_query_match = """
MATCH (n:Node { uuid: $uuid })
CALL (n) {
    MATCH (n)-[r:IS_PART_OF]->(:Root)
    WHERE %(node_filter)s
    RETURN r
    ORDER BY r.from DESC
    LIMIT 1
}
WITH n, r
WHERE r.status = "active"
                """ % {"node_filter": node_filter}
            self.params.update(node_filter_params)
        self.add_to_query(node_query_match)

        # set the to time/user_id if the active IS_PART_OF edge is on this branch
        query = """
MATCH (root:Root)
LIMIT 1
CREATE (n)-[delete_edge:IS_PART_OF { branch: $branch, branch_level: $branch_level, status: "deleted", from: $at, from_user_id: $user_id }]->(root)
WITH r
WHERE r.branch = $branch
SET r.to = $at
SET r.to_user_id = $user_id
        """
        self.add_to_query(query)


class NodeUpdateMetadataQuery(NodeQuery):
    name = "node_update_metadata"
    type: QueryType = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        if not self.branch.is_default and not self.branch.is_global:
            raise ValueError("NodeUpdateMetadataQuery can only be used on the default or global branch")
        self.params["uuid"] = self.node_id
        self.params["branch"] = self.branch.name
        self.params["at"] = self.at.to_string()
        self.params["user_id"] = self.user_id

        query = """
MATCH (n:Node { uuid: $uuid })-[r:IS_PART_OF { branch_level: 1, status: "active" }]->(:Root)
WHERE r.to IS NULL
OPTIONAL MATCH (n)-[delete_edge:IS_PART_OF {status: "deleted", branch: $branch}]->(:Root)
WHERE delete_edge.from <= $at
WITH n, r
WHERE delete_edge IS NULL
SET n.updated_at = $at, n.updated_by = $user_id
        """
        self.add_to_query(query)


class NodeCheckIDQuery(Query):
    name = "node_check_id"

    type: QueryType = QueryType.READ

    def __init__(
        self,
        node_id: str,
        **kwargs: Any,
    ) -> None:
        self.node_id = node_id
        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.params["uuid"] = self.node_id

        query = """
        MATCH (root:Root)-[]-(n:Node { uuid: $uuid })
        """

        self.add_to_query(query)
        self.return_labels = ["n"]


GROUPED_ATTRIBUTE_FIELDS = frozenset({"id", "__typename", "value", "is_default", "is_from_profile", "is_protected"})
"""Attribute fields that the attributes collected by a grouped read can serve."""


def _updated_edges_filter(branch_filter: str, branch_agnostic: bool) -> str:
    """Return the condition on the edges `r` whose times give the last update of an attribute or a relationship.

    A clear on a branch gives the edge of the branch a `to` time and creates no edge, so closed edges count too.
    """
    return branch_filter if branch_agnostic else "r.branch IN $branch0 OR r.branch IN $branch1"


class NodeListGetAttributeQuery(Query):
    name = "node_list_get_attribute"
    type = QueryType.READ

    property_type_mapping = {
        "HAS_VALUE": ("r2", "av"),
        "HAS_OWNER": ("rel_owner", "owner"),
        "HAS_SOURCE": ("rel_source", "source"),
        "IS_PROTECTED": ("rel_isp", "isp"),
    }

    def __init__(
        self,
        ids: list[str],
        fields: dict | None = None,
        include_metadata: MetadataOptions = MetadataOptions.NONE,
        tracking_pool_attribute_names: Iterable[str] | None = None,
        group_values: bool = False,
        **kwargs: Any,
    ) -> None:
        """Read the attributes of the nodes `ids` name.

        `tracking_pool_attribute_names` limits the tracking pool read to the attributes it names; None reads
        it on every attribute, and an empty collection skips it.
        """
        self.ids = ids
        self.fields = fields
        self.include_metadata = include_metadata
        self.group_values = group_values
        self.tracking_pool_attribute_names = (
            frozenset(tracking_pool_attribute_names) if tracking_pool_attribute_names is not None else None
        )
        super().__init__(order_by=["node_uuid"] if group_values else ["n.uuid", "a.name"], **kwargs)

    @property
    def _include_source(self) -> bool:
        return bool(self.include_metadata & MetadataOptions.SOURCE)

    @property
    def _include_owner(self) -> bool:
        return bool(self.include_metadata & MetadataOptions.OWNER)

    @property
    def _include_tracking_pool(self) -> bool:
        if not self.include_metadata & MetadataOptions.TRACKING_POOL:
            return False
        return self.tracking_pool_attribute_names is None or bool(self.tracking_pool_attribute_names)

    @property
    def _include_updated_metadata(self) -> bool:
        return bool(self.include_metadata & (MetadataOptions.UPDATED_AT | MetadataOptions.UPDATED_BY))

    @property
    def _include_created_metadata(self) -> bool:
        return bool(self.include_metadata & (MetadataOptions.CREATED_AT | MetadataOptions.CREATED_BY))

    def _add_source_to_query(self, branch_filter_str: str) -> None:
        """Resolve the source a user set on the attribute; the number pool tracking it is read separately."""
        if not self._include_source:
            return
        # An attribute with several sources, or with none, has no single source to give.
        source_query = """
CALL (a) {
    MATCH (a)-[rel_source:HAS_SOURCE]->(source)
    WHERE all(r IN [rel_source] WHERE ( %(branch_filter)s ))
    WITH source, rel_source
    ORDER BY rel_source.branch_level DESC, rel_source.from DESC, rel_source.status ASC
    WITH source, head(collect(rel_source)) AS rel_source
    WHERE rel_source.status = "active"
    WITH collect([source, rel_source]) AS sources
    RETURN CASE WHEN size(sources) = 1 THEN sources[0][0] ELSE NULL END AS source,
        CASE WHEN size(sources) = 1 THEN sources[0][1] ELSE NULL END AS rel_source
}
        """ % {"branch_filter": branch_filter_str}
        self.add_to_query(source_query)
        self.return_labels.extend(["source", "rel_source"])

    def _add_owner_to_query(self, branch_filter_str: str) -> None:
        if not self._include_owner:
            return
        # An attribute with several own owners, or with none, has no single owner to give, and a copy from an
        # object template is not an own owner.
        owner_query = """
CALL (a) {
    MATCH (a)-[rel_owner:HAS_OWNER]->(owner:Node)
    WHERE all(r IN [rel_owner] WHERE ( %(branch_filter)s ))
    WITH owner, rel_owner
    ORDER BY rel_owner.branch_level DESC, rel_owner.from DESC, rel_owner.status ASC
    WITH owner, head(collect(rel_owner)) AS rel_owner
    WHERE rel_owner.status = "active"
    WITH collect([owner, rel_owner]) AS own_owners
    CALL (a) {
        OPTIONAL MATCH (a)-[mark:HAS_OWNER_SOURCE]->(template)
        WHERE all(r IN [mark] WHERE ( %(branch_filter)s ))
        WITH template, mark
        ORDER BY mark.branch_level DESC, mark.from DESC, mark.status ASC
        WITH template, head(collect(mark)) AS mark
        RETURN any(latest IN collect(mark) WHERE latest.status = "active") AS is_template_copy
    }
    WITH own_owners, size(own_owners) = 1 AND NOT is_template_copy AS has_single_owner
    RETURN CASE WHEN has_single_owner THEN own_owners[0][0] ELSE NULL END AS owner,
        CASE WHEN has_single_owner THEN own_owners[0][1] ELSE NULL END AS rel_owner
}
        """ % {"branch_filter": branch_filter_str}
        self.add_to_query(owner_query)
        self.return_labels.extend(["owner", "rel_owner"])

    def _add_tracking_pool_to_query(self) -> None:
        """Read the number pool tracking the attribute and if the branch's value is allocated.

        The record is on the global branch, so every branch reads the same pool; the provenance compares
        the value this branch holds with the numbers the pool allocated to the attribute.
        """
        if not self._include_tracking_pool:
            return
        attribute_filter = ""
        if self.tracking_pool_attribute_names is not None:
            attribute_filter = "a.name IN $tracking_pool_attribute_names AND "
            self.params["tracking_pool_attribute_names"] = sorted(self.tracking_pool_attribute_names)
        tracking_pool_query = """
CALL (a, av) {
    OPTIONAL MATCH (tracking_pool:Node:%(number_pool)s)-[reserved:IS_RESERVED]->(a)
    WHERE %(attribute_filter)sreserved.branch = $global_branch_name
      AND reserved.status = "active"
      AND reserved.from <= $tracking_pool_at
      AND (reserved.to IS NULL OR reserved.to > $tracking_pool_at)
    RETURN
        tracking_pool.uuid AS tracking_pool_uuid,
        reserved.allocated_values IS NOT NULL
            AND NOT coalesce(toInteger(av.value) IN reserved.allocated_values, FALSE)
            AS tracking_pool_is_provided
    ORDER BY reserved.from DESC
    LIMIT 1
}
        """ % {"number_pool": InfrahubKind.NUMBERPOOL, "attribute_filter": attribute_filter}
        self.params["global_branch_name"] = GLOBAL_BRANCH_NAME
        self.params["tracking_pool_at"] = self.at.to_string()
        self.add_to_query(tracking_pool_query)
        self.return_labels.extend(["tracking_pool_uuid", "tracking_pool_is_provided"])

    def _add_created_metadata_to_query(self) -> None:
        if not self._include_created_metadata:
            return
        if self.branch.is_default or self.branch.is_global:
            last_created_query = """
WITH *, a.created_at AS created_at, a.created_by AS created_by
            """
        else:
            last_created_query = """
CALL (a) {
    MATCH ()-[e:HAS_ATTRIBUTE {status: "active"}]->(a)
    RETURN e.from AS created_at, e.from_user_id AS created_by
    ORDER BY e.from ASC
    LIMIT 1
}
            """
        self.add_to_query(last_created_query)
        self.return_labels.extend(["created_at", "created_by"])

    def _add_updated_metadata_to_query(self, branch_filter_str: str) -> None:
        if not self._include_updated_metadata:
            return
        if self.branch.is_default or self.branch.is_global:
            last_updated_query = """
WITH *, a.updated_at AS updated_at, a.updated_by AS updated_by
            """
        else:
            if self.branch_agnostic:
                time_details = """
    WITH [r.from, r.from_user_id] AS from_details, [r.to, r.to_user_id] AS to_details
                """
            else:
                time_details = """
    WITH CASE
        WHEN r.branch IN $branch0 AND r.from < $time0 THEN [r.from, r.from_user_id]
        WHEN r.branch IN $branch1 AND r.from < $time1 THEN [r.from, r.from_user_id]
        ELSE [NULL, NULL]
    END AS from_details,
    CASE
        WHEN r.branch IN $branch0 AND r.to < $time0 THEN [r.to, r.to_user_id]
        WHEN r.branch IN $branch1 AND r.to < $time1 THEN [r.to, r.to_user_id]
        ELSE [NULL, NULL]
    END AS to_details
                """
            edge_filter = _updated_edges_filter(branch_filter=branch_filter_str, branch_agnostic=self.branch_agnostic)
            last_updated_query = """
CALL (a) {
    MATCH (a)-[r]->(property)
    WHERE %(edge_filter)s
    %(time_details)s
    WITH collect(from_details) AS from_details_list, collect(to_details) AS to_details_list
    WITH from_details_list + to_details_list AS details_list
    UNWIND details_list AS one_details
    WITH one_details[0] AS updated_at, one_details[1] AS updated_by
    WHERE updated_at IS NOT NULL
    WITH updated_at, updated_by
    ORDER BY updated_at DESC
    LIMIT 1
    RETURN updated_at, updated_by
}
            """ % {"edge_filter": edge_filter, "time_details": time_details}
        self.add_to_query(last_updated_query)
        self.return_labels.extend(["updated_at", "updated_by"])

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.params["ids"] = self.ids
        self.params["field_names"] = list(self.fields.keys()) if self.fields else []

        branch_filter, branch_params = self.branch.get_query_filter_path(
            at=self.at, branch_agnostic=self.branch_agnostic
        )
        self.params.update(branch_params)

        query = """
        MATCH (n:Node) WHERE n.uuid IN $ids
        MATCH (n)-[:HAS_ATTRIBUTE]-(a:Attribute)
        WHERE (a.name IN $field_names OR size($field_names) = 0)
        WITH DISTINCT n, a
        """
        self.add_to_query(query)

        query = """
CALL (n, a) {
    MATCH (n)-[r:HAS_ATTRIBUTE]-(a:Attribute)
    WHERE %(branch_filter)s
    RETURN r AS r1
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
}
WITH n, r1, a
WHERE r1.status = "active"
WITH n, r1, a
// The profile source is read per attribute, so the cost does not grow with the relationships of the node
// An attribute can have edges to several profiles, so only the newest edge of each profile tells if it is a source
CALL (a) {
    OPTIONAL MATCH (a)-[r:HAS_SOURCE]->(profile:CoreProfile)
    WHERE %(branch_filter)s
    WITH profile, r
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    WITH profile, head(collect(r)) AS latest
    RETURN any(edge IN collect(latest) WHERE edge.status = "active") AS has_active_profile
}
WITH *, has_active_profile = TRUE AS is_from_profile
CALL (a) {
    MATCH (a)-[r:HAS_VALUE]-(av:AttributeValue)
    WHERE %(branch_filter)s
    RETURN r as r2, av
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
}
WITH n, r1, a, r2, av, is_from_profile
WHERE r2.status = "active"
        """ % {"branch_filter": branch_filter}
        self.add_to_query(query)

        self.return_labels = ["n", "a", "av", "r1", "r2", "is_from_profile"]

        # Add Is_Protected
        query = """
CALL (a) {
    MATCH (a)-[r:IS_PROTECTED]-(isp:Boolean)
    WHERE (%(branch_filter)s)
    RETURN r AS rel_isp, isp
    ORDER BY rel_isp.branch_level DESC, rel_isp.from DESC, rel_isp.status ASC
    LIMIT 1
}
        """ % {"branch_filter": branch_filter}
        self.add_to_query(query)

        if self.group_values:
            self.add_to_query("""
WITH n.uuid AS node_uuid, collect({
    name: a.name, attr_labels: labels(a), attr_id: elementId(a), attr_uuid: a.uuid,
    attr_value_id: elementId(av), attr_value_uuid: av.uuid,
    value: av.value, content: properties(av), is_default: av.is_default,
    is_from_profile: coalesce(is_from_profile, false),
    flag_properties: {is_protected: isp.value},
    deleted: rel_isp.status = "deleted"
}) AS attributes
            """)
            self.return_labels = ["node_uuid", "attributes"]
            return

        self.return_labels.extend(["isp", "rel_isp"])
        self._add_source_to_query(branch_filter_str=branch_filter)
        self._add_owner_to_query(branch_filter_str=branch_filter)
        self._add_tracking_pool_to_query()
        self._add_created_metadata_to_query()
        self._add_updated_metadata_to_query(branch_filter_str=branch_filter)

    def get_attributes_group_by_node(self) -> dict[str, NodeAttributesFromDB]:
        attrs_by_node: dict[str, NodeAttributesFromDB] = {}

        for result in self.get_results_group_by(("n", "uuid"), ("a", "name")):
            node_id: str = result.get_node("n").get("uuid")
            attr_name: str = result.get_node("a").get("name")

            attr = self._extract_attribute_data(result=result)

            if node_id not in attrs_by_node:
                attrs_by_node[node_id] = NodeAttributesFromDB(node=result.get_node("n"))

            attrs_by_node[node_id].attrs[attr_name] = attr

        return attrs_by_node

    def get_grouped_attribute_values(self) -> dict[str, dict[str, AttributeFromDB]] | None:
        attributes_by_node: dict[str, dict[str, AttributeFromDB]] = {}

        for result in self.results:
            node_uuid = result.get_as_type(label="node_uuid", return_type=str)
            node_attributes = attributes_by_node.setdefault(node_uuid, {})
            seen: set[str] = set()
            attributes: list[dict[str, Any]] = result.get_as_list_of_type(label="attributes", return_type=dict)
            for attribute in attributes:
                name = attribute["name"]
                if not isinstance(name, str) or name in seen:
                    return None
                seen.add(name)
                if attribute["deleted"]:
                    continue
                node_attributes[name] = AttributeFromDB(
                    name=name,
                    attr_labels=attribute["attr_labels"],
                    attr_id=attribute["attr_id"],
                    attr_uuid=attribute["attr_uuid"],
                    attr_value_id=attribute["attr_value_id"],
                    attr_value_uuid=attribute["attr_value_uuid"],
                    value=attribute["value"],
                    content=attribute["content"],
                    branch=self.branch.name,
                    is_default=attribute["is_default"],
                    is_from_profile=attribute["is_from_profile"],
                    flag_properties=attribute["flag_properties"],
                )

        return attributes_by_node

    def get_result_by_id_and_name(self, node_id: str, attr_name: str) -> tuple[AttributeFromDB, QueryResult]:
        for result in self.get_results_group_by(("n", "uuid"), ("a", "name")):
            if result.get_node("n").get("uuid") == node_id and result.get_node("a").get("name") == attr_name:
                return self._extract_attribute_data(result=result), result

        raise IndexError(f"Unable to find the result with ID: {node_id} and NAME: {attr_name}")

    def _extract_attribute_data(self, result: QueryResult) -> AttributeFromDB:
        attr = result.get_node("a")
        attr_value = result.get_node("av")
        is_from_profile = result.get_as_type(label="is_from_profile", return_type=bool)

        data = AttributeFromDB(
            name=attr.get("name"),
            attr_labels=list(attr.labels),
            attr_id=attr.element_id,
            attr_uuid=attr.get("uuid"),
            attr_value_id=attr_value.element_id,
            attr_value_uuid=attr_value.get("uuid"),
            value=attr_value.get("value"),
            is_default=attr_value.get("is_default"),
            is_from_profile=is_from_profile,
            content=attr_value._properties,
            branch=self.branch.name,
            flag_properties={
                "is_protected": result.get_node("isp").get("value"),
            },
        )

        if self.include_metadata & MetadataOptions.CREATED_AT:
            created_at_str = result.get_as_str("created_at")
            data.created_at = Timestamp(created_at_str) if created_at_str else None
        if self.include_metadata & MetadataOptions.CREATED_BY:
            data.created_by = result.get_as_str("created_by")
        if self.include_metadata & MetadataOptions.UPDATED_AT:
            updated_at_str = result.get_as_str("updated_at")
            data.updated_at = Timestamp(updated_at_str) if updated_at_str else None
        if self.include_metadata & MetadataOptions.UPDATED_BY:
            data.updated_by = result.get_as_str("updated_by")

        if self._include_source and result.get("source"):
            data.node_properties["source"] = AttributeNodePropertyFromDB(
                uuid=result.get_node("source").get("uuid"), labels=list(result.get_node("source").labels)
            )

        if self._include_owner and result.get("owner"):
            data.node_properties["owner"] = AttributeNodePropertyFromDB(
                uuid=result.get_node("owner").get("uuid"), labels=list(result.get_node("owner").labels)
            )

        if self._include_tracking_pool and (
            self.tracking_pool_attribute_names is None or data.name in self.tracking_pool_attribute_names
        ):
            data.tracking_pool_loaded = True
            data.tracking_pool = None
            if tracking_pool_uuid := result.get_as_optional_type("tracking_pool_uuid", return_type=str):
                is_provided = result.get_as_type("tracking_pool_is_provided", return_type=bool)
                data.tracking_pool = TrackingPool(
                    pool_id=tracking_pool_uuid,
                    provenance=PoolRecordProvenance.PROVIDED if is_provided else PoolRecordProvenance.ALLOCATED,
                )

        return data


class GroupedPeerNodes:
    def __init__(self) -> None:
        # {node_id: [rel_name, ...]}
        self._rel_names_by_node_id: dict[str, set[str]] = defaultdict(set)
        # {(node_id, rel_name): {RelationshipDirection: {peer_id, ...}}}
        self._rel_directions_map: dict[tuple[str, str], dict[RelationshipDirection, set[str]]] = defaultdict(dict)
        # {(node_id, rel_name, direction, peer_Id): {MetadataOptions: value}}
        self._metadata_map: dict[
            tuple[str, str, RelationshipDirection, str], dict[MetadataOptions, Timestamp | str | bool | None]
        ] = {}
        self._peer_kind_map: dict[str, str] = {}

    def add_peer(
        self,
        node_id: str,
        rel_name: str,
        peer_id: str,
        direction: RelationshipDirection,
        peer_kind: str,
        created_at: Timestamp | None = None,
        created_by: str | None = None,
        updated_at: Timestamp | None = None,
        updated_by: str | None = None,
        source_id: str | None = None,
        is_protected: bool | None = None,
    ) -> None:
        self._rel_names_by_node_id[node_id].add(rel_name)
        if direction not in self._rel_directions_map[node_id, rel_name]:
            self._rel_directions_map[node_id, rel_name][direction] = set()
        self._rel_directions_map[node_id, rel_name][direction].add(peer_id)
        self._peer_kind_map[peer_id] = peer_kind
        key = (node_id, rel_name, direction, peer_id)
        provided = (created_at, created_by, updated_at, updated_by, source_id, is_protected)
        if any(v is not None for v in provided):
            self._metadata_map[key] = {}
        if created_at is not None:
            self._metadata_map[key][MetadataOptions.CREATED_AT] = created_at
        if created_by is not None:
            self._metadata_map[key][MetadataOptions.CREATED_BY] = created_by
        if updated_at is not None:
            self._metadata_map[key][MetadataOptions.UPDATED_AT] = updated_at
        if updated_by is not None:
            self._metadata_map[key][MetadataOptions.UPDATED_BY] = updated_by
        if source_id is not None:
            self._metadata_map[key][MetadataOptions.SOURCE] = source_id
        if is_protected is not None:
            self._metadata_map[key][MetadataOptions.IS_PROTECTED] = is_protected

    def get_peer_ids(self, node_id: str, rel_name: str, direction: RelationshipDirection) -> set[str]:
        if (node_id, rel_name) not in self._rel_directions_map:
            return set()
        return self._rel_directions_map[node_id, rel_name].get(direction, set())

    def get_all_peers(self) -> set[str]:
        all_peers_set = set()
        for peer_direction_map in self._rel_directions_map.values():
            for peer_ids in peer_direction_map.values():
                all_peers_set.update(peer_ids)
        return all_peers_set

    def has_node(self, node_id: str) -> bool:
        return node_id in self._rel_names_by_node_id

    def get_metadata_map(
        self, node_id: str, rel_name: str, direction: RelationshipDirection, peer_id: str
    ) -> dict[MetadataOptions, Timestamp | str | bool | None]:
        return self._metadata_map.get((node_id, rel_name, direction, peer_id), {})

    def get_peer_kind(self, peer_id: str) -> str:
        return self._peer_kind_map[peer_id]


class NodeListGetRelationshipsQuery(Query):
    name: str = "node_list_get_relationship"
    type: QueryType = QueryType.READ

    def __init__(
        self,
        ids: list[str],
        outbound_identifiers: list[str] | None = None,
        inbound_identifiers: list[str] | None = None,
        bidirectional_identifiers: list[str] | None = None,
        include_metadata: MetadataOptions = MetadataOptions.NONE,
        **kwargs: Any,
    ) -> None:
        self.ids = ids
        self.outbound_identifiers = outbound_identifiers
        self.inbound_identifiers = inbound_identifiers
        self.bidirectional_identifiers = bidirectional_identifiers
        self.include_metadata = include_metadata
        super().__init__(**kwargs)

    def _add_created_metadata_to_query(self) -> None:
        if not (self.include_metadata & (MetadataOptions.CREATED_AT | MetadataOptions.CREATED_BY)):
            return
        if self.branch.is_default or self.branch.is_global:
            last_created_query = """
WITH *, rel.created_at AS created_at, rel.created_by AS created_by
            """
        else:
            last_created_query = """
WITH *, CASE
    WHEN r1.from < r2.from THEN [r1.from, r1.from_user_id]
    ELSE [r2.from, r2.from_user_id]
END AS created_details
WITH *, created_details[0] AS created_at, created_details[1] AS created_by
            """
        self.add_to_query(last_created_query)
        self.return_labels.extend(["created_at", "created_by"])

    def _add_updated_metadata_to_query(self, branch_filter_str: str) -> None:
        if not (self.include_metadata & (MetadataOptions.UPDATED_AT | MetadataOptions.UPDATED_BY)):
            return
        if self.branch.is_default or self.branch.is_global:
            last_updated_query = """
WITH *, rel.updated_at AS updated_at, rel.updated_by AS updated_by
            """
        else:
            if self.branch_agnostic:
                time_details = """
    WITH [r.from, r.from_user_id] AS from_details, [r.to, r.to_user_id] AS to_details
                """
            else:
                time_details = """
    WITH CASE
        WHEN r.branch IN $branch0 AND r.from < $time0 THEN [r.from, r.from_user_id]
        WHEN r.branch IN $branch1 AND r.from < $time1 THEN [r.from, r.from_user_id]
        ELSE [NULL, NULL]
    END AS from_details,
    CASE
        WHEN r.branch IN $branch0 AND r.to < $time0 THEN [r.to, r.to_user_id]
        WHEN r.branch IN $branch1 AND r.to < $time1 THEN [r.to, r.to_user_id]
        ELSE [NULL, NULL]
    END AS to_details
                """
            last_updated_query = """
CALL (rel) {
    // don't use IS_RELATED edges to handle the case when at least one of the
    // peers is a migrated-kind node
    MATCH (rel)-[r:!IS_RELATED]->(property)
    WHERE %(branch_filter)s
    %(time_details)s
    WITH collect(from_details) AS from_details_list, collect(to_details) AS to_details_list
    WITH from_details_list + to_details_list AS details_list
    UNWIND details_list AS one_details
    WITH one_details[0] AS updated_at, one_details[1] AS updated_by
    WHERE updated_at IS NOT NULL
    WITH updated_at, updated_by
    ORDER BY updated_at DESC
    LIMIT 1
    RETURN updated_at, updated_by
}
            """ % {"branch_filter": branch_filter_str, "time_details": time_details}
        self.add_to_query(last_updated_query)
        self.return_labels.extend(["updated_at", "updated_by"])

    def _add_is_protected_query(self, branch_filter: str) -> None:
        if not (self.include_metadata & MetadataOptions.IS_PROTECTED):
            return
        query = """
CALL (rel) {
    MATCH (rel)-[r:IS_PROTECTED]->(is_protected)
    WHERE %(branch_filter)s
    RETURN is_protected.value AS is_protected_value
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
}
        """ % {"branch_filter": branch_filter}
        self.add_to_query(query)
        self.return_labels.append("is_protected_value")

    def _add_node_property_query(self, node_prop: str, branch_filter: str) -> None:
        query = """
CALL (rel) {
    OPTIONAL MATCH (rel)-[r:HAS_%(node_prop_type)s]->(prop_node:Node)
    WHERE %(branch_filter)s
    WITH r, prop_node
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
    RETURN CASE
        WHEN r.status = "active" THEN prop_node.uuid
        ELSE NULL
    END AS %(node_prop)s_uuid
}
        """ % {
            "node_prop": node_prop,
            "node_prop_type": node_prop.upper(),
            "branch_filter": branch_filter,
        }
        self.add_to_query(query)
        self.return_labels.append(f"{node_prop}_uuid")

    def _add_has_source_query(self, branch_filter: str) -> None:
        if not (self.include_metadata & MetadataOptions.SOURCE):
            return
        self._add_node_property_query(node_prop="source", branch_filter=branch_filter)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.params["ids"] = self.ids
        self.params["outbound_identifiers"] = self.outbound_identifiers
        self.params["inbound_identifiers"] = self.inbound_identifiers
        self.params["bidirectional_identifiers"] = self.bidirectional_identifiers

        rels_filter, rels_params = self.branch.get_query_filter_path(at=self.at, branch_agnostic=self.branch_agnostic)
        self.params.update(rels_params)

        query = """
        MATCH (n:Node) WHERE n.uuid IN $ids
        // The second sort key makes Neo4j read every edge: LIMIT on an ordered index read can fail on Neo4j Enterprise
        CALL (n) {
            MATCH (n)<-[:IS_RELATED]-(rel:Relationship)<-[:IS_RELATED]-(peer)
            WHERE ($inbound_identifiers IS NULL OR rel.name in $inbound_identifiers)
            AND n.uuid <> peer.uuid
            WITH DISTINCT n, rel, peer
            CALL (n, rel, peer) {
                MATCH (n)<-[r:IS_RELATED]-(rel)
                WHERE (%(filters)s)
                WITH n, rel, peer, r
                ORDER BY r.from DESC, r.status ASC
                LIMIT 1
                WITH n, rel, peer, r AS r1
                WHERE r1.status = "active"
                MATCH (rel)<-[r:IS_RELATED]-(peer)
                WHERE (%(filters)s)
                WITH r1, r
                ORDER BY r.from DESC, r.status ASC
                LIMIT 1
                WITH r1, r AS r2
                WHERE r2.status = "active"
                RETURN r1, r2
            }
            RETURN n.uuid AS n_uuid, rel, peer.uuid AS peer_uuid, peer.kind AS peer_kind, "inbound" as direction, r1, r2
            UNION
            WITH n
            MATCH (n)-[:IS_RELATED]->(rel:Relationship)-[:IS_RELATED]->(peer)
            WHERE ($outbound_identifiers IS NULL OR rel.name in $outbound_identifiers)
            AND n.uuid <> peer.uuid
            WITH DISTINCT n, rel, peer
            CALL (n, rel, peer) {
                MATCH (n)-[r:IS_RELATED]->(rel)
                WHERE (%(filters)s)
                WITH n, rel, peer, r
                ORDER BY r.from DESC, r.status ASC
                LIMIT 1
                WITH n, rel, peer, r AS r1
                WHERE r1.status = "active"
                MATCH (rel)-[r:IS_RELATED]->(peer)
                WHERE (%(filters)s)
                WITH r1, r
                ORDER BY r.from DESC, r.status ASC
                LIMIT 1
                WITH r1, r AS r2
                WHERE r2.status = "active"
                RETURN r1, r2
            }
            RETURN n.uuid AS n_uuid, rel, peer.uuid AS peer_uuid, peer.kind AS peer_kind, "outbound" as direction, r1, r2
            UNION
            WITH n
            MATCH (n)-[:IS_RELATED]->(rel:Relationship)<-[:IS_RELATED]-(peer)
            WHERE ($bidirectional_identifiers IS NULL OR rel.name in $bidirectional_identifiers)
            AND n.uuid <> peer.uuid
            WITH DISTINCT n, rel, peer
            CALL (n, rel, peer) {
                MATCH (n)-[r:IS_RELATED]->(rel)
                WHERE (%(filters)s)
                WITH n, rel, peer, r
                ORDER BY r.from DESC, r.status ASC
                LIMIT 1
                WITH n, rel, peer, r AS r1
                WHERE r1.status = "active"
                MATCH (rel)<-[r:IS_RELATED]-(peer)
                WHERE (%(filters)s)
                WITH r1, r
                ORDER BY r.from DESC, r.status ASC
                LIMIT 1
                WITH r1, r AS r2
                WHERE r2.status = "active"
                RETURN r1, r2
            }
            RETURN n.uuid AS n_uuid, rel, peer.uuid AS peer_uuid, peer.kind AS peer_kind, "bidirectional" as direction, r1, r2
        }
        """ % {"filters": rels_filter}
        self.add_to_query(query)

        self.order_by = ["n_uuid", "rel_name", "peer_uuid", "direction"]
        self.return_labels = ["n_uuid", "peer_uuid", "peer_kind", "direction"]

        self._add_created_metadata_to_query()
        self._add_updated_metadata_to_query(branch_filter_str=rels_filter)
        self._add_is_protected_query(branch_filter=rels_filter)
        self._add_has_source_query(branch_filter=rels_filter)
        return_labels_str = ", ".join(sorted(self.return_labels))
        self.add_to_query(f"WITH DISTINCT {return_labels_str}, rel.name AS rel_name")
        self.return_labels.append("rel_name")

    def get_peers_group_by_node(self) -> GroupedPeerNodes:
        gpn = GroupedPeerNodes()
        for result in self.get_results():
            node_id = result.get_as_type("n_uuid", return_type=str)
            rel_name = result.get_as_type("rel_name", return_type=str)
            peer_id = result.get_as_type("peer_uuid", return_type=str)
            peer_kind = result.get_as_type("peer_kind", return_type=str)
            direction = str(result.get("direction"))

            created_at = None
            if self.include_metadata & MetadataOptions.CREATED_AT:
                created_at_str = result.get_as_optional_type("created_at", return_type=str)
                created_at = Timestamp(created_at_str) if created_at_str else None

            created_by_str = None
            if self.include_metadata & MetadataOptions.CREATED_BY:
                created_by_str = result.get_as_optional_type("created_by", return_type=str)

            updated_at = None
            if self.include_metadata & MetadataOptions.UPDATED_AT:
                updated_at_str = result.get_as_optional_type("updated_at", return_type=str)
                updated_at = Timestamp(updated_at_str) if updated_at_str else None

            updated_by_str = None
            if self.include_metadata & MetadataOptions.UPDATED_BY:
                updated_by_str = result.get_as_optional_type("updated_by", return_type=str)

            is_protected: bool | None = None
            if self.include_metadata & MetadataOptions.IS_PROTECTED:
                is_protected = result.get_as_type("is_protected_value", return_type=bool)

            source_id: str | None = None
            if self.include_metadata & MetadataOptions.SOURCE:
                source_id = result.get_as_optional_type("source_uuid", return_type=str)

            direction_enum = {
                "inbound": RelationshipDirection.INBOUND,
                "outbound": RelationshipDirection.OUTBOUND,
                "bidirectional": RelationshipDirection.BIDIR,
            }.get(direction)
            gpn.add_peer(
                node_id=node_id,
                rel_name=rel_name,
                peer_id=peer_id,
                direction=direction_enum,
                peer_kind=peer_kind,
                created_at=created_at,
                created_by=created_by_str,
                updated_at=updated_at,
                updated_by=updated_by_str,
                source_id=source_id,
                is_protected=is_protected,
            )

        return gpn


class NodeGetKindQuery(Query):
    name = "node_get_kind_query"
    type = QueryType.READ

    def __init__(self, ids: list[str], **kwargs: Any) -> None:
        self.ids = ids
        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.params["ids"] = self.ids
        query = """
MATCH (n:Node)-[r:IS_PART_OF {status: "active"}]->(:Root)
WHERE n.uuid IN $ids
        """
        # only add the branch filter logic if a branch is included in the query parameters
        if branch := getattr(self, "branch", None):
            branch = await registry.get_branch(db=db, branch=branch)
            branch_filter, branch_params = branch.get_query_filter_path(at=self.at)
            self.params.update(branch_params)
            query += f"AND {branch_filter}"
        query += """
WITH n.uuid AS node_id, n.kind AS node_kind
ORDER BY r.from DESC
WITH node_id, head(collect(node_kind)) AS node_kind
        """
        self.add_to_query(query)
        self.return_labels = ["node_id", "node_kind"]

    async def get_node_kind_map(self) -> dict[str, str]:
        node_kind_map: dict[str, str] = {}
        for result in self.get_results():
            node_kind_map[str(result.get("node_id"))] = str(result.get("node_kind"))
        return node_kind_map


@dataclass(frozen=True)
class NodeStoredLabels:
    """The labels stored on a node, read from the graph without instantiating the node."""

    kind: str
    """The kind of the node vertex active on the branch."""

    display_label: str | None
    """The stored display label, or None when it is empty, absent or not requested."""

    hfid: list[str] | None
    """The stored human-friendly ID, or None when it is empty, absent or not requested."""


class NodeListGetStoredLabelsQuery(Query):
    """Read the labels stored on a list of nodes without instantiating the nodes.

    The stored ``display_label`` and ``human_friendly_id`` attributes are what ``Node`` returns
    for its labels when they are populated, so this is the cheap way to label many nodes at once.
    Only the requested label attributes are read. A node that is not active on the branch is absent
    from the result; an active node is present even when none of its labels is stored.
    """

    name = "node_list_get_stored_labels"
    type = QueryType.READ

    def __init__(self, ids: list[str], label_names: list[str], **kwargs: Any) -> None:
        self.ids = ids
        self.label_names = label_names
        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        branch_filter, branch_params = self.branch.get_query_filter_path(
            at=self.at, branch_agnostic=self.branch_agnostic
        )
        self.params.update(branch_params)
        self.params["ids"] = self.ids
        self.params["label_names"] = self.label_names

        query = """
        MATCH (n:Node)
        WHERE n.uuid IN $ids
        // --------------------------
        // Keep the node vertex that is active on the branch: a deleted node has no active
        // IS_PART_OF edge and a kind migration leaves several vertices with the same uuid
        // --------------------------
        CALL (n) {
            MATCH (n)-[r:IS_PART_OF]->(:Root)
            WHERE %(branch_filter)s
            RETURN r AS root_edge
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH n
        WHERE root_edge.status = "active"
        // --------------------------
        // Collect the value of each requested label attribute active on the branch, one row per node
        // --------------------------
        CALL (n) {
            UNWIND $label_names AS attr_name
            // resolve each requested name to a single attribute, even if several claim to be active
            CALL (n, attr_name) {
                MATCH (n)-[r:HAS_ATTRIBUTE]->(attr:Attribute {name: attr_name})
                WHERE %(branch_filter)s
                RETURN attr, r AS attr_edge
                ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
                LIMIT 1
            }
            WITH attr
            WHERE attr_edge.status = "active"
            CALL (attr) {
                MATCH (attr)-[r:HAS_VALUE]->(av:AttributeValue)
                WHERE %(branch_filter)s
                RETURN r AS value_edge, av
                ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
                LIMIT 1
            }
            WITH attr, av
            WHERE value_edge.status = "active"
            RETURN collect([attr.name, av.value]) AS stored_values
        }
        """ % {"branch_filter": branch_filter}

        self.add_to_query(query)
        self.return_labels = ["n.uuid AS node_id", "n.kind AS node_kind", "stored_values"]

    def get_stored_labels(self) -> dict[str, NodeStoredLabels]:
        """Return the labels stored on every node active on the branch, keyed by node id.

        An empty stored value, including the ``NULL_VALUE`` sentinel an unset label stores, reads as
        None on purpose: whether it should read as empty or be computed from the node's fields
        depends on the node's schema, which ``Node`` knows and this query does not.
        """
        stored_labels: dict[str, NodeStoredLabels] = {}
        for result in self.get_results():
            stored_values: list[list[Any]] = result.get_as_type(label="stored_values", return_type=list)
            values = {str(name): value for name, value in stored_values}
            stored_labels[result.get_as_type(label="node_id", return_type=str)] = NodeStoredLabels(
                kind=result.get_as_type(label="node_kind", return_type=str),
                display_label=_stored_display_label(values.get(DISPLAY_LABEL_ATTRIBUTE_NAME)),
                hfid=_stored_hfid(values.get(HFID_ATTRIBUTE_NAME)),
            )
        return stored_labels


def _stored_display_label(raw: Any) -> str | None:
    if not raw or raw == NULL_VALUE:
        return None
    return str(raw)


def _stored_hfid(raw: Any) -> list[str] | None:
    """Parse a stored HFID, a JSON-encoded list, keeping its non-null items as ``Node.get_hfid`` does."""
    if not isinstance(raw, str) or raw == NULL_VALUE:
        return None
    try:
        parsed = ujson.loads(raw)
    except ujson.JSONDecodeError:
        return None
    if not isinstance(parsed, list) or not parsed:
        return None
    return [item for item in parsed if item is not None]


class NodeListGetInfoQuery(Query):
    name = "node_list_get_info"
    type = QueryType.READ

    def __init__(self, ids: list[str], include_metadata: MetadataOptions = MetadataOptions.NONE, **kwargs: Any) -> None:
        self.ids = ids
        self.include_metadata = include_metadata
        super().__init__(**kwargs)

    def _needs_user_timestamp_metadata(self) -> bool:
        return bool(self.include_metadata & MetadataOptions.USER_TIMESTAMPS)

    def _add_created_metadata_to_query(self, branch_filter_str: str) -> None:
        if self.branch.is_default or self.branch.is_global:
            created_metadata_query = """
WITH *, n.created_at AS created_at, n.created_by AS created_by
            """
        else:
            created_metadata_query = """
CALL (n) {
    MATCH (:Node {uuid: n.uuid})-[r:IS_PART_OF {status: "active"}]->(:Root)
    WHERE %(branch_filter)s
    RETURN r.from AS created_at, r.from_user_id AS created_by
    ORDER BY r.from ASC
    LIMIT 1
}
            """ % {"branch_filter": branch_filter_str}
        self.add_to_query(created_metadata_query)
        self.return_labels.extend(["created_at", "created_by"])

    def _add_updated_metadata_to_query(self, branch_filter_str: str) -> None:
        if self.branch.is_default or self.branch.is_global:
            last_update_query = """
WITH *, n.updated_at AS updated_at, n.updated_by AS updated_by
            """
        else:
            if self.branch_agnostic:
                time_details = """
    WITH [r.from, r.from_user_id] AS from_details, [r.to, r.to_user_id] AS to_details
                """
            else:
                time_details = """
    WITH CASE
        WHEN r.branch IN $branch0 AND r.from < $time0 THEN [r.from, r.from_user_id]
        WHEN r.branch IN $branch1 AND r.from < $time1 THEN [r.from, r.from_user_id]
        ELSE [NULL, NULL]
    END AS from_details,
    CASE
        WHEN r.branch IN $branch0 AND r.to < $time0 THEN [r.to, r.to_user_id]
        WHEN r.branch IN $branch1 AND r.to < $time1 THEN [r.to, r.to_user_id]
        ELSE [NULL, NULL]
    END AS to_details
                """
            last_update_query = """
MATCH (n)-[r:HAS_ATTRIBUTE|IS_RELATED]-(field:Attribute|Relationship)
WHERE %(branch_filter)s
WITH DISTINCT n, r_is_part_of, field
CALL (field) {
    MATCH (field)-[r]-(property)
    WHERE %(edge_filter)s
    %(time_details)s
    WITH collect(from_details) AS from_details_list, collect(to_details) AS to_details_list
    WITH from_details_list + to_details_list AS details_list
    UNWIND details_list AS one_details
    WITH one_details[0] AS updated_at, one_details[1] AS updated_by
    WHERE updated_at IS NOT NULL
    WITH updated_at, updated_by
    ORDER BY updated_at DESC
    LIMIT 1
    RETURN updated_at, updated_by
}
WITH n, r_is_part_of, updated_at, updated_by
// updated_by ordering preferences non "__system__" users
ORDER BY elementId(n), updated_at DESC, updated_by DESC
WITH n, r_is_part_of, head(collect(updated_at)) AS updated_at, head(collect(updated_by)) AS updated_by
            """ % {
                "branch_filter": branch_filter_str,
                "edge_filter": _updated_edges_filter(
                    branch_filter=branch_filter_str, branch_agnostic=self.branch_agnostic
                ),
                "time_details": time_details,
            }
        self.add_to_query(last_update_query)
        self.return_labels.extend(["updated_at", "updated_by"])

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        branch_filter, branch_params = self.branch.get_query_filter_path(
            at=self.at, branch_agnostic=self.branch_agnostic
        )
        self.params.update(branch_params)
        self.params["ids"] = self.ids
        self.order_by = ["n.uuid"]

        query = """
        MATCH p = (root:Root)<-[:IS_PART_OF]-(n:Node)
        WHERE n.uuid IN $ids
        CALL (root, n) {
            MATCH (root:Root)<-[r:IS_PART_OF]-(n:Node)
            WHERE %(branch_filter)s
            RETURN r AS r_is_part_of
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH n, r_is_part_of
        WHERE r_is_part_of.status = "active"
        """ % {"branch_filter": branch_filter}
        self.add_to_query(query)
        self.return_labels = [
            "labels(n) AS node_labels",
            "r_is_part_of.branch AS branch",
            "elementId(n) AS node_database_id",
            "n.uuid AS node_uuid",
        ]

        if self._needs_user_timestamp_metadata():
            self._add_updated_metadata_to_query(branch_filter_str=branch_filter)
            self._add_created_metadata_to_query(branch_filter_str=branch_filter)

    async def get_nodes(self, db: InfrahubDatabase, duplicate: bool = False) -> AsyncIterator[NodeToProcess]:
        """Return all the node objects as NodeToProcess."""
        for result in self.get_results():
            raw_labels: list[str] = result.get_as_type(label="node_labels", return_type=list)
            labels = [str(lbl) for lbl in raw_labels]
            schema = find_node_schema(db=db, branch=self.branch, labels=labels, duplicate=duplicate)
            node_branch = self.branch
            if self.branch_agnostic:
                node_branch = result.get_as_type(label="branch", return_type=str)

            created_at = None
            created_by = None
            if self.include_metadata & (MetadataOptions.CREATED_AT | MetadataOptions.UPDATED_AT):
                raw_created_at = result.get_as_str(label="created_at")
                created_at = Timestamp(raw_created_at) if raw_created_at else None
            if self.include_metadata & (MetadataOptions.CREATED_BY | MetadataOptions.UPDATED_BY):
                created_by = result.get_as_str(label="created_by")
            updated_at = None
            updated_by = None
            if self.include_metadata & MetadataOptions.UPDATED_AT:
                raw_updated_at = result.get_as_str(label="updated_at")
                updated_at = Timestamp(raw_updated_at) if raw_updated_at else None
            if self.include_metadata & MetadataOptions.UPDATED_BY:
                updated_by = result.get_as_str(label="updated_by")

            yield NodeToProcess(
                schema=schema,
                node_id=result.get_as_type(label="node_database_id", return_type=str),
                node_uuid=result.get_as_type(label="node_uuid", return_type=str),
                branch=node_branch,
                labels=labels,
                created_at=created_at,
                created_by=created_by,
                updated_at=updated_at or created_at,
                updated_by=updated_by or created_by,
            )


class NodeGetByHFIDQuery(Query):
    """Query to lookup nodes by their HFID.

    This query uses the stored `human_friendly_id` attribute on nodes.
    """

    name = "node_get_by_hfid"
    type = QueryType.READ

    def __init__(self, node_kind: str, hfids: list[list[str]], **kwargs: Any) -> None:
        self.node_kind = node_kind
        self.hfids = hfids
        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        branch_filter, branch_params = self.branch.get_query_filter_path(
            at=self.at, branch_agnostic=self.branch_agnostic
        )
        self.params.update(branch_params)

        # The list is stored as a string in the database
        self.params["hfid_values"] = [ujson.dumps(hfid) for hfid in self.hfids]

        query = """
        // --------------------------
        // Start from the indexed HFID value to ensure the query planner
        // uses the AttributeValueIndexed index. HFIDs larger than
        // MAX_STRING_LENGTH are not indexed and thus not searchable.
        // --------------------------
        MATCH (av:AttributeValueIndexed)
        WHERE av.value IN $hfid_values
        MATCH (av)<-[:HAS_VALUE]-(attr:Attribute {name: "human_friendly_id"})<-[:HAS_ATTRIBUTE]-(n:%(node_kind)s)
        WITH DISTINCT n, attr, av
        // --------------------------
        // Filter IS_PART_OF edges to ensure node is active
        // --------------------------
        CALL (n) {
            MATCH (n)-[r:IS_PART_OF]->(:Root)
            WHERE %(branch_filter)s
            RETURN r
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH n, attr, av
        WHERE r.status = "active"
        // --------------------------
        // Filter HAS_ATTRIBUTE edges to confirm the attribute
        // is actively linked to the node on the correct branch
        // --------------------------
        CALL (n, attr) {
            MATCH (attr)<-[r:HAS_ATTRIBUTE]-(n)
            WHERE %(branch_filter)s
            RETURN r
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH n, attr, av
        WHERE r.status = "active"
        """
        if ranks_latest_value(branch=self.branch, branch_agnostic=self.branch_agnostic):
            query += """
        // --------------------------
        // Keep the HFID only if it is the latest value of the attribute:
        // on a branch, the default branch's edge to a replaced value stays open
        // --------------------------
        CALL (attr) {
            MATCH (attr)-[r:HAS_VALUE]->(latest_av:AttributeValue)
            WHERE %(branch_filter)s
            RETURN r, latest_av
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH n, av, r, latest_av
        WHERE r.status = "active" AND latest_av.value = av.value
        """
        else:
            query += """
        // --------------------------
        // Filter HAS_VALUE edges to resolve the active value
        // on the correct branch at the requested point in time
        // --------------------------
        CALL (av, attr) {
            MATCH (av)<-[r:HAS_VALUE]-(attr)
            WHERE %(branch_filter)s
            RETURN r
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH n, av, r
        WHERE r.status = "active"
        """
        query %= {
            "branch_filter": branch_filter,
            "node_kind": self.node_kind,
        }

        self.add_to_query(query)
        self.return_labels = ["DISTINCT n.uuid AS node_uuid", "av.value AS hfid"]

    def get_node_uuids(self) -> list[str]:
        """Get the list of node UUIDs from the query results."""
        return [result.get_as_type(label="node_uuid", return_type=str) for result in self.get_results()]

    def get_node_uuids_by_hfid(self) -> dict[tuple[str, ...], list[str]]:
        """Get the node UUIDs that each HFID of the query results matches."""
        uuids: dict[tuple[str, ...], list[str]] = defaultdict(list)
        for result in self.get_results():
            hfid = tuple(ujson.loads(result.get_as_type(label="hfid", return_type=str)))
            uuids[hfid].append(result.get_as_type(label="node_uuid", return_type=str))
        return dict(uuids)


class NodeGetListQuery(Query):
    """List the nodes of a kind.

    The text of the query depends on the runtime of the database object that initializes it, so execute it with the
    same object.
    """

    name = "node_get_list"
    type = QueryType.READ

    def __init__(
        self,
        schema: MainSchemaTypes,
        filters: dict | None = None,
        partial_match: bool = False,
        order: OrderModel | None = None,
        index_start: IndexStart | None = None,
        **kwargs: Any,
    ) -> None:
        """Prepare the list query of a kind.

        Args:
            schema: The kind to list.
            filters: The filters of the read.
            partial_match: Match attribute values as substrings.
            order: The order of the result.
            index_start: The filter to enter the query from. Without one the query reads every node of the kind.
            **kwargs: Passed to the base query.

        Raises:
            ValueError: When an index start comes with a filter on node ids, on owners or on sources.

        """
        self.schema = schema
        self.filters = filters
        self.partial_match = partial_match
        if index_start and filters and ("id" in filters or "ids" in filters):
            raise ValueError("A list query filtered on node ids cannot start from an index")
        if index_start and has_ownership_filter(filters=filters):
            raise ValueError("A list query filtered on owners or on sources cannot start from an index")
        self.index_start = index_start
        self._variables_to_track = ["n", "rb"]
        self._validate_filters()

        # Force disabling order when `limit` is 1 as it simplifies the query a lot.
        if "limit" in kwargs and kwargs["limit"] == 1:
            order = OrderModel(disable=True) if order is None else order.model_copy(update={"disable": True})

        self.requested_order = order

        super().__init__(**kwargs)

    @property
    def has_filters(self) -> bool:
        if not self.filters or self.has_filter_by_id:
            return False
        return True

    @property
    def has_filter_by_id(self) -> bool:
        if self.filters and "id" in self.filters:
            return True
        return False

    def _get_parsed_schema_order_by(self) -> list[ParsedOrderByEntry]:
        if self.requested_order and self.requested_order.by:
            return [
                parse_order_by_path(field=entry.field, direction=entry.direction, node_schema=self.schema)
                for entry in self.requested_order.by
            ]
        query_time_order_overrides_schema = bool(self.requested_order)
        if query_time_order_overrides_schema:
            return []
        if not self.schema.order_by:
            return []
        return [parse_order_by_entry(entry=entry, node_schema=self.schema) for entry in self.schema.order_by]

    @property
    def _has_metadata_filters(self) -> bool:
        """Check if any metadata filters are requested."""
        if not self.filters:
            return False
        return any(key.startswith(NODE_METADATA_PREFIX) for key in self.filters)

    def _validate_filters(self) -> None:
        if not self.filters:
            return
        filter_errors = []
        for filter_str in self.filters:
            if filter_str in OWNERSHIP_FILTERS:
                continue
            split_filter = filter_str.split("__")
            if len(split_filter) > 2 and split_filter[-1] == "isnull":
                filter_errors.append(
                    f"{filter_str} is not allowed: 'isnull' is not supported for attributes of relationships"
                )
        if filter_errors:
            raise RuntimeError(*filter_errors)

    def _track_variable(self, variable: str) -> None:
        if variable not in self._variables_to_track:
            self._variables_to_track.append(variable)

    def _untrack_variable(self, variable: str) -> None:
        with contextlib.suppress(ValueError):
            self._variables_to_track.remove(variable)

    def _get_tracked_variables(self) -> list[str]:
        return self._variables_to_track

    def _add_created_metadata_subquery(self, branch_filter: str) -> None:
        """Add subquery to extract both created_at and created_by metadata.

        Returns both values since they come from the same source (node properties or IS_PART_OF relationship).
        This subquery can be used for both filtering and ordering.
        """
        tracked_vars = ", ".join(self._get_tracked_variables())

        if self.branch.is_default or self.branch.is_global:
            created_query = f"WITH {tracked_vars}, n.created_at AS created_at, n.created_by AS created_by"
        else:
            created_query = """
CALL (n) {
    MATCH (:Node {uuid: n.uuid})-[r:IS_PART_OF {status: "active"}]->(:Root)
    WHERE %(branch_filter)s
    RETURN r.from AS created_at, r.from_user_id AS created_by
    ORDER BY r.from ASC
    LIMIT 1
}
WITH %(tracked_vars)s, created_at, created_by
            """ % {"branch_filter": branch_filter, "tracked_vars": tracked_vars}

        self.add_to_query(created_query)
        self._track_variable("created_at")
        self._track_variable("created_by")

    def _add_updated_metadata_subquery(self, branch_filter: str) -> None:
        """Add subquery to extract both updated_at and updated_by metadata.

        Returns both values since they come from the same source (node properties or attribute/relationship traversal).
        This subquery can be used for both filtering and ordering.
        """
        tracked_vars = ", ".join(self._get_tracked_variables())

        if self.branch.is_default or self.branch.is_global:
            updated_query = f"WITH {tracked_vars}, n.updated_at AS updated_at, n.updated_by AS updated_by"
        else:
            if self.branch_agnostic:
                time_details = """
    WITH [r.from, r.from_user_id] AS from_details, [r.to, r.to_user_id] AS to_details
                """
            else:
                time_details = """
    WITH CASE
        WHEN r.branch IN $branch0 AND r.from < $time0 THEN [r.from, r.from_user_id]
        WHEN r.branch IN $branch1 AND r.from < $time1 THEN [r.from, r.from_user_id]
        ELSE [NULL, NULL]
    END AS from_details,
    CASE
        WHEN r.branch IN $branch0 AND r.to < $time0 THEN [r.to, r.to_user_id]
        WHEN r.branch IN $branch1 AND r.to < $time1 THEN [r.to, r.to_user_id]
        ELSE [NULL, NULL]
    END AS to_details
                """

            updated_query = """
MATCH (n)-[r:HAS_ATTRIBUTE|IS_RELATED]-(field:Attribute|Relationship)
WHERE %(branch_filter)s
WITH DISTINCT %(tracked_vars)s, field
CALL (field) {
    MATCH (field)-[r]-(property)
    WHERE %(edge_filter)s
    %(time_details)s
    WITH collect(from_details) AS from_details_list, collect(to_details) AS to_details_list
    WITH from_details_list + to_details_list AS details_list
    UNWIND details_list AS one_details
    WITH one_details[0] AS updated_at_val, one_details[1] AS updated_by_val
    WHERE updated_at_val IS NOT NULL
    ORDER BY updated_at_val DESC
    LIMIT 1
    RETURN updated_at_val, updated_by_val
}
WITH %(tracked_vars)s, updated_at_val, updated_by_val
ORDER BY elementId(n), updated_at_val DESC
WITH %(tracked_vars)s,
     head(collect(updated_at_val)) AS updated_at,
     head(collect(updated_by_val)) AS updated_by
            """ % {
                "branch_filter": branch_filter,
                "edge_filter": _updated_edges_filter(branch_filter=branch_filter, branch_agnostic=self.branch_agnostic),
                "time_details": time_details,
                "tracked_vars": tracked_vars,
            }

        self.add_to_query(updated_query)
        self._track_variable("updated_at")
        self._track_variable("updated_by")

    def _add_metadata_subqueries(
        self,
        field_requirements: list[FieldAttributeRequirement],
        branch_filter: str,
    ) -> None:
        """Add unified subqueries for metadata filtering and ordering.

        Uses a single subquery per metadata type (created or updated) that returns both
        _at and _by values, since they come from the same source. This is more efficient
        than separate subqueries for filtering and ordering.
        """
        # Configuration for each metadata type: (allowed_fields, at_field, by_field, subquery_method)
        metadata_configs = [
            (METADATA_CREATED_FIELDS, METADATA_CREATED_AT, METADATA_CREATED_BY, self._add_created_metadata_subquery),
            (METADATA_UPDATED_FIELDS, METADATA_UPDATED_AT, METADATA_UPDATED_BY, self._add_updated_metadata_subquery),
        ]

        for allowed_fields, at_field, by_field, add_subquery in metadata_configs:
            requirements = [far for far in field_requirements if far.is_metadata and far.field_name in allowed_fields]
            if not requirements:
                continue

            add_subquery(branch_filter)

            is_first_filter = True
            for far in requirements:
                field = at_field if far.field_name == at_field else by_field

                if far.is_metadata_filter:
                    param_name = f"metadata_filter_{far.field_name}_{far.field_attr_name}_{far.index}"
                    if is_first_filter:
                        self.add_to_query(f"WHERE {field} {far.comparison_operator} ${param_name}")
                        is_first_filter = False
                    else:
                        self.add_to_query(f"AND {field} {far.comparison_operator} ${param_name}")
                    self.params[param_name] = far.field_attr_value

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.order_by = []
        index_start = self.index_start

        self.return_labels = ["n.uuid", "rb.branch", f"{db.get_id_function_name()}(rb) as rb_id"]

        branch_filter, branch_params = self.branch.get_query_filter_path(
            at=self.at, branch_agnostic=self.branch_agnostic
        )
        self.params.update(branch_params)

        node_labels = self.schema.kind
        node_ids_where = ""
        if self.filters and ("id" in self.filters or "ids" in self.filters):
            self.params["node_ids"] = [self.filters["id"]] if self.has_filter_by_id else self.filters["ids"]
            # Of a node vertex's labels only Node carries the uuid index, and the uuid check has to be in the
            # first MATCH for Neo4j to use that index instead of reading every node of the kind.
            node_labels = f"Node:{self.schema.kind}"
            node_ids_where = "n.uuid IN $node_ids"

        if has_owner_filter(filters=self.filters):
            # The owner filter binds `n` before the first MATCH, so the query starts from the owners.
            owner_filter = OwnerFilter(
                branch=self.branch,
                at=self.at,
                schema_branch=db.schema.get_schema_branch(name=self.branch.name),
                kind=self.schema.kind,
            )
            owner_query, owner_params = owner_filter.render(filters=self.filters or {})
            self.add_to_query(owner_query)
            self.params.update(owner_params)

        if self.filters and self.filters.get(SOURCES_IDS_FILTER) is not None:
            # Without an owner filter, the source filter binds `n` before the first MATCH and starts from the sources.
            source_query, source_params = SourceFilter(branch=self.branch, at=self.at).render(
                kind=self.schema.kind,
                source_ids=self.filters[SOURCES_IDS_FILTER],
                bound=has_owner_filter(filters=self.filters),
            )
            self.add_to_query(source_query)
            self.params.update(source_params)

        # The initial subquery is used to filter out deleted nodes because we can have multiple valid results per branch
        #   and we need to filter out the one that have been deleted in the branch.
        # If we are on the default branch, the subquery is not required because only one valid result is expected at a given time
        if index_start:
            self._add_index_start_query(index_start=index_start, branch_filter=branch_filter)
        elif not self.branch.is_default:
            topquery = """
            MATCH (n:%(node_labels)s)
            %(node_ids_where)s
            CALL (n) {
                MATCH (root:Root)<-[r:IS_PART_OF]-(n)
                WHERE %(branch_filter)s
                RETURN r
                ORDER BY r.branch_level DESC, r.from DESC
                LIMIT 1
            }
            WITH n, r as rb
            WHERE rb.status = "active"
            """ % {
                "branch_filter": branch_filter,
                "node_labels": node_labels,
                "node_ids_where": f"WHERE {node_ids_where}" if node_ids_where else "",
            }
            self.add_to_query(topquery)
        else:
            # Without the hint Neo4j can seek the IS_PART_OF index on `from`, which reads the edge of every
            # node in the database before it checks the kind.
            topquery = """
            MATCH (root:Root)<-[r:IS_PART_OF]-(n:%(node_labels)s)
            %(scan_hint)s
            WHERE %(where)s
            WITH n, r as rb
            WHERE rb.status = "active"
            """ % {
                "where": f"{node_ids_where} AND ({branch_filter})" if node_ids_where else branch_filter,
                "node_labels": node_labels,
                "scan_hint": ""
                if node_ids_where or has_ownership_filter(filters=self.filters)
                else f"USING SCAN n:{self.schema.kind}",
            }
            self.add_to_query(topquery)

        if self.has_filter_by_id:
            return

        # Determine ordering behavior
        disable_order = bool(self.requested_order and self.requested_order.disable)
        has_any_order = bool(self.schema.order_by) or (
            self.requested_order is not None and self.requested_order.has_explicit_entries
        )

        # needs ordering or filter if...
        needs_order_or_filter = bool(
            # any filters are set
            self.has_filters
            or self._has_metadata_filters
            # or any ordering is set and ordering is not disabled
            or (has_any_order and not disable_order)
        )

        if not needs_order_or_filter:
            # Always order by uuid to guarantee pagination, see https://github.com/opsmill/infrahub/pull/4704.
            self.order_by = ["n.uuid"]
            return

        # Get unified field requirements for filtering and ordering
        field_attribute_requirements = self._get_field_requirements(disable_order=disable_order)

        is_default_or_global = self.branch.is_default or self.branch.is_global
        # Apply metadata subqueries first if default/global branch b/c they will be fast
        # Uses single subquery per metadata type for both filtering and ordering
        if is_default_or_global:
            self._add_metadata_subqueries(field_requirements=field_attribute_requirements, branch_filter=branch_filter)

        # Apply regular attribute/relationship filter subqueries
        await self._add_node_filter_attributes(
            db=db, field_attribute_requirements=field_attribute_requirements, branch_filter=branch_filter
        )

        # Apply metadata subqueries last if not default/global branch b/c they will be slow
        if not is_default_or_global:
            self._add_metadata_subqueries(field_requirements=field_attribute_requirements, branch_filter=branch_filter)

        # Apply order subqueries for non-metadata attributes.
        await self._add_node_order_attributes(
            db=db, field_requirements=field_attribute_requirements, branch_filter=branch_filter
        )

        # Emit the outer ORDER BY clauses in the schema-declared order.
        self._emit_schema_order_by(field_attribute_requirements)

        # Always order by uuid to guarantee pagination, see https://github.com/opsmill/infrahub/pull/4704.
        self.order_by.append("n.uuid")

    def _add_index_start_query(self, index_start: IndexStart, branch_filter: str) -> None:
        """Match the nodes of the kind that the index start reaches.

        They are a superset of the nodes the filters keep, so the filter subqueries that follow still decide
        the result.
        """
        self.params.update(index_start.params)

        # Collecting the indexed vertices first makes Neo4j expand from them instead of from the kind label.
        query = """
        %(indexed_vertex_match)s
        WITH collect(%(indexed_vertex)s) AS index_start_vertices
        UNWIND index_start_vertices AS %(indexed_vertex)s
        MATCH (n:%(node_kind)s)%(path_to_indexed_vertex)s(%(indexed_vertex)s)
        WITH DISTINCT n
        """ % {
            "indexed_vertex_match": index_start.indexed_vertex_match,
            "indexed_vertex": index_start.indexed_vertex.name,
            "node_kind": self.schema.kind,
            "path_to_indexed_vertex": index_start.path_to_indexed_vertex,
        }
        self.add_to_query(query)

        if self.branch.is_default:
            query = """
            MATCH (root:Root)<-[r:IS_PART_OF]-(n)
            WHERE %(branch_filter)s
            WITH n, r as rb
            WHERE rb.status = "active"
            """ % {"branch_filter": branch_filter}
        else:
            query = """
            CALL (n) {
                MATCH (root:Root)<-[r:IS_PART_OF]-(n)
                WHERE %(branch_filter)s
                RETURN r
                ORDER BY r.branch_level DESC, r.from DESC
                LIMIT 1
            }
            WITH n, r as rb
            WHERE rb.status = "active"
            """ % {"branch_filter": branch_filter}
        self.add_to_query(query)

    async def _add_node_filter_attributes(
        self,
        db: InfrahubDatabase,
        field_attribute_requirements: list[FieldAttributeRequirement],
        branch_filter: str,
    ) -> None:
        if not field_attribute_requirements:
            return

        filter_query: list[str] = []
        filter_params: dict[str, Any] = {}

        for far in field_attribute_requirements:
            # Only process non-metadata filters; metadata filters are handled by _add_metadata_subqueries
            if not far.is_filter or far.is_metadata:
                continue

            extra_tail_properties = {far.node_value_query_variable: "value"}
            subquery, subquery_params, subquery_result_name = await build_subquery_filter(
                db=db,
                field=far.field,
                name=far.field_name,
                filter_name=far.field_attr_name,
                filter_value=far.field_attr_value,
                branch_filter=branch_filter,
                branch=self.branch,
                subquery_idx=far.index,
                partial_match=self.partial_match,
                extra_tail_properties=extra_tail_properties,
                branch_agnostic=self.branch_agnostic,
            )
            for query_var in extra_tail_properties:
                self._track_variable(query_var)
            with_str = ", ".join(
                [
                    f"{subquery_result_name} as {label}" if label == "n" else label
                    for label in self._get_tracked_variables()
                ]
            )

            filter_params.update(subquery_params)
            filter_query.extend(("CALL (n) {", subquery, "}", f"WITH {with_str}"))

            # Add WHERE clause immediately after the filter subquery for better performance
            where_clause = self._build_filter_where_clause(far)
            if where_clause:
                filter_query.append(where_clause)

        if filter_query:
            self.add_to_query(filter_query)
        self.params.update(filter_params)

    async def _add_node_order_attributes(
        self,
        db: InfrahubDatabase,
        field_requirements: list[FieldAttributeRequirement],
        branch_filter: str,
    ) -> None:
        """Add ordering subqueries for schema attributes.

        Outer ORDER BY clauses are emitted by _emit_schema_order_by() so mixed
        metadata/attribute entries land in their schema-declared order.
        """
        sort_keys_to_read = [
            far for far in field_requirements if far.is_order and not far.is_filter and not far.is_metadata
        ]
        reads_later_keys = len(sort_keys_to_read) > 1
        is_default_or_global = self.branch.is_default or self.branch.is_global
        reads_last_update_from_edges = not is_default_or_global and any(
            far.is_metadata and far.field_name in METADATA_UPDATED_FIELDS for far in field_requirements
        )
        # Neo4j 2026.05 loses rows of the subquery that reads the last update from the edges when it reads later keys
        # from rows that are already sorted.
        can_group_by_peers = not (reads_later_keys and reads_last_update_from_edges)
        for far in field_requirements:
            # Skip metadata ordering - handled by _add_metadata_subqueries
            if far.is_metadata or not far.is_order:
                continue

            if far.field is None:
                continue

            # If this field is also used for filtering, the filter subquery already
            # extracted the value - no dedicated order subquery needed.
            if far.is_filter:
                continue

            # Grouping reads the key for every node, which costs more than reading a later key for the rows of a page.
            if can_group_by_peers and far.is_first_sort_key and isinstance(far.field, RelationshipSchema):
                peer_attribute = self._get_peer_order_attribute(
                    db=db, relationship=far.field, order_by=far.field_attr_name
                )
                if peer_attribute is not None:
                    self._add_peer_order_value(
                        db=db,
                        relationship=far.field,
                        peer_attribute=peer_attribute,
                        order_value=far.node_value_query_variable,
                        branch_filter=branch_filter,
                    )
                    if reads_later_keys:
                        # Rows that are already sorted let Neo4j read the later keys only for the rows of the page.
                        direction = (far.order_direction or OrderDirection.ASC).value
                        self.add_to_query(f"ORDER BY {far.node_value_query_variable} {direction}")
                    continue

            subquery, subquery_params, _ = await build_subquery_order(
                db=db,
                field=far.field,
                name=far.field_name,
                order_by=far.field_attr_name,
                branch_filter=branch_filter,
                branch=self.branch,
                subquery_idx=far.index,
                result_prefix=far.node_value_query_variable,
            )
            self._track_variable(far.node_value_query_variable)
            with_str = ", ".join(self._get_tracked_variables())

            self.params.update(subquery_params)
            self.add_to_query(["CALL (n) {", subquery, "}", f"WITH {with_str}"])

    def _get_peer_order_attribute(
        self, db: InfrahubDatabase, relationship: RelationshipSchema, order_by: str
    ) -> AttributeSchema | None:
        """Return the peer attribute that sorts the nodes, or None when its value cannot be read once per group of nodes."""
        if relationship.hierarchical:
            return None

        attribute_name, property_name = order_by.split("__", maxsplit=1)
        if property_name not in PEER_ORDER_PROPERTIES:
            return None

        peer_schema = relationship.get_peer_schema(db=db, branch=self.branch)
        peer_field = peer_schema.get_field(name=attribute_name, raise_on_error=False)
        return peer_field if isinstance(peer_field, AttributeSchema) else None

    def _add_peer_order_value(
        self,
        db: InfrahubDatabase,
        relationship: RelationshipSchema,
        peer_attribute: AttributeSchema,
        order_value: str,
        branch_filter: str,
    ) -> None:
        """Add the value of a peer attribute that sorts the nodes, read once for all the nodes that have the same peers.

        The latest path from a node to a value decides, whatever peer it goes through: the highest sum of branch
        levels, then the latest value edge, then the latest attribute edge, then an active path before a deleted one.
        A node without a path, or with a deleted latest path, stays in the list without a value.
        """
        to_relationship, to_peer = PEER_PATH_DIRECTIONS[relationship.direction]
        value_label = (
            GraphAttributeValueNode if is_large_attribute_type(peer_attribute.kind) else GraphAttributeValueIndexedNode
        ).get_default_label()
        tracked_variables = self._get_tracked_variables()
        runs_on_parallel_runtime = db.get_query_runtime(name=self.name, type=self.type) == Neo4jRuntime.PARALLEL
        # Without this aggregation, the other runtimes count the complete group again for each row that a sort holds.
        node_value = "group_value" if runs_on_parallel_runtime else "max(group_value)"

        self.params[f"{order_value}_rel_name"] = relationship.get_identifier()
        self.params[f"{order_value}_attr_name"] = peer_attribute.name

        query = """
// --------------------------
// group the nodes that have the same paths to the same peers
// --------------------------
CALL (n) {
    MATCH (n)%(to_relationship)s(:Relationship {name: $%(order_value)s_rel_name})%(to_peer)s(peer:Node)
    WHERE all(r IN [r1, r2] WHERE (%(branch_filter)s))
    RETURN collect([
        peer, r1.branch_level + r2.branch_level, r1.status = "active" AND r2.status = "active"
    ]) AS peer_paths
}
WITH peer_paths, collect([%(tracked_variables)s]) AS grouped_rows
// --------------------------
// find the latest value of each group
// --------------------------
CALL (peer_paths) {
    UNWIND peer_paths AS peer_path
    WITH peer_path[0] AS peer, peer_path[1] AS peer_branch_level, peer_path[2] AS peer_is_active
    MATCH (peer)-[r1:HAS_ATTRIBUTE]-(:Attribute {name: $%(order_value)s_attr_name})-[r2:HAS_VALUE]-(av:%(value_label)s)
    WHERE all(r IN [r1, r2] WHERE (%(branch_filter)s))
    // max() compares lists element by element, so the first elements of a path decide and the value breaks a tie
    WITH max([
        peer_branch_level + r1.branch_level + r2.branch_level,
        r2.from,
        r1.from,
        peer_is_active AND r1.status = "active" AND r2.status = "active",
        av.value
    ]) AS latest_path
    RETURN CASE WHEN latest_path[3] THEN latest_path[4] END AS group_value
}
UNWIND grouped_rows AS grouped_row
WITH %(ungrouped_variables)s, %(node_value)s AS %(order_value)s
        """ % {
            "branch_filter": branch_filter,
            "order_value": order_value,
            "node_value": node_value,
            "to_relationship": QueryRel(
                name="r1", labels=[DatabaseEdgeType.IS_RELATED.value], direction=to_relationship
            ),
            "to_peer": QueryRel(name="r2", labels=[DatabaseEdgeType.IS_RELATED.value], direction=to_peer),
            "tracked_variables": ", ".join(tracked_variables),
            "ungrouped_variables": ", ".join(
                f"grouped_row[{index}] AS {variable}" for index, variable in enumerate(tracked_variables)
            ),
            "value_label": value_label,
        }
        self.add_to_query(query)
        self._track_variable(order_value)

    def _emit_schema_order_by(self, field_requirements: list[FieldAttributeRequirement]) -> None:
        order_reqs = [far for far in field_requirements if far.is_order]
        order_reqs.sort(key=lambda far: far.schema_order_position if far.schema_order_position is not None else 0)
        for far in order_reqs:
            direction = (far.order_direction or OrderDirection.ASC).value
            variable = far.field_name if far.is_metadata else far.node_value_query_variable
            self.order_by.append(f"{variable} {direction}")

    def _build_filter_where_clause(self, far: FieldAttributeRequirement) -> str | None:
        """Build a WHERE clause for a single filter requirement.

        Returns the WHERE clause string, or None if no clause is needed.
        """
        if not far.is_filter or not far.is_attribute_value:
            return None

        var_name = f"final_attr_value{far.index}"
        self.params[var_name] = far.field_attr_comparison_value

        if self.partial_match:
            if isinstance(far.field_attr_comparison_value, list):
                # If the any filter is an array/list
                var_array = f"{var_name}_array"
                return f"WHERE any({var_array} IN ${var_name} WHERE toLower(toString({far.node_value_query_variable})) CONTAINS toLower({var_array}))"
            return f"WHERE toLower(toString({far.node_value_query_variable})) CONTAINS toLower(toString(${var_name}))"

        if far.field and isinstance(far.field, AttributeSchema) and far.field.kind == "List":
            if isinstance(far.field_attr_comparison_value, list):
                self.params[var_name] = build_regex_attrs(values=far.field_attr_comparison_value)
            else:
                self.params[var_name] = build_regex_attrs(values=[far.field_attr_comparison_value])
            return f"WHERE toString({far.node_value_query_variable}) =~ ${var_name}"

        return f"WHERE {far.node_value_query_variable} {far.comparison_operator} ${var_name}"

    def _upsert_metadata_order_requirement(
        self,
        filter_requirements: list[FieldAttributeRequirement],
        metadata_field: str,
        direction: OrderDirection,
        position: int,
        index: int,
    ) -> FieldAttributeRequirement | None:
        """Promote an existing filter FAR for the same metadata field, or build a new ORDER-only FAR.

        Metadata filter FARs use operator-specific `field_attr_name` ("before", "after",
        "value", ...), so we match on `field_name` alone — any FAR for the same metadata
        field is fine because the outer ORDER BY references the field name directly.
        """
        for req in filter_requirements:
            if req.field_name == metadata_field:
                req.types.append(FieldAttributeRequirementType.ORDER)
                req.order_direction = direction
                req.schema_order_position = position
                return None
        return FieldAttributeRequirement(
            field_name=metadata_field,
            field=None,
            field_attr_name=metadata_field,
            field_attr_value=None,
            index=index,
            types=[FieldAttributeRequirementType.ORDER],
            order_direction=direction,
            is_metadata=True,
            schema_order_position=position,
        )

    def _upsert_attribute_order_requirement(
        self,
        filter_requirements: list[FieldAttributeRequirement],
        parsed: ParsedAttributeOrderBy | ParsedRelationshipAttributeOrderBy,
        position: int,
        index: int,
    ) -> FieldAttributeRequirement | None:
        if parsed.kind is OrderByTargetKind.ATTRIBUTE:
            order_by_field_name = parsed.attribute_name
            order_by_attr_property_name = parsed.property_name
        else:
            order_by_field_name = parsed.relationship_name
            order_by_attr_property_name = f"{parsed.attribute_name}__{parsed.property_name}"

        for req in filter_requirements:
            if req.field_name == order_by_field_name and req.field_attr_name == order_by_attr_property_name:
                req.types.append(FieldAttributeRequirementType.ORDER)
                req.order_direction = parsed.direction
                req.schema_order_position = position
                return None

        return FieldAttributeRequirement(
            field_name=order_by_field_name,
            field=self.schema.get_field(order_by_field_name),
            field_attr_name=order_by_attr_property_name,
            field_attr_value=None,
            index=index,
            types=[FieldAttributeRequirementType.ORDER],
            order_direction=parsed.direction,
            schema_order_position=position,
        )

    def _get_order_requirements(
        self,
        filter_requirements: list[FieldAttributeRequirement],
    ) -> list[FieldAttributeRequirement]:
        """Build ordering requirements.

        Handles metadata-based and attribute-based ordering from query overrides or
        the order_by defined on the schema.
        May modify existing requirements in filter_requirements to add ORDER type.
        Returns list of new FieldAttributeRequirement objects for order-only fields.
        Each ORDER requirement is tagged with `schema_order_position` reflecting its
        position in the originally declared ordering list, so the outer ORDER BY clause
        can be emitted in the declared order regardless of which helper builds the subquery.
        """
        new_requirements: list[FieldAttributeRequirement] = []
        base_index = len(filter_requirements) + 1

        # requested order only supports metadata ordering for now
        if self.requested_order and self.requested_order.node_metadata:
            nm = self.requested_order.node_metadata
            pairs: list[tuple[str, OrderDirection]] = []
            if nm.created_at:
                pairs.append((METADATA_CREATED_AT, nm.created_at))
            if nm.updated_at:
                pairs.append((METADATA_UPDATED_AT, nm.updated_at))
            for position, (metadata_field, direction) in enumerate(pairs):
                new_req = self._upsert_metadata_order_requirement(
                    filter_requirements, metadata_field, direction, position, base_index + position
                )
                if new_req is not None:
                    new_requirements.append(new_req)
            return new_requirements

        for position, parsed in enumerate(self._get_parsed_schema_order_by()):
            if parsed.kind is OrderByTargetKind.METADATA:
                new_req = self._upsert_metadata_order_requirement(
                    filter_requirements,
                    parsed.metadata_field.value,
                    parsed.direction,
                    position,
                    base_index + position,
                )
            else:
                new_req = self._upsert_attribute_order_requirement(
                    filter_requirements, parsed, position, base_index + position
                )
            if new_req is not None:
                new_requirements.append(new_req)

        return new_requirements

    def _get_field_requirements(self, disable_order: bool = False) -> list[FieldAttributeRequirement]:
        """Build unified list of field requirements for filtering and ordering."""
        filter_requirements = get_filter_requirements(
            schema=self.schema, filters=self.filters, partial_match=self.partial_match
        )
        if disable_order:
            return filter_requirements
        return filter_requirements + self._get_order_requirements(filter_requirements)

    def get_node_ids(self) -> list[str]:
        return [str(result.get("n.uuid")) for result in self.get_results()]


@dataclass(frozen=True)
class NodeGetListByAttributeValueQueryResult:
    """Result from NodeGetListByAttributeValueQuery."""

    uuid: str
    kind: str


class NodeGetListByAttributeValueQuery(Query):
    """Find the nodes whose indexed attribute values match a search text, best match first.

    Matches are ranked and sorted before the branch and time checks, so the checks run only on
    the rows read until the limit is filled, and the first row of a node that passes them is its
    best match.
    """

    name = "node_get_list_by_attribute_value"
    type = QueryType.READ
    insert_return = False

    def __init__(
        self,
        search_value: str,
        kinds: list[str] | None = None,
        partial_match: bool = True,
        case_sensitive: bool = False,
        **kwargs: Any,
    ) -> None:
        self.search_value = search_value
        self.kinds = kinds
        self.partial_match = partial_match
        self.case_sensitive = case_sensitive

        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.return_labels = ["uuid", "kind"]

        branch_filter, branch_params = self.branch.get_query_filter_path(
            at=self.at, branch_agnostic=self.branch_agnostic
        )
        self.params.update(branch_params)
        self.params["search_value"] = self.search_value
        self.params["null_value"] = NULL_VALUE
        self.params["label_attribute_name"] = DISPLAY_LABEL_ATTRIBUTE_NAME

        # A value stored as a list, such as a schema attribute's default value, converts to null and never matches.
        value = "toLower(toStringOrNull(av.value))"
        search = "toLower($search_value)"
        operator = "CONTAINS" if self.partial_match else "="
        if self.case_sensitive:
            # Comparing the stored value to four spellings, rather than lowercasing it, keeps the value indexes usable.
            match_predicate = (
                f"(av.value {operator} $search_original OR av.value {operator} $search_lower "
                f"OR av.value {operator} $search_upper OR av.value {operator} $search_title)"
            )
            self.params["search_original"] = self.search_value
            self.params["search_lower"] = self.search_value.lower()
            self.params["search_upper"] = self.search_value.upper()
            self.params["search_title"] = self.search_value.capitalize()
        else:
            match_predicate = f"{value} {operator} {search}"

        kind_filter = ""
        if self.kinds:
            kind_filter = "AND any(l IN labels(n) WHERE l in $kinds)"
            self.params["kinds"] = self.kinds

        query = """
        // --------------------------
        // start with every attribute holding a matching value
        // --------------------------
        MATCH (av:AttributeValueIndexed)<-[:HAS_VALUE]-(attr)
        WHERE av.value <> $null_value
        AND %(match_predicate)s
        // --------------------------
        // rank each match, best first
        // --------------------------
        WITH attr, av, attr.name = $label_attribute_name AS is_label, %(value)s AS value, %(search)s AS search
        WITH attr, av, CASE
            WHEN is_label AND value = search THEN 6
            WHEN is_label AND value STARTS WITH search THEN 5
            WHEN is_label THEN 4
            WHEN value = search THEN 3
            WHEN value STARTS WITH search THEN 2
            ELSE 1
        END AS match_quality, size(value) AS value_length
        // Ties break on the attribute's uuid, not the node's, so that a node is read only when its row is checked.
        ORDER BY match_quality DESC, value_length ASC, attr.uuid
        // --------------------------
        // find the node that owns the attribute, of a searched kind
        // --------------------------
        CALL (attr) {
            MATCH (attr)<-[r:HAS_ATTRIBUTE]-(n)
            WHERE %(branch_filter)s
            RETURN r, n
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH n, attr, av, match_quality, value_length
        WHERE r.status = "active"
        %(kind_filter)s
        // --------------------------
        // keep the matches that are the attribute's current value
        // --------------------------
        // Only the attribute's latest HAS_VALUE edge counts, as a value changed on a branch leaves the old value's edge active on the parent branch.
        CALL (attr) {
            MATCH (attr)-[r:HAS_VALUE]->(current_value)
            WHERE %(branch_filter)s
            RETURN r, current_value
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH n, attr, match_quality, value_length
        WHERE r.status = "active" AND current_value = av
        // --------------------------
        // keep the nodes that exist on the branch at the searched time
        // --------------------------
        CALL (n) {
            MATCH (n)-[r:IS_PART_OF]->(:Root)
            WHERE %(branch_filter)s
            RETURN r
            ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
            LIMIT 1
        }
        WITH n, attr, match_quality, value_length
        WHERE r.status = "active"
        // An ORDER BY holds only for the clause right after it, so the ranking is applied again before the results.
        WITH n
        ORDER BY match_quality DESC, value_length ASC, attr.uuid
        RETURN DISTINCT n.uuid AS uuid, n.kind AS kind
        """ % {
            "match_predicate": match_predicate,
            "value": value,
            "search": search,
            "kind_filter": kind_filter,
            "branch_filter": branch_filter,
        }

        self.add_to_query(query)

    def get_data(self) -> Generator[NodeGetListByAttributeValueQueryResult]:
        """Yield results as typed dataclass instances."""
        for result in self.get_results():
            yield NodeGetListByAttributeValueQueryResult(
                uuid=result.get_as_str("uuid"),
                kind=result.get_as_str("kind"),
            )


class NodeGetHierarchyQuery(Query):
    name = "node_get_hierarchy"
    type = QueryType.READ

    def __init__(
        self,
        direction: RelationshipHierarchyDirection,
        node_schema: NodeSchema | GenericSchema,
        node_id: str | None = None,
        node_ids: list[str] | None = None,
        filters: dict | None = None,
        hierarchical_ordering: bool = False,
        order: OrderModel | None = None,
        **kwargs: Any,
    ) -> None:
        """Read the ancestors or descendants of one node (``node_id``) or of several nodes (``node_ids``).

        Raises:
            ValueError: When neither or both of ``node_id`` and ``node_ids`` are given.

        """
        if (node_id is None) == (node_ids is None):
            raise ValueError("Exactly one of node_id and node_ids is required")
        self.filters = filters or {}
        self.direction = direction
        self.node_ids = [node_id] if node_id is not None else list(node_ids or [])
        self.node_schema = node_schema
        self.hierarchical_ordering = hierarchical_ordering
        self.requested_order = order

        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        hierarchy_schema = self.node_schema.get_hierarchy_schema(db=db, branch=self.branch)
        branch_filter, branch_params = self.branch.get_query_filter_path(at=self.at.to_string())
        self.params.update(branch_params)
        self.order_by = []
        self.params["uuids"] = self.node_ids

        filter_str = "[:IS_RELATED*2..%s { hierarchy: $hierarchy }]" % (
            config.SETTINGS.database.max_depth_search_hierarchy * 2,
        )
        self.params["hierarchy"] = hierarchy_schema.kind

        filter_str = (
            f"-{filter_str}->" if self.direction == RelationshipHierarchyDirection.ANCESTORS else f"<-{filter_str}-"
        )

        froms_var = db.render_list_comprehension(items="relationships(path)", item_name="from")
        with_clause = (
            "peer, path,"
            " reduce(br_lvl = 0, r in relationships(path) | CASE WHEN r.branch_level > br_lvl THEN r.branch_level ELSE br_lvl END) AS branch_level,"
            f" {froms_var} AS froms"
        )

        query = """
        MATCH (n:Node)
        WHERE n.uuid IN $uuids
        MATCH path = (n)%(filter)s(peer:Node)
        WHERE $hierarchy IN LABELS(peer) AND all(r IN relationships(path) WHERE (%(branch_filter)s))
        """ % {"filter": filter_str, "branch_filter": branch_filter}

        if not self.branch.is_default:
            query += """
        WITH DISTINCT n, last(nodes(path)) AS peer
        CALL (n, peer) {
            MATCH path = (n)%(filter)s(peer)
            WHERE all(r IN relationships(path) WHERE (%(branch_filter)s))
            WITH %(with_clause)s
            RETURN all(r IN relationships(path) WHERE (r.status = "active")) AS is_active
            ORDER BY branch_level DESC, froms[-1] DESC, froms[-2] DESC, is_active DESC
            LIMIT 1
        }
        WITH n.uuid AS source_uuid, peer, is_active
        """ % {"filter": filter_str, "branch_filter": branch_filter, "with_clause": with_clause}
        else:
            query += """
        WITH DISTINCT n, last(nodes(path)) AS peer, all(r IN relationships(path) WHERE (r.status = "active")) AS is_active
        WITH n.uuid AS source_uuid, peer, is_active
            """

        self.add_to_query(query)
        where_clause = ["is_active = TRUE"]

        clean_filters = extract_field_filters(field_name=self.direction.value, filters=self.filters)

        if (clean_filters and "id" in clean_filters) or "ids" in clean_filters:
            where_clause.append("peer.uuid IN $peer_ids")
            extra_id = [clean_filters["id"]] if clean_filters.get("id") else []
            self.params["peer_ids"] = list(clean_filters.get("ids", [])) + extra_id

        self.add_to_query("WHERE " + " AND ".join(where_clause))

        self.return_labels = ["source_uuid", "peer"]

        # ----------------------------------------------------------------------------
        # FILTER Results
        # ----------------------------------------------------------------------------
        filter_cnt = 0
        for peer_filter_name, peer_filter_value in clean_filters.items():
            if "__" not in peer_filter_name:
                continue

            filter_cnt += 1

            filter_field_name, filter_next_name = peer_filter_name.split("__", maxsplit=1)

            if filter_field_name not in hierarchy_schema.valid_input_names:
                continue

            field = hierarchy_schema.get_field(filter_field_name)

            subquery, subquery_params, subquery_result_name = await build_subquery_filter(
                db=db,
                node_alias="peer",
                field=field,
                name=filter_field_name,
                filter_name=filter_next_name,
                filter_value=peer_filter_value,
                branch_filter=branch_filter,
                branch=self.branch,
                subquery_idx=filter_cnt,
            )
            self.params.update(subquery_params)

            with_str = ", ".join(
                [f"{subquery_result_name} as {label}" if label == "peer" else label for label in self.return_labels]
            )

            self.add_subquery(subquery=subquery, node_alias="peer", with_clause=with_str)

        # ----------------------------------------------------------------------------
        # ORDER Results
        # ----------------------------------------------------------------------------
        if self.hierarchical_ordering:
            return
        await self._add_peer_order_by(db=db, hierarchy_schema=hierarchy_schema, branch_filter=branch_filter)
        self.order_by.append("peer.uuid ASC")

    async def _add_peer_order_by(
        self, db: InfrahubDatabase, hierarchy_schema: NodeSchema | GenericSchema, branch_filter: str
    ) -> None:
        if self.requested_order and self.requested_order.disable:
            return

        if self.requested_order and self.requested_order.by:
            entries: list[ParsedOrderByEntry] = [
                parse_order_by_path(field=entry.field, direction=entry.direction, node_schema=hierarchy_schema)
                for entry in self.requested_order.by
            ]
        elif self.requested_order and self.requested_order.node_metadata:
            nm = self.requested_order.node_metadata
            entries = []
            if nm.created_at:
                entries.append(
                    ParsedMetadataOrderBy(
                        raw=f"{_NODE_METADATA_PREFIX}__{METADATA_CREATED_AT}",
                        direction=nm.created_at,
                        metadata_field=OrderByMetadataField.CREATED_AT,
                    )
                )
            if nm.updated_at:
                entries.append(
                    ParsedMetadataOrderBy(
                        raw=f"{_NODE_METADATA_PREFIX}__{METADATA_UPDATED_AT}",
                        direction=nm.updated_at,
                        metadata_field=OrderByMetadataField.UPDATED_AT,
                    )
                )
        elif hasattr(hierarchy_schema, "order_by") and hierarchy_schema.order_by:
            entries = [
                parse_order_by_entry(entry=entry, node_schema=hierarchy_schema) for entry in hierarchy_schema.order_by
            ]
        else:
            return

        for order_cnt, parsed in enumerate(entries, start=1):
            if parsed.kind is OrderByTargetKind.METADATA:
                subquery, subquery_params, subquery_result_name = build_subquery_order_metadata(
                    metadata_field=parsed.metadata_field.value,
                    branch=self.branch,
                    branch_filter=branch_filter,
                    branch_agnostic=self.branch_agnostic,
                    node_alias="peer",
                    subquery_idx=order_cnt,
                )
                self.order_by.append(f"{subquery_result_name} {parsed.direction.value}")
                self.params.update(subquery_params)
                self.add_subquery(subquery=subquery, node_alias="peer")
                continue

            if parsed.kind is OrderByTargetKind.ATTRIBUTE:
                order_by_field_name = parsed.attribute_name
                order_by_next_name = parsed.property_name
            else:
                order_by_field_name = parsed.relationship_name
                order_by_next_name = f"{parsed.attribute_name}__{parsed.property_name}"

            field = hierarchy_schema.get_field(order_by_field_name)

            subquery, subquery_params, subquery_result_name = await build_subquery_order(
                db=db,
                field=field,
                node_alias="peer",
                name=order_by_field_name,
                order_by=order_by_next_name,
                branch_filter=branch_filter,
                branch=self.branch,
                subquery_idx=order_cnt,
            )
            self.order_by.append(f"{subquery_result_name} {parsed.direction.value}")
            self.params.update(subquery_params)
            self.add_subquery(subquery=subquery, node_alias="peer")

    def get_peer_ids(self) -> Generator[str]:
        for result in self.get_results_group_by(("peer", "uuid")):
            yield result.get_node("peer").get("uuid")

    def get_peer_ids_by_source(self) -> dict[str, list[str]]:
        """Return the IDs of the peers of each node the query started from, in the order of the query."""
        peer_ids_by_source: dict[str, list[str]] = {node_id: [] for node_id in self.node_ids}
        seen: set[tuple[str, str]] = set()
        for result in self.get_results():
            source_uuid = result.get_as_type("source_uuid", return_type=str)
            peer_uuid = str(result.get_node("peer").get("uuid"))
            if (source_uuid, peer_uuid) in seen:
                continue
            seen.add((source_uuid, peer_uuid))
            peer_ids_by_source.setdefault(source_uuid, []).append(peer_uuid)
        return peer_ids_by_source

    def get_relatives(self) -> Generator[PeerInfo]:
        for result in self.get_results_group_by(("peer", "uuid")):
            peer_node = result.get_node("peer")
            yield PeerInfo(
                uuid=peer_node.get("uuid"),
                kind=peer_node.get("kind"),
                db_id=peer_node.element_id,
            )
