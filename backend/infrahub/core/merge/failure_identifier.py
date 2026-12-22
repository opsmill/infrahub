from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub import config
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.filters import BranchListFilters
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.core.timestamp import Timestamp
from infrahub.log import get_logger

from .application_closer import MergeApplicationCloser
from .merge_locker import get_merge_lock_holder_worker_id
from .write_blocker import MergeProtectionState, MergeWriteBlocker

if TYPE_CHECKING:
    from infrahub.core.schema_change.protocols import MergeApplicationStore
    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices
    from infrahub.services.adapters.cache import InfrahubCache
    from infrahub.services.component import InfrahubComponent

log = get_logger()

MERGE_WORKER_STOPPED_ERROR = "The worker that ran the merge stopped before the merge ended."


class MergeFailureIdentifier:
    """Act on a merge whose worker died mid-flight.

    ``detect_and_mark`` is a read-side liveness check: a branch stuck in ``MERGING`` whose merge-lock
    holder is no longer a live worker (after a grace period) is flipped to the durable
    ``MERGE_FAILED`` status, and the shared write-protection key is updated so every worker keeps
    rejecting writes to the default branch with the recovery message. The application of that merge,
    when it is still running or applied, is set to failed.
    """

    def __init__(
        self,
        db: InfrahubDatabase,
        cache: InfrahubCache,
        component: InfrahubComponent,
        merge_write_blocker: MergeWriteBlocker,
        default_branch: Branch,
        grace_period_seconds: int,
        merge_applications: MergeApplicationStore,
        application_closer: MergeApplicationCloser,
    ) -> None:
        self.db = db
        self.cache = cache
        self.component = component
        self.merge_write_blocker = merge_write_blocker
        self.default_branch = default_branch
        self.grace_period_seconds = grace_period_seconds
        self.merge_applications = merge_applications
        self.application_closer = application_closer

    async def should_mark_as_failed_merge(self, *, branch: Branch, now: Timestamp) -> bool:
        """Decide whether a branch stuck in ``MERGING`` is a dead merge whose worker died mid-flight.

        A merge has failed when all of the following hold:
          - the branch is still ``MERGING`` (it never reached ``MERGED`` or rolled back to ``OPEN``),
          - the global merge lock is *held* — a dead worker cannot release it, so a genuine failure
            leaves it held; an absent lock is ambiguous (a cache flush during a live merge would look
            the same) and is deliberately not flagged,
          - the lock holder is not among the live workers (the holder died), and
          - the merge has been running longer than the grace period, which absorbs a transient
            worker-heartbeat write blip so a healthy merge is never mis-flagged.
        """
        if branch.status != BranchStatus.MERGING:
            return False
        lock_holder_worker_id = await self.merge_lock_holder()
        if lock_holder_worker_id is None:
            return False
        if lock_holder_worker_id in await self._active_worker_ids():
            return False
        if branch.merge_started_at is None:
            return False
        return Timestamp(branch.merge_started_at).add(seconds=self.grace_period_seconds) < now

    async def merge_lock_holder(self) -> str | None:
        """Return the worker id currently holding the global merge lock, or ``None`` if it is unheld."""
        return await get_merge_lock_holder_worker_id(cache=self.cache)

    async def scan(self) -> str | None:
        """Detect a dead merge and reconcile the protection key.

        Flip any dead ``MERGING`` branch to ``MERGE_FAILED`` (holding the protection), then
        re-align the shared write-protection key with the durable branch status so it self-heals
        after a restart or cache flush. Returns the branch flagged failed this pass, or ``None``.
        Idempotent.
        """
        flagged = await self._detect_and_mark()
        await self._reconcile_protection_key()
        return flagged

    async def _detect_and_mark(self) -> str | None:
        merging = await Branch.get_list(db=self.db, branch_filters=BranchListFilters(status=BranchStatus.MERGING))
        if not merging:
            return None

        now = Timestamp()
        for branch in merging:
            if not await self.should_mark_as_failed_merge(branch=branch, now=now):
                continue

            branch.status = BranchStatus.MERGE_FAILED
            await branch.save(db=self.db)
            registry.refresh_cached_branch(branch)
            await self.merge_write_blocker.set(branch=branch.name, state=MergeProtectionState.MERGE_FAILED)

            worker_id = await self.merge_lock_holder()
            log.warning(
                "merge.failure.detected",
                branch=branch.name,
                merge_started_at=branch.merge_started_at,
                worker_id=worker_id,
            )
            try:
                await self._fail_application(branch=branch)
            # The branch no longer reads as merging, so an error of the records must not stop the reconciliation of the key.
            except Exception:
                log.exception("merge.failure.application_not_closed", branch=branch.name)
            return branch.name

        return None

    async def _fail_application(self, branch: Branch) -> None:
        """Set the application of the merge that the branch started to failed, when it is still running or applied.

        A merge of an earlier branch that had the same name started at another time, so its application is not read.
        """
        if branch.merge_started_at is None:
            return
        application = await self.merge_applications.get_merge_application(
            source_branch=branch.name, merge_at=Timestamp(branch.merge_started_at)
        )
        if application is None:
            return
        await self.application_closer.close(
            application=application,
            status=SchemaChangeApplicationStatus.FAILED,
            error=MERGE_WORKER_STOPPED_ERROR,
            user_id=SYSTEM_USER_ID,
        )

    async def _reconcile_protection_key(self) -> None:
        """Re-align the shared write-protection key with the durable branch status.

        The cache key is the fast signal every worker reads, but it is volatile (a restart or cache
        flush can drop it). The durable ``MERGING``/``MERGE_FAILED`` branch status in the database is
        the source of truth, so this restores the key when it is missing for a protected branch and
        removes it when no branch is protected and no live worker holds the merge lock.
        """
        # At most one branch is protected at a time (merges are serialized by the global lock);
        # MERGE_FAILED takes precedence as the durable, more severe state.
        protected_branches = await Branch.get_list(
            db=self.db,
            branch_filters=BranchListFilters(statuses=[BranchStatus.MERGE_FAILED, BranchStatus.MERGING]),
        )
        protected = next(
            (b for b in protected_branches if b.status == BranchStatus.MERGE_FAILED),
            protected_branches[0] if protected_branches else None,
        )

        protection = await self.merge_write_blocker.get()

        if protected is None:
            # A merge sets the protection before it saves its branch as merging, and waits for the graph lock between.
            if protection is not None and not await self._merge_lock_held_by_a_live_worker():
                await self.merge_write_blocker.delete()
            return

        expected_state = (
            MergeProtectionState.MERGE_FAILED
            if protected.status == BranchStatus.MERGE_FAILED
            else MergeProtectionState.MERGING
        )
        if protection is None or protection.branch != protected.name or protection.state != expected_state:
            await self.merge_write_blocker.set(branch=protected.name, state=expected_state)

    async def _merge_lock_held_by_a_live_worker(self) -> bool:
        lock_holder_worker_id = await self.merge_lock_holder()
        return lock_holder_worker_id is not None and lock_holder_worker_id in await self._active_worker_ids()

    async def _active_worker_ids(self) -> set[str]:
        return await self.component.list_active_worker_ids()


async def scan_for_failed_merges(db: InfrahubDatabase, service: InfrahubServices) -> str | None:
    """Build the identifier from the running service and run one detection scan."""
    default_branch = await registry.get_branch(db=db, branch=registry.default_branch)
    merge_applications = build_merge_application_repository(db=db)
    identifier = MergeFailureIdentifier(
        db=db,
        cache=service.cache,
        component=service.component,
        merge_write_blocker=MergeWriteBlocker(cache=service.cache),
        default_branch=default_branch,
        grace_period_seconds=config.SETTINGS.main.merge_failure_grace_period_seconds,
        merge_applications=merge_applications,
        application_closer=MergeApplicationCloser(merge_applications=merge_applications),
    )
    return await identifier.scan()
