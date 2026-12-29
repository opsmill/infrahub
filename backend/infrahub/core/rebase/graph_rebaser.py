from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.query.branch import (
    RebaseClosedEdgesDeleteQuery,
    RebaseEdgePassQuery,
    RebaseMoveEdgesQuery,
    RebaseStartTimesRemoveQuery,
    RebaseStartTimesRestoreQuery,
)
from infrahub.database import retry_db_transaction

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


class BranchGraphRebaser:
    """Runs the four passes of a rebase over the edges of a branch, each in batches that commit on their own.

    The move stores the start time of each edge that it moves on the edge, so that the restore can set it back. A pass
    selects the edges that are left to change, so a pass that stopped part way is ended by running it again. No pass
    reads or writes the branch itself. Each pass needs a database that is not in a transaction.

    A pass that fails with a transient error of the database, such as a deadlock, runs again, up to the retry limit of
    the database settings. A run that fails returns no count, so the count that a pass returns is that of its last
    run: it leaves out the edges that the batches of an earlier run committed before that run failed.
    """

    def __init__(self, *, db: InfrahubDatabase, batch_size: int) -> None:
        self.db = db
        self.batch_size = batch_size

    async def move(self, *, branch: Branch, at: Timestamp) -> int:
        """Set the start time of each edge of the branch that is open at the rebase time to that time.

        An edge that starts at or after the rebase time is left as it is.

        Returns:
            The number of edges moved.

        """
        return await self._run_pass(
            query=RebaseMoveEdgesQuery(branch_name=branch.name, rebase_at=at, batch_size=self.batch_size)
        )

    async def restore(self, *, branch: Branch) -> int:
        """Set the start time of each edge that the move changed back to the time from before the move.

        Returns:
            The number of edges restored.

        """
        return await self._run_pass(
            query=RebaseStartTimesRestoreQuery(branch_name=branch.name, batch_size=self.batch_size)
        )

    async def delete_closed_edges(self, *, branch: Branch, at: Timestamp) -> int:
        """Delete each edge of the branch that ends at or before the rebase time, and each vertex that this leaves with no edge.

        Returns:
            The number of edges deleted.

        """
        return await self._run_pass(
            query=RebaseClosedEdgesDeleteQuery(branch_name=branch.name, rebase_at=at, batch_size=self.batch_size)
        )

    async def remove_start_times(self, *, branch: Branch) -> int:
        """Remove the start time from before the move from each edge of the branch that holds one.

        After this pass, the restore changes no edge.

        Returns:
            The number of edges changed.

        """
        return await self._run_pass(
            query=RebaseStartTimesRemoveQuery(branch_name=branch.name, batch_size=self.batch_size)
        )

    @retry_db_transaction(name="rebase_edge_pass")
    async def _run_pass(self, query: RebaseEdgePassQuery) -> int:
        """Run the pass, again after a transient error of the database, and return the count of the run that ended."""
        await query.execute(db=self.db)
        return query.get_nbr_edges_changed()
