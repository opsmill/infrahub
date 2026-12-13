from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.query import Query, QueryType

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase

_NODE_EDGE_TYPES = (DatabaseEdgeType.IS_PART_OF, DatabaseEdgeType.HAS_ATTRIBUTE, DatabaseEdgeType.IS_RELATED)
"""The edge types that have a node vertex at one end."""

_PROPERTY_EDGE_TYPES = (
    DatabaseEdgeType.HAS_VALUE,
    DatabaseEdgeType.IS_PROTECTED,
    DatabaseEdgeType.HAS_SOURCE,
    DatabaseEdgeType.HAS_OWNER,
)
"""The edge types that start at the vertex of an attribute or of a relationship."""

DATA_CHANGE_EDGE_TYPES = (*_NODE_EDGE_TYPES, *_PROPERTY_EDGE_TYPES)
"""The edge types whose start or end after a time counts as a change to a node."""


@dataclass(frozen=True)
class DataChangeCountQueryResult:
    kind: str
    nbr_nodes: int
    limit_reached: bool


class DataChangeCountQuery(Query):
    """Return, for each kind, how many nodes with the kind as a label have an edge that started or ended after a time.

    The edges are those of the branches named: the edges of the node vertex to the root, to its attributes and to its
    relationships, and the edges of those attributes and relationships to their values and properties. A relationship
    counts for the node at each of its ends.

    The read starts from the indexes on the start and on the end of each edge type, which hold the edges of every
    branch, so it stops after `scan_limit` edges, whatever their branch. Each count is then a lower bound, and
    `limit_reached` is true on every row.
    """

    name = "schema-change-data-change-count"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(
        self, *, branch_names: Sequence[str], kinds: Sequence[str], since: Timestamp, scan_limit: int, **kwargs: Any
    ) -> None:
        super().__init__(**kwargs)
        self.params = {
            "branch_names": list(branch_names),
            "kinds": list(kinds),
            "since": since.to_string(),
            "scan_limit": scan_limit,
            "node_edge_types": [edge_type.value for edge_type in _NODE_EDGE_TYPES],
            "property_edge_types": [edge_type.value for edge_type in _PROPERTY_EDGE_TYPES],
        }
        # An edge that started and ended after the time is read from the index on its start only, so no edge counts
        # twice against the limit.
        # Each read names its index, because the planner otherwise seeks the edges that started before the time.
        edge_reads = [
            read % {"edge_type": edge_type.value}
            for edge_type in DATA_CHANGE_EDGE_TYPES
            for read in (
                """
            MATCH ()-[e:%(edge_type)s]->()
            USING INDEX SEEK e:%(edge_type)s(from)
            WHERE e.from > $since
            RETURN e
            """,
                """
            MATCH ()-[e:%(edge_type)s]->()
            USING INDEX SEEK e:%(edge_type)s(to)
            WHERE e.to > $since AND e.from <= $since
            RETURN e
            """,
            )
        ]
        query = """
        CALL () {
            %(edge_reads)s
        }
        WITH e
        LIMIT $scan_limit
        CALL (e) {
            CALL (e) {
                WITH e
                WHERE e.branch IN $branch_names AND type(e) IN $node_edge_types
                UNWIND [startNode(e), endNode(e)] AS n
                WITH n
                WHERE n:Node
                RETURN n
                UNION
                WITH e
                WHERE e.branch IN $branch_names AND type(e) IN $property_edge_types
                WITH startNode(e) AS field
                MATCH (field)<-[:HAS_ATTRIBUTE]-(n)
                WHERE n:Node
                RETURN n
                UNION
                WITH e
                WHERE e.branch IN $branch_names AND type(e) IN $property_edge_types
                WITH startNode(e) AS field
                MATCH (field)-[:IS_RELATED]-(n)
                WHERE field:Relationship AND n:Node
                RETURN n
            }
            RETURN collect(n) AS changed_nodes
        }
        UNWIND CASE WHEN size(changed_nodes) = 0 THEN [null] ELSE changed_nodes END AS changed_node
        WITH count(DISTINCT e) AS nbr_edges_read, collect(DISTINCT changed_node) AS changed_nodes
        UNWIND $kinds AS kind
        RETURN
            kind,
            size([changed_node IN changed_nodes WHERE kind IN labels(changed_node)]) AS nbr_nodes,
            nbr_edges_read >= $scan_limit AS limit_reached
        """ % {"edge_reads": "UNION ALL".join(edge_reads)}
        self.add_to_query(query)
        self.return_labels = ["kind", "nbr_nodes", "limit_reached"]

    def get_data(self) -> Generator[DataChangeCountQueryResult]:
        for result in self.get_results():
            yield DataChangeCountQueryResult(
                kind=result.get_as_type(label="kind", return_type=str),
                nbr_nodes=result.get_as_type(label="nbr_nodes", return_type=int),
                limit_reached=result.get_as_type(label="limit_reached", return_type=bool),
            )


@dataclass(frozen=True)
class DataChangeCounts:
    counts: dict[str, int]
    """The number of nodes changed, by each kind asked for."""

    limit_reached: bool
    """Whether the read stopped at its limit of changed edges; each count is then a lower bound."""


class StagedDataChangeCounter:
    """Counts the nodes of some kinds that a branch changed after a time."""

    def __init__(self, db: InfrahubDatabase, scan_limit: int) -> None:
        """Build the counter.

        Args:
            scan_limit: How many changed edges, of every branch, one count reads at most.

        """
        self.db = db
        self.scan_limit = scan_limit

    async def count(self, *, branch: str, kinds: Sequence[str], since: Timestamp) -> DataChangeCounts:
        """Return, for each kind, how many nodes the branch or the global branch changed after `since`.

        A node counts for its kind and for each generic that its kind inherits from. The changes that another
        branch made are not counted, so a branch other than the default branch does not count those of the default
        branch.
        """
        if not kinds:
            return DataChangeCounts(counts={}, limit_reached=False)
        query = DataChangeCountQuery(
            branch_names=[branch, GLOBAL_BRANCH_NAME], kinds=kinds, since=since, scan_limit=self.scan_limit
        )
        await query.execute(db=self.db)
        rows = list(query.get_data())
        return DataChangeCounts(
            counts={row.kind: row.nbr_nodes for row in rows}, limit_reached=any(row.limit_reached for row in rows)
        )
