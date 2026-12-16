from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.schema_change.protocols import StagedApplyBranchStatusWriter
from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyProtectionState

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyWriteBlocker
    from infrahub.database import InfrahubDatabase


class StoredStagedApplyBranchStatusWriter(StagedApplyBranchStatusWriter):
    """Saves the status of an apply on its branch, and holds the write block of that status in the cache.

    The block is set before the status and lifted after it, because every worker reads the block and only the
    database holds the status: a write can then never pass while the branch reads as applying.
    """

    def __init__(self, *, db: InfrahubDatabase, write_blocker: StagedApplyWriteBlocker) -> None:
        self.db = db
        self.write_blocker = write_blocker

    async def mark_applying(self, *, branch: Branch) -> None:
        await self.write_blocker.set(branch=branch.name, state=StagedApplyProtectionState.APPLYING)
        branch.status = BranchStatus.APPLYING
        await branch.save(db=self.db)

    async def mark_apply_failed(self, *, branch: Branch) -> None:
        await self.write_blocker.set(branch=branch.name, state=StagedApplyProtectionState.APPLY_FAILED)
        branch.status = BranchStatus.APPLY_FAILED
        await branch.save(db=self.db)

    async def reopen(self, *, branch: Branch, status: BranchStatus) -> None:
        branch.status = status
        await branch.save(db=self.db)
        await self.write_blocker.delete(branch=branch.name)
