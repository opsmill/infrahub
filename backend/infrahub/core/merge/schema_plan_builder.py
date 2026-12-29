from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, override

from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.planner import SchemaReplayPlan
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.before_merge.protocols import ConflictSelectionReader
    from infrahub.core.schema_change.protocols import StoredSchemaReader
    from infrahub.core.schema_change.replay.planner import SchemaReplayPlanner
    from infrahub.core.schema_change.repository import AppliedSchemaChanges


class StoredSchemaChangeReader(Protocol):
    """Reads the applied schema changes of several branches in one query."""

    async def list_applied_schema_changes(
        self, *, ranges: Sequence[AppliedSchemaChangeRange]
    ) -> dict[str, AppliedSchemaChanges]: ...


@dataclass(frozen=True)
class SchemaChangesOfBothBranches:
    """The schema changes that an operation plans its steps from, those of each branch in the order in which it applied them."""

    branch: AppliedSchemaChanges

    default_branch: AppliedSchemaChanges
    """Those that the default branch applied after the `branched_from` of the branch."""

    ancestor_schema: SchemaBranch | None
    """The schema of the default branch at the `branched_from` of the branch; `None` when the read did not load it."""


class SchemaChangesReader(Protocol):
    """Reads the schema changes that an operation on a branch plans its steps from; it writes nothing."""

    async def read(self, *, branch: Branch, default_branch: Branch, at: Timestamp) -> SchemaChangesOfBothBranches:
        """Return the schema changes that each branch had applied at `at`.

        Raises:
            MergeRefusedError: When the schema changes of a branch cannot be given, for a reason that the user can clear.

        """
        ...


class StoredSchemaChangesReader(SchemaChangesReader):
    """Returns the schema changes that the database holds."""

    def __init__(self, records: StoredSchemaChangeReader) -> None:
        self.records = records

    @override
    async def read(self, *, branch: Branch, default_branch: Branch, at: Timestamp) -> SchemaChangesOfBothBranches:
        applied = await self.records.list_applied_schema_changes(
            ranges=[
                AppliedSchemaChangeRange(branch=branch.name, applied_at_or_before=at),
                AppliedSchemaChangeRange(
                    branch=default_branch.name,
                    applied_after=Timestamp(branch.get_branched_from()),
                    applied_at_or_before=at,
                ),
            ]
        )
        return SchemaChangesOfBothBranches(
            branch=applied[branch.name], default_branch=applied[default_branch.name], ancestor_schema=None
        )


class MergeSchemaSource(Protocol):
    """Gives the schema that the registry holds for a branch."""

    def get_schema_branch(self, *, name: str) -> SchemaBranch: ...


class CurrentSchemaReader(Protocol):
    async def read_schema(self, *, branch_name: str) -> SchemaBranch: ...


class MergeRegistrySchemaReader:
    """Return the schema that the registry holds for a branch, without reloading it."""

    def __init__(self, schema_source: MergeSchemaSource) -> None:
        self.schema_source = schema_source

    async def read_schema(self, *, branch_name: str) -> SchemaBranch:
        return self.schema_source.get_schema_branch(name=branch_name)


@dataclass(frozen=True)
class MergeSchemaPlan:
    """The steps that a merge of a branch applies, with what they were planned from at the time of the plan."""

    plan: SchemaReplayPlan
    schema_hash: str
    default_branch_schema_hash: str
    resolutions_hash: str
    resolutions: SchemaConflictResolutions
    """The conflicts of the branch's diff on schema vertices; none when neither side has a schema change."""

    ancestor_schema: SchemaBranch | None
    """The schema of the default branch at `branched_from`; `None` when neither side has a schema change."""

    branch_version: int | None
    """The highest version of the branch at the time of the plan; `None` when it had applied no schema change."""

    default_branch_version: int | None
    """The highest version of the default branch at the time of the plan; `None` when it had applied no schema change."""

    branched_from: str
    """The `branched_from` of the branch when the plan was built."""


class MergeSchemaPlanBuilder:
    """Reads the schema changes and the schemas of both sides of a merge, and plans the steps of the merge."""

    def __init__(
        self,
        current_schemas: CurrentSchemaReader,
        schema_reader: StoredSchemaReader,
        schema_changes_reader: SchemaChangesReader,
        selection_reader: ConflictSelectionReader,
        planner: SchemaReplayPlanner,
    ) -> None:
        self.current_schemas = current_schemas
        self.schema_reader = schema_reader
        self.schema_changes_reader = schema_changes_reader
        self.selection_reader = selection_reader
        self.planner = planner

    async def _read_schema(self, *, branch: Branch, applied: AppliedSchemaChanges, at: Timestamp) -> SchemaBranch:
        """Return the schema of the branch at `at`: the current one unless the branch applied a schema change after `at`."""
        if applied.highest_version == applied.highest_version_at_or_before:
            schema = await self.current_schemas.read_schema(branch_name=branch.name)
            # A refresh of the registry deletes from its shared cache the node schemas that no registered schema uses.
            return schema.duplicate_with_own_cache(name=branch.name)
        return await self.schema_reader.load_schema(branch=branch, at=at)

    async def build(self, *, branch: Branch, default_branch: Branch, at: Timestamp) -> MergeSchemaPlan:
        """Plan the steps from the schema changes and the schemas of both branches at `at`, without writing anything.

        A plan without schema changes needs no ancestor schema.

        Raises:
            MergeRefusedError: When the schema changes of a branch cannot be given, for a reason that the user can clear.

        """
        branched_from = branch.get_branched_from()
        schema_changes = await self.schema_changes_reader.read(branch=branch, default_branch=default_branch, at=at)
        branch_changes, default_branch_changes = schema_changes.branch, schema_changes.default_branch
        # A branch reload can copy the default schema when the stored hashes match.
        default_branch_schema = await self._read_schema(branch=default_branch, applied=default_branch_changes, at=at)
        branch_schema = await self._read_schema(branch=branch, applied=branch_changes, at=at)
        selections = await self.selection_reader.read(branch=branch)

        if branch_changes.schema_changes or default_branch_changes.schema_changes:
            ancestor_schema = schema_changes.ancestor_schema or await self.schema_reader.load_schema(
                branch=default_branch, at=Timestamp(branched_from)
            )
            resolutions = selections.resolve(ancestor_schema=ancestor_schema)
            plan = self.planner.plan(
                ancestor_schema=ancestor_schema,
                default_branch_schema=default_branch_schema,
                branch_schema=branch_schema,
                default_branch_changes=default_branch_changes.schema_changes,
                branch_changes=branch_changes.schema_changes,
                resolutions=resolutions,
            )
        else:
            ancestor_schema = None
            resolutions = SchemaConflictResolutions()
            plan = SchemaReplayPlan(default_on_branch=(), branch_on_default=(), final_schema=default_branch_schema)

        return MergeSchemaPlan(
            plan=plan,
            schema_hash=branch_schema.get_hash(),
            default_branch_schema_hash=default_branch_schema.get_hash(),
            resolutions_hash=selections.hash(branch_schema=branch_schema, default_branch_schema=default_branch_schema),
            resolutions=resolutions,
            ancestor_schema=ancestor_schema,
            branch_version=branch_changes.highest_version_at_or_before,
            default_branch_version=default_branch_changes.highest_version_at_or_before,
            branched_from=branched_from,
        )
