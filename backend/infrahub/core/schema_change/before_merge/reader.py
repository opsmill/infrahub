from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.before_merge.models import BeforeMergeFacts, BeforeMergeReading
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_BRANCH_MERGE_REFUSED_ERROR
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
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
    ) -> None:
        self.plan_builder = plan_builder
        self.renamed_field_detector = renamed_field_detector
        self.renamed_kind_detector = renamed_kind_detector
        self.schema_changes = schema_changes
        self.constraint_reader = constraint_reader
        self.scope_resolver = scope_resolver

    async def read(self, *, branch: Branch, default_branch: Branch, at: Timestamp) -> BeforeMergeReading:
        """Read what a merge of the branch would check.

        Args:
            at: The time of the reading: the schema changes and the schemas of both branches are read at that time.

        """
        plan = await self.plan_builder.build(branch=branch, default_branch=default_branch, at=at)
        staged = await self.schema_changes.get_staged_schema_change(branch=branch.name)
        facts = BeforeMergeFacts(
            calculated_at=at,
            branched_from=Timestamp(plan.branched_from),
            branch_version=plan.branch_version,
            default_branch_version=plan.default_branch_version,
            schema_hash=plan.schema_hash,
            default_branch_schema_hash=plan.default_branch_schema_hash,
            staged_schema_change_id=staged.schema_change.uuid if staged is not None else None,
            resolutions_hash=plan.resolutions_hash,
        )

        fields = await self.renamed_field_detector.detect(plan=plan.plan, branch=branch)
        kinds = await self.renamed_kind_detector.detect(
            plan=plan.plan, ancestor_schema=plan.ancestor_schema, branch=branch
        )
        refusals = [item.count_message for item in (*fields, *kinds)]
        merge_refusals = [item.message for item in (*fields, *kinds)]
        if staged is not None:
            message = SCHEMA_CHANGE_STAGED_BRANCH_MERGE_REFUSED_ERROR.format(branch=branch.name)
            refusals.append(message)
            merge_refusals.append(message)

        if plan.plan.final_schema is not None:
            constraints, conflicted_fields = await self.constraint_reader.read_constraints(plan=plan.plan)
        else:
            constraints, conflicted_fields = (), frozenset()

        branch_scope, default_scope = self.scope_resolver.merge_scopes(
            branch=branch, default_branch=default_branch, at=at
        )
        return BeforeMergeReading(
            branch=branch,
            default_branch=default_branch,
            plan=plan,
            facts=facts,
            refusals=tuple(refusals),
            merge_refusals=tuple(merge_refusals),
            constraints=constraints,
            conflicted_fields=conflicted_fields,
            default_on_branch_scope=branch_scope,
            branch_on_default_scope=default_scope,
        )
