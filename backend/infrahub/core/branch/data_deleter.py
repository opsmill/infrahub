from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.models import Branch
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.query.branch import (
    DeleteBranchAgnosticAttributesQuery,
    DeleteBranchAgnosticRelationshipsQuery,
    DeleteBranchEdgesQuery,
    DeleteBranchReservedAttributesQuery,
)
from infrahub.core.query.branch_agnostic_retirement import RetireBranchAgnosticFieldsQuery
from infrahub.core.query.standard_node import StandardNodeDeleteQuery
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import ValidationError
from infrahub.log import get_logger

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

# The agnostic cleanup and the agnostic retirement batch Nodes, and each one can drag an unbounded
# number of peer vertices into the transaction with it -- for the retirement, its fields evaluated
# against every branch -- so their batch is capped low.
MAX_AGNOSTIC_PEER_BATCH_SIZE = 500


@dataclass(frozen=True)
class BranchDeleteResult:
    """What a delete attempt actually did.

    `branch_deleted` is false when the branch had already been removed by the time this attempt got
    to it, which is how a caller knows not to repeat the work that follows a delete.
    """

    branch_deleted: bool
    edges_removed: int


class BranchDataDeleterInterface(Protocol):
    """The database side of a branch delete."""

    async def branch_exists(self, branch: Branch) -> bool: ...

    async def delete(self, branch: Branch, user_id: str = SYSTEM_USER_ID) -> BranchDeleteResult: ...


class SchemaChangeRecordDeleter(Protocol):
    async def delete_branch_schema_changes(self, *, branch: str, batch_size: int) -> int: ...


class LoggerInterface(Protocol):
    """Just enough of a logger for progress reporting."""

    def info(self, message: str, /) -> Any: ...


class BranchDataDeleter:
    """Remove a branch, every edge belonging to it, and the vertices that only it kept alive.

    The graph work is split into one bounded query per batch so that no single transaction has to
    hold the whole branch in memory. Each query is its own auto-commit transaction, which also means
    an interrupted delete can be resumed by running the whole thing again.
    """

    def __init__(
        self,
        db: InfrahubDatabase,
        batch_size: int,
        schema_change_records: SchemaChangeRecordDeleter,
        log: LoggerInterface | None = None,
    ) -> None:
        self.db = db
        self.batch_size = batch_size
        self.schema_change_records = schema_change_records
        self.log = log or get_logger()

    async def branch_exists(self, branch: Branch) -> bool:
        """Tell whether this branch is still stored, and not a new one that took its name."""
        return await Branch.get(id=str(branch.uuid), db=self.db) is not None

    async def delete(self, branch: Branch, user_id: str = SYSTEM_USER_ID) -> BranchDeleteResult:
        """Remove the branch's data and then the branch itself.

        Returns whether the Branch object was actually deleted in case multiple processes try to
        delete concurrently so the caller can know which delete really succeeded. The data is found
        by branch name, so the caller must not run two deletes of one name at the same time.

        Raises:
            ValidationError: When the branch is the default branch or an internal one.

        """
        if branch.is_default:
            raise ValidationError(f"Unable to delete {branch.name} it is the default branch.")
        if branch.is_global:
            raise ValidationError(f"Unable to delete {branch.name} this is an internal branch.")

        # Once this branch is gone, the data stored under its name belongs to a new branch.
        if not await self.branch_exists(branch=branch):
            return BranchDeleteResult(branch_deleted=False, edges_removed=0)

        if branch.status != BranchStatus.DELETING:
            branch.status = BranchStatus.DELETING
            await branch.save(db=self.db)

        edges_removed = await self.delete_branch_data(branch_name=branch.name, user_id=user_id)

        query = await StandardNodeDeleteQuery.init(db=self.db, node=branch)
        await query.execute(db=self.db)
        branch_deleted = query.stats.get_counter("nodes_deleted") > 0

        return BranchDeleteResult(branch_deleted=branch_deleted, edges_removed=edges_removed)

    async def delete_branch_data(self, branch_name: str, user_id: str = SYSTEM_USER_ID) -> int:
        """Remove a branch's data without requiring the branch itself to still exist.

        Returns the number of edges removed, so a caller whose own logging is the only thing the
        operator can see is able to report progress. The schema change records of the branch are
        deleted too, and their edges are not part of that number.
        """
        agnostic_edges_count = await self._delete_agnostic_peers(branch_name=branch_name)
        await self._retire_agnostic_fields(branch_name=branch_name, user_id=user_id)
        branch_edges_count = await self._delete_edges(branch_name=branch_name)
        await self._delete_schema_changes(branch_name=branch_name)
        return agnostic_edges_count + branch_edges_count

    async def _delete_agnostic_peers(self, branch_name: str) -> int:
        """Drop the agnostic attributes and relationships of Nodes that exist on no other branch.

        Also drops the attributes a number pool reserves that exist only on this branch, whose global
        IS_RESERVED edge would otherwise keep them alive after the branch's edges are gone.

        The agnostic queries locate those Nodes through the branch's IS_PART_OF edges, and the
        reserved-attribute query locates its attributes through the branch's HAS_ATTRIBUTE edges, so
        this has to finish before the edge deletion starts removing them. Resuming a delete that
        failed part way through this stage is safe for the same reason: none of those edges has been
        touched yet.

        Returns the number of edges removed, which is every edge of the peers detached here, not
        only the agnostic ones that led to them.
        """
        batch_size = min(self.batch_size, MAX_AGNOSTIC_PEER_BATCH_SIZE)

        relationships_query = await DeleteBranchAgnosticRelationshipsQuery.init(
            db=self.db, branch_name=branch_name, batch_size=batch_size
        )
        await relationships_query.execute(db=self.db)

        attributes_query = await DeleteBranchAgnosticAttributesQuery.init(
            db=self.db, branch_name=branch_name, batch_size=batch_size
        )
        await attributes_query.execute(db=self.db)

        reserved_attributes_query = await DeleteBranchReservedAttributesQuery.init(
            db=self.db, branch_name=branch_name, batch_size=batch_size
        )
        await reserved_attributes_query.execute(db=self.db)

        edges_removed = (
            relationships_query.stats.get_counter("relationships_deleted")
            + attributes_query.stats.get_counter("relationships_deleted")
            + reserved_attributes_query.stats.get_counter("relationships_deleted")
        )
        if edges_removed:
            self.log.info(
                f"Deleted agnostic peers of nodes only on branch '{branch_name}' and pool-reserved "
                f"attributes only on branch '{branch_name}', {edges_removed} edge(s) removed"
            )
        return edges_removed

    async def _retire_agnostic_fields(self, branch_name: str, user_id: str) -> None:
        """Close the global edges of branch-agnostic fields this branch was the last to retain.

        The complement of the agnostic-peer hard-delete: that stage removes the peers of Nodes
        existing on no other branch, while this one covers Nodes that do exist elsewhere but,
        following this branch's delete, are no longer readable on any branch. Retention is
        re-evaluated across every remaining branch, so anything still readable somewhere stays open.

        Uses IS_PART_OF edges on this branch, so must run before those edges are deleted. The query
        streams the candidate Nodes and evaluates them per batch, so the transaction memory it needs
        is bounded by the batch size rather than by the size of the branch.
        """
        batch_size = min(self.batch_size, MAX_AGNOSTIC_PEER_BATCH_SIZE)

        query = await RetireBranchAgnosticFieldsQuery.init(
            db=self.db, branch_name=branch_name, at=Timestamp(), batch_size=batch_size, user_id=user_id
        )
        await query.execute(db=self.db)

        edges_closed = query.closed_edge_count()
        if edges_closed:
            self.log.info(
                f"Retired agnostic fields no branch retains after deleting branch '{branch_name}', "
                f"{edges_closed} global edge(s) closed"
            )

    async def _delete_edges(self, branch_name: str) -> int:
        edges_removed = 0
        for edge_type in DatabaseEdgeType:
            deleted_total = 0
            while True:
                # A fresh query per batch: the stats counters accumulate per instance, so a reused
                # one would never report zero again and the loop would not end.
                query = await DeleteBranchEdgesQuery.init(
                    db=self.db, branch_name=branch_name, edge_type=edge_type, batch_size=self.batch_size
                )
                await query.execute(db=self.db)
                deleted = query.deleted_edge_count()
                if not deleted:
                    break
                deleted_total += deleted

            if deleted_total:
                edges_removed += deleted_total
                self.log.info(f"Deleted {deleted_total} {edge_type.value} edge(s) on branch '{branch_name}'")

        return edges_removed

    async def _delete_schema_changes(self, branch_name: str) -> None:
        """Delete the schema changes recorded on the branch, with their operations, applications and migration records."""
        deleted = await self.schema_change_records.delete_branch_schema_changes(
            branch=branch_name, batch_size=self.batch_size
        )
        if deleted:
            self.log.info(f"Deleted {deleted} schema change(s) of branch '{branch_name}' with their records")
