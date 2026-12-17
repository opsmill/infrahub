from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaChangeImpactStatus

if TYPE_CHECKING:
    from infrahub.core.merge.schema_plan_builder import MergeSchemaSource
    from infrahub.core.schema_change.before_merge.protocols import ConflictSelectionReader
    from infrahub.core.schema_change.models import SchemaChangeImpact
    from infrahub.core.schema_change.protocols import BeforeMergeVersionReader, BranchStateReader


class BeforeMergeOutOfDateReader:
    """Compare a pre-merge result with the stored branches and current schema conflict selections."""

    def __init__(
        self,
        *,
        branch_reader: BranchStateReader,
        versions: BeforeMergeVersionReader,
        schema_source: MergeSchemaSource,
        selection_reader: ConflictSelectionReader,
        default_branch_name: str,
    ) -> None:
        self.branch_reader = branch_reader
        self.versions = versions
        self.schema_source = schema_source
        self.selection_reader = selection_reader
        self.default_branch_name = default_branch_name

    async def read(self, *, impact: SchemaChangeImpact) -> bool | None:
        if impact.status is not SchemaChangeImpactStatus.DONE:
            return None
        branch = await self.branch_reader.get_branch(name=impact.branch)
        staged = await self.versions.get_staged_schema_version(
            branch=branch.name, default_branch=self.default_branch_name
        )
        applied = await self.versions.get_highest_applied_versions(branches=(branch.name, self.default_branch_name))
        changed = impact.before_merge_inputs_changed(
            schema_hash=staged.schema_hash,
            default_branch_schema_hash=staged.default_branch_schema_hash,
            branched_from=branch.get_branched_from(),
            staged_schema_change_id=staged.schema_change_id,
            branch_version=applied[branch.name],
            default_branch_version=applied[self.default_branch_name],
        )
        if changed is not False:
            return changed
        selections = await self.selection_reader.read(branch=branch)
        resolutions_hash = selections.hash(
            branch_schema=self.schema_source.get_schema_branch(name=branch.name),
            default_branch_schema=self.schema_source.get_schema_branch(name=self.default_branch_name),
        )
        return impact.resolutions_hash != resolutions_hash
