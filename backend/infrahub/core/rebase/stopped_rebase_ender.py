from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

from infrahub.core.merge.application_closer import FailedMergeApplication
from infrahub.core.merge.rollback_handler import PreMergeState
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import RebaseNotEndedError
from infrahub.lock import get_lock_cache_key

from .constants import GLOBAL_LOCKS_OF_A_REBASE
from .gate import STOPPED_REBASE_STATES
from .refusals import REBASE_STOPPED_FAILURE

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.diff.diff_locker import DiffLocker
    from infrahub.core.models import SchemaBranchHash
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
    from infrahub.core.schema_change.protocols import MergeApplicationStore, StoredSchemaReader
    from infrahub.lock import InfrahubLockRegistry
    from infrahub.locks.cleaner import StaleLockCleaner

    from .gate import RebaseGate
    from .protocols import BranchRefreshAnnouncer, GraphRebaser, RebaseStateStore, RollbackHandlerBuilder
    from .rebase_locker import RebaseLocker
    from .refusals import RebaseFailure


class StoppedRebaseOutcome(Enum):
    """What the end of a stopped rebase did to the branch."""

    ROLLED_BACK = "rolled_back"
    """The rollback of the rebase reverted what the rebase wrote in the graph and in the schema of the branch."""

    FINISHED = "finished"
    """The branch had all that the rebase gives it, so the last passes over its edges ran and it left `NEED_REBASE`.

    The branch is `OPEN`, or `NEED_UPGRADE_REBASE` when that was its status from before the rebase.
    """

    STATUS_RESTORED = "status_restored"
    """The rebase had no application and the branch had not moved, so the start times of its edges and its status were set back."""

    NOTHING_TO_END = "nothing_to_end"
    """The branch holds no start time of a rebase, and nothing was written."""


class StoppedRebaseEnder:
    """Ends a rebase that no worker continues, so that the branch leaves the status that the rebase gave it.

    This is a rebase whose worker stopped, or a rebase that raised an error. A rebase that has an application is
    finished once the application is applied, and rolled back before that. A rebase that has none changes no schema: it
    is finished once the branch moved to the rebase time, and undone before that. No step and no graph migration runs,
    so a finished branch that an upgrade marked keeps `NEED_UPGRADE_REBASE`.
    """

    def __init__(
        self,
        *,
        rebase_gate: RebaseGate,
        rebase_locker: RebaseLocker,
        lock_cleaner: StaleLockCleaner,
        lock_registry: InfrahubLockRegistry,
        diff_locker: DiffLocker,
        default_branch_name: str,
        refresh_announcer: BranchRefreshAnnouncer,
        graph_rebaser: GraphRebaser,
        state_store: RebaseStateStore,
        merge_applications: MergeApplicationStore,
        build_rollback_handler: RollbackHandlerBuilder,
        schema_reader: StoredSchemaReader,
        schema_manager: SchemaManager,
    ) -> None:
        """Build the ender.

        Args:
            merge_applications: Reads the applications of the rebases.
            build_rollback_handler: Builds the handler that reverts the rebase of the branch that the ender is given.
            schema_reader: Reads the schema that the steps of a rebase stored for its branch.
            schema_manager: Holds the schema of each branch in this process.

        """
        self.rebase_gate = rebase_gate
        self.rebase_locker = rebase_locker
        self.lock_cleaner = lock_cleaner
        self.lock_registry = lock_registry
        self.diff_locker = diff_locker
        self.default_branch_name = default_branch_name
        self.refresh_announcer = refresh_announcer
        self.graph_rebaser = graph_rebaser
        self.state_store = state_store
        self.merge_applications = merge_applications
        self.build_rollback_handler = build_rollback_handler
        self.schema_reader = schema_reader
        self.schema_manager = schema_manager

    async def end_if_stopped(self, *, branch: Branch, user_id: str) -> StoppedRebaseOutcome:
        """End the rebase of the branch when it stopped, for a caller that holds no lock, and return what was done.

        Nothing is ended while a worker runs the rebase, or when the branch object holds no start time of a rebase.
        Otherwise the rebase is ended under the rebase lock of the branch, once the branch object has the values that
        the database holds. The other workers are told to read the branches again when something was ended.

        Raises:
            BranchNotFoundError: When the branch was deleted before the lock was taken.
            ValueError: When the branch holds the start time of a rebase and no status from before it. The branch is
                not saved.
            InitializationError: When the rebase had no application, the branch moved to the rebase time and holds no
                schema hash. The branch is not saved.
            RebaseNotEndedError: When a part of the rollback failed. The branch keeps the start time of the
                rebase, so that another end rolls it back.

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

        The caller has read that no worker continues that rebase. The global locks and the locks of the diff of the
        branch that the rebase can have left are deleted when their holder is not an active worker, then the rebase is
        ended under the global graph lock.
        Neither is done when there is nothing to end.

        Raises:
            ValueError: When the branch holds the start time of a rebase and no status from before it. The branch is
                not saved.
            InitializationError: When the rebase had no application, the branch moved to the rebase time and holds no
                schema hash. The branch is not saved.
            RebaseNotEndedError: When a part of the rollback failed. The branch keeps the start time of the
                rebase, so that another end rolls it back.

        """
        if branch.rebase_started_at is None:
            return StoppedRebaseOutcome.NOTHING_TO_END

        await self.lock_cleaner.clear_if_holder_dead(
            keys=[
                *(get_lock_cache_key(name=lock_name) for lock_name in GLOBAL_LOCKS_OF_A_REBASE),
                *self.diff_locker.get_cache_keys(
                    base_branch_name=self.default_branch_name, diff_branch_name=branch.name
                ),
            ]
        )
        async with self.lock_registry.global_graph_lock():
            return await self.end_under_graph_lock(branch=branch, failure=REBASE_STOPPED_FAILURE, user_id=user_id)

    async def end_under_graph_lock(
        self, *, branch: Branch, failure: RebaseFailure, user_id: str
    ) -> StoppedRebaseOutcome:
        """End the rebase whose start time the branch holds, for a caller that also holds the global graph lock.

        The branch object is changed and saved, unless there is nothing to end. A second call ends nothing.

        Args:
            failure: What failed in the rebase, which the application of a rebase that is rolled back stores.

        Raises:
            ValueError: When the branch holds the start time of a rebase and no status from before it. The branch is
                not saved.
            InitializationError: When the rebase had no application, the branch moved to the rebase time and holds no
                schema hash. The branch is not saved.
            RebaseNotEndedError: When a part of the rollback failed. The branch keeps the start time of the
                rebase, so that another end rolls it back.

        """
        if branch.rebase_started_at is None:
            return StoppedRebaseOutcome.NOTHING_TO_END

        application = await self._read_application(branch=branch)
        if application is not None:
            if application.application.status is SchemaChangeApplicationStatus.APPLIED:
                return await self._finish(
                    branch=branch, schema_hash=await self._load_stored_schema(branch=branch), user_id=user_id
                )
            return await self._roll_back(branch=branch, application=application, failure=failure, user_id=user_id)

        # A rebase moves its branch only to a time at or after its start time, and a branch that has not moved holds an earlier time.
        if Timestamp(branch.get_branched_from()) >= Timestamp(branch.rebase_started_at):
            return await self._finish(branch=branch, schema_hash=branch.active_schema_hash, user_id=user_id)

        await self.graph_rebaser.restore(branch=branch)
        await self.state_store.restore(branch=branch, user_id=user_id)
        return StoppedRebaseOutcome.STATUS_RESTORED

    async def _read_application(self, *, branch: Branch) -> MergeApplicationRecord | None:
        """Return the application of the rebase whose start time the branch holds, or none when that rebase stored none."""
        application = await self.merge_applications.get_latest_merge_application(branch=branch.name)
        # The time of a rebase is never before its start, so an earlier time is the one of an earlier rebase.
        if application is None or Timestamp(application.application.at) < Timestamp(branch.rebase_started_at):
            return None
        return application

    async def _load_stored_schema(self, *, branch: Branch) -> SchemaBranchHash:
        """Load the schema that the steps stored for the branch into this process, and return its hash."""
        schema = await self.schema_reader.load_schema(branch=branch)
        async with self.lock_registry.local_schema_lock():
            self.schema_manager.set_schema_branch(name=branch.name, schema=schema)
        return schema.get_hash_full()

    async def _finish(self, *, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> StoppedRebaseOutcome:
        rebase_at = Timestamp(branch.get_branched_from())
        await self.graph_rebaser.delete_closed_edges(branch=branch, at=rebase_at)
        await self.graph_rebaser.remove_start_times(branch=branch)
        await self.state_store.open_unless_upgrade_needed(branch=branch, schema_hash=schema_hash, user_id=user_id)
        return StoppedRebaseOutcome.FINISHED

    async def _roll_back(
        self, *, branch: Branch, application: MergeApplicationRecord, failure: RebaseFailure, user_id: str
    ) -> StoppedRebaseOutcome:
        """Revert a rebase whose application is not applied, and give the branch the state from before the rebase.

        Raises:
            ValueError: When the application holds no `branched_from` from before the rebase. Nothing is reverted.
            RebaseNotEndedError: When a part of the rollback failed.

        """
        branched_from = application.application.branched_from
        if branched_from is None:
            raise ValueError(
                f"The application of the rebase of branch '{branch.name}' holds no `branched_from` from before the rebase"
            )
        is_rolled_back = await self.build_rollback_handler(
            branch=branch, branched_from=Timestamp(branched_from)
        ).rollback(
            step_timestamps=application.step_timestamps,
            pre_merge_state=PreMergeState(
                captured_at=Timestamp(application.application.at),
                # No step writes this property of the branch, so the branch still holds the value from before the rebase.
                target_schema_changed_at=branch.schema_changed_at,
                source_branched_from=branched_from,
            ),
            application=FailedMergeApplication(
                record=application,
                reverted_status=SchemaChangeApplicationStatus.ROLLED_BACK,
                reverted_error=failure.rolled_back_text,
                failed_error=failure.not_rolled_back_text,
            ),
            user_id=user_id,
        )
        if not is_rolled_back:
            raise RebaseNotEndedError(f"Branch '{branch.name}': {failure.not_rolled_back_text}")
        return StoppedRebaseOutcome.ROLLED_BACK
