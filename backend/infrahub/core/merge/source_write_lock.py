"""Keep the writes to the source branch of a merge apart from the diff the merge takes."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from infrahub.exceptions import LockWaitTimeoutError, MergeRefusedError
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub.lock import InfrahubLockRegistry, InfrahubSharedLock

log = get_logger()

MERGE_SOURCE_WRITE_LOCK_NAMESPACE = "merge_source_write"


class MergeSourceWriteLock:
    """Let a merge wait for the writes to its source branch that began before it blocked them.

    A write holds the lock of its branch in shared mode from its check of the merge write block to its
    commit. A merge takes that lock in exclusive mode once it has set the block, so every write that
    passed the check has committed before the merge takes its diff.
    """

    def __init__(self, lock_registry: InfrahubLockRegistry) -> None:
        self.lock_registry = lock_registry

    @asynccontextmanager
    async def writing(self, branch_name: str) -> AsyncGenerator[None]:
        """Hold the branch for one write, alongside other writes, until the block ends."""
        async with self._branch_lock(branch_name=branch_name).shared():
            yield

    async def wait_for_writes(self, branch_name: str) -> None:
        """Return once every write that holds the branch has released it.

        Raises:
            MergeRefusedError: When writes still hold the branch once the wait limit passes.

        """
        branch_lock = self._branch_lock(branch_name=branch_name)
        try:
            await branch_lock.acquire_exclusive()
        except LockWaitTimeoutError as exc:
            log.warning(exc.message, branch=branch_name)
            raise MergeRefusedError(
                input_value=(
                    f"Cannot merge. Writes to branch '{branch_name}' that began before the merge are still in "
                    "progress: retry the merge."
                )
            ) from exc
        await branch_lock.release_exclusive()

    def _branch_lock(self, branch_name: str) -> InfrahubSharedLock:
        return self.lock_registry.get_shared(name=branch_name, namespace=MERGE_SOURCE_WRITE_LOCK_NAMESPACE)
