from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.query import Query, QueryType
from infrahub.exceptions import QueryError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema_change.protocols import BranchRegistrySchemaReader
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
"""The edge types that start at the vertex of an attribute or of a relationship, and for the sources and the owners
also at the node vertex or at a set of owners and sources of the node."""

DATA_CHANGE_EDGE_TYPES = (*_NODE_EDGE_TYPES, *_PROPERTY_EDGE_TYPES)
"""The edge types whose start after a time counts as a change to a node."""

_ENDED_EDGE_TYPES = (DatabaseEdgeType.IS_RELATED, DatabaseEdgeType.HAS_SOURCE, DatabaseEdgeType.HAS_OWNER)
"""The edge types whose end after a time also counts, because removing a relationship or clearing a source or an
owner can end an edge without writing one."""


def _label(kind: str) -> str:
    return "`" + kind.replace("`", "``") + "`"


@dataclass(frozen=True)
class DataChangedQueryResult:
    changed: bool
    """Whether one of the edges read is one that the condition of the query keeps."""

    limit_reached: bool
    """Whether the condition keeps no edge read and more edges changed after the time than the query reads."""


class ChangedEdgeQuery(Query):
    """Return whether an edge of the branches named that started or ended after a time is one that the condition keeps.

    The edges are those of the node vertex to the root, to its attributes and to its relationships, those of its
    attributes and relationships to their values and properties, and those of the node vertex and of its sets of
    owners and sources to its sources and owners. An edge of a type that a change can end without
    writing an edge also counts when it ended after the time. The query reads the changed edges from the indexes on
    their start and on their end, which hold the edges of every branch, so it reads at most `edge_limit` of them, in
    no set order and whatever their branch, and stops at the first one that the condition keeps. When it keeps none,
    a second read counts the changed edges up to `edge_limit` plus one, to tell whether more changed than the first
    read covered.
    """

    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(
        self, *, branch_names: Sequence[str], since: Timestamp, edge_limit: int, edge_condition: str, **kwargs: Any
    ) -> None:
        """Build the query.

        Args:
            edge_condition: The Cypher condition on the edge `e` and on its ends `start_vertex` and `end_vertex`.

        """
        super().__init__(**kwargs)
        self.params = {
            "branch_names": list(branch_names),
            "since": since.to_string(),
            "edge_limit": edge_limit,
            "edge_limit_and_one": edge_limit + 1,
        }
        # Each read names its index, because the planner otherwise seeks the edges that started before the time.
        # The branch is filtered on its own first, because the planner otherwise expands every edge read to its node.
        edge_reads = [
            """
                MATCH ()-[e:%(edge_type)s]->()
                USING INDEX SEEK e:%(edge_type)s(from)
                WHERE e.from > $since
                RETURN e
            """
            % {"edge_type": edge_type.value}
            for edge_type in DATA_CHANGE_EDGE_TYPES
        ] + [
            """
                MATCH ()-[e:%(edge_type)s]->()
                USING INDEX SEEK e:%(edge_type)s(to)
                WHERE e.to > $since AND e.from <= $since
                RETURN e
            """
            % {"edge_type": edge_type.value}
            for edge_type in _ENDED_EDGE_TYPES
        ]
        changed_edges = "CALL () {%s}" % "UNION ALL".join(edge_reads)
        query = """
        OPTIONAL CALL () {
            %(changed_edges)s
            WITH e
            LIMIT $edge_limit
            WITH e
            WHERE e.branch IN $branch_names
            WITH e, startNode(e) AS start_vertex, endNode(e) AS end_vertex
            WHERE %(edge_condition)s
            RETURN e AS changed_edge
            LIMIT 1
        }
        CALL (changed_edge) {
            WITH changed_edge
            WHERE changed_edge IS NULL
            %(changed_edges)s
            WITH e
            LIMIT $edge_limit_and_one
            RETURN count(e) > $edge_limit AS limit_reached
        }
        RETURN changed_edge IS NOT NULL AS data_changed, limit_reached
        """ % {"changed_edges": changed_edges, "edge_condition": edge_condition}
        self.add_to_query(query)
        self.return_labels = ["data_changed", "limit_reached"]

    def get_data(self) -> DataChangedQueryResult:
        """Return whether an edge read is one that the condition keeps, and whether the limit was reached.

        Raises:
            QueryError: When the query returned no row.

        """
        result = self.get_result()
        if result is None:
            raise QueryError(
                query=self.get_query(), params=self.params, message="The query of the data changes returned no row."
            )
        return DataChangedQueryResult(
            changed=result.get_as_type(label="data_changed", return_type=bool),
            limit_reached=result.get_as_type(label="limit_reached", return_type=bool),
        )


class DataChangedQuery(ChangedEdgeQuery):
    """Return whether an edge of the branches named that started or ended after a time changed a node with one of the labels."""

    name = "schema-change-data-changed"

    def __init__(
        self, *, branch_names: Sequence[str], labels: Sequence[str], since: Timestamp, edge_limit: int, **kwargs: Any
    ) -> None:
        """Build the query.

        Raises:
            ValueError: When no label is given.

        """
        if not labels:
            raise ValueError("The data changes are read for at least one label")
        edge_condition = """(type(e) IN $node_edge_types AND (start_vertex:%(labels)s OR end_vertex:%(labels)s))
            OR (
                type(e) IN $property_edge_types
                AND (
                    start_vertex:%(labels)s
                    OR EXISTS { MATCH (start_vertex:Attribute)<-[:HAS_ATTRIBUTE]-(:%(labels)s) }
                    OR EXISTS { MATCH (start_vertex:Relationship)-[:IS_RELATED]-(:%(labels)s) }
                    OR EXISTS { MATCH (start_vertex:LineageSet)<-[:HAS_LINEAGE_SET|HAS_TARGET_LINEAGE_SET]-(:%(labels)s) }
                )
            )""" % {"labels": "|".join(_label(label) for label in labels)}
        super().__init__(
            branch_names=branch_names, since=since, edge_limit=edge_limit, edge_condition=edge_condition, **kwargs
        )
        self.params["node_edge_types"] = [edge_type.value for edge_type in _NODE_EDGE_TYPES]
        self.params["property_edge_types"] = [edge_type.value for edge_type in _PROPERTY_EDGE_TYPES]


class StagedDataChangeChecker:
    """Tells whether a branch changed a node of some kinds after a time, reading a bounded number of changed edges."""

    def __init__(self, db: InfrahubDatabase, schema_reader: BranchRegistrySchemaReader, edge_limit: int) -> None:
        """Build the checker.

        Args:
            edge_limit: How many edges that changed after the time, of every branch, one check reads at most.

        """
        self.db = db
        self.schema_reader = schema_reader
        self.edge_limit = edge_limit

    async def has_changed(self, *, branch: str, kinds: Sequence[str], since: Timestamp) -> bool | None:
        """Return whether the branch or the global branch changed a node of one of the kinds after `since`.

        A node is of a kind when the kind is its own or a generic that its kind inherits from. A kind that the stored
        schema of the branch does not hold has no node. The changes that another branch made are not read, so a branch other
        than the default branch does not read those of the default branch. Return `None` when no edge read changed a
        node of the kinds and more edges, of every branch, changed after `since` than the limit.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.
            QueryError: When the query returned no row.

        """
        schema = await self.schema_reader.refresh_registry(branch_name=branch)
        labels = sorted({kind for kind in kinds if schema.has(name=kind)})
        if not labels:
            return False
        query = DataChangedQuery(
            branch_names=[branch, GLOBAL_BRANCH_NAME], labels=labels, since=since, edge_limit=self.edge_limit
        )
        await query.execute(db=self.db)
        check = query.get_data()
        if check.changed:
            return True
        if check.limit_reached:
            return None
        return False
