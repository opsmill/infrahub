from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.merge.rollback_handler import GraphReverter, OperationStateRestorer
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.merge.rollback_handler import PreMergeState

    from .protocols import GraphRebaser, RebaseStateStore


class RebaseGraphReverter(GraphReverter):
    """Reverts what the rebase of a branch wrote on the edges of the branch."""

    def __init__(self, *, graph_rebaser: GraphRebaser, branch: Branch) -> None:
        self.graph_rebaser = graph_rebaser
        self.branch = branch

    @property
    @override
    def has_started(self) -> bool:
        """Always true, because a rebase is reverted only once the first batch of its move can have committed."""
        return True

    @override
    async def revert(self, *, started_at: Timestamp, step_timestamps: Sequence[Timestamp]) -> None:
        """Set the start time of each edge that the rebase moved back to the time from before the move.

        Each moved edge holds the start time to set back, so neither argument is read. A revert of a rebase that moved
        no edge changes nothing.
        """
        await self.graph_rebaser.restore(branch=self.branch)


class RebaseStateRestorer(OperationStateRestorer):
    """Gives a branch whose rebase was reverted the `branched_from` and the status that it had before the rebase."""

    def __init__(self, *, state_store: RebaseStateStore, branch: Branch) -> None:
        self.state_store = state_store
        self.branch = branch

    @override
    async def restore(self, *, pre_state: PreMergeState, user_id: str) -> None:
        """Set the `branched_from` captured before the rebase on the branch, and restore the status of the branch.

        One statement writes both and clears the start time of the rebase, so the writes that the status of a branch
        in a rebase refuses are allowed again once the branch is restored.

        Raises:
            ValueError: When the database holds no status from before a rebase for the branch. Nothing is written.

        """
        await self.state_store.restore_with_branched_from(
            branch=self.branch, branched_from=Timestamp(pre_state.source_branched_from), user_id=user_id
        )
