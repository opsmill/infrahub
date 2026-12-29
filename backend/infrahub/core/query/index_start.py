from __future__ import annotations

from dataclasses import dataclass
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
    from collections.abc import Sequence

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

PEER_ID_FILTER_NAMES = frozenset({"id", "ids"})


@dataclass(frozen=True)
class IndexStart:
    """A filter whose path a list query can enter from its indexed end instead of from every node of the kind."""

    position: int
    path: list[QueryElement]
    last_edge: QueryRel
    indexed_vertex: QueryNode
    indexed_vertex_where: list[str]
    params: dict[str, Any]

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

    @property
    def edge_count_subquery(self) -> str:
        """Count the edges on the indexed vertices from the degree that each vertex stores, without expanding them."""
        return """
            CALL () {
                %(indexed_vertex_match)s
                RETURN sum(COUNT { ()%(last_edge)s(%(indexed_vertex)s) }) AS %(edges_variable)s
            }
            """ % {
            "indexed_vertex_match": self.indexed_vertex_match,
            "last_edge": self.last_edge,
            "indexed_vertex": self.indexed_vertex.name,
            "edges_variable": self.edges_variable,
        }


@dataclass(frozen=True)
class PeerAttributeIndexStart(IndexStart):
    """A filter on an attribute of a peer, which enters the query from the value and goes through the peers that hold it."""

    peer: QueryNode
    peer_edge: QueryRel
    path_from_peer: list[QueryElement]

    @property
    def edge_count_subquery(self) -> str:
        """Count the edges on the values, and on the peers that hold them unless the values alone rule the start out.

        One value can lead to a peer that most nodes of the kind relate to, so the edges on the values do not tell
        what the start reads. Finding the peers expands the edges on the values, up to `max_value_edges` of them.
        """
        return """
            CALL (max_value_edges) {
                CALL () {
                    %(indexed_vertex_match)s
                    RETURN collect(%(indexed_vertex)s) AS indexed_vertices,
                        sum(COUNT { ()%(last_edge)s(%(indexed_vertex)s) }) AS value_edges
                }
                CALL (max_value_edges, indexed_vertices, value_edges) {
                    WITH *
                    WHERE value_edges <= max_value_edges
                    UNWIND indexed_vertices AS %(indexed_vertex)s
                    MATCH %(peer)s%(path_from_peer)s(%(indexed_vertex)s)
                    WITH DISTINCT %(peer_name)s
                    RETURN sum(COUNT { ()%(peer_edge)s(%(peer_name)s) }) AS peer_edges
                }
                RETURN value_edges + peer_edges AS %(edges_variable)s
            }
            """ % {
            "indexed_vertex_match": self.indexed_vertex_match,
            "last_edge": self.last_edge,
            "indexed_vertex": self.indexed_vertex.name,
            "peer": self.peer,
            "peer_name": self.peer.name,
            "path_from_peer": "".join(str(item) for item in self.path_from_peer),
            "peer_edge": self.peer_edge,
            "edges_variable": self.edges_variable,
        }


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


def _build_path_to_peer(field: RelationshipSchema, relationship_name_param: str) -> list[QueryElement]:
    edge_label = DatabaseEdgeType.IS_RELATED.value
    to_relationship, to_peer = PEER_PATH_DIRECTIONS[field.direction]
    return [
        QueryRel(name="r1", labels=[edge_label], direction=to_relationship),
        QueryNode(name="rl", labels=["Relationship"], params={"name": f"${relationship_name_param}"}),
        QueryRel(name="r2", labels=[edge_label], direction=to_peer),
    ]


def _build_peer_edge(field: RelationshipSchema) -> QueryRel:
    _, to_peer = PEER_PATH_DIRECTIONS[field.direction]
    return QueryRel(labels=[DatabaseEdgeType.IS_RELATED.value], direction=to_peer)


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

    return IndexStart(
        position=position,
        path=_build_path_to_peer(field=field, relationship_name_param=f"{prefix}_rel_name"),
        last_edge=_build_peer_edge(field=field),
        indexed_vertex=indexed_vertex,
        indexed_vertex_where=indexed_vertex_where,
        params=params,
    )


def _build_peer_attribute_start(
    field: RelationshipSchema, peer_schema: MainSchemaTypes, filter_name: str, filter_value: Any, position: int
) -> PeerAttributeIndexStart | None:
    # In a hierarchy the filter also matches the peers further up or down, which a path of one relationship misses.
    if field.hierarchical:
        return None

    attribute_name, _, attribute_filter_name = filter_name.partition("__")
    attribute = peer_schema.get_field(name=attribute_name, raise_on_error=False)
    if not isinstance(attribute, AttributeSchema):
        return None

    attribute_start = _build_attribute_value_start(
        field=attribute, filter_name=attribute_filter_name, filter_value=filter_value, position=position
    )
    if attribute_start is None:
        return None

    relationship_name_param = f"index_start{position}_rel_name"
    peer = QueryNode(name="peer", labels=["Node"])
    path_to_peer = _build_path_to_peer(field=field, relationship_name_param=relationship_name_param)
    return PeerAttributeIndexStart(
        position=position,
        path=[*path_to_peer, peer, *attribute_start.path],
        last_edge=attribute_start.last_edge,
        indexed_vertex=attribute_start.indexed_vertex,
        indexed_vertex_where=attribute_start.indexed_vertex_where,
        params={**attribute_start.params, relationship_name_param: field.get_identifier()},
        peer=peer,
        peer_edge=_build_peer_edge(field=field),
        path_from_peer=attribute_start.path,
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
    relationship and, with `peer_schema`, an exact value of such an attribute of the peers. The start has no branch
    or time condition, so it reaches every node the filter keeps.
    """
    if isinstance(field, AttributeSchema) and not partial_match:
        return _build_attribute_value_start(
            field=field, filter_name=filter_name, filter_value=filter_value, position=position
        )
    if isinstance(field, RelationshipSchema):
        if filter_name in PEER_ID_FILTER_NAMES:
            return _build_peer_start(field=field, filter_name=filter_name, filter_value=filter_value, position=position)
        if peer_schema and not partial_match:
            return _build_peer_attribute_start(
                field=field,
                peer_schema=peer_schema,
                filter_name=filter_name,
                filter_value=filter_value,
                position=position,
            )
    return None


def get_index_starts(
    db: InfrahubDatabase,
    schema: MainSchemaTypes,
    branch: Branch,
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
        field = requirement.field
        peer_schema = field.get_peer_schema(db=db, branch=branch) if isinstance(field, RelationshipSchema) else None
        index_start = build_index_start(
            field=field,
            filter_name=requirement.field_attr_name,
            filter_value=requirement.field_attr_value,
            partial_match=partial_match,
            position=len(index_starts) + 1,
            peer_schema=peer_schema,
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

        peer_attribute_starts = [start for start in index_starts if isinstance(start, PeerAttributeIndexStart)]
        other_starts = [start for start in index_starts if not isinstance(start, PeerAttributeIndexStart)]
        self._add_edge_counts(index_starts=other_starts)
        if peer_attribute_starts:
            self._add_max_value_edges(counted_starts=other_starts)
            self._add_edge_counts(index_starts=peer_attribute_starts)

    def _add_edge_counts(self, index_starts: Sequence[IndexStart]) -> None:
        for index_start in index_starts:
            self.params.update(index_start.params)
            self.add_to_query(index_start.edge_count_subquery)
            self.return_labels.append(index_start.edges_variable)

    def _add_max_value_edges(self, counted_starts: list[IndexStart]) -> None:
        """Set the number of edges above which a start is ruled out by the nodes of the kind or by a counted start."""
        query = """
        WITH *, reduce(
            fewest = kind_count / %(min_kind_nodes_per_edge)s, edges IN [%(counted_edges)s] |
            CASE WHEN edges < fewest THEN edges ELSE fewest END
        ) AS max_value_edges
        """ % {
            "min_kind_nodes_per_edge": INDEX_START_MIN_KIND_NODES_PER_EDGE,
            "counted_edges": ", ".join(index_start.edges_variable for index_start in counted_starts),
        }
        self.add_to_query(query)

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
