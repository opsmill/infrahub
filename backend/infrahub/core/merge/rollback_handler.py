from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub import lock
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
from infrahub.lock import GLOBAL_SCHEMA_LOCK
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.diff.merger.merger import DiffMerger
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase
    from infrahub.log import InfrahubLogger

    from .application_closer import FailedMergeApplication, MergeApplicationCloser
    from .schema_realigner import DestinationSchemaRealigner
    from .write_blocker import MergeWriteBlocker


@dataclass(frozen=True)
class PreMergeState:
    """State captured once the merge holds the graph lock, before it writes anything.

    The rollback reverts every destination write at or after ``captured_at`` and restores the source branch's
    ``branched_from``. It restores the captured ``schema_changed_at`` when it saves the destination hash recomputed
    after the revert.
    """

    captured_at: Timestamp
    destination_schema_changed_at: str | None
    source_branched_from: str | None


class MergeRollbackHandler:
    """Best-effort in-process rollback of a failed merge.

    The graph revert is the same range rollback out-of-process recovery uses, keyed on the merge
    start. On top of it this handler realigns the destination's stored schema hash and schema
    registry with the schema stored after the revert, closes the application of the merge, restores
    the source branch, and lifts the write protection.

    Returns True when every sub-step up to the restore of the branch to OPEN succeeds; a failure to lift
    the write protection after that is logged and left to the periodic scan. On a failure of an earlier
    sub-step it returns False and leaves the partially-recovered state for out-of-process recovery (or
    an operator) to reconcile. Never raises.
    """

    def __init__(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        destination_branch: Branch,
        diff_merger: DiffMerger,
        merge_write_blocker: MergeWriteBlocker,
        schema_manager: SchemaManager,
        schema_realigner: DestinationSchemaRealigner,
        application_closer: MergeApplicationCloser,
        logger: InfrahubLogger | None = None,
    ) -> None:
        self.db = db
        self.source_branch = source_branch
        self.destination_branch = destination_branch
        self.diff_merger = diff_merger
        self.merge_write_blocker = merge_write_blocker
        self.schema_manager = schema_manager
        self.schema_realigner = schema_realigner
        self.application_closer = application_closer
        self.log = logger or get_logger()

    async def rollback(
        self,
        *,
        step_timestamps: Sequence[Timestamp],
        pre_merge_state: PreMergeState,
        application: FailedMergeApplication | None,
        user_id: str,
    ) -> bool:
        """Revert a failed merge and close its application, then reopen the source branch and lift the write protection.

        The graph revert, the schema realignment and the close of the application run under the global schema lock, so
        that no schema load writes the destination, or takes a version after the schema changes that the merge wrote
        on it, while they run. When one of them fails, the application is closed as failed.

        Args:
            step_timestamps: The timestamp of each step of the merge that started.
            pre_merge_state: State captured once the merge held the graph lock.
            application: The application of the merge, or none when the merge has none or it could not be read.
            user_id: User recorded on the branches and the application that the rollback saves.

        Returns:
            True when the branch is back to OPEN. False when a part of the rollback failed, leaving the branch for
            out-of-process recovery to complete.

        """
        try:
            # Only the global lock: this process's schema lock is taken around the registry update alone, so local
            # refreshes are not held up during the revert.
            async with lock.registry.get(name=GLOBAL_SCHEMA_LOCK):
                reverted = await self._revert_destination(
                    step_timestamps=step_timestamps,
                    pre_merge_state=pre_merge_state,
                    user_id=user_id,
                ) and await self._close_reverted_application(application=application, user_id=user_id)
        except Exception:
            self.log.exception("Schema lock failed during merge rollback")
            reverted = False
        if not reverted:
            await self._close_failed_application(application=application, user_id=user_id)
            return False

        try:
            self.source_branch.branched_from = pre_merge_state.source_branched_from
            self.source_branch.status = BranchStatus.OPEN
            await self.source_branch.save(db=self.db, user_id=user_id)
            # The merge shares this object, so the cache gets a copy.
            registry.refresh_cached_branch(self.source_branch.model_copy(deep=True))
        except Exception:
            # The write protection is still set, so no write reaches the reverted default branch before a recovery reverts it again.
            self.log.exception("Branch state restore failed during merge rollback")
            return False

        try:
            await self.merge_write_blocker.delete()
        except Exception:
            # The graph is reverted and no branch is merging, so the periodic scan lifts the protection that stays.
            self.log.exception("Could not lift the write protection after the merge rollback")

        self.log.info(f"Merge rollback completed; branch '{self.source_branch.name}' returned to OPEN")

        return True

    async def _close_reverted_application(self, application: FailedMergeApplication | None, user_id: str) -> bool:
        """Close the application of the reverted merge, and return False when that failed, after logging it."""
        if application is None:
            return True
        try:
            await self.application_closer.close(
                application=application.record,
                status=application.reverted_status,
                error=application.reverted_error,
                user_id=user_id,
            )
        # A failed close leaves the rollback incomplete for the recovery, and must not replace the error of the merge.
        except Exception:
            self.log.exception("Could not close the application of the merge during merge rollback")
            return False
        return True

    async def _close_failed_application(self, application: FailedMergeApplication | None, user_id: str) -> None:
        """Close the application of a merge that was not rolled back as failed; raises nothing but cancellation."""
        if application is None:
            return
        try:
            await self.application_closer.close(
                application=application.record,
                status=SchemaChangeApplicationStatus.FAILED,
                error=application.failed_error,
                user_id=user_id,
            )
        # The recovery closes the application that this close leaves open, and the error of the merge must stay.
        except Exception:
            self.log.exception("Could not close the application of the merge that was not rolled back")

    async def _revert_destination(
        self,
        *,
        step_timestamps: Sequence[Timestamp],
        pre_merge_state: PreMergeState,
        user_id: str,
    ) -> bool:
        """Revert the destination's graph and realign its schema metadata with the database.

        The schema metadata is realigned only when the graph merge began writing, which precedes every step that saves
        the schema and makes the range revert cover schema writes. A merge refused before writing anything leaves the
        stored hash, its timestamp and the schema registry as they are.

        Returns:
            True when the revert and the realignment succeeded; False when one failed, after logging it.

        """
        try:
            await self.diff_merger.rollback(
                merge_started_at=pre_merge_state.captured_at, step_timestamps=step_timestamps
            )
        except Exception:
            self.log.exception("Graph rollback failed during merge rollback")
            return False

        if not self.diff_merger.merge_started:
            return True
        try:
            await self._realign_destination_schema(pre_merge_state=pre_merge_state, user_id=user_id)
        except Exception:
            # Hold the write protection (leave the branch MERGING + key set) rather than reopening on a
            # partially-recovered state, so the failure is handled by recovery instead of allowing writes.
            self.log.exception("Registry restore failed during merge rollback")
            return False
        return True

    async def _realign_destination_schema(self, pre_merge_state: PreMergeState, user_id: str) -> None:
        """Realign the destination's database schema metadata, then set the registry and the shared branch from it."""
        realigned = await self.schema_realigner.realign(
            branch_name=self.destination_branch.name,
            captured_schema_changed_at=pre_merge_state.destination_schema_changed_at,
            user_id=user_id,
        )
        async with lock.registry.local_schema_lock():
            self.schema_manager.set_schema_branch(name=realigned.branch.name, schema=realigned.schema)
            # The merge collaborators share this branch object.
            self.destination_branch.schema_hash = realigned.branch.schema_hash
            self.destination_branch.schema_changed_at = realigned.branch.schema_changed_at
            registry.refresh_cached_branch(realigned.branch)
