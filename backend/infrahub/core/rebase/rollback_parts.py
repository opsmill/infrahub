from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.merge.rollback_handler import GraphReverter, OperationStateRestorer
from infrahub.core.query.rollback import RollbackScope
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.merge.rollback_handler import PreMergeState
    from infrahub.core.rollback import GraphRollbacker

    from .protocols import GraphRebaser, RebaseStateStore


class RebaseGraphReverter(GraphReverter):
    """Reverts what the rebase of a branch wrote in the graph, on the branch and on the global branch.

    The revert has three parts, in this order: the writes at the timestamps of the steps, the start times of the edges
    that the rebase moved, and the writes at the rebase time. A part that fails stops the revert. A second revert
    completes one that stopped, because each part selects only what is left to revert.
    """

    def __init__(self, *, rollbacker: GraphRollbacker, graph_rebaser: GraphRebaser, branch: Branch) -> None:
        self.rollbacker = rollbacker
        self.graph_rebaser = graph_rebaser
        self.branch = branch

    @property
    @override
    def has_started(self) -> bool:
        """Always true, because a rebase is reverted only once the first batch of its move can have committed."""
        return True

    @override
    async def revert(self, *, started_at: Timestamp, step_timestamps: Sequence[Timestamp]) -> None:
        """Give the edges of the branch and of the global branch the state from before the rebase.

        An edge that another user wrote on the global branch at exactly one of these times is reverted too.

        Args:
            started_at: The rebase time.
            step_timestamps: The timestamp of each step that started; empty when none did.

        """
        # An edge that a step created can hold a copy of a stored start time, which the restore would set as its start time.
        if step_timestamps:
            await self._revert_writes_at(timestamps=step_timestamps)
        # Every moved edge starts at the rebase time until its start time is restored, so a rollback at that time would delete it.
        await self.graph_rebaser.restore(branch=self.branch)
        await self._revert_writes_at(timestamps=[started_at])

    async def _revert_writes_at(self, *, timestamps: Sequence[Timestamp]) -> None:
        await self.rollbacker.rollback(target_branch=self.branch, ats=timestamps, scope=RollbackScope.AT_TIMESTAMP)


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
