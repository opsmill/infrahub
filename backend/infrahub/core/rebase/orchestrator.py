from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.merge.rollback_handler import PreMergeState
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import ValidationError
from infrahub.lock import get_lock_cache_key

from .refusals import describe_diff_that_ends_before_rebase

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from logging import Logger, LoggerAdapter

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.diff.diff_locker import DiffLocker
    from infrahub.core.diff.merger.exclusion_plan import OwnerDiffResolution
    from infrahub.core.diff.model.path import EnrichedDiffRoot, EnrichedDiffRootMetadata
    from infrahub.core.diff.update_requester import BranchDiffUpdateRequester
    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
    from infrahub.lock import InfrahubLockRegistry
    from infrahub.locks.cleaner import StaleLockCleaner

    from .gate import RebaseGate
    from .protocols import (
        BranchChangesReader,
        BranchMover,
        BranchRefreshAnnouncer,
        ConflictChecker,
        GraphRebaser,
        RebaseEnder,
        RebaseStateStore,
        RollbackHandler,
        SchemaRebaser,
    )
    from .rebase_locker import RebaseLocker


@dataclass(frozen=True)
class RebaseResult:
    """What a rebase that succeeded did, for the work that follows it."""

    rebase_at: Timestamp
    """The rebase time, which is the `branched_from` of the branch after the rebase."""

    previous_branched_from: Timestamp
    """The `branched_from` of the branch from before the rebase."""

    branch_diff: EnrichedDiffRoot | None
    """The changes of the branch from before the rebase, or none when no event of the rebase is sent."""

    migrations: list[SchemaUpdateMigrationInfo]
    """The migrations that ran on the rebased branch."""


class RebaseOrchestrator:
    """Rebases one branch on the default branch, in an order that lets a rebase that fails or stops be undone or finished.

    The database sessions of the collaborators must not be in a transaction, because the passes over the edges of the
    branch commit in batches.
    """

    def __init__(
        self,
        *,
        branch: Branch,
        default_branch: Branch,
        apply_gate: StagedApplyGate,
        rebase_gate: RebaseGate,
        rebase_locker: RebaseLocker,
        stopped_rebase_ender: RebaseEnder,
        lock_cleaner: StaleLockCleaner,
        global_locks_to_clear: Sequence[str],
        lock_registry: InfrahubLockRegistry,
        diff_locker: DiffLocker,
        state_store: RebaseStateStore,
        refresh_announcer: BranchRefreshAnnouncer,
        diff_update_requester: BranchDiffUpdateRequester[EnrichedDiffRootMetadata],
        branch_changes_reader: BranchChangesReader,
        conflict_checker: ConflictChecker,
        schema_rebaser: SchemaRebaser,
        graph_rebaser: GraphRebaser,
        branched_from_mover: BranchMover,
        rollback_handler: RollbackHandler,
        clock: Callable[[], Timestamp],
        log: Logger | LoggerAdapter[Logger],
    ) -> None:
        """Build the orchestrator of the rebase of one branch.

        Args:
            branch: The branch to rebase. The rebase changes and saves this object, after it gave the object the
                values that the database holds once the rebase lock of the branch is taken.
            global_locks_to_clear: The names of the global locks that the rebase deletes before it starts, when their
                holder is not an active worker. Empty for a rebase that runs while other workers do, because the
                holder of such a lock can miss its heartbeats and still write the graph.

        """
        self.branch = branch
        self.default_branch = default_branch
        self.apply_gate = apply_gate
        self.rebase_gate = rebase_gate
        self.rebase_locker = rebase_locker
        self.stopped_rebase_ender = stopped_rebase_ender
        self.lock_cleaner = lock_cleaner
        self.global_locks_to_clear = global_locks_to_clear
        self.lock_registry = lock_registry
        self.diff_locker = diff_locker
        self.state_store = state_store
        self.refresh_announcer = refresh_announcer
        self.diff_update_requester = diff_update_requester
        self.branch_changes_reader = branch_changes_reader
        self.conflict_checker = conflict_checker
        self.schema_rebaser = schema_rebaser
        self.graph_rebaser = graph_rebaser
        self.branched_from_mover = branched_from_mover
        self.rollback_handler = rollback_handler
        self.clock = clock
        self.log = log

    async def rebase(self, *, context: InfrahubContext, user_id: str) -> RebaseResult:
        """Rebase the branch on the default branch, at the end time of the diff that the rebase updates.

        The branch has the status `NEED_REBASE` from the start of the rebase until its end. A refusal, or an error
        before the `branched_from` of the branch moves, leaves the branch as it was before the rebase. An error of the
        migrations, or an error that the move of `branched_from` raises after the database committed it, leaves the
        branch rebased, with the schema that it had before the rebase. The branch is then `OPEN`,
        or `NEED_UPGRADE_REBASE` when it had that status before the rebase. The other
        workers are told to read the branches again once the status of the rebase is set, and once more when the
        rebase has ended, with or without an error.

        Args:
            context: The context of the request that started the rebase.
            user_id: The account that the rebase runs as.

        Raises:
            StagedSchemaChangeApplyUnfinishedError: When an apply of the schema change staged on the branch runs, or
                stopped with its worker. The rebase has then deleted no lock and written nothing.
            ValidationError: When a rebase of the branch is running, when the start time of the rebase is not later
                than the `branched_from` of the branch, when the diff of the branch ends before the rebase started
                after two requests, when a conflict needs a resolution for the branch or a change of the data, or
                when a node violates a constraint of the schema after the rebase.
            BranchNotFoundError: When the branch was deleted before the rebase took the rebase lock of the branch.

        """
        # The recovery of an apply rolls back the edges that hold the time of the apply, and a rebase moves or deletes those edges.
        await self.apply_gate.refuse_unfinished_apply(branch_name=self.branch.name)
        await self.rebase_gate.refuse_rebase(branch=self.branch)

        await self.lock_cleaner.clear_if_holder_dead(
            keys=[
                *(get_lock_cache_key(name=lock_name) for lock_name in self.global_locks_to_clear),
                *self._get_diff_lock_keys(),
            ]
        )
        async with self.rebase_locker.lock(branch=self.branch):
            if self.branch.rebase_started_at is not None:
                stopped_rebase_outcome = await self.stopped_rebase_ender.end(branch=self.branch, user_id=user_id)
                self.log.info(
                    f"Ended the rebase of branch '{self.branch.name}' that had stopped: {stopped_rebase_outcome.value}"
                )
            try:
                return await self._rebase_under_rebase_lock(context=context, user_id=user_id)
            finally:
                # Each end of the rebase, and the end of a stopped rebase before it, saves a status that the other workers have not read.
                await self._announce_end()

    def _get_diff_lock_keys(self) -> list[str]:
        """Return the cache key of each of the two locks that an update of the diff of the branch holds."""
        return [
            get_lock_cache_key(
                name=self.diff_locker.get_lock_name(
                    base_branch_name=self.default_branch.name,
                    diff_branch_name=self.branch.name,
                    is_incremental=is_incremental,
                ),
                namespace=self.diff_locker.lock_namespace,
            )
            for is_incremental in (False, True)
        ]

    async def _rebase_under_rebase_lock(self, *, context: InfrahubContext, user_id: str) -> RebaseResult:
        previous_branched_from = Timestamp(self.branch.get_branched_from())
        started_at = self.clock()
        await self.state_store.start(branch=self.branch, at=started_at)
        graph_lock = self.lock_registry.global_graph_lock()
        try:
            await self.refresh_announcer.announce()
            diff = await self.diff_update_requester.request(
                base_branch=self.default_branch, diff_branch=self.branch, ends_at_or_after=started_at
            )
            # The end of a stopped rebase reads a `branched_from` that is earlier than the start time as a branch that has not moved.
            if diff.to_time < started_at:
                raise ValidationError(describe_diff_that_ends_before_rebase(branch_name=self.branch.name))
            # The rebase time is the end time of the diff, so the rebase leaves out a change that either branch receives while it runs.
            rebase_at = diff.to_time
            owner_list_resolutions = await self.conflict_checker.check(diff=diff)
            await self.schema_rebaser.validate_constraints(diff=diff)
            # A diff update after the rebase replaces this diff, so the changes of the branch are read before the move.
            branch_diff = await self.branch_changes_reader.read(diff=diff)
            await graph_lock.acquire()
        # A cancelled rebase must give the branch its status back too.
        except BaseException:
            await self._restore_state(user_id=user_id)
            raise
        try:
            migrations = await self._rebase_under_graph_lock(
                previous_branched_from=previous_branched_from,
                owner_list_resolutions=owner_list_resolutions,
                rebase_at=rebase_at,
                context=context,
                user_id=user_id,
            )
        finally:
            await graph_lock.release()
        return RebaseResult(
            rebase_at=rebase_at,
            previous_branched_from=previous_branched_from,
            branch_diff=branch_diff,
            migrations=migrations,
        )

    async def _rebase_under_graph_lock(
        self,
        *,
        previous_branched_from: Timestamp,
        owner_list_resolutions: list[OwnerDiffResolution],
        rebase_at: Timestamp,
        context: InfrahubContext,
        user_id: str,
    ) -> list[SchemaUpdateMigrationInfo]:
        """Move the branch to the rebase time and migrate it, then open it, and return the migrations that ran."""
        try:
            reading = await self.branched_from_mover.read_before_move(
                branch=self.branch,
                previous_branched_from=previous_branched_from,
                owner_list_resolutions=owner_list_resolutions,
                rebase_at=rebase_at,
            )
            schemas = await self.schema_rebaser.read_schemas_before_move()
        # A cancelled rebase must give the branch its status back too.
        except BaseException:
            await self._restore_state(user_id=user_id)
            raise

        state_before_move = PreMergeState(
            captured_at=rebase_at,
            target_schema_changed_at=self.branch.schema_changed_at,
            source_branched_from=previous_branched_from.to_string(),
        )
        try:
            await self.graph_rebaser.move(branch=self.branch, at=rebase_at)
            await self.branched_from_mover.move(
                branch=self.branch,
                reading=reading,
                previous_branched_from=previous_branched_from,
                rebase_at=rebase_at,
                user_id=user_id,
            )
        # A cancellation can leave a part of the edges at the rebase time, so it needs the same end as an error.
        except BaseException:
            await self._end_failed_move(state_before_move=state_before_move, rebase_at=rebase_at, user_id=user_id)
            raise
        self.log.info("Branch graph rebased")

        # The cache holds this object itself, since the schema update of the migrations changes its hash with the cached schema.
        self.state_store.cache_branch_object(branch=self.branch)

        try:
            migrations = await self.schema_rebaser.migrate(
                schemas=schemas, rebase_at=rebase_at, context=context, user_id=user_id
            )
        # A cancelled rebase whose branch moved must be finished too, because the branch otherwise refuses every write.
        except BaseException:
            await self._finish_moved_branch(user_id=user_id, failure="its migrations failed")
            raise
        await self.graph_rebaser.delete_closed_edges(branch=self.branch, at=rebase_at)
        await self.graph_rebaser.remove_start_times(branch=self.branch)
        await self.state_store.open(branch=self.branch, schema_hash=self.branch.active_schema_hash, user_id=user_id)
        return migrations

    async def _end_failed_move(self, *, state_before_move: PreMergeState, rebase_at: Timestamp, user_id: str) -> None:
        """Revert a move that failed, or finish the rebase when the database committed the move; raises nothing but cancellation.

        The branch object gets the values that the database holds. When the database cannot be read, nothing is
        reverted or finished, and the branch keeps the start time of the rebase.
        """
        try:
            await self.state_store.refresh(branch=self.branch)
        # The branch is read while the failure of the move is handled, and an error of the database must not replace that failure.
        except Exception:
            self.log.exception(
                f"The rebase of branch '{self.branch.name}' failed, and the branch could not be read from the "
                "database to find whether it moved to the rebase time; the next rebase of the branch ends this "
                "rebase, and so does the merge watcher task"
            )
            return
        # The database can commit the move of `branched_from` and the move still raise, and a rollback does not revert every write of that commit.
        if Timestamp(self.branch.get_branched_from()) == rebase_at:
            await self._finish_moved_branch(
                user_id=user_id, failure="the move of its `branched_from` was committed and raised an error"
            )
            return
        is_rolled_back = await self.rollback_handler.rollback(
            step_timestamps=[], pre_merge_state=state_before_move, application=None, user_id=user_id
        )
        if not is_rolled_back:
            self.log.error(
                f"The rebase of branch '{self.branch.name}' failed and its rollback did not complete; "
                "the next rebase of the branch ends this rebase"
            )

    async def _finish_moved_branch(self, *, user_id: str, failure: str) -> None:
        """Finish the rebase of a branch that moved to the rebase time, after a failure; raises nothing but cancellation.

        No graph migration of the branch follows, so a branch that an upgrade marked is not opened.

        Args:
            user_id: The account that the rebase runs as.
            failure: What failed after the branch moved, as the end of the sentence that is logged when the rebase
                cannot be finished.

        """
        try:
            await self.stopped_rebase_ender.end_under_graph_lock(branch=self.branch, user_id=user_id)
        # The rebase is finished while a failure is handled, and an error of the database must not replace that failure.
        except Exception:
            self.log.exception(f"Could not finish the rebase of branch '{self.branch.name}' after {failure}")

    async def _announce_end(self) -> None:
        """Tell the other workers to read the branches again once the rebase has ended; raises nothing but cancellation."""
        try:
            await self.refresh_announcer.announce()
        # The end is announced while the result or the error of the rebase is returned, and an error of the announcement must not replace either.
        except Exception:
            self.log.exception(
                f"Could not tell the other workers that the rebase of branch '{self.branch.name}' ended; each of them "
                "reads the status of the branch at its next refresh of the branches"
            )

    async def _restore_state(self, *, user_id: str) -> None:
        """Give the branch the status that it had before the rebase; raises nothing but cancellation."""
        try:
            await self.state_store.restore(branch=self.branch, user_id=user_id)
        # The status is restored while a refusal or a failure of the rebase is handled, and an error of the database must not replace it.
        except Exception:
            self.log.exception(f"Could not restore the status of branch '{self.branch.name}' after its rebase ended")
