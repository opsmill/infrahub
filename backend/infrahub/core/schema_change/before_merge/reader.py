from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.before_merge.models import BeforeMergeFacts, BeforeMergeReading
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_BRANCH_MERGE_REFUSED_ERROR
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.core.branch import Branch
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope, MigrationScopeSelector
    from infrahub.core.schema_change.before_merge.protocols import (
        MergeConstraintReader,
        MergeScopeResolver,
        RenamedFieldDetector,
        RenamedKindDetector,
    )
    from infrahub.core.schema_change.protocols import MergeSchemaPlanSource, StagedSchemaChangeReader
    from infrahub.core.schema_change.replay.planner import PlannedStep


class BeforeMergeReader:
    """Collect all inputs that depend on the diff while the caller holds its lock."""

    def __init__(
        self,
        *,
        plan_builder: MergeSchemaPlanSource,
        renamed_field_detector: RenamedFieldDetector,
        renamed_kind_detector: RenamedKindDetector,
        schema_changes: StagedSchemaChangeReader,
        constraint_reader: MergeConstraintReader,
        scope_resolver: MergeScopeResolver,
        scope_selector: MigrationScopeSelector,
        clock: Callable[[], Timestamp],
    ) -> None:
        self.plan_builder = plan_builder
        self.renamed_field_detector = renamed_field_detector
        self.renamed_kind_detector = renamed_kind_detector
        self.schema_changes = schema_changes
        self.constraint_reader = constraint_reader
        self.scope_resolver = scope_resolver
        self.scope_selector = scope_selector
        self.clock = clock

    async def read(self, *, source_branch: Branch, destination_branch: Branch) -> BeforeMergeReading:
        calculated_at = self.clock()
        plan = await self.plan_builder.build(source_branch=source_branch, destination_branch=destination_branch)
        staged = await self.schema_changes.get_staged_schema_change(branch=source_branch.name)
        facts = BeforeMergeFacts(
            calculated_at=calculated_at,
            branched_from=Timestamp(plan.branched_from),
            branch_version=plan.branch_version,
            default_branch_version=plan.default_branch_version,
            schema_hash=plan.schema_hash,
            default_branch_schema_hash=plan.default_branch_schema_hash,
            staged_schema_change_id=staged.schema_change.uuid if staged is not None else None,
            resolutions_hash=plan.resolutions_hash,
        )

        fields = await self.renamed_field_detector.detect(plan=plan.plan, branch=source_branch)
        kinds = await self.renamed_kind_detector.detect(
            plan=plan.plan, ancestor_schema=plan.ancestor_schema, branch=source_branch
        )
        refusals = [item.count_message for item in (*fields, *kinds)]
        merge_refusals = [item.message for item in (*fields, *kinds)]
        if staged is not None:
            message = SCHEMA_CHANGE_STAGED_BRANCH_MERGE_REFUSED_ERROR.format(branch=source_branch.name)
            refusals.append(message)
            merge_refusals.append(message)

        if plan.plan.final_schema is not None:
            constraints, conflicted_fields = await self.constraint_reader.read_constraints(plan=plan.plan)
        else:
            constraints, conflicted_fields = (), frozenset()

        branch_scope, default_scope = self.scope_resolver.merge_scopes(
            branch=source_branch, default_branch=destination_branch, at=calculated_at
        )
        return BeforeMergeReading(
            source_branch=source_branch,
            destination_branch=destination_branch,
            plan=plan,
            facts=facts,
            refusals=tuple(refusals),
            merge_refusals=tuple(merge_refusals),
            constraints=constraints,
            conflicted_fields=conflicted_fields,
            default_on_branch_scope=branch_scope,
            branch_on_default_scope=default_scope,
            default_on_branch_node_ids=await self._node_ids(steps=plan.plan.default_on_branch, scope=branch_scope),
            branch_on_default_node_ids=await self._node_ids(steps=plan.plan.branch_on_default, scope=default_scope),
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
