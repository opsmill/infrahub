from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub import config
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.filters import BranchListFilters
from infrahub.core.schema_change.staging.apply_branch_status import StoredStagedApplyBranchStatusWriter
from infrahub.core.schema_change.staging.apply_state import read_apply_lock_holder
from infrahub.core.schema_change.staging.apply_write_blocker import (
    MalformedStagedApplyProtectionError,
    StagedApplyProtectionState,
    StagedApplyWriteBlocker,
)
from infrahub.core.timestamp import Timestamp
from infrahub.log import get_logger

if TYPE_CHECKING:
    from infrahub.core.schema_change.protocols import StagedApplyBranchStatusWriter
    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices
    from infrahub.services.adapters.cache import InfrahubCache
    from infrahub.services.protocols import WorkerLiveness

log = get_logger()

_PROTECTION_OF_STATUS: dict[BranchStatus, StagedApplyProtectionState] = {
    BranchStatus.APPLYING: StagedApplyProtectionState.APPLYING,
    BranchStatus.APPLY_FAILED: StagedApplyProtectionState.APPLY_FAILED,
}


class StagedApplyFailureIdentifier:
    """Act on an apply of a staged schema change whose worker stopped, and keep the write blocks of the applies in line with the branch statuses.

    A branch still applying whose apply lock is held by a worker that is no longer active, once the grace period after
    the worker asked for the lock has passed, is set to apply failed, so its writes stay blocked until a recovery that
    needs no force. An absent lock is not flagged: a cache flush during a running apply looks the same.
    """

    def __init__(
        self,
        *,
        db: InfrahubDatabase,
        cache: InfrahubCache,
        worker_liveness: WorkerLiveness,
        write_blocker: StagedApplyWriteBlocker,
        branch_status: StagedApplyBranchStatusWriter,
        grace_period_seconds: int,
    ) -> None:
        self.db = db
        self.cache = cache
        self.worker_liveness = worker_liveness
        self.write_blocker = write_blocker
        self.branch_status = branch_status
        self.grace_period_seconds = grace_period_seconds

    async def scan(self) -> list[str]:
        """Set each applying branch whose worker stopped to apply failed, then align the write blocks with the branch statuses.

        Returns the name of each branch set to apply failed by this scan. Running it again changes nothing more.
        """
        flagged = await self._detect_and_mark()
        await self._reconcile_protection_keys()
        return flagged

    async def _detect_and_mark(self) -> list[str]:
        applying = await Branch.get_list(db=self.db, branch_filters=BranchListFilters(status=BranchStatus.APPLYING))
        if not applying:
            return []

        now = Timestamp()
        active_worker_ids = await self.worker_liveness.list_active_worker_ids()
        flagged: list[str] = []
        for branch in applying:
            holder = await read_apply_lock_holder(cache=self.cache, branch=branch.name)
            if holder is None or not holder.has_stopped(
                active_worker_ids=active_worker_ids, now=now, grace_period_seconds=self.grace_period_seconds
            ):
                continue
            await self.branch_status.mark_apply_failed(branch=branch)
            log.warning("schema_change.staged_apply.failure.detected", branch=branch.name, worker_id=holder.worker_id)
            flagged.append(branch.name)
        return flagged

    async def _reconcile_protection_keys(self) -> None:
        """Re-align the write block of each branch with its durable status.

        The cache keys are the fast signal every worker reads, but a restart or a cache flush can drop them. So this
        sets the key of each applying or apply failed branch that lacks the matching one, and deletes a key whose branch
        has neither status, unless a worker that runs the apply of that branch still holds its apply lock.
        """
        protected = await Branch.get_list(
            db=self.db,
            branch_filters=BranchListFilters(statuses=[BranchStatus.APPLYING, BranchStatus.APPLY_FAILED]),
        )
        expected = {branch.name: _PROTECTION_OF_STATUS[branch.status] for branch in protected}
        for branch_name, state in expected.items():
            try:
                current = await self.write_blocker.get(branch=branch_name)
            except MalformedStagedApplyProtectionError:
                current = None
            if current != state:
                await self.write_blocker.set(branch=branch_name, state=state)

        orphans = [name for name in await self.write_blocker.list_protected_branches() if name not in expected]
        if not orphans:
            return
        now = Timestamp()
        active_worker_ids = await self.worker_liveness.list_active_worker_ids()
        for branch_name in orphans:
            # An apply sets the block before it saves its branch as applying, and lifts it after it saves the end status.
            holder = await read_apply_lock_holder(cache=self.cache, branch=branch_name)
            if holder is not None and not holder.has_stopped(
                active_worker_ids=active_worker_ids, now=now, grace_period_seconds=self.grace_period_seconds
            ):
                continue
            await self.write_blocker.delete(branch=branch_name)


async def scan_for_stopped_staged_applies(db: InfrahubDatabase, service: InfrahubServices) -> list[str]:
    """Build the identifier from the running service and run one detection scan."""
    write_blocker = StagedApplyWriteBlocker(cache=service.cache)
    identifier = StagedApplyFailureIdentifier(
        db=db,
        cache=service.cache,
        worker_liveness=service.component,
        write_blocker=write_blocker,
        branch_status=StoredStagedApplyBranchStatusWriter(db=db, write_blocker=write_blocker),
        grace_period_seconds=config.SETTINGS.main.merge_failure_grace_period_seconds,
    )
    return await identifier.scan()
