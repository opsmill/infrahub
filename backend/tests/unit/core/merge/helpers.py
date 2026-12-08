from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, override
from uuid import uuid4

from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.diff_locker import DiffLocker
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.diff.model.path import BranchTrackingId, EnrichedDiffRootMetadata
from infrahub.core.merge.before_merge_check import BeforeMergeCheck
from infrahub.core.merge.conflict_gate import DataConflictGate
from infrahub.core.merge.constraints import MergeConstraintValidator
from infrahub.core.merge.schema_gate import MergeSchemaGate
from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan, MergeSchemaSource, StoredSchemaChangeReader
from infrahub.core.merge.schema_step_applier import SchemaVertexMetadataStore
from infrahub.core.schema_change.merge_application_repository import CreatedMergeApplication
from infrahub.core.schema_change.protocols import MergeApplicationStore, MergeSchemaPlanSource, StoredSchemaReader
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.version_resolver import AppliedVersionReader
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.determiner import ConstraintValidatorDeterminer
from tests.adapters.cache import MemoryCache
from tests.unit.core.schema_change.replay.helpers import (
    RecordingMigrationValidator,
    RecordingStepSchemaUpdateExecutor,
    plan_schema_changes,
    schema_after,
    side_schema_changes,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import NodeDiffFieldSummary
    from infrahub.core.merge.constraints import MergeConstraintValidationResult
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaDiff, SchemaUpdateConstraintInfo, SchemaUpdateMigrationInfo
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
    from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord, SchemaChangeCopy
    from infrahub.core.schema_change.models import SchemaChangeMigration
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.schema_change.repository import (
        AppliedSchemaChangeRange,
        AppliedSchemaChanges,
        AppliedSchemaChangeVersion,
    )
    from infrahub.core.validators.models.validate_migration import (
        SchemaValidateMigrationData,
        SchemaValidatorPathResponseData,
    )
    from infrahub.lock import InfrahubLockRegistry
    from tests.adapters.lock import LockTimeline

BRANCHED_FROM = "2026-12-01T08:00:00.000000Z"
DEFAULT_BRANCH_FIRST_VERSION = 1
BRANCH_FIRST_VERSION = 101
APPLICATION_ID = "0a6f2c1e-93d7-4b58-a1c4-7e2d9f5b3a60"

DELETE_UNAPPLIED_MERGE_APPLICATIONS = "delete_unapplied_merge_applications"
CREATE_MERGE_APPLICATION = "create_merge_application"
CLOSE_MERGE_APPLICATION = "close_merge_application"
CREATE_FINAL_VALIDATION_RECORDS = "create_final_validation_records"
COMPLETE_MERGE_APPLICATION = "complete_merge_application"
GET_FAILED_MIGRATION = "get_failed_migration"
GET_MERGE_APPLICATION = "get_merge_application"
UNDO_MERGE_COMPLETION = "undo_merge_completion"
COPY_PREVIOUS_METADATA = "copy_previous_metadata"
VALIDATE_CONSTRAINTS = "validate_constraints"
READ_HIGHEST_VERSION = "read_highest_version"
BUILD_PLAN = "build_plan"
CHECK_DATA_CONFLICTS = "check_data_conflicts"
READ_VALIDATION_OUTCOMES = "read_validation_outcomes"


class ConcurrencyRecordingMigrationValidator(RecordingMigrationValidator):
    """A migration validator that keeps each message, and the highest number of validations that ran at the same time."""

    def __init__(self, *, responses: Sequence[SchemaValidatorPathResponseData] = ()) -> None:
        super().__init__(responses=responses)
        self.nbr_running = 0
        self.max_running = 0

    @override
    async def validate(self, *, message: SchemaValidateMigrationData) -> list[SchemaValidatorPathResponseData]:
        self.nbr_running += 1
        self.max_running = max(self.max_running, self.nbr_running)
        try:
            # Gives the loop to the validations that wait to start, so that those that no bound holds back start now.
            await asyncio.sleep(0)
            return await super().validate(message=message)
        finally:
            self.nbr_running -= 1


def build_merge_plan(
    *,
    base_schema: SchemaBranch,
    default_branch_changes: Sequence[Sequence[SchemaOperation]] = (),
    branch_changes: Sequence[Sequence[SchemaOperation]] = (),
) -> MergeSchemaPlan:
    """Plan the merge of a branch and a default branch that started from the base schema and made these schema changes.

    Each side numbers its schema changes from its first version, and the ID and the summary of a schema change are
    made from its version.
    """
    on_default_branch = side_schema_changes(default_branch_changes, first_version=DEFAULT_BRANCH_FIRST_VERSION)
    on_branch = side_schema_changes(branch_changes, first_version=BRANCH_FIRST_VERSION)
    return MergeSchemaPlan(
        plan=plan_schema_changes(
            base_schema=base_schema, default_branch_changes=on_default_branch, branch_changes=on_branch
        ),
        resolutions=SchemaConflictResolutions(),
        ancestor_schema=base_schema,
        branch_version=on_branch[-1].version if on_branch else None,
        default_branch_version=on_default_branch[-1].version if on_default_branch else None,
        branched_from=BRANCHED_FROM,
    )


def default_branch_schema_after(
    *, base_schema: SchemaBranch, default_branch_changes: Sequence[Sequence[SchemaOperation]]
) -> SchemaBranch:
    """Return the schema of a default branch that started from the base schema and made these schema changes."""
    return schema_after(
        schema=base_schema,
        schema_changes=side_schema_changes(default_branch_changes, first_version=DEFAULT_BRANCH_FIRST_VERSION),
    )


def planned_steps(plan: MergeSchemaPlan) -> tuple[PlannedStep, ...]:
    """Return the steps of a plan in the order that a merge stores and runs them."""
    return (*plan.plan.default_on_branch, *plan.plan.branch_on_default)


def step_ids_of(plan: MergeSchemaPlan) -> tuple[str, ...]:
    """Return the ID that the recording store gives each step of a plan, in the order of the steps."""
    return tuple(f"step-{position}" for position in range(len(planned_steps(plan))))


@dataclass(frozen=True)
class MergeStoreCall:
    method: str
    arguments: dict[str, object]


class RecordingMergeApplicationStore(MergeApplicationStore):
    """A store of merge applications that keeps each call and appends its name to `order`, which it can share; it stores nothing.

    `create_merge_application` returns `APPLICATION_ID` and one step ID for each step, made from its position.
    """

    def __init__(self, order: list[str], timeline: LockTimeline | None = None) -> None:
        self.order = order
        self.timeline = timeline
        """Gets a checkpoint named after `complete_merge_application` at each call of it."""

        self.failed_migration: SchemaChangeMigration | None = None
        """What `get_failed_migration` returns."""

        self.failed_migration_error: Exception | None = None
        """What `get_failed_migration` raises, after it kept the call."""

        self.final_validation_error: Exception | None = None
        """What `create_final_validation_records` raises, after it kept the call."""

        self.completion_stored = True
        """What `complete_merge_application` returns."""

        self.completion_error: Exception | None = None
        """What `complete_merge_application` raises, after it kept the call."""

        self.stored_application: MergeApplicationRecord | None = None
        """What `get_merge_application` returns."""

        self.read_error: Exception | None = None
        """What `get_merge_application` raises, after it kept the call."""

        self.close_error: Exception | None = None
        """What `close_merge_application` raises, after it kept the call."""

        self.calls: list[MergeStoreCall] = []

    def _record(self, method: str, **arguments: object) -> None:
        self.order.append(method)
        self.calls.append(MergeStoreCall(method=method, arguments=arguments))

    def calls_of(self, method: str) -> list[dict[str, object]]:
        return [call.arguments for call in self.calls if call.method == method]

    @override
    async def delete_unapplied_merge_applications(self, *, source_branch: str, batch_size: int) -> int:
        self._record(DELETE_UNAPPLIED_MERGE_APPLICATIONS, source_branch=source_branch, batch_size=batch_size)
        return 1

    @override
    async def create_merge_application(
        self, *, branch: str, source_branch: str, at: Timestamp, steps: Sequence[PlannedStep], user_id: str
    ) -> CreatedMergeApplication:
        self._record(
            CREATE_MERGE_APPLICATION,
            branch=branch,
            source_branch=source_branch,
            at=at,
            steps=tuple(steps),
            user_id=user_id,
        )
        return CreatedMergeApplication(
            application_id=APPLICATION_ID, step_ids=tuple(f"step-{position}" for position in range(len(steps)))
        )

    @override
    async def close_merge_application(
        self, *, application_id: str, status: SchemaChangeApplicationStatus, error: str, user_id: str
    ) -> bool:
        self._record(
            CLOSE_MERGE_APPLICATION, application_id=application_id, status=status, error=error, user_id=user_id
        )
        if self.close_error is not None:
            raise self.close_error
        return True

    @override
    async def create_final_validation_records(
        self, *, application_id: str, validations: Sequence[ValidationOutcome]
    ) -> None:
        self._record(CREATE_FINAL_VALIDATION_RECORDS, application_id=application_id, validations=list(validations))
        if self.final_validation_error is not None:
            raise self.final_validation_error

    @override
    async def complete_merge_application(
        self,
        *,
        application_id: str,
        default_branch: str,
        copies: Sequence[SchemaChangeCopy],
        parent_id: str | None,
        user_id: str,
    ) -> bool:
        if self.timeline is not None:
            self.timeline.checkpoint(COMPLETE_MERGE_APPLICATION)
        self._record(
            COMPLETE_MERGE_APPLICATION,
            application_id=application_id,
            default_branch=default_branch,
            copies=list(copies),
            parent_id=parent_id,
            user_id=user_id,
        )
        if self.completion_error is not None:
            raise self.completion_error
        return self.completion_stored

    @override
    async def get_failed_migration(self, *, step_id: str) -> SchemaChangeMigration | None:
        self._record(GET_FAILED_MIGRATION, step_id=step_id)
        if self.failed_migration_error is not None:
            raise self.failed_migration_error
        return self.failed_migration

    @override
    async def get_merge_application(self, *, source_branch: str, merge_at: Timestamp) -> MergeApplicationRecord | None:
        self._record(GET_MERGE_APPLICATION, source_branch=source_branch, merge_at=merge_at)
        if self.read_error is not None:
            raise self.read_error
        return self.stored_application

    @override
    async def undo_merge_completion(self, *, application_id: str) -> bool:
        self._record(UNDO_MERGE_COMPLETION, application_id=application_id)
        return True


class FixedMergeSchemaPlanSource(MergeSchemaPlanSource):
    """Returns the plan it was built with, and keeps the branches of each request."""

    def __init__(self, plan: MergeSchemaPlan, order: list[str]) -> None:
        self.plan = plan
        self.order = order
        self.requests: list[tuple[Branch, Branch]] = []
        """The source branch and the destination branch of each request."""

    @override
    async def build(self, *, source_branch: Branch, destination_branch: Branch) -> MergeSchemaPlan:
        self.order.append(BUILD_PLAN)
        self.requests.append((source_branch, destination_branch))
        return self.plan


class RecordingDataConflictGate(DataConflictGate):
    """A conflict gate that keeps the branch of each check, then raises `error` when it has one."""

    def __init__(self, order: list[str], error: Exception | None = None) -> None:
        self.order = order
        self.error = error
        self.checked: list[Branch] = []

    @override
    async def check(self, *, source_branch: Branch) -> None:
        self.order.append(CHECK_DATA_CONFLICTS)
        self.checked.append(source_branch)
        if self.error is not None:
            raise self.error


@dataclass(frozen=True)
class BeforeMergeCheckRequest:
    branch: Branch
    default_branch: Branch
    plan: MergeSchemaPlan
    user_id: str


class FixedBeforeMergeCheck(BeforeMergeCheck):
    """Returns the outcomes it was built with, by the ID of their schema change, and keeps each request."""

    def __init__(self, order: list[str], outcomes: Mapping[str, Sequence[ValidationOutcome]]) -> None:
        self.order = order
        self.outcomes_by_schema_change = {
            schema_change_id: list(step_outcomes) for schema_change_id, step_outcomes in outcomes.items()
        }
        self.requests: list[BeforeMergeCheckRequest] = []

    @override
    async def outcomes(
        self, *, branch: Branch, default_branch: Branch, plan: MergeSchemaPlan, user_id: str
    ) -> dict[str, list[ValidationOutcome]]:
        self.order.append(READ_VALIDATION_OUTCOMES)
        self.requests.append(
            BeforeMergeCheckRequest(branch=branch, default_branch=default_branch, plan=plan, user_id=user_id)
        )
        return self.outcomes_by_schema_change


class RecordingSchemaVertexMetadataStore(SchemaVertexMetadataStore):
    """A metadata store that counts its copies and appends the name of each one to `order`, then raises `error` when it has one."""

    def __init__(self, order: list[str], error: Exception | None = None) -> None:
        self.order = order
        self.error = error
        self.nbr_copies = 0

    @override
    async def copy_previous_metadata(self) -> None:
        self.order.append(COPY_PREVIOUS_METADATA)
        self.nbr_copies += 1
        if self.error is not None:
            raise self.error


class RegistrySavingStepSchemaUpdateExecutor(RecordingStepSchemaUpdateExecutor):
    """A schema update executor that keeps each call, then gives the registry the candidate schema as the schema of the branch.

    It writes nothing to a database and runs no migration. With an error, it raises it and leaves the registry as it is.
    """

    def __init__(self, order: list[str], schema_manager: SchemaManager, error: Exception | None = None) -> None:
        super().__init__(order=order, error=error)
        self.schema_manager = schema_manager

    @override
    async def execute(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        rollback_schema: SchemaBranch,
        candidate_schema: SchemaBranch,
        at: Timestamp,
        context: InfrahubContext,
        diff: SchemaDiff,
        migrations: list[SchemaUpdateMigrationInfo],
        limit: list[str],
        user_id: str,
        manage_rollback: bool,
        step_id: str,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
    ) -> str:
        schema_hash = await super().execute(
            branch=branch,
            origin_schema=origin_schema,
            rollback_schema=rollback_schema,
            candidate_schema=candidate_schema,
            at=at,
            context=context,
            diff=diff,
            migrations=migrations,
            limit=limit,
            user_id=user_id,
            manage_rollback=manage_rollback,
            step_id=step_id,
            node_scope=node_scope,
            operation_ats=operation_ats,
        )
        self.schema_manager.set_schema_branch(name=branch.name, schema=candidate_schema)
        return schema_hash


class OrderRecordingMigrationValidator(RecordingMigrationValidator):
    """A migration validator that keeps each message and appends its name to `order`, then raises `error` when it has one."""

    def __init__(
        self,
        order: list[str],
        *,
        responses: Sequence[SchemaValidatorPathResponseData] = (),
        error: Exception | None = None,
    ) -> None:
        super().__init__(responses=responses)
        self.order = order
        self.error = error

    @override
    async def validate(self, *, message: SchemaValidateMigrationData) -> list[SchemaValidatorPathResponseData]:
        self.order.append(VALIDATE_CONSTRAINTS)
        responses = await super().validate(message=message)
        if self.error is not None:
            raise self.error
        return responses


class CheckpointingVersionReader(AppliedVersionReader):
    """Returns the highest applied version it was built with for every branch, and marks each read on the lock timeline."""

    def __init__(self, timeline: LockTimeline, highest_version: AppliedSchemaChangeVersion | None) -> None:
        self.timeline = timeline
        self.highest_version = highest_version
        self.branches_read: list[str] = []

    @override
    async def get_highest_applied_version(self, *, branch: str) -> AppliedSchemaChangeVersion | None:
        self.timeline.checkpoint(READ_HIGHEST_VERSION)
        self.branches_read.append(branch)
        return self.highest_version

    @override
    async def get_highest_applied_version_at(self, *, branch: str, at: Timestamp) -> AppliedSchemaChangeVersion | None:
        return None


@dataclass(frozen=True)
class DataDiffConstraintRequest:
    schema_branch: SchemaBranch
    kinds: list[str]
    """The kind of each field summary given, in their order."""


class RecordingConstraintDeterminer(ConstraintValidatorDeterminer):
    """Returns the constraints it was built with, and keeps the schema and the kinds of each request; it reads nothing."""

    def __init__(self, constraints: Sequence[SchemaUpdateConstraintInfo] = ()) -> None:
        self.constraints = list(constraints)
        self.requests: list[DataDiffConstraintRequest] = []

    @override
    async def get_constraints(
        self, schema_branch: SchemaBranch, node_diffs: list[NodeDiffFieldSummary], filter_invalid: bool = True
    ) -> list[SchemaUpdateConstraintInfo]:
        self.requests.append(
            DataDiffConstraintRequest(schema_branch=schema_branch, kinds=[summary.kind for summary in node_diffs])
        )
        return list(self.constraints)


UPDATE_BRANCH_DIFF = "update_branch_diff"
CHECK_SCHEMA_CHANGES = "check_schema_changes"
VALIDATE_DATA_DIFF = "validate_data_diff"
MERGE_GRAPH = "merge_graph"


class RecordingDiffCoordinator(DiffCoordinator):
    """A diff coordinator that keeps the branches of each update and calculates nothing."""

    def __init__(self, order: list[str]) -> None:
        self.order = order
        self.updates: list[tuple[Branch, Branch]] = []
        """The base branch and the diff branch of each update."""

    @override
    async def update_branch_diff(
        self, base_branch: Branch, diff_branch: Branch, proposed_change_id: str | None = None
    ) -> EnrichedDiffRootMetadata:
        self.order.append(UPDATE_BRANCH_DIFF)
        self.updates.append((base_branch, diff_branch))
        now = Timestamp()
        return EnrichedDiffRootMetadata(
            base_branch_name=base_branch.name,
            diff_branch_name=diff_branch.name,
            from_time=now,
            to_time=now,
            uuid=str(uuid4()),
            tracking_id=BranchTrackingId(name=diff_branch.name),
        )


class RecordingDiffLocker(DiffLocker):
    """A diff locker whose locks come from the registry it is given."""

    def __init__(self, lock_registry: InfrahubLockRegistry) -> None:
        self.lock_registry = lock_registry


@dataclass(frozen=True)
class SchemaGateCheck:
    merge_at: Timestamp
    user_id: str


class FixedMergeSchemaGate(MergeSchemaGate):
    """Returns the result it was built with, or raises `error`, and keeps each check; it reads and stores nothing."""

    def __init__(
        self, order: list[str], timeline: LockTimeline, result: MergeSchemaGateResult, error: Exception | None = None
    ) -> None:
        self.order = order
        self.timeline = timeline
        self.result = result
        self.error = error
        self.checks: list[SchemaGateCheck] = []

    @override
    async def check(self, *, merge_at: Timestamp, user_id: str) -> MergeSchemaGateResult:
        self.order.append(CHECK_SCHEMA_CHANGES)
        self.timeline.checkpoint(CHECK_SCHEMA_CHANGES)
        self.checks.append(SchemaGateCheck(merge_at=merge_at, user_id=user_id))
        if self.error is not None:
            raise self.error
        return self.result


class FixedMergeConstraintValidator(MergeConstraintValidator):
    """Returns the result it was built with, and keeps the schema of each validation; it reads nothing."""

    def __init__(self, order: list[str], timeline: LockTimeline, result: MergeConstraintValidationResult) -> None:
        self.order = order
        self.timeline = timeline
        self.result = result
        self.candidate_schemas: list[SchemaBranch] = []

    @override
    async def validate(self, candidate_schema: SchemaBranch) -> MergeConstraintValidationResult:
        self.order.append(VALIDATE_DATA_DIFF)
        self.timeline.checkpoint(VALIDATE_DATA_DIFF)
        self.candidate_schemas.append(candidate_schema)
        return self.result


@dataclass(frozen=True)
class GraphMergeCall:
    at: Timestamp
    user_id: str
    excluded_kinds: tuple[str, ...]


class RecordingDiffMerger(DiffMerger):
    """A diff merger that keeps each graph merge, then raises `error` when it has one; it writes nothing."""

    def __init__(self, order: list[str], timeline: LockTimeline, error: Exception | None = None) -> None:
        self.order = order
        self.timeline = timeline
        self.error = error
        self.graph_merges: list[GraphMergeCall] = []

    @override
    async def merge_graph(
        self, at: Timestamp, user_id: str = SYSTEM_USER_ID, excluded_kinds: Sequence[str] = ()
    ) -> None:
        self.order.append(MERGE_GRAPH)
        self.timeline.checkpoint(MERGE_GRAPH)
        self.graph_merges.append(GraphMergeCall(at=at, user_id=user_id, excluded_kinds=tuple(excluded_kinds)))
        if self.error is not None:
            raise self.error


@dataclass(frozen=True)
class StoredSchemaRead:
    branch: str
    at: str | None


class RecordingStoredSchemaReader(StoredSchemaReader):
    """Returns the schema it was built with, and keeps the branch and the time of each read."""

    def __init__(self, schema: SchemaBranch) -> None:
        self.schema = schema
        self.reads: list[StoredSchemaRead] = []

    @override
    async def load_schema(self, *, branch: Branch, at: Timestamp | None = None) -> SchemaBranch:
        self.reads.append(StoredSchemaRead(branch=branch.name, at=None if at is None else at.to_string()))
        return self.schema


class FixedMergeSchemaSource(MergeSchemaSource):
    """Returns the schema it was built with for each branch name."""

    def __init__(self, schemas: Mapping[str, SchemaBranch]) -> None:
        self.schemas = dict(schemas)

    @override
    def get_schema_branch(self, *, name: str) -> SchemaBranch:
        return self.schemas[name]


class FixedStoredSchemaChangeReader(StoredSchemaChangeReader):
    """Returns the applied schema changes it was built with for each branch name, whatever the range."""

    def __init__(self, applied: Mapping[str, AppliedSchemaChanges]) -> None:
        self.applied = dict(applied)

    @override
    async def list_applied_schema_changes(
        self, *, ranges: Sequence[AppliedSchemaChangeRange]
    ) -> dict[str, AppliedSchemaChanges]:
        return {applied_range.branch: self.applied[applied_range.branch] for applied_range in ranges}


class FixedMergeSchemaChangeReader:
    """Says that every merge applies schema changes, or that none does, and keeps the branches of each read."""

    def __init__(self, applies_schema_changes: bool) -> None:
        self._applies_schema_changes = applies_schema_changes
        self.reads: list[tuple[str, str]] = []
        """The source branch and the destination branch of each read."""

    async def applies_schema_changes(self, *, source_branch: Branch, destination_branch: Branch) -> bool:
        self.reads.append((source_branch.name, destination_branch.name))
        return self._applies_schema_changes


class LockObservingCache(MemoryCache):
    """Keeps the locks that were held at each write of one key."""

    def __init__(self, timeline: LockTimeline, observed_key: str) -> None:
        super().__init__()
        self.timeline = timeline
        self.observed_key = observed_key
        self.locks_held_at_each_write: list[set[str]] = []

    @override
    async def set(self, key: str, value: str, expires: int | None = None, not_exists: bool = False) -> bool | None:
        if key == self.observed_key:
            self.locks_held_at_each_write.append(self.timeline.currently_held())
        return await super().set(key=key, value=value, expires=expires, not_exists=not_exists)
