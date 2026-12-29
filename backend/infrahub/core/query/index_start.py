from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import RelationshipDirection
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.constants.relationship_label import RELATIONSHIP_TO_NODE_LABEL, RELATIONSHIP_TO_VALUE_LABEL
from infrahub.core.graph.schema import GraphAttributeValueIndexedNode
from infrahub.core.query import Query, QueryElement, QueryNode, QueryRel, QueryRelDirection, QueryType
from infrahub.core.query.node_get_list_filters import get_filter_requirements
from infrahub.core.schema.attribute_schema import AttributeSchema
from infrahub.core.schema.relationship_schema import RelationshipSchema
from infrahub.types import is_large_attribute_type

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.database import InfrahubDatabase

# A start from an index reads every edge of the indexed vertices, whatever kind is on the other side; in query
# profiles that reads more than a read of every node of the kind at one node per edge, and less at two.
INDEX_START_MIN_KIND_NODES_PER_EDGE = 2

# The edges around a Relationship vertex point the way the relationship does, so the path to the peer follows them.
PEER_PATH_DIRECTIONS: dict[RelationshipDirection, tuple[QueryRelDirection, QueryRelDirection]] = {
    RelationshipDirection.BIDIR: (QueryRelDirection.OUTBOUND, QueryRelDirection.INBOUND),
    RelationshipDirection.OUTBOUND: (QueryRelDirection.OUTBOUND, QueryRelDirection.OUTBOUND),
    RelationshipDirection.INBOUND: (QueryRelDirection.INBOUND, QueryRelDirection.INBOUND),
}


@dataclass(frozen=True)
class PeerStep:
    """The part of a path that lies between the nodes of a list and a value that their peer holds."""

    relationship_edge: QueryRel
    path_to_value: list[QueryElement]


@dataclass(frozen=True)
class IndexStart:
    """A filter whose path a list query can enter from its indexed end instead of from every node of the kind."""

    position: int
    path: list[QueryElement]
    last_edge: QueryRel
    indexed_vertex: QueryNode
    indexed_vertex_where: list[str]
    params: dict[str, Any]
    peer_step: PeerStep | None = None

    @property
    def edges_variable(self) -> str:
        return f"index_start{self.position}_edges"

    @property
    def indexed_vertex_match(self) -> str:
        if not self.indexed_vertex_where:
            return f"MATCH {self.indexed_vertex}"
        return f"MATCH {self.indexed_vertex}\nWHERE {' AND '.join(self.indexed_vertex_where)}"

    @property
    def path_to_indexed_vertex(self) -> str:
        return "".join(str(item) for item in self.path)


def _is_list_of_scalars(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str | int | bool) for item in value)


def _build_attribute_value_start(
    field: AttributeSchema, filter_name: str, filter_value: Any, position: int
) -> IndexStart | None:
    if is_large_attribute_type(field.kind):
        return None

    value = field.convert_enum_to_value(filter_value) if field.enum else filter_value
    prefix = f"index_start{position}"
    indexed_vertex = QueryNode(name="av", labels=[GraphAttributeValueIndexedNode.get_default_label()])
    indexed_vertex_where: list[str] = []
    if filter_name == "value" and isinstance(value, str | int | bool):
        indexed_vertex.params = {"value": f"${prefix}_value"}
    elif filter_name == "values" and _is_list_of_scalars(value):
        indexed_vertex_where.append(f"{indexed_vertex.name}.value IN ${prefix}_value")
    else:
        return None

    return IndexStart(
        position=position,
        path=[
            QueryRel(labels=[RELATIONSHIP_TO_NODE_LABEL]),
            QueryNode(name="i", labels=["Attribute"], params={"name": f"${prefix}_name"}),
            QueryRel(labels=[RELATIONSHIP_TO_VALUE_LABEL]),
        ],
        last_edge=QueryRel(labels=[RELATIONSHIP_TO_VALUE_LABEL]),
        indexed_vertex=indexed_vertex,
        indexed_vertex_where=indexed_vertex_where,
        params={f"{prefix}_name": field.name, f"{prefix}_value": value},
    )


def _build_peer_start(
    field: RelationshipSchema, filter_name: str, filter_value: Any, position: int
) -> IndexStart | None:
    prefix = f"index_start{position}"
    indexed_vertex = QueryNode(name="peer", labels=["Node"])
    indexed_vertex_where: list[str] = []
    params: dict[str, Any] = {f"{prefix}_rel_name": field.get_identifier()}
    if filter_name == "id" and isinstance(filter_value, str):
        indexed_vertex.params = {"uuid": f"${prefix}_peer_id"}
        params[f"{prefix}_peer_id"] = filter_value
    elif filter_name == "ids" and isinstance(filter_value, list):
        indexed_vertex_where.append(f"{indexed_vertex.name}.uuid IN ${prefix}_peer_ids")
        params[f"{prefix}_peer_ids"] = filter_value
    else:
        return None

    edge_label = DatabaseEdgeType.IS_RELATED.value
    to_relationship, to_peer = PEER_PATH_DIRECTIONS[field.direction]
    return IndexStart(
        position=position,
        path=[
            QueryRel(name="r1", labels=[edge_label], direction=to_relationship),
            QueryNode(name="rl", labels=["Relationship"], params={"name": f"${prefix}_rel_name"}),
            QueryRel(name="r2", labels=[edge_label], direction=to_peer),
        ],
        last_edge=QueryRel(labels=[edge_label], direction=to_peer),
        indexed_vertex=indexed_vertex,
        indexed_vertex_where=indexed_vertex_where,
        params=params,
    )


def _build_peer_attribute_value_start(
    field: RelationshipSchema, peer_schema: MainSchemaTypes, filter_name: str, filter_value: Any, position: int
) -> IndexStart | None:
    # The path to a hierarchical peer has a variable length, so the degree of the peer says little about its cost.
    if field.hierarchical:
        return None

    peer_field_name, _, peer_filter_name = filter_name.partition("__")
    if peer_field_name not in peer_schema.valid_input_names:
        return None
    peer_field = peer_schema.get_field(name=peer_field_name, raise_on_error=False)
    if not isinstance(peer_field, AttributeSchema):
        return None

    value_start = _build_attribute_value_start(
        field=peer_field, filter_name=peer_filter_name, filter_value=filter_value, position=position
    )
    if value_start is None:
        return None

    edge_label = DatabaseEdgeType.IS_RELATED.value
    prefix = f"index_start{position}"
    to_relationship, to_peer = PEER_PATH_DIRECTIONS[field.direction]
    return replace(
        value_start,
        path=[
            QueryRel(name="r1", labels=[edge_label], direction=to_relationship),
            QueryNode(name="rl", labels=["Relationship"], params={"name": f"${prefix}_rel_name"}),
            QueryRel(name="r2", labels=[edge_label], direction=to_peer),
            QueryNode(name="peer", labels=["Node"]),
            *value_start.path,
        ],
        params={**value_start.params, f"{prefix}_rel_name": field.get_identifier()},
        peer_step=PeerStep(
            relationship_edge=QueryRel(labels=[edge_label], direction=to_peer), path_to_value=value_start.path
        ),
    )


def build_index_start(
    field: AttributeSchema | RelationshipSchema | None,
    filter_name: str,
    filter_value: Any,
    partial_match: bool,
    position: int,
    peer_schema: MainSchemaTypes | None = None,
) -> IndexStart | None:
    """Return the index start of a filter, or None when the filter cannot be answered from an index.

    An exact value of an attribute whose values are indexed qualifies, and so do the ids of the peers of a
    relationship and, when the schema of the peer is given, an exact value of an attribute of the peer. The start
    has no branch or time condition, so it reaches every node the filter keeps.
    """
    if isinstance(field, AttributeSchema) and not partial_match:
        return _build_attribute_value_start(
            field=field, filter_name=filter_name, filter_value=filter_value, position=position
        )
    if isinstance(field, RelationshipSchema):
        if "__" not in filter_name:
            return _build_peer_start(field=field, filter_name=filter_name, filter_value=filter_value, position=position)
        if peer_schema and not partial_match:
            return _build_peer_attribute_value_start(
                field=field,
                peer_schema=peer_schema,
                filter_name=filter_name,
                filter_value=filter_value,
                position=position,
            )
    return None


def get_index_starts(
    db: InfrahubDatabase,
    branch: Branch,
    schema: MainSchemaTypes,
    filters: dict[str, Any] | None,
    partial_match: bool,
) -> list[IndexStart]:
    """Return the index start of each filter of a list read that has one, none when the read filters on node ids."""
    if not filters or "id" in filters or "ids" in filters:
        return []

    index_starts: list[IndexStart] = []
    for requirement in get_filter_requirements(schema=schema, filters=filters, partial_match=partial_match):
        if requirement.is_metadata:
            continue
        index_start = build_index_start(
            field=requirement.field,
            filter_name=requirement.field_attr_name,
            filter_value=requirement.field_attr_value,
            partial_match=partial_match,
            position=len(index_starts) + 1,
            peer_schema=requirement.field.get_peer_schema(db=db, branch=branch)
            if isinstance(requirement.field, RelationshipSchema)
            else None,
        )
        if index_start:
            index_starts.append(index_start)
    return index_starts


class NodeGetListIndexStartQuery(Query):
    """Count the edges each index start would read, and the nodes of the kind a list query reads without one."""

    name = "node_get_list_index_start"
    type = QueryType.READ

    def __init__(self, node_kind: str, index_starts: list[IndexStart]) -> None:
        # One row comes back, and a read without a limit is sent a second time when a page holds one row.
        super().__init__(limit=1)
        self.index_starts = index_starts

        query = """
        CALL () {
            MATCH (kind_node:%(node_kind)s)
            RETURN count(kind_node) AS kind_count
        }
        """ % {"node_kind": node_kind}
        self.add_to_query(query)
        self.return_labels = ["kind_count"]

        for index_start in self.index_starts:
            self.params.update(index_start.params)
            if index_start.peer_step:
                self._add_peer_attribute_count(index_start=index_start, peer_step=index_start.peer_step)
            else:
                self._add_count(index_start=index_start)

    def _add_count(self, index_start: IndexStart) -> None:
        query = """
        CALL () {
            %(indexed_vertex_match)s
            RETURN sum(COUNT { ()%(last_edge)s(%(indexed_vertex)s) }) AS %(edges_variable)s
        }
        """ % {
            "indexed_vertex_match": index_start.indexed_vertex_match,
            "last_edge": index_start.last_edge,
            "indexed_vertex": index_start.indexed_vertex.name,
            "edges_variable": index_start.edges_variable,
        }
        self.add_to_query(query)
        self.return_labels.append(index_start.edges_variable)

    def _add_peer_attribute_count(self, index_start: IndexStart, peer_step: PeerStep) -> None:
        """Count the edges of the values and the relationship edges of the peers that hold them.

        The peers have to be reached for the second count, so it is left out when the edges of the values already
        rule the start out. That bounds what the count reads to a share of the nodes of the kind.
        """
        variable = f"index_start{index_start.position}"
        query = """
        CALL () {
            %(indexed_vertex_match)s
            RETURN collect(%(indexed_vertex)s) AS %(variable)s_vertices,
                sum(COUNT { ()%(last_edge)s(%(indexed_vertex)s) }) AS %(variable)s_value_edges
        }
        CALL (kind_count, %(variable)s_vertices, %(variable)s_value_edges) {
            UNWIND CASE
                WHEN %(variable)s_value_edges * %(min_kind_nodes)s <= kind_count THEN %(variable)s_vertices
                ELSE []
            END AS %(indexed_vertex)s
            MATCH (peer:Node)%(path_to_value)s(%(indexed_vertex)s)
            WITH DISTINCT peer
            RETURN sum(COUNT { ()%(relationship_edge)s(peer) }) AS %(variable)s_peer_edges
        }
        """ % {
            "indexed_vertex_match": index_start.indexed_vertex_match,
            "indexed_vertex": index_start.indexed_vertex.name,
            "variable": variable,
            "last_edge": index_start.last_edge,
            "min_kind_nodes": INDEX_START_MIN_KIND_NODES_PER_EDGE,
            "path_to_value": "".join(str(item) for item in peer_step.path_to_value),
            "relationship_edge": peer_step.relationship_edge,
        }
        self.add_to_query(query)
        self.return_labels.append(f"{variable}_value_edges + {variable}_peer_edges AS {index_start.edges_variable}")

    def get_selected_index_start(self) -> IndexStart | None:
        """Return the index start that reads the fewest edges, or None when reading every node of the kind costs less."""
        result = self.get_result()
        if result is None:
            return None

        kind_count = result.get_as_type("kind_count", return_type=int)
        edges_by_position = {
            index_start.position: result.get_as_type(index_start.edges_variable, return_type=int)
            for index_start in self.index_starts
        }
        cheapest = min(self.index_starts, key=lambda index_start: edges_by_position[index_start.position])
        if edges_by_position[cheapest.position] * INDEX_START_MIN_KIND_NODES_PER_EDGE > kind_count:
            return None
        return cheapest
