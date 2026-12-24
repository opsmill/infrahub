from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

from infrahub.core.timestamp import Timestamp
from infrahub.lock import get_lock_cache_key

from .constants import GLOBAL_LOCKS_OF_A_REBASE
from .gate import STOPPED_REBASE_STATES

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.lock import InfrahubLockRegistry
    from infrahub.locks.cleaner import StaleLockCleaner

    from .gate import RebaseGate
    from .protocols import BranchRefreshAnnouncer, GraphRebaser, RebaseStateStore
    from .rebase_locker import RebaseLocker


class StoppedRebaseOutcome(Enum):
    """What the end of a stopped rebase did to the branch."""

    ROLLED_BACK = "rolled_back"
    """The rollback of the rebase reverted what the rebase wrote in the graph and in the schema of the branch."""

    FINISHED = "finished"
    """The branch had moved to the rebase time, so the last passes over its edges ran and the branch left `NEED_REBASE`.

    The branch is `OPEN`, or `NEED_UPGRADE_REBASE` when that was its status from before the rebase.
    """

    STATUS_RESTORED = "status_restored"
    """The branch had not moved, so the start times of its edges and its status were set back."""

    NOTHING_TO_END = "nothing_to_end"
    """The branch holds no start time of a rebase, and nothing was written."""


class StoppedRebaseEnder:
    """Ends a rebase that no worker continues, so that the branch leaves the status that the rebase gave it.

    This is a rebase whose worker stopped, or a rebase whose migrations failed. A rebase that ended before the branch
    moved to the rebase time is undone, and a rebase that ended afterwards is finished. No migration runs, so a
    finished branch that an upgrade marked keeps `NEED_UPGRADE_REBASE`.
    """

    def __init__(
        self,
        *,
        rebase_gate: RebaseGate,
        rebase_locker: RebaseLocker,
        lock_cleaner: StaleLockCleaner,
        lock_registry: InfrahubLockRegistry,
        refresh_announcer: BranchRefreshAnnouncer,
        graph_rebaser: GraphRebaser,
        state_store: RebaseStateStore,
    ) -> None:
        self.rebase_gate = rebase_gate
        self.rebase_locker = rebase_locker
        self.lock_cleaner = lock_cleaner
        self.lock_registry = lock_registry
        self.refresh_announcer = refresh_announcer
        self.graph_rebaser = graph_rebaser
        self.state_store = state_store

    async def end_if_stopped(self, *, branch: Branch, user_id: str) -> StoppedRebaseOutcome:
        """End the rebase of the branch when it stopped, for a caller that holds no lock, and return what was done.

        Nothing is ended while a worker runs the rebase, or when the branch object holds no start time of a rebase.
        Otherwise the rebase is ended under the rebase lock of the branch, once the branch object has the values that
        the database holds. The other workers are told to read the branches again when something was ended.

        Raises:
            BranchNotFoundError: When the branch was deleted before the lock was taken.
            ValueError: When the branch holds the start time of a rebase and no status from before it. The branch is
                not saved.
            InitializationError: When the branch moved to the rebase time and holds no schema hash. The branch is not
                saved.

        """
        if await self.rebase_gate.read_state(branch=branch) not in STOPPED_REBASE_STATES:
            return StoppedRebaseOutcome.NOTHING_TO_END
        async with self.rebase_locker.lock(branch=branch):
            outcome = await self.end(branch=branch, user_id=user_id)
        if outcome is not StoppedRebaseOutcome.NOTHING_TO_END:
            await self.refresh_announcer.announce()
        return outcome

    async def end(self, *, branch: Branch, user_id: str) -> StoppedRebaseOutcome:
        """End the rebase whose start time the branch holds, for a caller that holds only the rebase lock of the branch.

        The caller has read that no worker continues that rebase. The global locks that the rebase can have left are
        deleted when their holder is not an active worker, then the rebase is ended under the global graph lock.
        Neither is done when there is nothing to end.

        Raises:
            ValueError: When the branch holds the start time of a rebase and no status from before it. The branch is
                not saved.
            InitializationError: When the branch moved to the rebase time and holds no schema hash. The branch is not
                saved.

        """
        if branch.rebase_started_at is None:
            return StoppedRebaseOutcome.NOTHING_TO_END

        await self.lock_cleaner.clear_if_holder_dead(
            keys=[get_lock_cache_key(name=lock_name) for lock_name in GLOBAL_LOCKS_OF_A_REBASE]
        )
        async with self.lock_registry.global_graph_lock():
            return await self.end_under_graph_lock(branch=branch, user_id=user_id)

    async def end_under_graph_lock(self, *, branch: Branch, user_id: str) -> StoppedRebaseOutcome:
        """End the rebase whose start time the branch holds, for a caller that also holds the global graph lock.

        The branch object is changed and saved, unless there is nothing to end. A second call ends nothing.

        Raises:
            ValueError: When the branch holds the start time of a rebase and no status from before it. The branch is
                not saved.
            InitializationError: When the branch moved to the rebase time and holds no schema hash. The branch is not
                saved.

        """
        if branch.rebase_started_at is None:
            return StoppedRebaseOutcome.NOTHING_TO_END

        branched_from = Timestamp(branch.get_branched_from())
        # A rebase moves its branch only to a time at or after its start time, and a branch that has not moved holds an earlier time.
        if branched_from >= Timestamp(branch.rebase_started_at):
            schema_hash = branch.active_schema_hash
            await self.graph_rebaser.delete_closed_edges(branch=branch, at=branched_from)
            await self.graph_rebaser.remove_start_times(branch=branch)
            await self.state_store.open_unless_upgrade_needed(branch=branch, schema_hash=schema_hash, user_id=user_id)
            return StoppedRebaseOutcome.FINISHED

        await self.graph_rebaser.restore(branch=branch)
        await self.state_store.restore(branch=branch, user_id=user_id)
        return StoppedRebaseOutcome.STATUS_RESTORED
