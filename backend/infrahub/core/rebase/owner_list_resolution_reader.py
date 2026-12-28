from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.diff.model.path import BranchTrackingId, ConflictSelection
from infrahub.core.diff.query.filters import EnrichedDiffQueryFilters
from infrahub.core.ownership.fields import is_owner_list_path

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.diff.merger.exclusion_plan import MergeExclusionPlanBuilder, OwnerDiffResolution
    from infrahub.core.schema.manager import SchemaManager

    from .protocols import ConflictedDiffReader


class DiffOwnerListResolutionReader:
    """Reads from the stored diff of a branch the owner lists and the source lists that a rebase keeps."""

    def __init__(
        self,
        *,
        diff_reader: ConflictedDiffReader,
        schema_manager: SchemaManager,
        exclusion_plan_builder: MergeExclusionPlanBuilder,
    ) -> None:
        self.diff_reader = diff_reader
        self.schema_manager = schema_manager
        self.exclusion_plan_builder = exclusion_plan_builder

    async def read(self, *, branch: Branch) -> list[OwnerDiffResolution]:
        """Return the holder of each conflict on an owner list or a source list of the diff of the branch.

        Each conflict counts as resolved for the branch, whatever selection the diff stores, so the read is for a
        rebase whose checks have accepted every conflict of the diff.
        """
        if not await self._has_owner_list_conflict(branch=branch):
            return []
        conflicted_diff = await self.diff_reader.get_one(
            diff_branch_name=branch.name,
            tracking_id=BranchTrackingId(name=branch.name),
            filters=EnrichedDiffQueryFilters(only_conflicted=True),
        )
        # A selection can be saved after the checks of the rebase read it, and the rebase keeps the lists that those checks accepted.
        for conflict in conflicted_diff.get_all_conflicts().values():
            conflict.selected_branch = ConflictSelection.DIFF_BRANCH
        plan = self.exclusion_plan_builder.build(
            diff=conflicted_diff,
            schema_branch=self.schema_manager.get_schema_branch(name=branch.name),
            excluded_kinds=(),
        )
        return plan.owner_diff_resolutions

    async def _has_owner_list_conflict(self, *, branch: Branch) -> bool:
        """Return whether one of the conflicts of the diff is on a list, which costs less to read than the nodes of the diff."""
        conflicts = self.diff_reader.get_all_conflicts_with_level_for_diff(
            diff_branch_name=branch.name, tracking_id=BranchTrackingId(name=branch.name)
        )
        return any([is_owner_list_path(path=conflict_path) async for conflict_path, _, _ in conflicts])
