from __future__ import annotations

from typing import TYPE_CHECKING, Any, override

from infrahub.core.branch import Branch
from infrahub.core.constants import BranchSupportType

if TYPE_CHECKING:
    from infrahub.core.timestamp import Timestamp


class MigrationMergeView(Branch):
    """Read the current default branch with only the source edges the graph merge copies."""

    @override
    def get_query_filter_path(
        self,
        at: Timestamp | str | None = None,
        is_isolated: bool = True,
        branch_agnostic: bool = False,
        variable_name: str = "r",
        params_prefix: str = "",
    ) -> tuple[str, dict[str, Any]]:
        branch_filter, params = super().get_query_filter_path(
            at=at,
            is_isolated=is_isolated,
            branch_agnostic=branch_agnostic,
            variable_name=variable_name,
            params_prefix=params_prefix,
        )
        params[f"{params_prefix}merge_source"] = self.name
        params[f"{params_prefix}aware"] = BranchSupportType.AWARE.value
        # Node existence follows the node's branch support, but each field has its own support.
        edge = variable_name
        return (
            f"""({branch_filter} AND (
            {edge}.branch <> ${params_prefix}merge_source OR
            CASE WHEN endNode({edge}):Attribute OR endNode({edge}):Relationship
                THEN endNode({edge}).branch_support
                ELSE startNode({edge}).branch_support
            END = ${params_prefix}aware
        ))""",
            params,
        )
