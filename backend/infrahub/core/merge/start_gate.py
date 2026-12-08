from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from .write_blocker import MERGE_BRANCH_CREATE_LOCK_NAME, MergeProtectionState

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.lock import InfrahubLockRegistry

    from .repository_import_guard import RepositoryImportGuard
    from .write_blocker import MergeWriteBlocker


class MergeSchemaChangeReader(Protocol):
    """Reads whether the merge of a branch has schema changes to apply."""

    async def applies_schema_changes(self, *, source_branch: Branch, destination_branch: Branch) -> bool: ...


class MergeStartGate:
    """Block writes for a merge only once the source branch passes the checks that need no graph write."""

    def __init__(
        self,
        merge_write_blocker: MergeWriteBlocker,
        repository_import_guard: RepositoryImportGuard,
        schema_changes: MergeSchemaChangeReader,
        lock_registry: InfrahubLockRegistry,
        destination_branch: Branch,
    ) -> None:
        self.merge_write_blocker = merge_write_blocker
        self.repository_import_guard = repository_import_guard
        self.schema_changes = schema_changes
        self.lock_registry = lock_registry
        self.destination_branch = destination_branch

    async def block_writes(self, branch: Branch) -> None:
        """Set the merge write block for `branch`, after checking its imports before and under the block.

        The block says whether the merge applies schema changes, as the stored schema changes of both branches say
        when the block is set.

        Raises:
            MergeRepositoryImportError: When an import on `branch` blocks the merge; the write block is not left set.
            LockWaitTimeoutError: When a branch creation still holds the branch creation lock after the wait limit;
                the write block is not set.

        """
        # Refusing before the block is set keeps a refused merge from rejecting the import it waits for.
        await self.repository_import_guard.verify(branch=branch)

        # Each branch creation holds a share of this lock from its check of the block to its write of the branch.
        async with self.lock_registry.get_shared(name=MERGE_BRANCH_CREATE_LOCK_NAME).exclusive():
            await self.merge_write_blocker.set(
                branch=branch.name,
                state=MergeProtectionState.MERGING,
                applies_schema_changes=await self.schema_changes.applies_schema_changes(
                    source_branch=branch, destination_branch=self.destination_branch
                ),
            )
        try:
            # An import can start or fail between the first check and the block.
            await self.repository_import_guard.verify(branch=branch)
        except BaseException:
            await self.merge_write_blocker.delete()
            raise
