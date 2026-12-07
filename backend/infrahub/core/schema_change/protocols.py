from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub.core.diff.model.path import EnrichedDiffConflict, NodeDiffFieldSummary, TrackingId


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
