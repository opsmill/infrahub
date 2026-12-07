from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.filters import BranchListFilters
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.diff.diff_locker import DiffLocker
from infrahub.core.manager import NodeManager
from infrahub.core.protocols import CoreProposedChange
from infrahub.core.query.rollback import RollbackScope
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
from infrahub.core.timestamp import Timestamp
from infrahub.lock import GLOBAL_GRAPH_LOCK, GLOBAL_SCHEMA_LOCK, LOCK_PREFIX
from infrahub.log import get_logger
from infrahub.proposed_change.constants import ProposedChangeState

from .merge_locker import MERGE_LOCK_KEY
from .write_blocker import MalformedMergeProtectionError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.rollback import GraphRollbacker
    from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
    from infrahub.core.schema_change.protocols import MergeApplicationStore
    from infrahub.database import InfrahubDatabase
    from infrahub.locks.cleaner import StaleLockCleaner
    from infrahub.services.adapters.cache import InfrahubCache

    from .failure_identifier import MergeFailureIdentifier
    from .schema_realigner import DestinationSchemaRealigner
    from .write_blocker import MergeWriteBlocker

log = get_logger()

MERGE_RECOVERED_ERROR = "The merge did not end, and the merge recovery rolled it back."

RECOVERED_APPLICATION_STATUSES = frozenset(
    {
        SchemaChangeApplicationStatus.RUNNING,
        SchemaChangeApplicationStatus.APPLIED,
        SchemaChangeApplicationStatus.FAILED,
    }
)
"""The statuses of the application of a merge whose writes the graph can still hold."""


class RecoveryOutcome(Enum):
    NOTHING_TO_RECOVER = "nothing_to_recover"
    RECOVERABLE = "recoverable"
    RECOVERED = "recovered"
    ORPHANED_CLEARED = "orphaned_cleared"
    FAILED = "failed"


@dataclass(frozen=True)
class RecoveryReport:
    outcome: RecoveryOutcome
    branch: str | None
    proposed_change: str | None
    merge_started_at: str | None


class MergeFailureRecoverer:
    """Reverse a failed branch merge and return the system to a writable state.

    A merge that dies mid-flight leaves the default branch partially merged and write-protected.
    ``recover`` finds that branch, reverses the partial merge with the range rollback, sets the
    application of the merge to rolled back, resets any associated proposed change and then the
    branch to ``OPEN``, and lifts the write protection. It is idempotent. A run interrupted before
    the write protection is lifted leaves the branch flagged so a re-run re-detects it, re-runs the
    rollback (a no-op) and finishes the reset.
    """

    def __init__(
        self,
        db: InfrahubDatabase,
        merge_write_blocker: MergeWriteBlocker,
        identifier: MergeFailureIdentifier,
        default_branch: Branch,
        cache: InfrahubCache,
        rollbacker: GraphRollbacker,
        schema_realigner: DestinationSchemaRealigner,
        lock_cleaner: StaleLockCleaner,
        diff_locker: DiffLocker,
        merge_applications: MergeApplicationStore,
    ) -> None:
        self.db = db
        self.merge_write_blocker = merge_write_blocker
        self.identifier = identifier
        self.default_branch = default_branch
        self.cache = cache
        self.rollbacker = rollbacker
        self.schema_realigner = schema_realigner
        self.lock_cleaner = lock_cleaner
        self.diff_locker = diff_locker
        self.merge_applications = merge_applications

    async def preview(self, *, force: bool = False, branch_name: str | None = None) -> RecoveryReport:
        """Report whether a failed merge can be recovered, making no changes.

        Read-only: it never lifts write protection or touches a branch. When a recoverable branch is
        found it reports ``RECOVERABLE`` with the branch, its merge start and any associated proposed
        change so an operator can decide; otherwise it reports ``NOTHING_TO_RECOVER``.
        """
        recoverable = await self._find_recoverable(force=force, branch_name=branch_name)
        if recoverable is None:
            return RecoveryReport(
                outcome=RecoveryOutcome.NOTHING_TO_RECOVER, branch=None, proposed_change=None, merge_started_at=None
            )

        branch, proposed_change = recoverable
        return RecoveryReport(
            outcome=RecoveryOutcome.RECOVERABLE,
            branch=branch.name,
            proposed_change=proposed_change.get_id() if proposed_change else None,
            merge_started_at=branch.merge_started_at,
        )

    async def recover(self, *, force: bool = False, branch_name: str | None = None) -> RecoveryReport:
        """Recover the failed merge.

        Recovery always acts on a branch already flagged ``MERGE_FAILED``. It also acts on a branch
        stuck in ``MERGING`` when the merge is provably dead, and with ``force`` on one with an absent
        merge lock.

        When nothing needs recovering, clears a stale write-protection cache key if one names a branch
        that no longer exists (``ORPHANED_CLEARED``) or reports ``NOTHING_TO_RECOVER`` otherwise. On a
        recoverable branch, rolls the merge back at its start and at the timestamp of each of its
        steps that started, sets its application to rolled back, resets the proposed change and the
        branch to ``OPEN`` and lifts the write protection, returning ``RECOVERED`` or ``FAILED``.
        """
        recoverable = await self._find_recoverable(force=force, branch_name=branch_name)
        if recoverable is None:
            # A named branch that is not recoverable leaves any cache key belonging to another branch
            # in place; only auto-detect mode may clear an orphaned cache key.
            if branch_name is not None:
                return RecoveryReport(
                    outcome=RecoveryOutcome.NOTHING_TO_RECOVER, branch=None, proposed_change=None, merge_started_at=None
                )
            return await self._clear_orphaned_or_nothing()

        branch, proposed_change = recoverable
        merge_started_at = branch.merge_started_at
        proposed_change_id = proposed_change.get_id() if proposed_change else None

        log.info(
            "merge.recovery.started",
            branch=branch.name,
            merge_started_at=merge_started_at,
            proposed_change=proposed_change_id,
        )
        started_at = time.monotonic()
        try:
            # The steps of the merge are read before the rollback, which needs the timestamp of each one.
            application = await self._read_application(branch=branch)
            await self._rollback(
                merge_started_at=merge_started_at,
                step_timestamps=application.step_timestamps if application is not None else (),
            )
            await self._roll_application_back(application=application)
            # Restore the destination schema metadata right after the graph rollback so a failure here
            # leaves the branch flagged and a re-run is idempotent.
            await self._restore_destination_schema_metadata(branch=branch)
            # Reset the proposed change before the branch in case a later step fails, the branch stays
            # flagged so a re-run re-detects it and completes.
            await self._reset_proposed_change(proposed_change=proposed_change)
            # Drop the stale merge lock while protection is still up, so this unconditional delete can
            # only hit the dead worker's lock, not a lock for a fresh merge.
            await self._release_merge_lock()
            # Clear the branch/global locks the dead merge leaked, while protection is still up. Unlike
            # the merge lock these may be legitimately held by a live flow, so a liveness check guards
            # each delete.
            await self._clear_stale_locks(branch=branch)
            await self._reset_branch(branch=branch)
            # Lift the write protection last, so a failure earlier in the sequence leaves it in place.
            await self.merge_write_blocker.delete()
        except Exception as exc:
            log.error("merge.recovery.failed", branch=branch.name, error=str(exc), exc_info=True)
            return RecoveryReport(
                outcome=RecoveryOutcome.FAILED,
                branch=branch.name,
                proposed_change=proposed_change_id,
                merge_started_at=merge_started_at,
            )

        log.info(
            "merge.recovery.completed",
            branch=branch.name,
            proposed_change=proposed_change_id,
            duration_ms=int((time.monotonic() - started_at) * 1000),
        )
        return RecoveryReport(
            outcome=RecoveryOutcome.RECOVERED,
            branch=branch.name,
            proposed_change=proposed_change_id,
            merge_started_at=merge_started_at,
        )

    async def _find_recoverable(
        self, *, force: bool, branch_name: str | None
    ) -> tuple[Branch, CoreProposedChange | None] | None:
        """Return the recoverable branch and its associated proposed change, or ``None`` if none.

        Shared by the read-only preview and the mutating recovery so both agree on what is
        recoverable; the caller decides whether to act on the returned live objects.
        """
        branch = await self._find_recoverable_branch(force=force, branch_name=branch_name)
        if branch is None:
            return None
        proposed_change = await self._find_proposed_change(branch_name=branch.name)
        return branch, proposed_change

    async def _find_recoverable_branch(self, *, force: bool, branch_name: str | None) -> Branch | None:
        """Return the branch whose failed merge must be recovered, or ``None`` if none is found.

        A branch recorded ``MERGE_FAILED`` is always recoverable. A branch still ``MERGING`` is
        recoverable when its merge is provably dead — the merge lock is held by a worker that is no
        longer active and the grace period has passed. A ``MERGING`` branch whose lock holder is a live
        worker is a healthy merge and is left untouched.

        A ``MERGING`` branch with no lock is ambiguous and is gated behind ``force``. The missing lock
        could be caused by a cache flush during a healthy merge.
        """
        branches = await Branch.get_list(
            db=self.db,
            branch_filters=BranchListFilters(statuses=[BranchStatus.MERGE_FAILED, BranchStatus.MERGING]),
        )
        if branch_name is not None:
            branches = [b for b in branches if b.name == branch_name]

        failed = next((b for b in branches if b.status == BranchStatus.MERGE_FAILED), None)
        if failed is not None:
            return failed

        merging = [b for b in branches if b.status == BranchStatus.MERGING]
        if not merging:
            return None

        now = Timestamp()
        for branch in merging:
            if await self.identifier.should_mark_as_failed_merge(branch=branch, now=now):
                return branch
            if force and await self.identifier.merge_lock_holder() is None:
                return branch
        return None

    async def _clear_orphaned_or_nothing(self) -> RecoveryReport:
        """Clear a stale write-protection cache key when no merge still owns it.

        A key naming a branch still ``MERGING`` is left in place. A key is stale and dropped when its
        branch was removed out-of-band, is malformed with no identifiable branch, or is already
        ``OPEN``. A cache read error propagates rather than dropping a key whose value could not be read.
        """
        try:
            protection = await self.merge_write_blocker.get()
        except MalformedMergeProtectionError:
            # A present-but-unparseable cache key names no branch to recover but still blocks writes; drop it.
            log.warning("merge.recovery.orphaned_cleared")
            await self.merge_write_blocker.delete()
            return RecoveryReport(
                outcome=RecoveryOutcome.ORPHANED_CLEARED, branch=None, proposed_change=None, merge_started_at=None
            )

        if protection is None:
            return RecoveryReport(
                outcome=RecoveryOutcome.NOTHING_TO_RECOVER, branch=None, proposed_change=None, merge_started_at=None
            )

        existing = await Branch.get_list(db=self.db, name=protection.branch)
        branch = existing[0] if existing else None
        if branch is not None and branch.status == BranchStatus.MERGING:
            # A live in-progress merge (or an ambiguous absent-lock merge not auto-recovered) still owns
            # the key. A MERGE_FAILED branch would have been recovered before reaching here.
            return RecoveryReport(
                outcome=RecoveryOutcome.NOTHING_TO_RECOVER, branch=None, proposed_change=None, merge_started_at=None
            )

        log.warning("merge.recovery.orphaned_cleared", branch=protection.branch)
        await self.merge_write_blocker.delete()
        return RecoveryReport(
            outcome=RecoveryOutcome.ORPHANED_CLEARED,
            branch=protection.branch,
            proposed_change=None,
            merge_started_at=None,
        )

    async def _read_application(self, branch: Branch) -> MergeApplicationRecord | None:
        """Return the application of the merge that the branch started, with its steps, or none.

        A merge of an earlier branch that had the same name started at another time, so it is not returned.
        """
        if branch.merge_started_at is None:
            return None
        return await self.merge_applications.get_merge_application(
            source_branch=branch.name, merge_at=Timestamp(branch.merge_started_at)
        )

    async def _rollback(self, merge_started_at: str | None, step_timestamps: Sequence[Timestamp]) -> None:
        """Reverse every default-branch write stamped at or after the merge start.

        Scoped to the default branch (the only merge target) and keyed on the merge start; the write
        block guarantees the merge owned every default-branch write in that window, so a range revert
        restores the pre-merge graph and per-node metadata. A missing timestamp means the cache key
        predates the recorded merge start and there is nothing to reverse.

        Args:
            step_timestamps: The timestamp of each step of the merge that started; the writes on the
                global branch and the vertex metadata are reversed only at the merge start and at
                these timestamps.

        """
        if merge_started_at is None:
            return
        await self.rollbacker.rollback(
            target_branch=self.default_branch,
            ats=[Timestamp(merge_started_at), *step_timestamps],
            scope=RollbackScope.SINCE_TIMESTAMP,
        )

    async def _roll_application_back(self, application: MergeApplicationRecord | None) -> None:
        """Set the application of the merge and its steps to rolled back, once the graph is reverted.

        The schema changes that the merge wrote on the default branch are deleted first, and the steps are linked
        again to the schema changes of the branch. An application that the checks before the merge refused, or that
        an earlier run rolled back, is left as it is.
        """
        if application is None or application.application.status not in RECOVERED_APPLICATION_STATUSES:
            return
        application_id = application.application.uuid
        # The status does not say whether the merge wrote its schema changes on the default branch once it is failed.
        await self.merge_applications.undo_merge_completion(application_id=application_id)
        await self.merge_applications.close_merge_application(
            application_id=application_id,
            status=SchemaChangeApplicationStatus.ROLLED_BACK,
            error=application.application.error or MERGE_RECOVERED_ERROR,
            user_id=SYSTEM_USER_ID,
        )

    async def _reset_branch(self, branch: Branch) -> None:
        branch.status = BranchStatus.OPEN
        await branch.save(db=self.db)
        registry.refresh_cached_branch(branch)

    async def _restore_destination_schema_metadata(self, branch: Branch) -> None:
        """Realign the destination's database schema metadata with the rolled-back graph, then cache the branch."""
        realigned = await self.schema_realigner.realign(
            branch_name=self.default_branch.name,
            captured_schema_changed_at=branch.pre_merge_destination_schema_changed_at,
        )
        self.default_branch = realigned.branch
        registry.refresh_cached_branch(realigned.branch)

    async def _release_merge_lock(self) -> None:
        """Release the global merge lock a dead merge worker left held by dropping its cache key.

        A no-op when the lock is already unheld.
        """
        await self.cache.delete(key=MERGE_LOCK_KEY)

    async def _clear_stale_locks(self, branch: Branch) -> None:
        """Clear the diff-update and global graph/schema locks a dead merge may have left held.

        Deletes only keys whose holder is no longer an active worker, so a lock a live flow still
        holds is left in place.
        """
        diff_names = [
            self.diff_locker.get_lock_name(
                base_branch_name=self.default_branch.name, diff_branch_name=branch.name, is_incremental=incremental
            )
            for incremental in (False, True)
        ]
        keys = [
            f"{LOCK_PREFIX}.{GLOBAL_GRAPH_LOCK}",
            f"{LOCK_PREFIX}.{GLOBAL_SCHEMA_LOCK}",
            *(f"{LOCK_PREFIX}.{DiffLocker.lock_namespace}.{name}" for name in diff_names),
        ]
        await self.lock_cleaner.clear_if_holder_dead(keys=keys)

    async def _find_proposed_change(self, branch_name: str) -> CoreProposedChange | None:
        proposed_changes = await NodeManager.query(
            db=self.db,
            schema=CoreProposedChange,
            filters={"source_branch__value": branch_name, "state__value": ProposedChangeState.MERGING.value},
            branch=self.default_branch,
        )
        return proposed_changes[0] if proposed_changes else None

    async def _reset_proposed_change(self, proposed_change: CoreProposedChange | None) -> None:
        if proposed_change is None:
            return
        # The state attribute is enum-backed: reads coerce back to the enum, writes take the raw value.
        proposed_change.state.value = ProposedChangeState.OPEN.value  # type: ignore[misc]  # ty: ignore[invalid-assignment]
        await proposed_change.save(db=self.db)
