from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.before_merge.models import BeforeMergeNodeIds

if TYPE_CHECKING:
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope, MigrationScopeSelector
    from infrahub.core.schema_change.before_merge.models import BeforeMergeReading
    from infrahub.core.schema_change.before_merge.protocols import MergeScopeResolver
    from infrahub.core.schema_change.replay.planner import PlannedStep


class BeforeMergeNodeIdReader:
    """Resolve each migration scope at most once while the caller holds the diff lock."""

    def __init__(self, *, scope_resolver: MergeScopeResolver, scope_selector: MigrationScopeSelector) -> None:
        self.scope_resolver = scope_resolver
        self.scope_selector = scope_selector

    async def read(self, *, reading: BeforeMergeReading) -> BeforeMergeNodeIds:
        """Read node IDs only for directions with migrations that use them."""
        plan = reading.plan.plan
        return BeforeMergeNodeIds(
            default_on_branch=await self._node_ids(steps=plan.default_on_branch, scope=reading.default_on_branch_scope),
            branch_on_default=await self._node_ids(steps=plan.branch_on_default, scope=reading.branch_on_default_scope),
        )

    async def _node_ids(self, *, steps: tuple[PlannedStep, ...], scope: MigrationNodeScope) -> tuple[str, ...]:
        for step in steps:
            if step.candidate is None or step.origin_schema is None:
                continue
            if any(
                self.scope_selector.requires_node_ids(
                    migration=migration,
                    scope=scope,
                    previous_schema=step.origin_schema,
                    new_schema=step.candidate.schema,
                )
                for migration in step.candidate.validation.migrations
            ):
                return tuple(await self.scope_resolver.resolve(scope=scope))
        return ()
