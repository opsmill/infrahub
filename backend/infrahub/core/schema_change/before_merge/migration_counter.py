from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.migrations.query.merge_view import MigrationMergeView
from infrahub.core.schema_change.before_merge.models import BeforeMergeMigrationCounts
from infrahub.core.schema_change.enums import SchemaChangeStepDirection, SchemaChangeStepStatus

if TYPE_CHECKING:
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope, MigrationScopeSelector
    from infrahub.core.schema_change.before_merge.models import BeforeMergeReading, BeforeMergeValidation
    from infrahub.core.schema_change.impact.impact_builder import PlannedMigration, PlannedStepMigrationCounter
    from infrahub.core.schema_change.replay.planner import PlannedStep


class BeforeMergeMigrationCounter:
    """Count each direction's migrations on the data the graph merge would leave on the default branch."""

    def __init__(self, *, step_counter: PlannedStepMigrationCounter, scope_selector: MigrationScopeSelector) -> None:
        self.step_counter = step_counter
        self.scope_selector = scope_selector

    async def count(
        self, *, reading: BeforeMergeReading, validation: BeforeMergeValidation
    ) -> BeforeMergeMigrationCounts:
        counts: list[tuple[PlannedMigration, ...]] = [()] * len(validation.steps)
        merge_view = MigrationMergeView.model_validate(reading.source_branch, from_attributes=True).model_copy(
            update={"is_isolated": False}
        )
        for direction, scope, node_ids in (
            (
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
                reading.default_on_branch_scope,
                reading.default_on_branch_node_ids,
            ),
            (
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                reading.branch_on_default_scope,
                reading.branch_on_default_node_ids,
            ),
        ):
            indexed_steps = {
                position: item.step
                for position, item in enumerate(validation.steps)
                if item.step.direction is direction
                and item.status not in {SchemaChangeStepStatus.CONFLICT, SchemaChangeStepStatus.NOT_CHECKED}
            }
            if not indexed_steps:
                continue
            steps = tuple(indexed_steps.values())
            scopes = self._scopes(steps=steps, scope=scope, node_ids=node_ids)
            migrations = await self.step_counter.count(
                steps=steps, branch=merge_view, at=reading.facts.calculated_at, scopes=scopes
            )
            for position, counted in zip(indexed_steps, migrations, strict=True):
                counts[position] = counted
        return BeforeMergeMigrationCounts(by_step=tuple(counts))

    def _scopes(
        self,
        *,
        steps: tuple[PlannedStep, ...],
        scope: MigrationNodeScope,
        node_ids: tuple[str, ...],
    ) -> list[list[frozenset[str] | None]]:
        selected = frozenset(node_ids)
        scopes = []
        for step in steps:
            if step.candidate is None or step.origin_schema is None:
                raise ValueError("A checked step needs both schemas to select nodes for its migrations")
            scopes.append(
                [
                    selected
                    if self.scope_selector.requires_node_ids(
                        migration=migration,
                        scope=scope,
                        previous_schema=step.origin_schema,
                        new_schema=step.candidate.schema,
                    )
                    else None
                    for migration in step.candidate.validation.migrations
                ]
            )
        return scopes
