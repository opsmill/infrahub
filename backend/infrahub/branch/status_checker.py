from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.filters import BranchListFilters
from infrahub.core.merge.write_blocker import MergeProtection, MergeProtectionState, MergeWriteBlocker
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_APPLY_FAILED_BLOCK_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RUNNING_BLOCK_ERROR,
)
from infrahub.core.schema_change.staging.apply_write_blocker import (
    StagedApplyProtectionState,
    StagedApplyWriteBlocker,
)
from infrahub.exceptions import (
    BranchAlreadyMergedError,
    BranchNeedsRebaseError,
    MergeInProgressError,
    MergeRecoveryRequiredError,
    StagedApplyInProgressError,
    StagedApplyRecoveryRequiredError,
)
from infrahub.log import get_logger

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase
    from infrahub.services.adapters.cache import InfrahubCache

log = get_logger()

MERGE_IN_PROGRESS_MESSAGE = "A merge is currently in progress; writes are temporarily blocked. Please retry shortly."

MERGE_RECOVERY_REQUIRED_MESSAGE = (
    "A previous merge failed and left the default branch protected. Writes stay blocked until an "
    "administrator runs `infrahub recover merge`. Please contact an administrator."
)


def _merging_branch_message(branch_name: str) -> str:
    return f"Branch '{branch_name}' is being merged and is read-only. No modifications are allowed."


_APPLY_PROTECTION_OF_STATUS: dict[BranchStatus, StagedApplyProtectionState] = {
    BranchStatus.APPLYING: StagedApplyProtectionState.APPLYING,
    BranchStatus.APPLY_FAILED: StagedApplyProtectionState.APPLY_FAILED,
}


def _raise_if_apply_protected(branch_name: str, protection: StagedApplyProtectionState | None) -> None:
    if protection is None:
        return
    if protection == StagedApplyProtectionState.APPLY_FAILED:
        raise StagedApplyRecoveryRequiredError(
            identifier=branch_name, message=SCHEMA_CHANGE_STAGED_APPLY_FAILED_BLOCK_ERROR.format(branch=branch_name)
        )
    raise StagedApplyInProgressError(
        identifier=branch_name, message=SCHEMA_CHANGE_STAGED_APPLY_RUNNING_BLOCK_ERROR.format(branch=branch_name)
    )


class BranchStatusChecker:
    def __init__(
        self, db: InfrahubDatabase, merge_write_blocker: MergeWriteBlocker, apply_write_blocker: StagedApplyWriteBlocker
    ) -> None:
        self.db = db
        self.merge_write_blocker = merge_write_blocker
        self.apply_write_blocker = apply_write_blocker

    def check_merge_status(self, branch: Branch) -> None:
        if branch.status == BranchStatus.MERGED:
            raise BranchAlreadyMergedError(
                identifier=branch.name,
                message=f"Branch '{branch.name}' has been merged and is read-only. No modifications are allowed.",
            )

    def check_needs_rebase_status(self, branch: Branch) -> None:
        if branch.status == BranchStatus.NEED_REBASE:
            raise BranchNeedsRebaseError(
                identifier=branch.name, message=f"Branch {branch.name} must be rebased before any updates can be made"
            )

    async def check_merging_status(self, branch: Branch) -> None:
        """Check if writes are blocked by an in-progress or failed merge.

        Two branches are blocked: the merge *source* (it is heading to MERGED) and the *default*
        branch (the merge target). Its state decides the rejection:
          - MERGING: transient — the default branch becomes writable again once the merge completes,
            so the target gate raises the retryable MergeInProgressError, and
          - MERGE_FAILED: durable — a previous merge died, so the gate raises MergeRecoveryRequiredError
            (a distinct, non-retryable code) until an administrator runs ``infrahub recover merge``.

        If the cache lookup fails — unreachable backend, or a present-but-corrupt value that cannot be
        interpreted as "no merge in progress" — the gate falls back to the durable branch status in the
        database (the source of truth) rather than failing open. A cache outage therefore blocks writes
        only when a merge is genuinely in progress rather than freezing every default-branch write, and
        a corrupt value can never silently lift the block while a merge is still underway.

        Raises:
            MergeInProgressError: if the branch is blocked by an in-progress merge.
            MergeRecoveryRequiredError: if the branch is blocked by a failed merge awaiting recovery.

        """
        try:
            protection = await self.merge_write_blocker.get()
        except Exception:
            log.exception("merge-protection cache lookup failed; falling back to branch status in the database")
            protection = await self._get_merge_protection_from_db()

        if protection is None:
            return

        self._raise_if_blocked(branch=branch, protection=protection)

    def _raise_if_blocked(self, branch: Branch, protection: MergeProtection) -> None:
        is_source = branch.name == protection.branch
        if not (is_source or branch.is_default):
            return

        if protection.state == MergeProtectionState.MERGE_FAILED:
            raise MergeRecoveryRequiredError(
                identifier=branch.name,
                message=MERGE_RECOVERY_REQUIRED_MESSAGE,
                merging_branch=protection.branch,
            )

        message = _merging_branch_message(branch.name) if is_source else MERGE_IN_PROGRESS_MESSAGE
        raise MergeInProgressError(identifier=branch.name, message=message, merging_branch=protection.branch)

    async def check_branch_creation(self, branch_name: str) -> None:
        """Refuse the creation of a branch while a merge is in progress or a failed merge waits for its recovery.

        If the cache lookup fails, the creation is refused when the database holds a branch that is being merged or
        whose merge failed.

        Raises:
            MergeInProgressError: if a merge in progress refuses the creation.
            MergeRecoveryRequiredError: if a failed merge awaiting recovery refuses the creation.

        """
        try:
            protection = await self.merge_write_blocker.get()
        # The cache raises the errors of its driver, and a value that cannot be parsed raises too.
        except Exception:
            log.exception("merge-protection cache lookup failed; falling back to branch status in the database")
            protection = await self._get_merge_protection_from_db()

        if protection is None:
            return
        if protection.state == MergeProtectionState.MERGE_FAILED:
            raise MergeRecoveryRequiredError(
                identifier=branch_name, message=MERGE_RECOVERY_REQUIRED_MESSAGE, merging_branch=protection.branch
            )
        raise MergeInProgressError(
            identifier=branch_name, message=MERGE_IN_PROGRESS_MESSAGE, merging_branch=protection.branch
        )

    async def _get_merge_protection_from_db(self) -> MergeProtection | None:
        """Return the write protection that the durable branch statuses stand for, or none when no branch is protected.

        It does not say whether the merge applies schema changes.
        """
        branches = await Branch.get_list(
            db=self.db,
            branch_filters=BranchListFilters(statuses=[BranchStatus.MERGE_FAILED, BranchStatus.MERGING]),
        )
        failed = sorted(b.name for b in branches if b.status == BranchStatus.MERGE_FAILED)
        if failed:
            return MergeProtection(branch=failed[0], state=MergeProtectionState.MERGE_FAILED)
        merging = sorted(b.name for b in branches if b.status == BranchStatus.MERGING)
        if merging:
            return MergeProtection(branch=merging[0], state=MergeProtectionState.MERGING)
        return None

    async def check_applying_status(self, branch: Branch) -> None:
        """Check if writes on the branch are blocked by the apply of its staged schema change.

        The apply blocks every change to its branch while it runs, and after it failed without a complete rollback or
        its worker stopped, until an administrator recovers it. If the cache lookup fails, the gate falls back to the
        durable branch status in the database.

        Raises:
            StagedApplyInProgressError: if the apply of the staged schema change of the branch runs.
            StagedApplyRecoveryRequiredError: if the apply of the staged schema change of the branch waits for its recovery.

        """
        try:
            protection = await self.apply_write_blocker.get(branch=branch.name)
        # The cache raises the errors of its driver, and a value that cannot be parsed raises too.
        except Exception:
            log.exception("apply-protection cache lookup failed; falling back to branch status in the database")
            protection = await self._get_apply_protection_from_db(branch_name=branch.name)

        _raise_if_apply_protected(branch_name=branch.name, protection=protection)

    async def check_stored_applying_status(self, branch_name: str) -> None:
        """Check the status of the branch stored in the database for the apply of its staged schema change.

        It reads no write block, because a cache flush removes the block while the stored status stays.

        Raises:
            StagedApplyInProgressError: if the branch is stored as applying.
            StagedApplyRecoveryRequiredError: if the branch is stored as waiting for the recovery of its apply.

        """
        protection = await self._get_apply_protection_from_db(branch_name=branch_name)
        _raise_if_apply_protected(branch_name=branch_name, protection=protection)

    async def _get_apply_protection_from_db(self, branch_name: str) -> StagedApplyProtectionState | None:
        stored = await Branch.get_by_name(db=self.db, name=branch_name)
        return _APPLY_PROTECTION_OF_STATUS.get(stored.status)

    async def check(self, branch: Branch) -> None:
        self.check_needs_rebase_status(branch)
        self.check_merge_status(branch)
        await self.check_merging_status(branch)
        await self.check_applying_status(branch)


def build_branch_status_checker(db: InfrahubDatabase, cache: InfrahubCache) -> BranchStatusChecker:
    """Return the checker of the branch statuses, with the write blocks of a merge and of an apply held in `cache`."""
    return BranchStatusChecker(
        db=db,
        merge_write_blocker=MergeWriteBlocker(cache=cache),
        apply_write_blocker=StagedApplyWriteBlocker(cache=cache),
    )
