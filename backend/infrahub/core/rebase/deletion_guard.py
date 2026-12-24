from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.exceptions import BranchNotFoundError

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub.database import InfrahubDatabase

    from .gate import RebaseGate
    from .rebase_locker import RebaseLocker


class DeletionBranchRefresher:
    """Gives the branch object of a deletion the values that the database holds for the branch, whatever its status."""

    def __init__(self, *, db: InfrahubDatabase) -> None:
        self.db = db

    async def refresh(self, *, branch: Branch) -> None:
        """Give the branch object each value that the database holds for the branch.

        A branch that the database no longer holds keeps its values, so that its deletion still does the work that
        follows the deletion of a branch that another task removed.
        """
        try:
            stored_branch = await Branch.get_by_name(db=self.db, name=branch.name, ignore_deleting=False)
        except BranchNotFoundError:
            return
        for field_name, value in stored_branch:
            setattr(branch, field_name, value)


class BranchDeletionGuard:
    """Keeps the deletion of a branch from running while a rebase of the branch runs, or stopped and was not ended.

    A rebase holds the rebase lock of its branch from before it stores its start time until it clears it, so a
    deletion that holds that lock and reads no start time runs beside no rebase, and no rebase starts during it.
    """

    def __init__(self, *, rebase_gate: RebaseGate, rebase_locker: RebaseLocker) -> None:
        self.rebase_gate = rebase_gate
        self.rebase_locker = rebase_locker

    @asynccontextmanager
    async def hold(self, *, branch: Branch) -> AsyncGenerator[None]:
        """Hold the rebase lock of the branch for the block, which deletes the branch.

        The state of a rebase is read before the lock is taken, because the worker that holds the lock afterwards
        reads as the worker of a running rebase. Once the lock is taken, the branch object gets the values that the
        database holds, and a start time that it then holds is that of a rebase that stopped. A branch with the
        status `DELETING` whose rebase stopped is accepted.

        Raises:
            ValidationError: When a rebase of the branch runs, or stopped and was not ended yet. The block does not
                run.

        """
        await self.rebase_gate.refuse_deletion(branch=branch)
        async with self.rebase_locker.lock(branch=branch):
            self.rebase_gate.refuse_deletion_under_rebase_lock(branch=branch)
            yield
