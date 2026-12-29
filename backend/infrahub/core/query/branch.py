from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from infrahub.core.branch.enums import STATUSES_THAT_ACCEPT_A_REBASE, TERMINAL_BRANCH_STATUSES, BranchStatus
from infrahub.core.branch.filters import BranchListFilters
from infrahub.core.constants import GLOBAL_BRANCH_NAME, NULL_VALUE
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.query import Query, QueryType
from infrahub.core.query.standard_node import StandardNodeGetListQuery
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence
    from datetime import datetime

    from infrahub.core.query import QueryResult
    from infrahub.database import InfrahubDatabase

REBASE_PREVIOUS_FROM_PROPERTY = "rebase_previous_from"
"""The edge property that holds the `from` that an edge of a branch had before the rebase of the branch moved it."""

type TimestampProperty = Literal["branched_from", "created_at", "updated_at"]
type TimestampBound = Literal["after", "before"]


class DeleteBranchAgnosticRelationshipsQuery(Query):
    """Delete the agnostic Relationship vertices attached to Nodes that only exist on this branch.

    Must run before any IS_PART_OF edge of the branch is deleted: the branch-only determination
    reads those edges, so once they are gone the affected Nodes can no longer be found and their
    agnostic peers leak.
    """

    name: str = "delete_branch_agnostic_relationships"
    insert_return: bool = False
    insert_limit: bool = False

    type: QueryType = QueryType.WRITE

    def __init__(self, branch_name: str, batch_size: int, **kwargs: Any) -> None:
        self.branch_name = branch_name
        self.batch_size = batch_size
        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        query = """
MATCH (:Root)<-[e:IS_PART_OF {status: "active"}]-(n:Node)
WHERE e.branch = $branch_name
AND NOT EXISTS {
    MATCH (n)-[ipo:IS_PART_OF {status: "active"}]->(:Root)
    WHERE ipo.branch <> $branch_name
}
CALL (n) {
    MATCH (n)-[:IS_RELATED {branch: $global_branch_name}]-(rel:Relationship)
    DETACH DELETE rel
} IN TRANSACTIONS OF %(batch_size)s ROWS
        """ % {"batch_size": self.batch_size}
        self.params["branch_name"] = self.branch_name
        self.params["global_branch_name"] = GLOBAL_BRANCH_NAME
        self.add_to_query(query)


class DeleteBranchAgnosticAttributesQuery(Query):
    """Delete the agnostic Attribute vertices attached to Nodes that only exist on this branch.

    Carries the same ordering requirement as the agnostic Relationship query.
    """

    name: str = "delete_branch_agnostic_attributes"
    insert_return: bool = False
    insert_limit: bool = False

    type: QueryType = QueryType.WRITE

    def __init__(self, branch_name: str, batch_size: int, **kwargs: Any) -> None:
        self.branch_name = branch_name
        self.batch_size = batch_size
        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        query = """
MATCH (:Root)<-[e:IS_PART_OF {status: "active"}]-(n:Node)
WHERE e.branch = $branch_name
AND NOT EXISTS {
    MATCH (n)-[ipo:IS_PART_OF {status: "active"}]->(:Root)
    WHERE ipo.branch <> $branch_name
}
CALL (n) {
    MATCH (n)-[:HAS_ATTRIBUTE {branch: $global_branch_name}]-(attr:Attribute)
    DETACH DELETE attr
} IN TRANSACTIONS OF %(batch_size)s ROWS
        """ % {"batch_size": self.batch_size}
        self.params["branch_name"] = self.branch_name
        self.params["global_branch_name"] = GLOBAL_BRANCH_NAME
        self.add_to_query(query)


class DeleteBranchReservedAttributesQuery(Query):
    """Delete the Attribute vertices a number pool reserves that exist only on this branch.

    A pool's IS_RESERVED edge is global, so the branch edge deletion never removes it, and an
    attribute whose every other edge is on this branch would be left holding only that edge: an
    object created on the branch, or the new vertex of an attribute renamed on it. Must run before
    the branch's edges are deleted, because it reads the attribute's owning edge on the branch.
    """

    name: str = "delete_branch_reserved_attributes"
    insert_return: bool = False
    insert_limit: bool = False

    type: QueryType = QueryType.WRITE

    def __init__(self, branch_name: str, batch_size: int, **kwargs: Any) -> None:
        self.branch_name = branch_name
        self.batch_size = batch_size
        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        query = """
MATCH ()-[:IS_RESERVED {branch: $global_branch_name}]->(attr:Attribute)
WITH DISTINCT attr
WHERE EXISTS {
    MATCH (:Node)-[:HAS_ATTRIBUTE {branch: $branch_name}]->(attr)
}
// --------------
// Every edge other than an IS_RESERVED edge must be on this branch. A global owning or value edge is
// real data on every branch.
// --------------
AND NOT EXISTS {
    MATCH (attr)-[kept]-()
    WHERE kept.branch <> $branch_name AND type(kept) <> "IS_RESERVED"
}
CALL (attr) {
    DETACH DELETE attr
} IN TRANSACTIONS OF %(batch_size)s ROWS
        """ % {"batch_size": self.batch_size}
        self.params["branch_name"] = self.branch_name
        self.params["global_branch_name"] = GLOBAL_BRANCH_NAME
        self.add_to_query(query)


class DeleteBranchEdgesQuery(Query):
    """Delete one batch of edges of a single type belonging to a branch, plus any vertex left bare.

    Every edge on the branch is removed by this query's DELETE, and both endpoints of each one are
    then re-examined, so a vertex is examined once per edge it had. The batch that removes its last
    edge is therefore the one that sees it at degree zero and deletes it. Nothing can be stranded,
    because no edge is ever removed by any other means -- which is why the vertices need no separate
    sweep afterwards, and why the vertex delete must not be a DETACH DELETE. A DETACH DELETE would
    take out the branch edges the vertex still had, and those edges would then never reach a batch
    of their own, leaving the vertices on their far side unexamined and orphaned.

    The DISTINCT is what makes this sound: it forces the whole batch's edge deletes to complete
    before the first vertex is examined, so degree zero means degree zero.

    Naming the edge type is what lets the `branch` range index be used for the match; the type
    cannot be a query parameter, so it is interpolated from the closed DatabaseEdgeType enum.

    Run repeatedly until it stops deleting edges.
    """

    name: str = "delete_branch_edges"
    insert_return: bool = False
    insert_limit: bool = False

    type: QueryType = QueryType.WRITE

    def __init__(self, branch_name: str, edge_type: DatabaseEdgeType, batch_size: int, **kwargs: Any) -> None:
        self.branch_name = branch_name
        self.edge_type = edge_type
        self.batch_size = batch_size
        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        query = """
MATCH (s)-[r:%(edge_type)s]->(d)
WHERE r.branch = $branch_name
WITH s, r, d
LIMIT $batch_size
DELETE r

WITH s, d
UNWIND [s, d] AS v
WITH DISTINCT v
WHERE NOT v:Root
// every "no owner" write on any branch ends at this vertex
AND NOT v:NoOwner
AND NOT EXISTS { MATCH (v)--() }
DELETE v
        """ % {"edge_type": self.edge_type.value}
        self.params["branch_name"] = self.branch_name
        self.params["batch_size"] = self.batch_size
        self.add_to_query(query)

    def deleted_edge_count(self) -> int:
        return self.stats.get_counter("relationships_deleted")


def _branch_edge_reads(edge_filter: str, returned: str) -> str:
    """Return one read of the edges of a branch for each edge type, joined so that the reads give one list of rows.

    Naming each edge type lets its `branch` index serve the read, so the cost follows the edges of the branch instead
    of every edge of the graph.

    Args:
        edge_filter: The conditions on the edge `r` that follow the condition on its branch.
        returned: The variables that each read returns, among the edge `r`, its start `s` and its end `d`.

    """
    return "UNION ALL".join(
        """
    MATCH (s)-[r:%(edge_type)s]->(d)
    USING INDEX SEEK r:%(edge_type)s(branch)
    WHERE r.branch = $branch_name
    %(edge_filter)s
    RETURN %(returned)s
"""
        % {"edge_type": edge_type.value, "edge_filter": edge_filter, "returned": returned}
        for edge_type in DatabaseEdgeType
    )


class RebaseEdgePassQuery(Query):
    """One pass of a rebase over the edges of a branch, which returns the number of edges that it changed as `nbr_edges`.

    Each batch of edges commits on its own, so the query needs an auto-commit transaction.
    """

    type: QueryType = QueryType.WRITE
    insert_return: bool = False
    insert_limit: bool = False

    def get_nbr_edges_changed(self) -> int:
        """Return the number of edges that the pass moved, restored, deleted or removed the stored start time from."""
        result = self.get_result()
        if result is None:
            return 0
        return result.get_as_type(label="nbr_edges", return_type=int)


class RebaseMoveEdgesQuery(RebaseEdgePassQuery):
    """Set the start time of each edge of a branch that is open at the rebase time to that time, and store its earlier start time on the edge.

    An edge is open at the rebase time when it has no end time, or an end time at or after the rebase time. The query
    leaves an edge that starts at or after the rebase time, and an edge that already holds a stored start time, so a
    second run moves only what the first run left. Each batch of edges commits on its own, so the query needs an
    auto-commit transaction.
    """

    name: str = "rebase-move-edges"

    def __init__(self, branch_name: str, rebase_at: Timestamp, batch_size: int) -> None:
        super().__init__()
        self.params["branch_name"] = branch_name
        self.params["at"] = rebase_at.to_string()
        self.params["batch_size"] = batch_size
        edge_filter = """
        AND r.%(previous_from)s IS NULL
        AND r.from < $at
        // one condition on `to`, because the planner can answer an OR with two reads of the index
        AND coalesce(r.to, $at) >= $at
        """ % {"previous_from": REBASE_PREVIOUS_FROM_PROPERTY}
        query = """
CALL () {
%(edge_reads)s
}
CALL (r) {
    SET r.%(previous_from)s = r.from
    SET r.from = $at
    RETURN count(r) AS nbr_edges_of_row
} IN TRANSACTIONS OF $batch_size ROWS
RETURN sum(nbr_edges_of_row) AS nbr_edges
        """ % {
            "edge_reads": _branch_edge_reads(edge_filter=edge_filter, returned="r"),
            "previous_from": REBASE_PREVIOUS_FROM_PROPERTY,
        }
        self.add_to_query(query)
        self.return_labels = ["nbr_edges"]


class RebaseStartTimesRestoreQuery(RebaseEdgePassQuery):
    """Set the start time of each edge of a branch that holds a stored start time back to that time, and remove the stored start time.

    Each batch of edges commits on its own, so the query needs an auto-commit transaction.
    """

    name: str = "rebase-start-times-restore"

    def __init__(self, branch_name: str, batch_size: int) -> None:
        super().__init__()
        self.params["branch_name"] = branch_name
        self.params["batch_size"] = batch_size
        query = """
CALL () {
%(edge_reads)s
}
CALL (r) {
    SET r.from = r.%(previous_from)s
    REMOVE r.%(previous_from)s
    RETURN count(r) AS nbr_edges_of_row
} IN TRANSACTIONS OF $batch_size ROWS
RETURN sum(nbr_edges_of_row) AS nbr_edges
        """ % {
            "edge_reads": _branch_edge_reads(
                edge_filter="AND r.%s IS NOT NULL" % REBASE_PREVIOUS_FROM_PROPERTY, returned="r"
            ),
            "previous_from": REBASE_PREVIOUS_FROM_PROPERTY,
        }
        self.add_to_query(query)
        self.return_labels = ["nbr_edges"]


class RebaseClosedEdgesDeleteQuery(RebaseEdgePassQuery):
    """Delete each edge of a branch that ends at or before the rebase time, and each vertex that this leaves with no edge.

    The move sets the start time of an edge that ends at the rebase time to that same time, so such an edge holds nothing
    that a read of the rebased branch returns.

    The batch that deletes the last edge of a vertex deletes the vertex, so a run that stops leaves no vertex without
    an edge for the next run. Each batch of edges commits on its own, so the query needs an auto-commit transaction.
    """

    name: str = "rebase-closed-edges-delete"

    def __init__(self, branch_name: str, rebase_at: Timestamp, batch_size: int) -> None:
        super().__init__()
        self.params["branch_name"] = branch_name
        self.params["at"] = rebase_at.to_string()
        self.params["batch_size"] = batch_size
        query = """
CALL () {
%(edge_reads)s
}
CALL (r, s, d) {
    DELETE r
    WITH s, d
    UNWIND [s, d] AS v
    WITH DISTINCT v
    // every "no owner" write on any branch ends at this vertex
    WHERE NOT v:NoOwner
    AND NOT EXISTS { MATCH (v)--() }
    DELETE v
    RETURN count(v) AS nbr_vertices_of_row
} IN TRANSACTIONS OF $batch_size ROWS
RETURN count(*) AS nbr_edges
        """ % {"edge_reads": _branch_edge_reads(edge_filter="AND r.to <= $at", returned="r, s, d")}
        self.add_to_query(query)
        self.return_labels = ["nbr_edges"]


class RebaseStartTimesRemoveQuery(RebaseEdgePassQuery):
    """Remove the stored start time from each edge of a branch that holds one.

    Each batch of edges commits on its own, so the query needs an auto-commit transaction.
    """

    name: str = "rebase-start-times-remove"

    def __init__(self, branch_name: str, batch_size: int) -> None:
        super().__init__()
        self.params["branch_name"] = branch_name
        self.params["batch_size"] = batch_size
        query = """
CALL () {
%(edge_reads)s
}
CALL (r) {
    REMOVE r.%(previous_from)s
    RETURN count(r) AS nbr_edges_of_row
} IN TRANSACTIONS OF $batch_size ROWS
RETURN sum(nbr_edges_of_row) AS nbr_edges
        """ % {
            "edge_reads": _branch_edge_reads(
                edge_filter="AND r.%s IS NOT NULL" % REBASE_PREVIOUS_FROM_PROPERTY, returned="r"
            ),
            "previous_from": REBASE_PREVIOUS_FROM_PROPERTY,
        }
        self.add_to_query(query)
        self.return_labels = ["nbr_edges"]


@dataclass(frozen=True)
class BranchGetIdsByNameQueryResult:
    name: str
    uuid: str


class BranchGetIdsByNameQuery(Query):
    """Read one branch ID per name, preferring a branch whose deletion has not started.

    A delete that fails partway leaves its branch in DELETING under the same name as a branch created afterwards.
    """

    name: str = "branch_get_ids_by_name"
    type: QueryType = QueryType.READ

    def __init__(self, names: list[str], **kwargs: Any) -> None:
        self.names = names
        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.params["names"] = self.names
        self.params["deleting_status"] = BranchStatus.DELETING.value
        query = """
        MATCH (n:Branch)
        WHERE n.name IN $names
        WITH n
        ORDER BY CASE n.status WHEN $deleting_status THEN 1 ELSE 0 END, n.uuid DESC
        WITH n.name AS name, head(collect(n.uuid)) AS uuid
        """
        self.add_to_query(query)
        self.return_labels = ["name", "uuid"]

    def get_data(self) -> Generator[BranchGetIdsByNameQueryResult]:
        for result in self.get_results():
            yield BranchGetIdsByNameQueryResult(
                name=result.get_as_type("name", str),
                uuid=result.get_as_type("uuid", str),
            )


@dataclass(frozen=True)
class BranchGetRebaseStartedQueryResult:
    name: str
    rebase_started_at: Timestamp


class BranchGetRebaseStartedQuery(Query):
    """Read the name and the start time of the rebase of each branch that holds one, in the order of the branch names.

    A branch with the status `DELETING` is left out, because nothing ends the rebase of a branch that is being deleted.
    """

    name: str = "branch-get-rebase-started"
    type: QueryType = QueryType.READ

    def __init__(self) -> None:
        super().__init__(order_by=["name"])
        self.params["null_value"] = NULL_VALUE
        self.params["deleting_status"] = BranchStatus.DELETING.value
        query = """
        MATCH (n:Branch)
        WHERE n.rebase_started_at IS NOT NULL AND n.rebase_started_at <> $null_value
        AND n.status <> $deleting_status
        WITH n.name AS name, n.rebase_started_at AS rebase_started_at
        """
        self.add_to_query(query)
        self.return_labels = ["name", "rebase_started_at"]

    def get_data(self) -> Generator[BranchGetRebaseStartedQueryResult]:
        for result in self.get_results():
            yield BranchGetRebaseStartedQueryResult(
                name=result.get_as_type("name", str),
                rebase_started_at=Timestamp(result.get_as_type("rebase_started_at", str)),
            )


@dataclass(frozen=True)
class BranchRebaseStateQueryResult:
    """The properties of a `Branch` vertex that a write of the state of a rebase sets, as the database holds them after that write."""

    status: BranchStatus
    status_before_rebase: BranchStatus | None
    rebase_started_at: str | None
    branched_from: str
    schema_hash: str | None
    """The schema hash of the branch, as the JSON text that the vertex stores."""

    schema_changed_at: str | None
    updated_at: str | None
    updated_by: str | None


class BranchRebaseStateWriteQuery(Query):
    """A write of the status of one branch with the properties of its rebase, which reads no other vertex.

    The statement takes the write lock of the `Branch` vertex with a property that it sets and removes, then matches
    the vertex again, so it reads the values that the last committed write stored and no other write changes them
    before it commits. It sets only the properties that the change of state owns, and returns them as stored.
    """

    type: QueryType = QueryType.WRITE
    insert_limit: bool = False

    def __init__(self, branch_uuid: str, updated_at: Timestamp, updated_by: str) -> None:
        super().__init__()
        self.params["uuid"] = branch_uuid
        self.params["updated_at"] = updated_at.to_string()
        self.params["updated_by"] = updated_by
        self.params["null_value"] = NULL_VALUE
        self.add_to_query("""
        MATCH (candidate:Branch {uuid: $uuid})
        SET candidate._write_lock = true
        REMOVE candidate._write_lock
        WITH candidate.uuid AS locked_id
        MATCH (n:Branch {uuid: locked_id})
        """)
        self.return_labels = [
            "n.status AS status",
            "n.status_before_rebase AS status_before_rebase",
            "n.rebase_started_at AS rebase_started_at",
            "n.branched_from AS branched_from",
            "n.schema_hash AS schema_hash",
            "n.schema_changed_at AS schema_changed_at",
            "n.updated_at AS updated_at",
            "n.updated_by AS updated_by",
        ]

    def get_stored_state(self) -> BranchRebaseStateQueryResult | None:
        """Return what the database holds for the branch after the statement, or none when it holds no vertex of that ID."""
        result = self.get_result()
        if result is None:
            return None
        status_before_rebase = _read_stored_text(result=result, label="status_before_rebase")
        return BranchRebaseStateQueryResult(
            status=BranchStatus(result.get_as_type(label="status", return_type=str)),
            status_before_rebase=None if status_before_rebase is None else BranchStatus(status_before_rebase),
            rebase_started_at=_read_stored_text(result=result, label="rebase_started_at"),
            branched_from=result.get_as_type(label="branched_from", return_type=str),
            schema_hash=_read_stored_text(result=result, label="schema_hash"),
            schema_changed_at=_read_stored_text(result=result, label="schema_changed_at"),
            updated_at=_read_stored_text(result=result, label="updated_at"),
            updated_by=_read_stored_text(result=result, label="updated_by"),
        )


def _read_stored_text(result: QueryResult, label: str) -> str | None:
    """Return a text property of a `Branch` vertex, or none when the vertex holds no value or the text that stands for none."""
    value = result.get_as_optional_type(label=label, return_type=str)
    return None if value == NULL_VALUE else value


@dataclass(frozen=True)
class RebaseStateStartQueryResult:
    state: BranchRebaseStateQueryResult
    has_earlier_start_time: bool
    """The branch already held the start time of a rebase, so the statement wrote nothing."""

    is_status_accepted: bool
    """A rebase can start on a branch of the stored status; when it cannot, the statement wrote nothing."""

    is_at_later_than_branched_from: bool
    """The start time given is later than the `branched_from` of the branch; when it is not, the statement wrote nothing."""


class RebaseStateStartQuery(BranchRebaseStateWriteQuery):
    """Store the status of a branch as its status from before a rebase, then set `NEED_REBASE` and the start time of the rebase.

    The statement writes nothing for a branch that already holds a start time, nothing for a branch that is merged,
    deleted or in one of these operations, and nothing when the start time given is not later than the
    `branched_from` of the branch. The two times are compared as times, not as text.
    """

    name: str = "rebase-state-start"

    def __init__(self, branch_uuid: str, started_at: Timestamp, updated_at: Timestamp, updated_by: str) -> None:
        super().__init__(branch_uuid=branch_uuid, updated_at=updated_at, updated_by=updated_by)
        self.params["started_at"] = started_at.to_string()
        self.params["need_rebase_status"] = BranchStatus.NEED_REBASE.value
        self.params["accepted_statuses"] = [status.value for status in STATUSES_THAT_ACCEPT_A_REBASE]
        self.add_to_query("""
        WITH n,
            (n.rebase_started_at IS NOT NULL AND n.rebase_started_at <> $null_value) AS has_earlier_start_time,
            n.status IN $accepted_statuses AS is_status_accepted,
            coalesce(datetime($started_at) > datetime(n.branched_from), false) AS is_at_later_than_branched_from
        FOREACH (_ IN CASE
            WHEN NOT has_earlier_start_time AND is_status_accepted AND is_at_later_than_branched_from THEN [1]
            ELSE []
        END |
            SET n.status_before_rebase = n.status
            SET n.status = $need_rebase_status,
                n.rebase_started_at = $started_at,
                n.updated_at = $updated_at,
                n.updated_by = $updated_by
        )
        """)
        self.return_labels.extend(["has_earlier_start_time", "is_status_accepted", "is_at_later_than_branched_from"])

    def get_data(self) -> RebaseStateStartQueryResult | None:
        """Return what the statement decided and what the database holds afterwards, or none when it holds no vertex of that ID."""
        state = self.get_stored_state()
        result = self.get_result()
        if state is None or result is None:
            return None
        return RebaseStateStartQueryResult(
            state=state,
            has_earlier_start_time=result.get_as_type(label="has_earlier_start_time", return_type=bool),
            is_status_accepted=result.get_as_type(label="is_status_accepted", return_type=bool),
            is_at_later_than_branched_from=result.get_as_type(label="is_at_later_than_branched_from", return_type=bool),
        )


@dataclass(frozen=True)
class RebaseStateRestoreQueryResult:
    state: BranchRebaseStateQueryResult
    has_status_before_rebase: bool
    """The branch held a status from before a rebase; when it held none, the statement wrote nothing."""

    holds_start_time: bool
    """The branch held the start time given; when it did not, the statement wrote nothing."""


class RebaseStateRestoreQuery(BranchRebaseStateWriteQuery):
    """Give a branch the status that it stores from before its rebase, and clear that status and the start time of the rebase.

    With a `branched_from`, the statement also sets it on the branch. The statement writes nothing for a branch that
    stores no status from before a rebase, or that does not hold the start time given.
    """

    name: str = "rebase-state-restore"

    def __init__(
        self,
        branch_uuid: str,
        started_at: str | None,
        branched_from: Timestamp | None,
        updated_at: Timestamp,
        updated_by: str,
    ) -> None:
        """Build the statement.

        Args:
            branch_uuid: The ID of the branch.
            started_at: The start time of the rebase that the statement ends; with none, the statement writes nothing.
            branched_from: The `branched_from` to set on the branch; with none, the branch keeps the one that it stores.
            updated_at: The time of the write.
            updated_by: The account that the write is recorded for.

        """
        super().__init__(branch_uuid=branch_uuid, updated_at=updated_at, updated_by=updated_by)
        self.params["started_at"] = started_at
        branched_from_write = ""
        if branched_from is not None:
            self.params["branched_from"] = branched_from.to_string()
            branched_from_write = "SET n.branched_from = $branched_from"
        self.add_to_query(
            """
        WITH n,
            (n.status_before_rebase IS NOT NULL AND n.status_before_rebase <> $null_value) AS has_status_before_rebase,
            coalesce(n.rebase_started_at = $started_at, false) AS holds_start_time
        FOREACH (_ IN CASE WHEN has_status_before_rebase AND holds_start_time THEN [1] ELSE [] END |
            SET n.status = n.status_before_rebase
            SET n.status_before_rebase = $null_value,
                n.rebase_started_at = $null_value,
                n.updated_at = $updated_at,
                n.updated_by = $updated_by
            %(branched_from_write)s
        )
        """
            % {"branched_from_write": branched_from_write}
        )
        self.return_labels.extend(["has_status_before_rebase", "holds_start_time"])

    def get_data(self) -> RebaseStateRestoreQueryResult | None:
        """Return what the statement decided and what the database holds afterwards, or none when it holds no vertex of that ID."""
        state = self.get_stored_state()
        result = self.get_result()
        if state is None or result is None:
            return None
        return RebaseStateRestoreQueryResult(
            state=state,
            has_status_before_rebase=result.get_as_type(label="has_status_before_rebase", return_type=bool),
            holds_start_time=result.get_as_type(label="holds_start_time", return_type=bool),
        )


@dataclass(frozen=True)
class RebaseStateEndQueryResult:
    state: BranchRebaseStateQueryResult
    holds_start_time: bool
    """The branch held the start time given; when it did not, the statement wrote nothing."""


class RebaseStateEndQuery(BranchRebaseStateWriteQuery):
    """Give a branch that moved to its rebase time its status and its schema hash, and clear the two properties of the rebase.

    The branch becomes `OPEN`, unless the status that it stores from before the rebase is one of the statuses to keep,
    which the branch then gets back. The statement writes nothing for a branch that does not hold the start time given.
    """

    name: str = "rebase-state-end"

    def __init__(
        self,
        branch_uuid: str,
        started_at: str | None,
        schema_hash: str,
        schema_changed_at: Timestamp | None,
        kept_statuses_before_rebase: Sequence[BranchStatus],
        updated_at: Timestamp,
        updated_by: str,
    ) -> None:
        """Build the statement.

        Args:
            branch_uuid: The ID of the branch.
            started_at: The start time of the rebase that the statement ends; with none, the statement writes nothing.
            schema_hash: The schema hash of the branch after the rebase, as the JSON text that the vertex stores.
            schema_changed_at: The time of the change of the schema, or none to keep the time that the branch stores.
            kept_statuses_before_rebase: The statuses from before the rebase that the branch gets back in place of
                `OPEN`.
            updated_at: The time of the write.
            updated_by: The account that the write is recorded for.

        """
        super().__init__(branch_uuid=branch_uuid, updated_at=updated_at, updated_by=updated_by)
        self.params["started_at"] = started_at
        self.params["schema_hash"] = schema_hash
        self.params["schema_changed_at"] = None if schema_changed_at is None else schema_changed_at.to_string()
        self.params["kept_statuses"] = [status.value for status in kept_statuses_before_rebase]
        self.params["open_status"] = BranchStatus.OPEN.value
        self.add_to_query("""
        WITH n, coalesce(n.rebase_started_at = $started_at, false) AS holds_start_time
        FOREACH (_ IN CASE WHEN holds_start_time THEN [1] ELSE [] END |
            SET n.status = CASE
                WHEN n.status_before_rebase IN $kept_statuses THEN n.status_before_rebase
                ELSE $open_status
            END
            SET n.schema_hash = $schema_hash,
                n.schema_changed_at = coalesce($schema_changed_at, n.schema_changed_at),
                n.status_before_rebase = $null_value,
                n.rebase_started_at = $null_value,
                n.updated_at = $updated_at,
                n.updated_by = $updated_by
        )
        """)
        self.return_labels.append("holds_start_time")

    def get_data(self) -> RebaseStateEndQueryResult | None:
        """Return what the statement decided and what the database holds afterwards, or none when it holds no vertex of that ID."""
        state = self.get_stored_state()
        result = self.get_result()
        if state is None or result is None:
            return None
        return RebaseStateEndQueryResult(
            state=state, holds_start_time=result.get_as_type(label="holds_start_time", return_type=bool)
        )


class BranchStatusOutsideRebaseSetQuery(BranchRebaseStateWriteQuery):
    """Set the status that a writer other than a rebase gives a branch.

    For a branch that holds the start time of a rebase, the statement stores the status as the status from before the
    rebase and leaves the status of the branch, so that a restore of the branch gives it the status given here.
    """

    name: str = "branch-status-outside-rebase-set"

    def __init__(self, branch_uuid: str, status: BranchStatus, updated_at: Timestamp, updated_by: str) -> None:
        super().__init__(branch_uuid=branch_uuid, updated_at=updated_at, updated_by=updated_by)
        self.params["status"] = status.value
        self.add_to_query("""
        WITH n, (n.rebase_started_at IS NOT NULL AND n.rebase_started_at <> $null_value) AS has_start_time
        FOREACH (_ IN CASE WHEN has_start_time THEN [1] ELSE [] END | SET n.status_before_rebase = $status)
        FOREACH (_ IN CASE WHEN has_start_time THEN [] ELSE [1] END | SET n.status = $status)
        SET n.updated_at = $updated_at, n.updated_by = $updated_by
        """)


class BranchUpdateQuery(Query):
    """Save the properties of an existing branch, except those that a rebase of the branch owns.

    The statement keeps the start time of a rebase and the status from before that rebase as the database holds them,
    and keeps the stored status while the branch holds a start time, because the writer can have read the branch
    before the rebase started. It takes the write lock of the `Branch` vertex with a property that it sets and
    removes, then matches the vertex again, so no rebase starts or ends between its read and its write.
    """

    name: str = "branch-update"
    type: QueryType = QueryType.WRITE
    insert_limit: bool = False

    def __init__(self, branch_uuid: str, properties: dict[str, Any]) -> None:
        """Build the statement.

        Args:
            branch_uuid: The ID of the branch.
            properties: Every property of the branch as the vertex stores it, which replaces the stored properties.

        """
        super().__init__()
        self.params["uuid"] = branch_uuid
        self.params["properties"] = properties
        self.params["null_value"] = NULL_VALUE
        self.add_to_query("""
        MATCH (candidate:Branch {uuid: $uuid})
        SET candidate._write_lock = true
        REMOVE candidate._write_lock
        WITH candidate.uuid AS locked_id
        MATCH (n:Branch {uuid: locked_id})
        WITH n,
            n.rebase_started_at AS rebase_started_at,
            n.status_before_rebase AS status_before_rebase,
            CASE
                WHEN n.rebase_started_at IS NOT NULL AND n.rebase_started_at <> $null_value THEN n.status
                ELSE $properties.status
            END AS status
        SET n = $properties
        SET n.rebase_started_at = rebase_started_at,
            n.status_before_rebase = status_before_rebase,
            n.status = status
        """)
        self.return_labels = ["n"]


class BranchNodeGetListQuery(StandardNodeGetListQuery):
    def __init__(
        self,
        exclude_global: bool = False,
        exclude_default: bool = False,
        exclude_terminal: bool = False,
        branch_filters: BranchListFilters | None = None,
        **kwargs: Any,
    ) -> None:
        self.branch_filters = branch_filters or BranchListFilters()
        self.exclude_global = exclude_global
        self.exclude_default = exclude_default
        self.exclude_terminal = exclude_terminal

        # Temporary storage for filter params (will be merged after super().__init__)
        self._branch_filter_params: dict[str, Any] = {}

        # Build raw_filter from branch_filters
        self.raw_filter = self._build_raw_filter()

        # Pass name/ids/partial_match to parent for existing handling
        super().__init__(
            ids=self.branch_filters.ids,
            node_name=self.branch_filters.name,
            partial_match=self.branch_filters.partial_match,
            **kwargs,
        )

        # Merge our filter params into the query params
        self.params.update(self._branch_filter_params)

    def _build_raw_filter(self) -> str:
        """Build Cypher WHERE clause conditions from branch_filters."""
        conditions: list[str] = []

        if self.exclude_terminal:
            terminal_values = ", ".join(f"'{status.value}'" for status in TERMINAL_BRANCH_STATUSES)
            conditions.append(f"NOT n.status IN [{terminal_values}]")
        else:
            # Always exclude DELETING branches
            conditions.append(f"n.status <> '{BranchStatus.DELETING.value}'")

        if self.exclude_global:
            conditions.append("n.is_global = false")

        if self.exclude_default:
            conditions.append("n.is_default = false")

        if self.branch_filters.status:
            param_name = "filter_status"
            self._branch_filter_params[param_name] = self.branch_filters.status.value
            conditions.append(f"n.status = ${param_name}")

        if self.branch_filters.statuses:
            param_name = "filter_statuses"
            self._branch_filter_params[param_name] = [status.value for status in self.branch_filters.statuses]
            conditions.append(f"n.status IN ${param_name}")

        if self.branch_filters.sync_with_git is not None:
            param_name = "filter_sync_with_git"
            self._branch_filter_params[param_name] = self.branch_filters.sync_with_git
            conditions.append(f"n.sync_with_git = ${param_name}")

        if self.branch_filters.created_by_id:
            param_name = "filter_created_by"
            self._branch_filter_params[param_name] = self.branch_filters.created_by_id
            conditions.append(f"n.created_by = ${param_name}")

        conditions.extend(self._build_timestamp_filters())

        return " AND ".join(conditions) if conditions else ""

    def _build_timestamp_filters(self) -> list[str]:
        """Return the timestamp range conditions for the same WHERE clause the caller assembles."""
        filters = self.branch_filters
        bounds: tuple[tuple[TimestampProperty, TimestampBound, datetime | None], ...] = (
            ("branched_from", "after", filters.branched_from_after),
            ("branched_from", "before", filters.branched_from_before),
            ("created_at", "after", filters.created_at_after),
            ("created_at", "before", filters.created_at_before),
            ("updated_at", "after", filters.updated_at_after),
            ("updated_at", "before", filters.updated_at_before),
        )
        conditions: list[str] = []
        for property_name, bound, value in bounds:
            if value is None:
                continue
            param_name = f"filter_{property_name}_{bound}"
            self._branch_filter_params[param_name] = Timestamp(value.isoformat()).to_string()
            comparator = ">" if bound == "after" else "<"
            conditions.append(f"(n.{property_name} IS NOT NULL AND n.{property_name} {comparator} ${param_name})")
        return conditions
