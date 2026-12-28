from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.constants import DiffAction
from infrahub.core.diff.model.path import BranchTrackingId, ConflictLevel, ConflictSelection
from infrahub.core.merge.conflict_gate import DataConflictGate
from infrahub.exceptions import MergeRefusedError

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import EnrichedDiffConflict

    from .protocols import ConflictLevelReader


class RebaseConflictGate(DataConflictGate):
    """Refuses the rebase of a branch for each conflict of its diff that the rebase cannot leave with the branch's side."""

    def __init__(self, *, conflict_reader: ConflictLevelReader) -> None:
        self.conflict_reader = conflict_reader

    async def check(self, *, branch: Branch) -> None:
        """Raise when the diff of the branch holds a conflict that the rebase cannot apply.

        Raises:
            MergeRefusedError: When a conflict needs a resolution for the branch or a change of the data; it lists the
                path of each one.

        """
        # A rebase keeps the branch's edges, so it cannot apply a resolution in favor of the default branch.
        conflicts_to_resolve: list[str] = []
        conflicts_to_update: list[str] = []
        async for conflict_path, conflict_level, conflict in self.conflict_reader.get_all_conflicts_with_level_for_diff(
            diff_branch_name=branch.name, tracking_id=BranchTrackingId(name=branch.name)
        ):
            if not self._rebase_keeps_branch_side(conflict_level=conflict_level, conflict=conflict):
                conflicts_to_update.append(conflict_path)
            elif conflict.selected_branch is not ConflictSelection.DIFF_BRANCH:
                conflicts_to_resolve.append(conflict_path)
        if conflicts_to_resolve or conflicts_to_update:
            raise MergeRefusedError(
                self._build_unrebasable_conflicts_message(
                    branch_name=branch.name,
                    conflicts_to_resolve=conflicts_to_resolve,
                    conflicts_to_update=conflicts_to_update,
                )
            )

    def _rebase_keeps_branch_side(self, *, conflict_level: ConflictLevel, conflict: EnrichedDiffConflict) -> bool:
        """Whether a rebase, which keeps the branch's edges, leaves the branch with its side of the conflict.

        The default branch can disconnect a relationship's vertex, which the branch's edges on that relationship hang
        from, and an attribute it removed leaves the branch's value edge on nothing.
        """
        return (
            conflict_level is ConflictLevel.ATTRIBUTE_PROPERTY and conflict.base_branch_action is not DiffAction.REMOVED
        )

    def _build_unrebasable_conflicts_message(
        self, *, branch_name: str, conflicts_to_resolve: list[str], conflicts_to_update: list[str]
    ) -> str:
        """Tell the user what each conflict blocking a rebase of the branch needs."""
        message = (
            f"Branch {branch_name} contains conflicts with the default branch that must be addressed before rebasing."
        )
        if conflicts_to_resolve:
            message += (
                " Resolve these conflicts in favor of the branch, in a proposed change or with the ResolveDiffConflict"
                " mutation, or update the data so that both branches agree:"
                f" {', '.join(sorted(conflicts_to_resolve))}."
            )
        if conflicts_to_update:
            message += (
                " Update the data so that both branches agree on these conflicts:"
                f" {', '.join(sorted(conflicts_to_update))}."
            )
        return message
