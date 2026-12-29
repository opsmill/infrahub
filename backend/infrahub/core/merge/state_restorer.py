from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.rollback_handler import OperationStateRestorer
from infrahub.core.registry import registry

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.merge.rollback_handler import PreMergeState
    from infrahub.core.merge.write_blocker import MergeWriteBlocker
    from infrahub.database import InfrahubDatabase
    from infrahub.log import InfrahubLogger


class MergeStateRestorer(OperationStateRestorer):
    """Reopens the source branch of a merge that was rolled back, then lifts the write protection."""

    def __init__(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        merge_write_blocker: MergeWriteBlocker,
        logger: InfrahubLogger,
    ) -> None:
        self.db = db
        self.source_branch = source_branch
        self.merge_write_blocker = merge_write_blocker
        self.log = logger

    @override
    async def restore(self, *, pre_state: PreMergeState, user_id: str) -> None:
        """Restore the `branched_from` and the OPEN status of the source branch, then lift the write protection.

        A failure to save the branch is raised, with the write protection still set. A failure to lift the write
        protection is logged and not raised.
        """
        self.source_branch.branched_from = pre_state.source_branched_from
        self.source_branch.status = BranchStatus.OPEN
        await self.source_branch.save(db=self.db, user_id=user_id)
        # The merge shares this object, so the cache gets a copy.
        registry.refresh_cached_branch(self.source_branch.model_copy(deep=True))

        try:
            await self.merge_write_blocker.delete()
        except Exception:
            # The graph is reverted and no branch is merging, so the periodic scan lifts the protection that stays.
            self.log.exception("Could not lift the write protection after the merge rollback")

        self.log.info(f"Merge rollback completed; branch '{self.source_branch.name}' returned to OPEN")
