from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.timestamp import Timestamp


class UpdatedBranchDiff(Protocol):
    @property
    def to_time(self) -> Timestamp:
        """The time up to which the diff holds the changes of both branches."""
        ...


class BranchDiffUpdater[DiffT: UpdatedBranchDiff](Protocol):
    async def update_branch_diff(self, *, base_branch: Branch, diff_branch: Branch) -> DiffT: ...


class BranchDiffUpdateRequester[DiffT: UpdatedBranchDiff]:
    """Requests the update of the diff of a branch, and once more when the diff that it receives ends too early.

    A request that finds an update of the diff in progress waits for it and receives the diff of that update, which
    ends at the time at which that update started.
    """

    def __init__(self, *, diff_coordinator: BranchDiffUpdater[DiffT]) -> None:
        self.diff_coordinator = diff_coordinator

    async def request(self, *, base_branch: Branch, diff_branch: Branch, ends_at_or_after: Timestamp) -> DiffT:
        """Update the diff of the branch, a second time when the first diff ends before `ends_at_or_after`.

        The second diff is returned whatever its end time, so the caller compares that time with `ends_at_or_after`
        when it cannot use an earlier diff.
        """
        diff = await self.diff_coordinator.update_branch_diff(base_branch=base_branch, diff_branch=diff_branch)
        if diff.to_time < ends_at_or_after:
            diff = await self.diff_coordinator.update_branch_diff(base_branch=base_branch, diff_branch=diff_branch)
        return diff
