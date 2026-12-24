from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.constants import DiffAction
from infrahub.core.diff.model.path import ConflictLevel, ConflictSelection
from infrahub.core.diff.query.filters import EnrichedDiffQueryFilters
from infrahub.core.ownership.fields import is_owner_list_path
from infrahub.exceptions import ValidationError

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.diff.merger.exclusion_plan import MergeExclusionPlanBuilder, OwnerDiffResolution
    from infrahub.core.diff.model.path import EnrichedDiffConflict, EnrichedDiffRootMetadata
    from infrahub.core.schema.manager import SchemaManager

    from .protocols import ConflictedDiffReader


class RebaseConflictChecker:
    """Refuses the rebase of one branch for a conflict that a rebase cannot apply, and reads the owner lists that the branch keeps."""

    def __init__(
        self,
        *,
        branch: Branch,
        diff_repository: ConflictedDiffReader,
        schema_manager: SchemaManager,
        exclusion_plan_builder: MergeExclusionPlanBuilder,
    ) -> None:
        self.branch = branch
        self.diff_repository = diff_repository
        self.schema_manager = schema_manager
        self.exclusion_plan_builder = exclusion_plan_builder

    async def check(self, *, diff: EnrichedDiffRootMetadata) -> list[OwnerDiffResolution]:
        """Refuse the rebase for a conflict of the diff that the rebase cannot apply.

        Returns:
            The holders whose conflict on an owner list or a source list is resolved for the branch.

        Raises:
            ValidationError: When a conflict needs a resolution for the branch or a change of the data.

        """
        # A rebase keeps the branch's edges, so it cannot apply a resolution in favor of the default branch.
        conflicts_to_resolve: list[str] = []
        conflicts_to_update: list[str] = []
        has_owner_list_conflicts = False
        async for conflict_path, conflict_level, conflict in self.diff_repository.get_all_conflicts_with_level_for_diff(
            diff_branch_name=diff.diff_branch_name, diff_id=diff.uuid
        ):
            has_owner_list_conflicts = has_owner_list_conflicts or is_owner_list_path(path=conflict_path)
            if not self._rebase_keeps_branch_side(conflict_level=conflict_level, conflict=conflict):
                conflicts_to_update.append(conflict_path)
            elif conflict.selected_branch is not ConflictSelection.DIFF_BRANCH:
                conflicts_to_resolve.append(conflict_path)
        if conflicts_to_resolve or conflicts_to_update:
            raise ValidationError(
                self._build_unrebasable_conflicts_message(
                    conflicts_to_resolve=conflicts_to_resolve, conflicts_to_update=conflicts_to_update
                )
            )
        if not has_owner_list_conflicts:
            return []
        return await self._get_owner_list_resolutions(diff=diff)

    def _rebase_keeps_branch_side(self, *, conflict_level: ConflictLevel, conflict: EnrichedDiffConflict) -> bool:
        """Whether a rebase, which keeps the branch's edges, leaves the branch with its side of the conflict.

        The default branch can disconnect a relationship's vertex, which the branch's edges on that relationship hang
        from, and an attribute it removed leaves the branch's value edge on nothing.
        """
        return (
            conflict_level is ConflictLevel.ATTRIBUTE_PROPERTY and conflict.base_branch_action is not DiffAction.REMOVED
        )

    def _build_unrebasable_conflicts_message(
        self, *, conflicts_to_resolve: list[str], conflicts_to_update: list[str]
    ) -> str:
        """Tell the user what each conflict blocking a rebase of the branch needs."""
        message = (
            f"Branch {self.branch.name} contains conflicts with the default branch that must be addressed before"
            " rebasing."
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

    async def _get_owner_list_resolutions(self, *, diff: EnrichedDiffRootMetadata) -> list[OwnerDiffResolution]:
        """Return the holders whose conflict on an owner list or a source list is resolved for the branch."""
        conflicted_diff = await self.diff_repository.get_one(
            diff_branch_name=diff.diff_branch_name,
            diff_id=diff.uuid,
            filters=EnrichedDiffQueryFilters(only_conflicted=True),
        )
        plan = self.exclusion_plan_builder.build(
            diff=conflicted_diff,
            schema_branch=self.schema_manager.get_schema_branch(name=self.branch.name),
            excluded_kinds=(),
        )
        return plan.owner_diff_resolutions
