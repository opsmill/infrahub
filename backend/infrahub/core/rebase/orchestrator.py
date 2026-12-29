from __future__ import annotations

from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
from infrahub.core.schema_change.replay.attribute_renames import get_attribute_renames
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import RebaseNotEndedError, ValidationError
from infrahub.lock import get_lock_cache_key

from .errors import RebaseEndedByAnotherWorkerError, RebaseRolledBackError
from .held_lock import hold_lock
from .refusals import (
    describe_diff_deleted_before_rebase,
    describe_diff_that_ends_before_rebase,
    describe_failed_rebase,
    describe_rebase_ended_by_another_worker,
    describe_work_left_out_of_finished_rebase,
)
from .registry_schema_keeper import RegistrySchemaKeeper
from .stopped_rebase_ender import StoppedRebaseOutcome

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from logging import Logger, LoggerAdapter

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.diff.diff_locker import DiffLocker
    from infrahub.core.diff.model.path import EnrichedDiffRoot, EnrichedDiffRootMetadata
    from infrahub.core.diff.update_requester import BranchDiffUpdateRequester
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.models import SchemaBranchHash
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema_change.protocols import MergeApplicationStore
    from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineageBuilder
    from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
    from infrahub.lock import InfrahubLockRegistry
    from infrahub.locks.cleaner import StaleLockCleaner

    from .gate import RebaseGate
    from .protocols import (
        BranchChangesReader,
        BranchMover,
        BranchRefreshAnnouncer,
        GraphRebaser,
        RebaseEnder,
        RebaseStateStore,
        SchemaGate,
        StepApplierBuilder,
        StoredDiffReader,
    )
    from .rebase_locker import RebaseLocker
    from .replaced_kind_deleter import ReplacedKindDeleter


@dataclass(frozen=True)
class RebaseResult:
    """What a rebase that succeeded did, for the work that follows it."""

    rebase_at: Timestamp
    """The rebase time, which is the `branched_from` of the branch after the rebase."""

    previous_branched_from: Timestamp
    """The `branched_from` of the branch from before the rebase."""

    branch_diff: EnrichedDiffRoot | None
    """The changes of the branch from before the rebase, or none when no event of the rebase is sent."""

    application_id: str | None
    """The ID of the application of the rebase, or none when the plan of the rebase had no step."""

    attributes_renamed_by_branch: Mapping[str, Mapping[str, str]]
    """The name on the branch of each attribute that the default branch names otherwise, by its kind and that other name."""

    attributes_renamed_by_default_branch: Mapping[str, Mapping[str, str]]
    """The name after the rebase of each attribute that the rebase renamed on the branch, by its kind and its earlier name."""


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
        diff_reader: StoredDiffReader,
        branch_changes_reader: BranchChangesReader,
        merge_applications: MergeApplicationStore,
        schema_gate: SchemaGate,
        build_step_applier: StepApplierBuilder,
        schema_manager: SchemaManager,
        lineage_builder: SchemaNameLineageBuilder,
        graph_rebaser: GraphRebaser,
        branched_from_mover: BranchMover,
        replaced_kind_deleter: ReplacedKindDeleter,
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
            diff_reader: Reads the diff of the branch again once the rebase holds the lock of that diff.
            merge_applications: Deletes the applications of the earlier rebases of the branch.
            schema_gate: Decides whether the schema changes and the data accept the rebase, and stores its application.
            build_step_applier: Builds the component that runs the steps, from the `branched_from` that the branch
                holds once the rebase lock is taken.
            schema_manager: Holds the schema of each branch in this process.
            lineage_builder: Follows the names that the steps give to the attributes.
            replaced_kind_deleter: Deletes the kinds that the branch stores and that the plan takes from the default
                branch.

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
        self.diff_reader = diff_reader
        self.branch_changes_reader = branch_changes_reader
        self.merge_applications = merge_applications
        self.schema_gate = schema_gate
        self.build_step_applier = build_step_applier
        self.schema_manager = schema_manager
        self.lineage_builder = lineage_builder
        self.graph_rebaser = graph_rebaser
        self.branched_from_mover = branched_from_mover
        self.replaced_kind_deleter = replaced_kind_deleter
        self.clock = clock
        self.log = log

    async def rebase(self, *, context: InfrahubContext, user_id: str) -> RebaseResult:
        """Rebase the branch on the default branch, at the end time of the diff that the rebase updates.

        The branch has the status `NEED_REBASE` from the start of the rebase until its end. A refusal, or an error
        before the application of the rebase is applied, leaves the branch as it was before the rebase; a rebase whose
        plan has no step has no application, and its branch is rebased once `branched_from` has moved. An error after
        that point does not undo the rebase: the last passes run again, and the result is returned when they succeed.
        The branch is then `OPEN`, or `NEED_UPGRADE_REBASE` when it had that status before the rebase. A cancellation
        after that point ends the rebase in the same way and is raised.

        When the end of a rebase that raised fails too, the branch keeps `NEED_REBASE` and the start time of the
        rebase, which the next rebase of the branch ends. The other workers are told to read the branches again once
        the status of the rebase is set, and once more when the rebase has ended, with or without an error.

        The rebase holds the lock of the diff of the branch from the read of the diff until its end, because its checks
        and its steps read the diff again and another update would replace it.

        Args:
            context: The context of the request that started the rebase.
            user_id: The account that the rebase runs as.

        Raises:
            StagedSchemaChangeApplyUnfinishedError: When an apply of the schema change staged on the branch runs, or
                stopped with its worker. The rebase has then deleted no lock and written nothing.
            ValidationError: When a rebase of the branch is running, when the start time of the rebase is not later
                than the `branched_from` of the branch, when the diff of the branch ends before the rebase started
                after two requests, or when that diff was deleted before the rebase held its lock.
            RebaseNotEndedError: When an earlier rebase of the branch stopped and could not be ended, or when this
                rebase failed after its first write to the graph and could not be ended.
            RebaseRolledBackError: When this rebase failed after its first write to the graph and was undone.
            RebaseEndedByAnotherWorkerError: When another worker ended this rebase before it was complete, which the
                merge watcher requests for a rebase whose worker misses its heartbeats.
            MergeSchemaChangesRefusedError: When a schema change of either branch refuses the rebase.
            MergeRefusedError: When a conflict needs a resolution for the branch or a change of the data, or when a
                node violates a constraint of the schema after the rebase.
            ImpactValidationError: When a validation of the schema changes or of the data could not run.
            BranchNotFoundError: When the branch was deleted before the rebase took the rebase lock of the branch.

        """
        # The recovery of an apply rolls back the edges that hold the time of the apply, and a rebase moves or deletes those edges.
        await self.apply_gate.refuse_unfinished_apply(branch_name=self.branch.name)
        await self.rebase_gate.refuse_rebase(branch=self.branch)

        await self.lock_cleaner.clear_if_holder_dead(
            keys=[
                *(get_lock_cache_key(name=lock_name) for lock_name in self.global_locks_to_clear),
                *self.diff_locker.get_cache_keys(
                    base_branch_name=self.default_branch.name, diff_branch_name=self.branch.name
                ),
            ]
        )
        async with self.rebase_locker.lock(branch=self.branch):
            if self.branch.rebase_started_at is not None:
                stopped_rebase_outcome = await self.stopped_rebase_ender.end(branch=self.branch, user_id=user_id)
                self.log.info(
                    f"Ended the rebase of branch '{self.branch.name}' that had stopped: {stopped_rebase_outcome.value}"
                )
                if stopped_rebase_outcome is StoppedRebaseOutcome.FINISHED:
                    self.log.warning(describe_work_left_out_of_finished_rebase(branch_name=self.branch.name))
            try:
                return await self._rebase_under_rebase_lock(context=context, user_id=user_id)
            finally:
                # Each end of the rebase, and the end of a stopped rebase before it, saves a status that the other workers have not read.
                await self._announce_end()

    async def _rebase_under_rebase_lock(self, *, context: InfrahubContext, user_id: str) -> RebaseResult:
        await self.merge_applications.delete_merge_applications(
            branch=self.branch.name, batch_size=SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
        )
        previous_branched_from = Timestamp(self.branch.get_branched_from())
        started_at = self.clock()
        await self.state_store.start(branch=self.branch, at=started_at)
        async with AsyncExitStack() as locks:
            try:
                await self.refresh_announcer.announce()
                await self.diff_update_requester.request(
                    base_branch=self.default_branch, diff_branch=self.branch, ends_at_or_after=started_at
                )
                await locks.enter_async_context(
                    hold_lock(
                        lock=self.diff_locker.acquire_lock(
                            target_branch_name=self.default_branch.name, source_branch_name=self.branch.name
                        ),
                        description=f"diff of branch '{self.branch.name}'",
                    )
                )
                diff = await self._read_diff(started_at=started_at)
                # The rebase time is the end time of the diff, so the rebase leaves out a change that either branch receives while it runs.
                rebase_at = diff.to_time
                # A diff update after the rebase replaces this diff, so the changes of the branch are read before the move.
                branch_diff = await self.branch_changes_reader.read(diff=diff)
                gate_result = await self.schema_gate.check(merge_at=rebase_at, user_id=user_id)
                await locks.enter_async_context(
                    hold_lock(lock=self.lock_registry.global_graph_lock(), description="whole graph")
                )
            # A cancelled rebase must give the branch its status back too.
            except BaseException as exc:
                # While the branch holds its start time, another end of the rebase can still close the application.
                await self._close_running_application(error=exc, user_id=user_id)
                await self._restore_state(user_id=user_id)
                raise
            with RegistrySchemaKeeper(
                schema_manager=self.schema_manager,
                branch_name=self.branch.name,
                schema_hash=self.branch.schema_hash,
            ) as schema_keeper:
                try:
                    await self._rebase_under_graph_lock(
                        gate_result=gate_result,
                        previous_branched_from=previous_branched_from,
                        rebase_at=rebase_at,
                        context=context,
                        user_id=user_id,
                    )
                # A cancellation can leave a part of the edges at the rebase time, so it needs the same end as an error.
                except BaseException as exc:
                    failure = await self._end_failed_rebase(
                        error=exc,
                        started_at=started_at,
                        rebase_at=rebase_at,
                        schema_keeper=schema_keeper,
                        user_id=user_id,
                    )
                    if not isinstance(exc, Exception):
                        raise
                    if failure is not None:
                        raise failure from exc
                    self.log.exception(
                        f"The rebase of branch '{self.branch.name}' raised an error once the branch was rebased. The "
                        "rebase was ended again without an error, so the work that follows a rebase runs"
                    )
        plan = gate_result.plan.plan
        return RebaseResult(
            rebase_at=rebase_at,
            previous_branched_from=previous_branched_from,
            branch_diff=branch_diff,
            application_id=gate_result.application_id,
            attributes_renamed_by_branch=get_attribute_renames(
                steps=plan.branch_on_default, lineage_builder=self.lineage_builder
            ),
            attributes_renamed_by_default_branch=get_attribute_renames(
                steps=plan.default_on_branch, lineage_builder=self.lineage_builder
            ),
        )

    async def _read_diff(self, *, started_at: Timestamp) -> EnrichedDiffRootMetadata:
        """Return the diff of the branch that the database holds, for a caller that holds the lock of that diff.

        Raises:
            ValidationError: When the diff was deleted after the rebase updated it, or ends before the rebase started.

        """
        diffs = await self.diff_reader.get_roots_metadata(
            diff_branch_names=[self.branch.name],
            base_branch_names=[self.default_branch.name],
            tracking_id=BranchTrackingId(name=self.branch.name),
        )
        if not diffs:
            raise ValidationError(describe_diff_deleted_before_rebase(branch_name=self.branch.name))
        diff = max(diffs, key=lambda stored: stored.to_time)
        # The end of a stopped rebase reads a time that is earlier than the start time as the one of an earlier rebase.
        if diff.to_time < started_at:
            raise ValidationError(describe_diff_that_ends_before_rebase(branch_name=self.branch.name))
        return diff

    async def _rebase_under_graph_lock(
        self,
        *,
        gate_result: MergeSchemaGateResult,
        previous_branched_from: Timestamp,
        rebase_at: Timestamp,
        context: InfrahubContext,
        user_id: str,
    ) -> None:
        """Move the branch to the rebase time and run the steps of the rebase on it, then open it."""
        step_applier = self.build_step_applier(branched_from=previous_branched_from)
        reading = await self.branched_from_mover.read_before_move(
            branch=self.branch, previous_branched_from=previous_branched_from, rebase_at=rebase_at
        )
        await self.graph_rebaser.move(branch=self.branch, at=rebase_at)
        await self.branched_from_mover.move(branch=self.branch, reading=reading, rebase_at=rebase_at, user_id=user_id)
        self.log.info("Branch graph rebased")

        # The migrations of the steps can read the branch from the cache, which must hold the `branched_from` that moved.
        self.state_store.cache_branch_object(branch=self.branch)
        await self.replaced_kind_deleter.delete(
            branch=self.branch, plan=gate_result.plan, at=rebase_at, user_id=user_id
        )
        await step_applier.apply(gate_result=gate_result, merge_at=rebase_at, context=context, user_id=user_id)

        await self.graph_rebaser.delete_closed_edges(branch=self.branch, at=rebase_at)
        await self.graph_rebaser.remove_start_times(branch=self.branch)
        await self.state_store.open(
            branch=self.branch, schema_hash=self._get_schema_hash(gate_result=gate_result), user_id=user_id
        )

    def _get_schema_hash(self, *, gate_result: MergeSchemaGateResult) -> SchemaBranchHash:
        """Return the hash of the schema that the final check loaded, or the one of the branch when no step ran."""
        if gate_result.application_id is None:
            return self.branch.active_schema_hash
        return self.schema_manager.get_schema_branch(name=self.branch.name).get_hash_full()

    async def _end_failed_rebase(
        self,
        *,
        error: BaseException,
        started_at: Timestamp,
        rebase_at: Timestamp,
        schema_keeper: RegistrySchemaKeeper,
        user_id: str,
    ) -> RebaseRolledBackError | RebaseEndedByAnotherWorkerError | RebaseNotEndedError | None:
        """End a rebase that raised under the global graph lock; raises nothing but cancellation.

        The branch object gets the values that the database holds, which tell how far the rebase went. When the
        database cannot be read, or the end fails, the branch keeps the start time of the rebase. When the branch no
        longer holds that start time, the rebase has ended: the write that opens the branch committed, or another
        worker ended the rebase, and this method ends nothing.

        Returns:
            The error to raise in place of `error`, which says whether the rebase was undone, was ended by another
            worker or could not be ended; none when the branch is rebased.

        """
        failure = describe_failed_rebase(branch_name=self.branch.name, error=error)
        is_registry_schema_stored = False
        try:
            await self.state_store.refresh(branch=self.branch)
            if self.branch.rebase_started_at != started_at.to_string():
                # Only the rebase that holds the start time moves the branch to its rebase time, and a rollback moves it back.
                is_registry_schema_stored = Timestamp(self.branch.get_branched_from()) == rebase_at
                if is_registry_schema_stored:
                    return None
                return RebaseEndedByAnotherWorkerError(
                    describe_rebase_ended_by_another_worker(branch_name=self.branch.name)
                )
            outcome = await self.stopped_rebase_ender.end_under_graph_lock(
                branch=self.branch, failure=failure, user_id=user_id
            )
            is_registry_schema_stored = True
        # The rebase is ended while its failure is handled, and an error of the end must not replace that failure.
        except Exception:
            self.log.exception(
                f"The rebase of branch '{self.branch.name}' failed and could not be ended; the next rebase of the "
                "branch ends it, and so does the merge watcher task"
            )
            return RebaseNotEndedError(failure.not_ended_text)
        finally:
            if not is_registry_schema_stored:
                await self._put_back_registry_schema(schema_keeper=schema_keeper)
        if outcome is StoppedRebaseOutcome.FINISHED:
            return None
        return RebaseRolledBackError(failure.rolled_back_text)

    async def _put_back_registry_schema(self, *, schema_keeper: RegistrySchemaKeeper) -> None:
        """Give this process the schema and the schema hash that it held for the branch before the steps.

        The next refresh of the branches then loads the stored schema when its hash is another one.
        """
        async with self.lock_registry.local_schema_lock():
            schema_keeper.put_back()
            self.state_store.cache_branch_object(
                branch=self.branch.model_copy(update={"schema_hash": schema_keeper.schema_hash})
            )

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

    async def _close_running_application(self, *, error: BaseException, user_id: str) -> None:
        """Set the application of a rebase that wrote nothing to the graph to rolled back; raises nothing but cancellation.

        An application that the refusal of the rebase closed keeps its status.
        """
        try:
            stored = await self.merge_applications.get_latest_merge_application(branch=self.branch.name)
            if stored is None or stored.application.status is not SchemaChangeApplicationStatus.RUNNING:
                return
            await self.merge_applications.close_merge_application(
                application_id=stored.application.uuid,
                status=SchemaChangeApplicationStatus.ROLLED_BACK,
                error=describe_failed_rebase(branch_name=self.branch.name, error=error).rolled_back_text,
                user_id=user_id,
            )
        # The application is closed while a failure of the rebase is handled, and an error of the database must not replace it.
        except Exception:
            self.log.exception(f"Could not close the application of the rebase of branch '{self.branch.name}'")

    async def _restore_state(self, *, user_id: str) -> None:
        """Give the branch the status that it had before the rebase; raises nothing but cancellation."""
        try:
            await self.state_store.restore(branch=self.branch, user_id=user_id)
        # The status is restored while a refusal or a failure of the rebase is handled, and an error of the database must not replace it.
        except Exception:
            self.log.exception(f"Could not restore the status of branch '{self.branch.name}' after its rebase ended")
