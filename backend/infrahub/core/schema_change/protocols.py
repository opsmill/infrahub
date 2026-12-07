from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import EnrichedDiffConflict, NodeDiffFieldSummary, TrackingId
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
    from infrahub.core.schema_change.merge_application_repository import CreatedMergeApplication
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.timestamp import Timestamp


class BranchDiffReader(Protocol):
    """Reads the stored diff of a branch against the default branch."""

    def get_all_conflicts_for_diff(
        self, *, diff_branch_name: str, tracking_id: TrackingId
    ) -> AsyncGenerator[tuple[str, EnrichedDiffConflict]]:
        """Yield the path and the conflict of each conflict of the diff."""
        ...

    async def get_node_field_summaries(
        self, *, diff_branch_name: str, tracking_id: TrackingId
    ) -> list[NodeDiffFieldSummary]: ...


class MergeSchemaPlanSource(Protocol):
    """Plans the steps that the merge of a branch into the default branch applies; it writes nothing."""

    async def build(self, *, source_branch: Branch, destination_branch: Branch) -> MergeSchemaPlan: ...


class MergeApplicationStore(Protocol):
    """Writes and reads the application of a merge, which records the steps of the merge and what they ran."""

    async def delete_unapplied_merge_applications(self, *, source_branch: str, batch_size: int) -> int:
        """Delete the applications of the merges of a branch that are not applied, and return how many were deleted."""
        ...

    async def create_merge_application(
        self, *, branch: str, source_branch: str, at: Timestamp, steps: Sequence[PlannedStep], user_id: str
    ) -> CreatedMergeApplication:
        """Create the running application of the merge at `at`, with one step for each planned step, in their order."""
        ...

    async def close_merge_application(
        self, *, application_id: str, status: SchemaChangeApplicationStatus, error: str, user_id: str
    ) -> bool:
        """Set the application to refused, failed or rolled back with its error, and return whether it is stored."""
        ...
