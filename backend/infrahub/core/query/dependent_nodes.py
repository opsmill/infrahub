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

# A relationship normally connects two nodes. History can add edges, so this is a cost estimate.
ESTIMATED_EDGES_PER_RELATIONSHIP = 2

MAX_PEER_EDGES_WITHOUT_NAME_COUNT = 10_000
"""How many edges across all changed peers we are willing to scan to save a database round trip.

Ownership and membership both use IS_RELATED. To find a group's owner starting from the group, Neo4j
has to follow every membership edge to check Relationship.name. In a local test with 10,000 members,
the owner lookup took about 9 ms from the group and 4 ms from the name index, excluding the queries
to choose a starting point. For a membership lookup at the same scale, counting by name added about
3 ms without changing the starting point.

The cutoff is a rule of thumb. Up to 10,000 edges in the requested direction, we skip the extra round
trip. Above that, if the peers have at most half as many edges as the target kind, we check whether
the name is rare enough to offer a cheaper start. We stop counting as soon as the peers win.

A native Neo4j relationship type per schema identifier would let us follow ownership edges directly,
skipping all membership edges. That could eliminate the name count and this cutoff.
"""


@dataclass(frozen=True)
class DependentNodesStartCounts:
    """The edges that each start of a dependent nodes lookup reads, on every branch and including deleted ones."""

    peer_edges: int
    """The edges of the peers, whatever the name of their relationships."""
    kind_edges: int
    """The edges of every node of the kind, whatever the name of their relationships."""

    @property
    def peers_beat_kind(self) -> bool:
        return self.peer_edges * START_FROM_PEERS_MIN_EDGE_RATIO <= self.kind_edges

    @property
    def name_count_limit(self) -> int:
        """Stop at the first number of matching relationships that makes the peer start worthwhile."""
        if not self.peers_beat_kind or self.peer_edges <= MAX_PEER_EDGES_WITHOUT_NAME_COUNT:
            return 0
        required_edges = self.peer_edges * START_FROM_PEERS_MIN_EDGE_RATIO
        return (required_edges + ESTIMATED_EDGES_PER_RELATIONSHIP - 1) // ESTIMATED_EDGES_PER_RELATIONSHIP


class DependentNodesStartQuery(Query):
    """Read the peer degrees and the kind's edge count without expanding either side."""

    name = "relationship_dependents_start"
    type = QueryType.READ

    def __init__(
        self,
        node_kind: str,
        relationship_direction: RelationshipDirection,
        peer_uuids: list[str],
    ) -> None:
        super().__init__()
        self.params = {"peer_uuids": peer_uuids}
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
        """ % {
            "node_kind": node_kind,
            "lstart": query_arrows.left.start,
            "lend": query_arrows.left.end,
            "rstart": query_arrows.right.start,
            "rend": query_arrows.right.end,
        }
        self.add_to_query(query=query)
        self.return_labels = ["peer_edges", "kind_edges"]

    def get_counts(self) -> DependentNodesStartCounts:
        result = self.results[0]
        return DependentNodesStartCounts(
            peer_edges=result.get_as_type("peer_edges", return_type=int),
            kind_edges=result.get_as_type("kind_edges", return_type=int),
        )


class DependentNodesNameCountQuery(Query):
    """Count matching relationship vertices only up to the number needed to choose a start."""

    name = "relationship_dependents_name_count"
    type = QueryType.READ

    def __init__(self, relationship_identifier: str, count_limit: int) -> None:
        super().__init__()
        self.params = {"rel_identifier": relationship_identifier, "count_limit": count_limit}
        self.add_to_query(
            query="""
MATCH (rel:Relationship {name: $rel_identifier})
WITH rel LIMIT $count_limit
        """
        )
        self.return_labels = ["count(*) AS named_relationships"]

    def get_count(self) -> int:
        return self.results[0].get_as_type("named_relationships", return_type=int)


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
