from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.before_merge.models import BeforeMergeFacts, BeforeMergeReading
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_BRANCH_MERGE_REFUSED_ERROR
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.before_merge.protocols import (
        MergeConstraintReader,
        MergeScopeResolver,
        RenamedFieldDetector,
        RenamedKindDetector,
    )
    from infrahub.core.schema_change.protocols import MergeSchemaPlanSource, StagedSchemaChangeReader


class BeforeMergeReader:
    """Read the merge plan and constraints while the caller holds the diff lock."""

    def __init__(
        self,
        *,
        plan_builder: MergeSchemaPlanSource,
        renamed_field_detector: RenamedFieldDetector,
        renamed_kind_detector: RenamedKindDetector,
        schema_changes: StagedSchemaChangeReader,
        constraint_reader: MergeConstraintReader,
        scope_resolver: MergeScopeResolver,
        clock: Callable[[], Timestamp],
    ) -> None:
        self.plan_builder = plan_builder
        self.renamed_field_detector = renamed_field_detector
        self.renamed_kind_detector = renamed_kind_detector
        self.schema_changes = schema_changes
        self.constraint_reader = constraint_reader
        self.scope_resolver = scope_resolver
        self.clock = clock

    async def read(
        self, *, source_branch: Branch, destination_branch: Branch, at: Timestamp | None = None
    ) -> BeforeMergeReading:
        """Read what a merge of the source branch would check.

        Args:
            at: The time of the reading, which a caller gives when its diff ends before the current time. The current
                time when not given.

        """
        calculated_at = at or self.clock()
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
        )
