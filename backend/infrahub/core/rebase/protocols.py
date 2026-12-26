from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.models import SchemaBranchHash
    from infrahub.core.query.branch import BranchGetRebaseStartedQueryResult
    from infrahub.core.timestamp import Timestamp


class GraphRebaser(Protocol):
    """Runs the passes of a rebase over the edges of a branch; each pass returns the number of edges that it changed."""

    async def move(self, *, branch: Branch, at: Timestamp) -> int:
        """Set the start time of each edge of the branch that is open at the rebase time to that time."""
        ...

    async def restore(self, *, branch: Branch) -> int:
        """Set the start time of each edge that the move changed back to the time from before the move."""
        ...

    async def delete_closed_edges(self, *, branch: Branch, at: Timestamp) -> int:
        """Delete each edge of the branch that ends before the rebase time."""
        ...

    async def remove_start_times(self, *, branch: Branch) -> int:
        """Remove the start time from before the move from each edge of the branch that holds one."""
        ...


class RebaseStateStore(Protocol):
    """Writes the status of a branch with the two properties of its rebase, and reads the branches as the database holds them."""

    async def refresh(self, *, branch: Branch) -> None:
        """Give the branch object each value that the database holds for the branch.

        Raises:
            BranchNotFoundError: When the database holds no branch of that name, or the branch is being deleted.

        """
        ...

    async def start(self, *, branch: Branch, at: Timestamp) -> None:
        """Store the status of the branch as its status from before, then set `NEED_REBASE` and the start time.

        Raises:
            ValueError: When the database holds the start time of a rebase for the branch. Nothing is written.
            ValidationError: When the status that the database holds for the branch accepts no rebase, such as
                `MERGING`, or when the start time is not later than the stored `branched_from`. Nothing is written.

        """
        ...

    async def restore(self, *, branch: Branch, user_id: str) -> None:
        """Set the status that the branch had before the rebase, and clear the start time and the status from before.

        Raises:
            ValueError: When the database holds no status from before a rebase for the branch. Nothing is written.

        """
        ...

    async def restore_with_branched_from(self, *, branch: Branch, branched_from: Timestamp, user_id: str) -> None:
        """Set the `branched_from` given and the status that the branch had before the rebase, and clear the start time and the status from before.

        Raises:
            ValueError: When the database holds no status from before a rebase for the branch. Nothing is written.

        """
        ...

    async def open(self, *, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> None:
        """Set `OPEN` and the schema hash on the branch, and clear the start time and the status from before."""
        ...

    async def open_unless_upgrade_needed(self, *, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> None:
        """Set the schema hash on the branch, and `OPEN` unless its status from before the rebase is `NEED_UPGRADE_REBASE`."""
        ...

    def cache_branch_object(self, *, branch: Branch) -> None:
        """Replace the cached copy of the branch with the branch object itself."""
        ...

    async def list_started(self) -> list[BranchGetRebaseStartedQueryResult]:
        """Return the name and the start time of the rebase of each branch that holds one, in the order of the names.

        A branch that is being deleted is left out.
        """
        ...
