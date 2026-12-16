from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.schema_change.protocols import StagedApplyBranchStatusWriter
from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyProtectionState
from infrahub.database import retry_db_transaction

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyWriteBlocker
    from infrahub.database import InfrahubDatabase


class StoredStagedApplyBranchStatusWriter(StagedApplyBranchStatusWriter):
    """Saves the status of an apply on its branch, and holds the write block of that status in the cache.

    The block is set before the status and lifted after it, because every worker reads the block and only the
    database holds the status: a write can then never pass while the branch reads as applying. Outside a transaction,
    a save that Neo4j rejects with a transient error runs again.
    """

    def __init__(self, *, db: InfrahubDatabase, write_blocker: StagedApplyWriteBlocker) -> None:
        self.db = db
        self.write_blocker = write_blocker

    async def mark_applying(self, *, branch: Branch) -> None:
        await self.write_blocker.set(branch=branch.name, state=StagedApplyProtectionState.APPLYING)
        branch.status = BranchStatus.APPLYING
        await self._save(branch=branch)

    async def mark_apply_failed(self, *, branch: Branch) -> None:
        await self.write_blocker.set(branch=branch.name, state=StagedApplyProtectionState.APPLY_FAILED)
        branch.status = BranchStatus.APPLY_FAILED
        await self._save(branch=branch)

    async def reopen(self, *, branch: Branch, status: BranchStatus) -> None:
        branch.status = status
        await self._save(branch=branch)
        await self.write_blocker.delete(branch=branch.name)

    async def _save(self, *, branch: Branch) -> None:
        if self.db.is_transaction:
            # A failed statement aborts the caller's transaction, so only the caller that owns it can run it again.
            await branch.save(db=self.db)
            return
        await self._save_with_retry(branch=branch)

    @retry_db_transaction(name="staged_apply_branch_status_write")
    async def _save_with_retry(self, *, branch: Branch) -> None:
        await branch.save(db=self.db)
