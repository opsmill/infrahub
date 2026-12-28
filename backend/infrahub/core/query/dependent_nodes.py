from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.query import Query, QueryType

if TYPE_CHECKING:
    from infrahub.core.constants import RelationshipDirection
    from infrahub.database import InfrahubDatabase


# Below this margin both starts read about the same number of edges.
START_FROM_PEERS_MIN_EDGE_RATIO = 2

# Reading this many edges takes a few milliseconds, so up to here the peers are a good start whatever the name has.
MAX_PEER_EDGES_WITHOUT_NAME_COUNT = 10_000


@dataclass(frozen=True)
class DependentNodesStartCounts:
    """The edges that each start of a dependent nodes lookup reads, on every branch and including deleted ones."""

    peer_edges: int
    """The edges of the peers, whatever the name of their relationships."""
    kind_edges: int
    """The edges of every node of the kind, whatever the name of their relationships."""
    name_edges: int
    """The edges of the relationships with the name of the lookup, 0 when the other counts decide without them."""

    @property
    def start_from_peers(self) -> bool:
        """Whether the peers have clearly fewer edges than the cheapest of the other starts."""
        edges_to_beat = self.kind_edges
        if self.peer_edges > MAX_PEER_EDGES_WITHOUT_NAME_COUNT:
            edges_to_beat = min(self.kind_edges, self.name_edges)
        return self.peer_edges * START_FROM_PEERS_MIN_EDGE_RATIO <= edges_to_beat


class DependentNodesStartQuery(Query):
    """Count the edges that each start of a dependent nodes lookup reads, without following them.

    Neo4j stores the number of edges per node and per kind. It has to count the relationships with one name, so the
    query does that only when the peers have many edges and still clearly fewer than the kind.
    """

    name = "relationship_dependents_start"
    type = QueryType.READ

    def __init__(
        self,
        node_kind: str,
        relationship_identifier: str,
        relationship_direction: RelationshipDirection,
        peer_uuids: list[str],
    ) -> None:
        super().__init__()
        self.params = {
            "rel_identifier": relationship_identifier,
            "peer_uuids": peer_uuids,
            "max_peer_edges_without_name_count": MAX_PEER_EDGES_WITHOUT_NAME_COUNT,
            "min_edge_ratio": START_FROM_PEERS_MIN_EDGE_RATIO,
        }
        query_arrows = self.get_query_arrows(direction=relationship_direction)
        query = """
CALL () {
    MATCH (peer:Node)
    WHERE peer.uuid IN $peer_uuids
    RETURN sum(COUNT { ()%(rstart)s[:IS_RELATED]%(rend)s(peer) }) AS peer_edges
}
CALL () {
    MATCH (:%(node_kind)s)%(lstart)s[edge:IS_RELATED]%(lend)s()
    RETURN count(edge) AS kind_edges
}
// --------------------
// a relationship has one edge to each of its two nodes.
// the CASE skips the count when it is not needed, which a WHERE before a MATCH does not.
// --------------------
WITH peer_edges, kind_edges, CASE
    WHEN peer_edges > $max_peer_edges_without_name_count AND peer_edges * $min_edge_ratio <= kind_edges
    THEN 2 * COUNT { (:Relationship {name: $rel_identifier}) }
    ELSE 0
END AS name_edges
        """ % {
            "node_kind": node_kind,
            "lstart": query_arrows.left.start,
            "lend": query_arrows.left.end,
            "rstart": query_arrows.right.start,
            "rend": query_arrows.right.end,
        }
        self.add_to_query(query=query)
        self.return_labels = ["peer_edges", "kind_edges", "name_edges"]

    def get_counts(self) -> DependentNodesStartCounts:
        result = self.results[0]
        return DependentNodesStartCounts(
            peer_edges=result.get_as_type("peer_edges", return_type=int),
            kind_edges=result.get_as_type("kind_edges", return_type=int),
            name_edges=result.get_as_type("name_edges", return_type=int),
        )


class DependentNodesQuery(Query):
    """Return the nodes of a kind related, through a named relationship, to any of a set of peer nodes.

    The path is traversed in the relationship's own direction, so a kind whose relationship points at
    its own kind resolves only the nodes on the owning side of the peers, not those on the opposite
    side.

    Considers edges at the timestamp on the input branch, default branch, and global branch, regardless
    of when the input branch forked from the default branch. That is, changes made on the default branch
    after the input branch was created WILL be included in the results.

    Each hop of the path (node→relationship and relationship→peer) is resolved to a single winner
    across the visible branches: the latest edge on the deepest branch decides, so a change on the
    input branch overrides the default branch. The user branch will always override the default
    branch if changes conflict.

    `start_from_peers` changes what the query reads, not what it returns: with it the lookup can start
    from the peers and read all their relationships, without it the lookup starts from the relationship
    name or from the nodes of the kind.
    """

    name = "relationship_dependents"
    type = QueryType.READ

    def __init__(
        self,
        node_kind: str,
        relationship_identifier: str,
        relationship_direction: RelationshipDirection,
        peer_uuids: list[str],
        default_branch_name: str,
        start_from_peers: bool = False,
        **kwargs: Any,
    ) -> None:
        self.node_kind = node_kind
        self.relationship_identifier = relationship_identifier
        self.relationship_direction = relationship_direction
        self.peer_uuids = peer_uuids
        self.default_branch_name = default_branch_name
        self.start_from_peers = start_from_peers
        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.params = {
            "rel_identifier": self.relationship_identifier,
            "peer_uuids": self.peer_uuids,
            "at": self.at.to_string(),
            "branch": self.branch.name,
            "default_branch": self.default_branch_name,
            "global_branch": GLOBAL_BRANCH_NAME,
        }
        query_arrows = self.get_query_arrows(direction=self.relationship_direction)
        query = """
// --------------------
// start with all possible active Relationship paths on a branch we care about
// --------------------
MATCH (node:%(node_kind)s)%(lstart)s[r1:IS_RELATED]%(lend)s(rel:Relationship {name: $rel_identifier})%(rstart)s[r2:IS_RELATED]%(rend)s(%(peer)s)
WHERE peer.uuid IN $peer_uuids
AND peer <> node
AND r1.branch IN [$branch, $default_branch, $global_branch]
AND r1.status = "active"
AND r1.from <= $at
AND (r1.to IS NULL OR r1.to >= $at)
AND r2.branch IN [$branch, $default_branch, $global_branch]
AND r2.status = "active"
AND r2.from <= $at
AND (r2.to IS NULL OR r2.to >= $at)
WITH DISTINCT peer, rel, node
// --------------------
// keep only active edges. the latest edge on the deepest branch wins.
// --------------------
CALL (node, rel) {
    MATCH (node)%(lstart)s[r:IS_RELATED]%(lend)s(rel)
    WHERE r.branch IN [$branch, $default_branch, $global_branch]
    AND r.from <= $at
    AND (r.to IS NULL OR r.to >= $at)
    WITH r.status = "active" AS is_active
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
    WITH is_active
    WHERE is_active = TRUE
    RETURN TRUE AS node_rel_is_live
}
CALL (rel, peer) {
    MATCH (rel)%(rstart)s[r:IS_RELATED]%(rend)s(peer)
    WHERE r.branch IN [$branch, $default_branch, $global_branch]
    AND r.from <= $at
    AND (r.to IS NULL OR r.to >= $at)
    WITH r.status = "active" AS is_active
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
    WITH is_active
    WHERE is_active = TRUE
    RETURN TRUE AS rel_peer_is_live
}
        """ % {
            "node_kind": self.node_kind,
            # The index on uuid belongs to the Node label, so Neo4j can start from the peers only with that label.
            "peer": "peer:Node" if self.start_from_peers else "peer",
            "lstart": query_arrows.left.start,
            "lend": query_arrows.left.end,
            "rstart": query_arrows.right.start,
            "rend": query_arrows.right.end,
        }
        self.add_to_query(query=query)
        self.return_labels = ["DISTINCT node.uuid AS node_uuid"]

    def get_dependent_uuids(self) -> set[str]:
        return {result.get_as_type("node_uuid", return_type=str) for result in self.results}
