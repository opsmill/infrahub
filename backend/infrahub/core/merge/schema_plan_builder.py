from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.planner import SchemaReplayPlan
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutionReader
    from infrahub.core.schema_change.replay.planner import SchemaReplayPlanner
    from infrahub.core.schema_change.repository import AppliedSchemaChanges
    from infrahub.database import InfrahubDatabase


class StoredSchemaChangeReader(Protocol):
    """Reads the applied schema changes of several branches in one query."""

    async def list_applied_schema_changes(
        self, *, ranges: Sequence[AppliedSchemaChangeRange]
    ) -> dict[str, AppliedSchemaChanges]: ...


class MergeSchemaSource(Protocol):
    """Gives the schema that the registry holds for a branch, and reads the schema of a branch at a time from the database."""

    def get_schema_branch(self, *, name: str) -> SchemaBranch: ...

    async def load_schema_from_db(self, *, db: InfrahubDatabase, branch: Branch, at: Timestamp) -> SchemaBranch: ...


@dataclass(frozen=True)
class MergeSchemaPlan:
    """The steps that a merge of a branch applies, with what they were planned from."""

    plan: SchemaReplayPlan
    resolutions: SchemaConflictResolutions
    """The conflicts of the branch's diff on schema vertices; none when neither side has a schema change."""

    ancestor_schema: SchemaBranch | None
    """The schema of the default branch at `branched_from`; `None` when neither side has a schema change."""

    branch_version: int | None
    """The highest applied version of the branch; `None` when it applied no schema change."""

    default_branch_version: int | None
    """The highest applied version of the default branch; `None` when it applied no schema change."""

    branched_from: str
    """The `branched_from` of the branch when the plan was built."""


class MergeSchemaPlanBuilder:
    """Reads the schema changes and the schemas of both sides of a merge, and plans the steps of the merge."""

    def __init__(
        self,
        db: InfrahubDatabase,
        schema_source: MergeSchemaSource,
        records: StoredSchemaChangeReader,
        resolution_reader: SchemaConflictResolutionReader,
        planner: SchemaReplayPlanner,
    ) -> None:
        self.db = db
        self.schema_source = schema_source
        self.records = records
        self.resolution_reader = resolution_reader
        self.planner = planner

    async def applies_schema_changes(self, *, source_branch: Branch, destination_branch: Branch) -> bool:
        """Return whether the plan of the merge of `source_branch` into `destination_branch` has at least one step."""
        branch_changes, default_branch_changes = await self._read_applied_schema_changes(
            source_branch=source_branch, destination_branch=destination_branch
        )
        return bool(branch_changes.schema_changes or default_branch_changes.schema_changes)

    async def _read_applied_schema_changes(
        self, *, source_branch: Branch, destination_branch: Branch
    ) -> tuple[AppliedSchemaChanges, AppliedSchemaChanges]:
        """Return the applied schema changes of the branch, then those that the default branch applied after the branch was created."""
        applied = await self.records.list_applied_schema_changes(
            ranges=[
                AppliedSchemaChangeRange(branch=source_branch.name),
                AppliedSchemaChangeRange(
                    branch=destination_branch.name, applied_after=Timestamp(source_branch.get_branched_from())
                ),
            ]
        )
        return applied[source_branch.name], applied[destination_branch.name]

    async def build(self, *, source_branch: Branch, destination_branch: Branch) -> MergeSchemaPlan:
        """Plan the merge of `source_branch` into `destination_branch`, the default branch; nothing is written.

        The plan has no step when neither side applied a schema change since `branched_from`; no schema is then read
        from the database, and the plan ends with the schema that the registry holds for the default branch.
        """
        branched_from = source_branch.get_branched_from()
        branched_at = Timestamp(branched_from)
        branch_changes, default_branch_changes = await self._read_applied_schema_changes(
            source_branch=source_branch, destination_branch=destination_branch
        )
        default_branch_schema = self.schema_source.get_schema_branch(name=destination_branch.name)

        if not branch_changes.schema_changes and not default_branch_changes.schema_changes:
            return MergeSchemaPlan(
                plan=SchemaReplayPlan(default_on_branch=(), branch_on_default=(), final_schema=default_branch_schema),
                resolutions=SchemaConflictResolutions(),
                ancestor_schema=None,
                branch_version=branch_changes.highest_version,
                default_branch_version=default_branch_changes.highest_version,
                branched_from=branched_from,
            )

        ancestor_schema = await self.schema_source.load_schema_from_db(
            db=self.db, branch=destination_branch, at=branched_at
        )
        resolutions = await self.resolution_reader.read(branch=source_branch, ancestor_schema=ancestor_schema)
        return MergeSchemaPlan(
            plan=self.planner.plan(
                ancestor_schema=ancestor_schema,
                default_branch_schema=default_branch_schema,
                branch_schema=self.schema_source.get_schema_branch(name=source_branch.name),
                default_branch_changes=default_branch_changes.schema_changes,
                branch_changes=branch_changes.schema_changes,
                resolutions=resolutions,
            ),
            resolutions=resolutions,
            ancestor_schema=ancestor_schema,
            branch_version=branch_changes.highest_version,
            default_branch_version=default_branch_changes.highest_version,
            branched_from=branched_from,
        )
