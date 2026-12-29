from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from infrahub import config
from infrahub.core.constants import RelationshipDirection
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.constants.relationship_label import RELATIONSHIP_TO_NODE_LABEL, RELATIONSHIP_TO_VALUE_LABEL
from infrahub.core.graph.schema import GraphAttributeValueIndexedNode
from infrahub.core.query import Query, QueryElement, QueryNode, QueryRel, QueryRelDirection, QueryType
from infrahub.core.query.case_spellings import get_case_spellings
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

# No total is stored for the values that contain a text, and LIMIT cannot take the number of nodes of the kind.
INDEX_START_MAX_PARTIAL_VALUES = 10_000

# The nodes below the nodes of a kind are not counted anywhere, so a larger hierarchy does not justify a larger start.
INDEX_START_MAX_COMPARED_HIERARCHY_NODES = 10_000

# The edges around a Relationship vertex point the way the relationship does, so the path to the peer follows them.
PEER_PATH_DIRECTIONS: dict[RelationshipDirection, tuple[QueryRelDirection, QueryRelDirection]] = {
    RelationshipDirection.BIDIR: (QueryRelDirection.OUTBOUND, QueryRelDirection.INBOUND),
    RelationshipDirection.OUTBOUND: (QueryRelDirection.OUTBOUND, QueryRelDirection.OUTBOUND),
    RelationshipDirection.INBOUND: (QueryRelDirection.INBOUND, QueryRelDirection.INBOUND),
}

PEER_ID_FILTER_NAMES = frozenset({"id", "ids"})


@dataclass(frozen=True)
class IndexLookup:
    """The indexed vertices that a filter names."""

    vertex: QueryNode
    last_edge: QueryRel
    params: dict[str, Any]
    where: list[str] = field(default_factory=list)

    @property
    def match(self) -> str:
        """Match each indexed vertex once."""
        if not self.where:
            return f"MATCH {self.vertex}"
        return f"MATCH {self.vertex}\nWHERE {' AND '.join(self.where)}"

    @property
    def edge_count(self) -> str:
        """Return the indexed vertices and the sum of the degree that each one stores, without expanding them."""
        return """
            %(match)s
            RETURN collect(%(vertex)s) AS indexed_vertices,
                sum(COUNT { ()%(last_edge)s(%(vertex)s) }) AS indexed_edges
            """ % {"match": self.match, "last_edge": self.last_edge, "vertex": self.vertex.name}


@dataclass(frozen=True)
class PartialValueLookup(IndexLookup):
    """The values that contain a text, whatever the case of its letters."""

    text_param: str = field(kw_only=True)
    spellings_param: str = field(kw_only=True)

    @property
    def _contains_text(self) -> str:
        # Cypher can evaluate this condition on every indexed value, and toLower and toString fail on a list.
        return f"toLower(toStringOrNull({self.vertex.name}.value)) CONTAINS toLower(${self.text_param})"

    @property
    def match(self) -> str:
        return """
            UNWIND $%(spellings_param)s AS spelling
            MATCH %(vertex)s
            WHERE %(vertex_name)s.value CONTAINS spelling AND %(contains_text)s
            WITH DISTINCT %(vertex_name)s
            """ % {
            "spellings_param": self.spellings_param,
            "vertex": self.vertex,
            "vertex_name": self.vertex.name,
            "contains_text": self._contains_text,
        }

    @property
    def edge_count(self) -> str:
        """Return the indexed vertices and the sum of their degrees, or null for both when the text is too common.

        The limit applies to the values that the index returns, before the rest of the text is compared, because
        reading them is what costs time.
        """
        return """
            UNWIND $%(spellings_param)s AS spelling
            MATCH %(vertex)s
            WHERE %(vertex_name)s.value CONTAINS spelling
            WITH %(vertex_name)s
            LIMIT %(max_values)s + 1
            WITH CASE
                WHEN count(%(vertex_name)s) <= %(max_values)s THEN collect(DISTINCT %(vertex_name)s)
            END AS candidates
            WITH [%(vertex_name)s IN candidates WHERE %(contains_text)s] AS indexed_vertices
            CALL (indexed_vertices) {
                UNWIND indexed_vertices AS %(vertex_name)s
                RETURN sum(COUNT { ()%(last_edge)s(%(vertex_name)s) }) AS edges
            }
            RETURN indexed_vertices, CASE WHEN indexed_vertices IS NOT NULL THEN edges END AS indexed_edges
            """ % {
            "spellings_param": self.spellings_param,
            "vertex": self.vertex,
            "vertex_name": self.vertex.name,
            "max_values": INDEX_START_MAX_PARTIAL_VALUES,
            "contains_text": self._contains_text,
            "last_edge": self.last_edge,
        }


@dataclass(frozen=True)
class IndexStart:
    """A filter whose path a list query can enter from its indexed end instead of from every node of the kind."""

    position: int
    path: list[QueryElement]
    """The path to the indexed vertices, from the nodes of the kind or, in a hierarchy, from the peers."""
    lookup: IndexLookup
    params: dict[str, Any]

    @property
    def edges_variable(self) -> str:
        """The number of edges the start reads, null when a limit stopped the count."""
        return f"index_start{self.position}_edges"

    @property
    def budget_variable(self) -> str:
        """The number of edges above which the read costs less without the start."""
        return f"index_start{self.position}_budget"

    @property
    def max_edges_variable(self) -> str:
        """The number of edges above which the count can stop, because the budget or another start rules this one out."""
        return f"index_start{self.position}_max_edges"

    @property
    def compared_node_count(self) -> str:
        """The number of nodes that a list query goes through for this filter without the start."""
        return "kind_count"

    @property
    def path_to_indexed_vertex(self) -> str:
        return "".join(str(item) for item in self.path)

    @property
    def _indexed_vertices(self) -> str:
        # Collecting the indexed vertices first makes Neo4j expand from them instead of from a label of the nodes.
        return """
        %(indexed_vertex_match)s
        WITH collect(%(indexed_vertex)s) AS index_start_vertices
        UNWIND index_start_vertices AS %(indexed_vertex)s""" % {
            "indexed_vertex_match": self.lookup.match,
            "indexed_vertex": self.lookup.vertex.name,
        }

    def get_node_match(self, node_kind: str) -> str:
        """Match once, as `n`, each node of the kind that the start reaches."""
        return """%(indexed_vertices)s
        MATCH (n:%(node_kind)s)%(path_to_indexed_vertex)s(%(indexed_vertex)s)
        WITH DISTINCT n
        """ % {
            "indexed_vertices": self._indexed_vertices,
            "indexed_vertex": self.lookup.vertex.name,
            "node_kind": node_kind,
            "path_to_indexed_vertex": self.path_to_indexed_vertex,
        }

    @property
    def edge_count_subquery(self) -> str:
        return """
            CALL () {
                CALL () {
                    %(indexed_edge_count)s
                }
                RETURN indexed_edges AS %(edges_variable)s
            }
            """ % {"indexed_edge_count": self.lookup.edge_count, "edges_variable": self.edges_variable}


@dataclass(frozen=True)
class PeerAttributeIndexStart(IndexStart):
    """A filter on an attribute of a peer, which enters the query from the value and goes through the peers that hold it."""

    peer: QueryNode
    peer_edge: QueryRel
    path_from_peer: list[QueryElement]

    @property
    def _peer_edge_count(self) -> str:
        """Count the edges on the peers that hold the values, unless the edges on the values rule the start out.

        One value can lead to a peer that most nodes of the kind relate to, so the edges on the values do not tell
        what the start reads. Finding the peers expands the edges on the values, up to the maximum of the start.
        """
        return """
            CALL () {
                %(indexed_edge_count)s
            }
            CALL (%(max_edges)s, indexed_vertices, indexed_edges) {
                WITH *
                WHERE indexed_edges <= %(max_edges)s
                UNWIND indexed_vertices AS %(indexed_vertex)s
                MATCH %(peer)s%(path_from_peer)s(%(indexed_vertex)s)
                WITH DISTINCT %(peer_name)s
                RETURN collect(%(peer_name)s) AS peers, sum(COUNT { ()%(peer_edge)s(%(peer_name)s) }) AS peer_edges
            }
            """ % {
            "indexed_edge_count": self.lookup.edge_count,
            "max_edges": self.max_edges_variable,
            "indexed_vertex": self.lookup.vertex.name,
            "peer": self.peer,
            "peer_name": self.peer.name,
            "path_from_peer": "".join(str(item) for item in self.path_from_peer),
            "peer_edge": self.peer_edge,
        }

    @property
    def edge_count_subquery(self) -> str:
        return """
            CALL (%(max_edges)s) {
                %(peer_edge_count)s
                RETURN indexed_edges + peer_edges AS %(edges_variable)s
            }
            """ % {
            "max_edges": self.max_edges_variable,
            "peer_edge_count": self._peer_edge_count,
            "edges_variable": self.edges_variable,
        }


@dataclass(frozen=True)
class HierarchyIndexStart(PeerAttributeIndexStart):
    """A filter on an attribute of the parents or the children, which also matches the nodes further up or down.

    The start goes from the peers to the nodes of the kind one level at a time and keeps each node of a level once,
    because many peers can share a parent and a path per peer reads the edges of this parent once per peer.
    """

    hierarchy: str
    hierarchy_edge: QueryRel
    max_depth: int

    @property
    def compared_node_count(self) -> str:
        # Without the start, a filter on the parents goes up one path per node of the kind, and a filter on the
        # children goes down to every node below them, however few nodes the kind has.
        if self.peer_edge.direction == QueryRelDirection.INBOUND:
            return """
            CASE
                WHEN hierarchy_count < %(max_nodes)s THEN hierarchy_count
                WHEN kind_count > %(max_nodes)s THEN kind_count
                ELSE %(max_nodes)s
            END""" % {"max_nodes": INDEX_START_MAX_COMPARED_HIERARCHY_NODES}
        return super().compared_node_count

    def _get_next_level(self, level: str, next_level: str) -> str:
        return """
                CALL (%(level)s) {
                    UNWIND %(level)s AS reached
                    MATCH (next_reached)%(edge)s()%(edge)s(reached)
                    RETURN collect(DISTINCT next_reached) AS %(next_level)s
                }""" % {"level": level, "next_level": next_level, "edge": self.hierarchy_edge}

    def get_node_match(self, node_kind: str) -> str:
        return """%(indexed_vertices)s
        MATCH %(peer)s%(path_from_peer)s(%(indexed_vertex)s)
        WITH collect(DISTINCT %(peer_name)s) AS level0%(next_levels)s
        UNWIND %(levels)s AS n
        WITH DISTINCT n
        WHERE n:%(node_kind)s
        """ % {
            "indexed_vertices": self._indexed_vertices,
            "indexed_vertex": self.lookup.vertex.name,
            "peer": self.peer,
            "peer_name": self.peer.name,
            "path_from_peer": self.path_to_indexed_vertex,
            "next_levels": "".join(
                self._get_next_level(level=f"level{depth}", next_level=f"level{depth + 1}")
                for depth in range(self.max_depth)
            ),
            "levels": " + ".join(f"level{depth + 1}" for depth in range(self.max_depth)),
            "node_kind": node_kind,
        }

    def _get_next_level_count(self, depth: int) -> str:
        """Count the edges on the next level, or return null when the edges counted so far exceed the maximum.

        The edges that a vertex stores include those outside the hierarchy, which are read to find the others.
        """
        return """
                WITH *, CASE WHEN edges%(depth)s <= %(max_edges)s THEN level%(depth)s END AS expanded%(depth)s%(next_level)s
                CALL (level%(next_depth)s) {
                    UNWIND level%(next_depth)s AS reached
                    RETURN sum(COUNT { ()%(peer_edge)s(reached) }) AS level_edges%(next_depth)s
                }
                WITH *, CASE
                    WHEN expanded%(depth)s IS NOT NULL THEN edges%(depth)s + level_edges%(next_depth)s
                END AS edges%(next_depth)s""" % {
            "depth": depth,
            "next_depth": depth + 1,
            "max_edges": self.max_edges_variable,
            "next_level": self._get_next_level(level=f"expanded{depth}", next_level=f"level{depth + 1}"),
            "peer_edge": self.peer_edge,
        }

    @property
    def edge_count_subquery(self) -> str:
        """Count the edges on the values, on the peers and on each level that the start goes on from."""
        return """
            CALL (%(max_edges)s) {
                %(peer_edge_count)s
                WITH *, peers AS level0,
                    CASE WHEN indexed_edges <= %(max_edges)s THEN indexed_edges + peer_edges END AS edges0%(next_levels)s
                RETURN edges%(last_depth)s AS %(edges_variable)s
            }
            """ % {
            "max_edges": self.max_edges_variable,
            "peer_edge_count": self._peer_edge_count,
            "next_levels": "".join(self._get_next_level_count(depth=depth) for depth in range(self.max_depth - 1)),
            "last_depth": self.max_depth - 1,
            "edges_variable": self.edges_variable,
        }


def _is_list_of_scalars(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str | int | bool) for item in value)


def _build_partial_value_lookup(
    attribute: AttributeSchema, value: Any, vertex: QueryNode, last_edge: QueryRel, position: int
) -> PartialValueLookup | None:
    # The text index holds strings only, and a partial match also finds a number by some of its digits.
    if not isinstance(value, str) or attribute.get_class().type is not str:
        return None

    spellings = get_case_spellings(text=value)
    if not spellings:
        return None

    text_param = f"index_start{position}_value"
    spellings_param = f"index_start{position}_spellings"
    return PartialValueLookup(
        vertex=vertex,
        last_edge=last_edge,
        params={text_param: value, spellings_param: spellings},
        text_param=text_param,
        spellings_param=spellings_param,
    )


def _build_value_lookup(
    attribute: AttributeSchema, filter_name: str, filter_value: Any, partial_match: bool, position: int
) -> IndexLookup | None:
    if is_large_attribute_type(attribute.kind):
        return None

    value = attribute.convert_enum_to_value(filter_value) if attribute.enum else filter_value
    vertex = QueryNode(name="av", labels=[GraphAttributeValueIndexedNode.get_default_label()])
    last_edge = QueryRel(labels=[RELATIONSHIP_TO_VALUE_LABEL])
    if partial_match and filter_name == "value":
        return _build_partial_value_lookup(
            attribute=attribute, value=value, vertex=vertex, last_edge=last_edge, position=position
        )

    value_param = f"index_start{position}_value"
    where: list[str] = []
    if filter_name == "value" and isinstance(value, str | int | bool):
        vertex.params = {"value": f"${value_param}"}
    elif filter_name == "values" and _is_list_of_scalars(value):
        # A partial match also compares a list of values exactly.
        where.append(f"{vertex.name}.value IN ${value_param}")
    else:
        return None
    return IndexLookup(vertex=vertex, last_edge=last_edge, params={value_param: value}, where=where)


def _build_path_to_value(attribute_name_param: str) -> list[QueryElement]:
    return [
        QueryRel(labels=[RELATIONSHIP_TO_NODE_LABEL]),
        QueryNode(name="i", labels=["Attribute"], params={"name": f"${attribute_name_param}"}),
        QueryRel(labels=[RELATIONSHIP_TO_VALUE_LABEL]),
    ]


def _build_attribute_value_start(
    field: AttributeSchema, filter_name: str, filter_value: Any, partial_match: bool, position: int
) -> IndexStart | None:
    lookup = _build_value_lookup(
        attribute=field,
        filter_name=filter_name,
        filter_value=filter_value,
        partial_match=partial_match,
        position=position,
    )
    if lookup is None:
        return None

    name_param = f"index_start{position}_name"
    return IndexStart(
        position=position,
        path=_build_path_to_value(attribute_name_param=name_param),
        lookup=lookup,
        params={**lookup.params, name_param: field.name},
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
    vertex = QueryNode(name="peer", labels=["Node"])
    where: list[str] = []
    params: dict[str, Any] = {}
    if filter_name == "id" and isinstance(filter_value, str):
        vertex.params = {"uuid": f"${prefix}_peer_id"}
        params[f"{prefix}_peer_id"] = filter_value
    elif filter_name == "ids" and isinstance(filter_value, list):
        where.append(f"{vertex.name}.uuid IN ${prefix}_peer_ids")
        params[f"{prefix}_peer_ids"] = filter_value
    else:
        return None

    relationship_name_param = f"{prefix}_rel_name"
    return IndexStart(
        position=position,
        path=_build_path_to_peer(field=field, relationship_name_param=relationship_name_param),
        lookup=IndexLookup(vertex=vertex, last_edge=_build_peer_edge(field=field), params=params, where=where),
        params={**params, relationship_name_param: field.get_identifier()},
    )


def _build_peer_attribute_start(
    field: RelationshipSchema,
    peer_schema: MainSchemaTypes,
    filter_name: str,
    filter_value: Any,
    partial_match: bool,
    position: int,
) -> PeerAttributeIndexStart | None:
    attribute_name, _, attribute_filter_name = filter_name.partition("__")
    attribute = peer_schema.get_field(name=attribute_name, raise_on_error=False)
    if not isinstance(attribute, AttributeSchema):
        return None

    lookup = _build_value_lookup(
        attribute=attribute,
        filter_name=attribute_filter_name,
        filter_value=filter_value,
        partial_match=partial_match,
        position=position,
    )
    if lookup is None:
        return None

    prefix = f"index_start{position}"
    path_from_peer = _build_path_to_value(attribute_name_param=f"{prefix}_name")
    params = {**lookup.params, f"{prefix}_name": attribute.name}
    if field.hierarchical:
        direction, _ = PEER_PATH_DIRECTIONS[field.direction]
        labels = [DatabaseEdgeType.IS_RELATED.value]
        return HierarchyIndexStart(
            position=position,
            path=path_from_peer,
            lookup=lookup,
            params={**params, f"{prefix}_hierarchy": field.hierarchical},
            peer=QueryNode(name="peer", labels=[field.hierarchical]),
            peer_edge=QueryRel(labels=labels, direction=direction),
            path_from_peer=path_from_peer,
            hierarchy=field.hierarchical,
            hierarchy_edge=QueryRel(labels=labels, direction=direction, params={"hierarchy": f"${prefix}_hierarchy"}),
            max_depth=config.SETTINGS.database.max_depth_search_hierarchy,
        )

    peer = QueryNode(name="peer", labels=["Node"])
    path_to_peer = _build_path_to_peer(field=field, relationship_name_param=f"{prefix}_rel_name")
    return PeerAttributeIndexStart(
        position=position,
        path=[*path_to_peer, peer, *path_from_peer],
        lookup=lookup,
        params={**params, f"{prefix}_rel_name": field.get_identifier()},
        peer=peer,
        peer_edge=_build_peer_edge(field=field),
        path_from_peer=path_from_peer,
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

    A value of an attribute whose values are indexed qualifies, and so do the ids of the peers of a relationship and,
    with `peer_schema`, a value of such an attribute of the peers. A partial match qualifies when the attribute holds
    text and the index can look up a piece of the value. The start has no branch or time condition, so it reaches
    every node the filter keeps.
    """
    if isinstance(field, AttributeSchema):
        return _build_attribute_value_start(
            field=field,
            filter_name=filter_name,
            filter_value=filter_value,
            partial_match=partial_match,
            position=position,
        )
    if isinstance(field, RelationshipSchema):
        if filter_name in PEER_ID_FILTER_NAMES:
            return _build_peer_start(field=field, filter_name=filter_name, filter_value=filter_value, position=position)
        if peer_schema:
            return _build_peer_attribute_start(
                field=field,
                peer_schema=peer_schema,
                filter_name=filter_name,
                filter_value=filter_value,
                partial_match=partial_match,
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

        self._add_node_count(label=node_kind, variable="kind_count")
        for hierarchy in {start.hierarchy for start in index_starts if isinstance(start, HierarchyIndexStart)}:
            self._add_node_count(label=hierarchy, variable="hierarchy_count")

        peer_attribute_starts = [start for start in index_starts if isinstance(start, PeerAttributeIndexStart)]
        other_starts = [start for start in index_starts if not isinstance(start, PeerAttributeIndexStart)]
        for index_start in index_starts:
            self._add_budget(index_start=index_start)
        for index_start in other_starts:
            self._add_edge_count(index_start=index_start)
        for index_start in peer_attribute_starts:
            self._add_max_edges(index_start=index_start, counted_starts=other_starts)
            self._add_edge_count(index_start=index_start)

    def _add_node_count(self, label: str, variable: str) -> None:
        query = """
        CALL () {
            MATCH (counted_node:%(label)s)
            RETURN count(counted_node) AS %(variable)s
        }
        """ % {"label": label, "variable": variable}
        self.add_to_query(query)
        self.return_labels.append(variable)

    def _add_edge_count(self, index_start: IndexStart) -> None:
        self.params.update(index_start.params)
        self.add_to_query(index_start.edge_count_subquery)
        self.return_labels.append(index_start.edges_variable)

    def _add_budget(self, index_start: IndexStart) -> None:
        query = """
        WITH *, %(compared_node_count)s / %(min_kind_nodes_per_edge)s AS %(budget)s
        """ % {
            "compared_node_count": index_start.compared_node_count,
            "min_kind_nodes_per_edge": INDEX_START_MIN_KIND_NODES_PER_EDGE,
            "budget": index_start.budget_variable,
        }
        self.add_to_query(query)
        self.return_labels.append(index_start.budget_variable)

    def _add_max_edges(self, index_start: PeerAttributeIndexStart, counted_starts: Sequence[IndexStart]) -> None:
        """Set the number of edges above which the start is ruled out by its budget or by a start within its own."""
        edges_within_budget = ", ".join(
            f"CASE WHEN {start.edges_variable} <= {start.budget_variable} THEN {start.edges_variable} END"
            for start in counted_starts
        )
        query = """
        WITH *, reduce(
            fewest = %(budget)s, edges IN [%(edges_within_budget)s] |
            CASE WHEN edges < fewest THEN edges ELSE fewest END
        ) AS %(max_edges)s
        """ % {
            "budget": index_start.budget_variable,
            "edges_within_budget": edges_within_budget,
            "max_edges": index_start.max_edges_variable,
        }
        self.add_to_query(query)

    def get_selected_index_start(self) -> IndexStart | None:
        """Return the index start that reads the fewest edges, or None when reading every node of the kind costs less."""
        result = self.get_result()
        if result is None:
            return None

        edges_by_position: dict[int, int] = {}
        for index_start in self.index_starts:
            edges = result.get_as_optional_type(index_start.edges_variable, return_type=int)
            budget = result.get_as_type(index_start.budget_variable, return_type=int)
            if edges is not None and edges <= budget:
                edges_by_position[index_start.position] = edges

        return min(
            (index_start for index_start in self.index_starts if index_start.position in edges_by_position),
            key=lambda index_start: edges_by_position[index_start.position],
            default=None,
        )
