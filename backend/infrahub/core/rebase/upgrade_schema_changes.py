from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, override

from infrahub_sdk.uuidt import UUIDT

from infrahub.core.merge.schema_plan_builder import SchemaChangesOfBothBranches, SchemaChangesReader
from infrahub.core.rebase.refusals import (
    refuse_rebase_for_unreadable_start_schema,
    refuse_rebase_for_unstated_schema_changes,
)
from infrahub.core.schema_change.difference_builder import SCHEMA_DIFFERENCE_ERRORS
from infrahub.core.schema_change.enums import SchemaChangeSource
from infrahub.core.schema_change.operations import build_schema_change_summary
from infrahub.core.schema_change.replay.planner import StoredSchemaChange
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.difference_builder import SchemaDifferenceOperationBuilder
    from infrahub.core.schema_change.protocols import StoredSchemaReader
    from infrahub.core.schema_change.repository import AppliedSchemaChanges


class UpgradeSchemaChangesReader(SchemaChangesReader):
    """Returns the stored schema changes of both branches, after those that neither branch stored before an upgrade.

    A version of Infrahub that stored no schema change left only the schemas that they produced. The missing schema
    changes of a branch are the difference between the schema that both branches started from and the schema of the
    branch just before its first stored schema change.
    """

    def __init__(
        self,
        stored_schema_changes_reader: SchemaChangesReader,
        schema_reader: StoredSchemaReader,
        difference_builder: SchemaDifferenceOperationBuilder,
        records_graph_version: int,
    ) -> None:
        """Build the reader.

        Args:
            records_graph_version: The graph version from which a branch has a stored schema change for each change of
                its schema.

        """
        self.stored_schema_changes_reader = stored_schema_changes_reader
        self.schema_reader = schema_reader
        self.difference_builder = difference_builder
        self.records_graph_version = records_graph_version

    @override
    async def read(self, *, branch: Branch, default_branch: Branch, at: Timestamp) -> SchemaChangesOfBothBranches:
        """Return the schema changes that each branch had applied at `at`, with one or two built for the missing ones.

        A built schema change has no version, and the source `upgrade`. Nothing is built for a branch whose graph version
        is the one of the records or a later one.

        Raises:
            MergeRefusedError: When this version does not accept a schema from before the upgrade, or when the missing
                schema changes of a branch cannot be stated as one or two schema changes.

        """
        stored = await self.stored_schema_changes_reader.read(branch=branch, default_branch=default_branch, at=at)
        if branch.graph_version is not None and branch.graph_version >= self.records_graph_version:
            return stored
        branched_from = Timestamp(branch.get_branched_from())
        try:
            ancestor_schema = await self.schema_reader.load_schema(branch=default_branch, at=branched_from)
        except SCHEMA_DIFFERENCE_ERRORS as exc:
            refusal = refuse_rebase_for_unreadable_start_schema(
                default_branch_name=default_branch.name, rebased_branch_name=branch.name, error=exc
            )
            raise refusal from exc
        return SchemaChangesOfBothBranches(
            branch=await self._with_missing_schema_changes(
                branch=branch,
                rebased_branch=branch,
                stored=stored.branch,
                ancestor_schema=ancestor_schema,
                branched_from=branched_from,
                at=at,
            ),
            default_branch=await self._with_missing_schema_changes(
                branch=default_branch,
                rebased_branch=branch,
                stored=stored.default_branch,
                ancestor_schema=ancestor_schema,
                branched_from=branched_from,
                at=at,
            ),
            ancestor_schema=ancestor_schema,
        )

    async def _with_missing_schema_changes(
        self,
        *,
        branch: Branch,
        rebased_branch: Branch,
        stored: AppliedSchemaChanges,
        ancestor_schema: SchemaBranch,
        branched_from: Timestamp,
        at: Timestamp,
    ) -> AppliedSchemaChanges:
        """Put the schema changes that a branch made after `branched_from` and did not store before its stored ones.

        Raises:
            MergeRefusedError: When this version does not accept the last schema that the branch had before its first
                stored schema change, or when these schema changes cannot be stated as one or two schema changes.

        """
        end_at = at
        if stored.schema_changes:
            first_applied_at = stored.schema_changes[0].applied_at
            if first_applied_at <= branched_from:
                # Only an earlier rebase stores one at that time, and it stores every schema change of the branch.
                return stored
            end_at = first_applied_at.subtract(microseconds=1)
        try:
            end_schema = await self.schema_reader.load_schema(branch=branch, at=end_at)
            operation_groups = self.difference_builder.build(start_schema=ancestor_schema, end_schema=end_schema)
        except SCHEMA_DIFFERENCE_ERRORS as exc:
            refusal = refuse_rebase_for_unstated_schema_changes(
                changed_branch_name=branch.name, rebased_branch_name=rebased_branch.name, error=exc
            )
            raise refusal from exc
        built = tuple(
            StoredSchemaChange(
                schema_change_id=str(UUIDT()),
                version=None,
                applied_at=end_at,
                summary=build_schema_change_summary(operations=operations),
                source=SchemaChangeSource.UPGRADE,
                operations=tuple(operations),
            )
            for operations in operation_groups
        )
        return replace(stored, schema_changes=(*built, *stored.schema_changes))
