from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from infrahub.lock import get_lock_cache_key

from .constants import BRANCH_REBASE_LOCK_NAMESPACE
from .held_lock import hold_lock

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub.core.branch import Branch
    from infrahub.lock import InfrahubLockRegistry
    from infrahub.locks.cleaner import StaleLockCleaner

    from .protocols import BranchRefresher


class RebaseLocker:
    """Takes the rebase lock of a branch, which a rebase, the end of a stopped rebase and a deletion hold while they write."""

    def __init__(
        self,
        *,
        lock_cleaner: StaleLockCleaner,
        lock_registry: InfrahubLockRegistry,
        branch_refresher: BranchRefresher,
    ) -> None:
        self.lock_cleaner = lock_cleaner
        self.lock_registry = lock_registry
        self.branch_refresher = branch_refresher

    @asynccontextmanager
    async def lock(self, *, branch: Branch) -> AsyncGenerator[None]:
        """Hold the rebase lock of the branch for the block.

        The caller has read that no worker runs a rebase of the branch. A rebase lock whose holder is not an active
        worker is cleared first. Once the lock is taken, the branch object gets the values that the database holds.

        Raises:
            BranchNotFoundError: When the refresher of the locker raises it for a branch that was deleted before the
                lock was taken.

        """
        await self.lock_cleaner.clear_if_holder_dead(
            keys=[get_lock_cache_key(name=branch.name, namespace=BRANCH_REBASE_LOCK_NAMESPACE)]
        )
        async with hold_lock(
            lock=self.lock_registry.get(name=branch.name, namespace=BRANCH_REBASE_LOCK_NAMESPACE),
            description=f"rebase of branch '{branch.name}'",
        ):
            # Another rebase of the branch can end while this caller waits for the lock, and it changes what the database holds for the branch.
            await self.branch_refresher.refresh(branch=branch)
            yield
