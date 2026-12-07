from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.exceptions import MergeConflictsUnresolvedError, MergeRefusedError

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.protocols import BranchDiffReader


class DataConflictGate(Protocol):
    """Refuses the merge of a branch for the conflicts of its diff that the entry point of the merge does not accept."""

    async def check(self, *, source_branch: Branch) -> None:
        """Raise the refusal of the merge when the diff of the branch holds a conflict that refuses it."""
        ...


class RefuseEveryConflictGate(DataConflictGate):
    """Refuses a merge that cannot record a resolution, for any conflict of the diff of the branch, resolved or not."""

    def __init__(self, diff_reader: BranchDiffReader) -> None:
        self.diff_reader = diff_reader

    async def check(self, *, source_branch: Branch) -> None:
        """Raise when the diff of the branch holds a conflict.

        Raises:
            MergeRefusedError: When the diff holds at least one conflict.

        """
        async for _ in self.diff_reader.get_all_conflicts_for_diff(
            diff_branch_name=source_branch.name, tracking_id=BranchTrackingId(name=source_branch.name)
        ):
            raise MergeRefusedError(
                f"Branch {source_branch.name} contains conflicts with the default branch."
                " Please create a Proposed Change to resolve the conflicts or manually update them before merging."
            )


class RefuseUnresolvedConflictGate(DataConflictGate):
    """Refuses a merge for each conflict of the diff of the branch that has no selected branch or cannot be resolved."""

    def __init__(self, diff_reader: BranchDiffReader) -> None:
        self.diff_reader = diff_reader

    async def check(self, *, source_branch: Branch) -> None:
        """Raise when a conflict of the diff of the branch is not resolved.

        Raises:
            MergeConflictsUnresolvedError: When a conflict has no selected branch or cannot be resolved; it lists
                the path of each one.

        """
        unresolved_paths = [
            conflict_path
            async for conflict_path, conflict in self.diff_reader.get_all_conflicts_for_diff(
                diff_branch_name=source_branch.name, tracking_id=BranchTrackingId(name=source_branch.name)
            )
            if conflict.selected_branch is None or conflict.resolvable is False
        ]
        if unresolved_paths:
            raise MergeConflictsUnresolvedError(conflict_paths=unresolved_paths, branch_name=source_branch.name)
