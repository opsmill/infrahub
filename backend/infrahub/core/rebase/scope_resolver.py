from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.schema_change.before_merge.protocols import MergeScopeResolver

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.migrations.schema.node_scope import BranchDiffNodesScope, CreatedNodesScope, MigrationNodeScope
    from infrahub.core.timestamp import Timestamp


class RebaseScopeResolver(MergeScopeResolver):
    """Gives the node sets of a rebase, which are the same before and after the rebase moves `branched_from`."""

    def __init__(self, scope_resolver: MergeScopeResolver, branched_from: Timestamp) -> None:
        """Build the resolver.

        Args:
            branched_from: The `branched_from` of the branch from before the rebase.

        """
        self.scope_resolver = scope_resolver
        self.branched_from = branched_from

    @override
    def merge_scopes(
        self, *, branch: Branch, default_branch: Branch, at: Timestamp
    ) -> tuple[BranchDiffNodesScope, CreatedNodesScope]:
        branch_before_rebase = branch.model_copy(update={"branched_from": self.branched_from.to_string()})
        return self.scope_resolver.merge_scopes(branch=branch_before_rebase, default_branch=default_branch, at=at)

    @override
    async def resolve(self, *, scope: MigrationNodeScope) -> list[str]:
        return await self.scope_resolver.resolve(scope=scope)
