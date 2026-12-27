from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, override
from uuid import uuid4

from infrahub.core.constants import SYSTEM_USER_ID, SchemaPathType
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.diff_locker import DiffLocker
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.diff.model.path import BranchTrackingId, EnrichedDiffRootMetadata
from infrahub.core.merge.before_merge_check import BeforeMergeCheck
from infrahub.core.merge.conflict_gate import DataConflictGate
from infrahub.core.merge.schema_gate import GateValidationRecorder, MergeSchemaGate
from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan, MergeSchemaSource, StoredSchemaChangeReader
from infrahub.core.merge.schema_step_applier import SchemaVertexMetadataStore
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.before_merge.models import BeforeMergeMigrationCounts, BeforeMergeNodeIds
from infrahub.core.schema_change.before_merge.protocols import (
    BeforeMergeCounter,
    BeforeMergeNodeIdSource,
    BeforeMergeReadingSource,
    BeforeMergeResultStore,
)
from infrahub.core.schema_change.before_merge.step_validator import BeforeMergeStepValidator
from infrahub.core.schema_change.enums import (
    SchemaChangeSource,
    SchemaChangeStepDirection,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.protocols import MergeSchemaPlanSource
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.planner import PlannedStep, StoredSchemaChange
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.schema_change.version_resolver import AppliedVersionReader
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.determiner import ConstraintValidatorDeterminer
from tests.adapters.cache import MemoryCache
from tests.unit.core.schema_change.replay.helpers import (
    DEFAULT_BRANCH_FIRST_VERSION,
    RecordingMigrationValidator,
    plan_schema_changes,
    schema_after,
    schema_changes_of_both_sides,
    side_schema_changes,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import NodeDiffFieldSummary
    from infrahub.core.merge.constraints import MergeConstraintValidationResult
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.models import SchemaItemCause, SchemaUpdateConstraintInfo
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.before_merge.models import (
        BeforeMergeReading,
        BeforeMergeStepValidation,
        BeforeMergeValidation,
    )
    from infrahub.core.schema_change.before_merge.protocols import DataConstraintValidator
    from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecords
    from infrahub.core.schema_change.merge_application_repository import CreatedMergeApplication
    from infrahub.core.schema_change.operations import SchemaOperation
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
SCHEMA_CHANGE_APPLIED_AT = Timestamp("2026-12-01T09:00:00.000000Z")

COPY_PREVIOUS_METADATA = "copy_previous_metadata"
VALIDATE_CONSTRAINTS = "validate_constraints"
READ_HIGHEST_VERSION = "read_highest_version"
BUILD_PLAN = "build_plan"
CHECK_DATA_CONFLICTS = "check_data_conflicts"
READ_VALIDATION_OUTCOMES = "read_validation_outcomes"
READ_BEFORE_MERGE = "read_before_merge"
VALIDATE_STEPS = "validate_steps"
VALIDATE_DATA = "validate_data"
READ_NODE_IDS = "read_node_ids"
COUNT_MIGRATIONS = "count_migrations"
STORE_BEFORE_MERGE = "store_before_merge"
NODE_VALUE = "SN-48213"
DATABASE_MESSAGE = "Neo.ClientError.Statement.SyntaxError at bolt://database:7687"
SERIAL_OPTIONAL_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind="InfraDevice", field_name="serial", property_name="optional"
)
SERIAL_UNIQUE_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind="InfraDevice", field_name="serial", property_name="unique"
)
DEVICE_UNIQUENESS_PATH = SchemaPath(
    path_type=SchemaPathType.NODE,
    schema_kind="InfraDevice",
    field_name="uniqueness_constraints",
    property_name="uniqueness_constraints",
)
ASSET_TAG_PATH = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="InfraDevice", field_name="asset_tag")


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
    on_default_branch, on_branch = schema_changes_of_both_sides(default_branch_changes, branch_changes)
    return MergeSchemaPlan(
        plan=plan_schema_changes(
            base_schema=base_schema, default_branch_changes=on_default_branch, branch_changes=on_branch
        ),
        resolutions=SchemaConflictResolutions(),
        schema_hash="branch-hash",
        default_branch_schema_hash="default-hash",
        resolutions_hash="selection-hash",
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


class FixedMergeSchemaPlanSource(MergeSchemaPlanSource):
    """Returns the plan it was built with, and keeps the branches and the time of each request."""

    def __init__(self, plan: MergeSchemaPlan, order: list[str]) -> None:
        self.plan = plan
        self.order = order
        self.requests: list[tuple[Branch, Branch, Timestamp]] = []
        """The branch, the default branch and the time of each request."""

    @override
    async def build(self, *, branch: Branch, default_branch: Branch, at: Timestamp) -> MergeSchemaPlan:
        self.order.append(BUILD_PLAN)
        self.requests.append((branch, default_branch, at))
        return self.plan


class RecordingDataConflictGate(DataConflictGate):
    """A conflict gate that keeps the branch of each check, then raises `error` when it has one."""

    def __init__(self, order: list[str], error: Exception | None = None) -> None:
        self.order = order
        self.error = error
        self.checked: list[Branch] = []

    @override
    async def check(self, *, branch: Branch) -> None:
        self.order.append(CHECK_DATA_CONFLICTS)
        self.checked.append(branch)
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
        self.error: Exception | None = None

    @override
    async def outcomes(
        self, *, branch: Branch, default_branch: Branch, plan: MergeSchemaPlan, user_id: str
    ) -> dict[str, list[ValidationOutcome]]:
        self.order.append(READ_VALIDATION_OUTCOMES)
        self.requests.append(
            BeforeMergeCheckRequest(branch=branch, default_branch=default_branch, plan=plan, user_id=user_id)
        )
        if self.error is not None:
            raise self.error
        return self.outcomes_by_schema_change


class FixedBeforeMergeReader(BeforeMergeReadingSource):
    """Return one reading, or raise one error, and keep the branches and the time the merge asked for."""

    def __init__(self, *, order: list[str], reading: BeforeMergeReading) -> None:
        self.order = order
        self.reading = reading
        self.error: Exception | None = None
        self.requests: list[tuple[Branch, Branch, Timestamp]] = []

    @override
    async def read(self, *, branch: Branch, default_branch: Branch, at: Timestamp) -> BeforeMergeReading:
        self.order.append(READ_BEFORE_MERGE)
        self.requests.append((branch, default_branch, at))
        if self.error is not None:
            raise self.error
        return self.reading


class RecordingBeforeMergeStepValidator(BeforeMergeStepValidator):
    """Validate with supplied outcomes and record when the merge requested them."""

    def __init__(
        self, *, order: list[str], before_merge_check: BeforeMergeCheck, constraint_validator: DataConstraintValidator
    ) -> None:
        super().__init__(before_merge_check=before_merge_check, constraint_validator=constraint_validator)
        self.order = order

    @override
    async def validate_steps(
        self, *, reading: BeforeMergeReading, user_id: str
    ) -> tuple[BeforeMergeStepValidation, ...]:
        self.order.append(VALIDATE_STEPS)
        return await super().validate_steps(reading=reading, user_id=user_id)

    @override
    async def validate_data(self, *, reading: BeforeMergeReading) -> MergeConstraintValidationResult | None:
        self.order.append(VALIDATE_DATA)
        return await super().validate_data(reading=reading)


class RecordingBeforeMergeNodeIdReader(BeforeMergeNodeIdSource):
    def __init__(self, *, order: list[str]) -> None:
        self.order = order
        self.error: BaseException | None = None
        self.node_ids = BeforeMergeNodeIds(default_on_branch=("branch-node",), branch_on_default=("main-node",))

    @override
    async def read(self, *, reading: BeforeMergeReading) -> BeforeMergeNodeIds:
        self.order.append(READ_NODE_IDS)
        if self.error is not None:
            raise self.error
        return self.node_ids


class RecordingBeforeMergeMigrationCounter(BeforeMergeCounter):
    def __init__(self, *, order: list[str]) -> None:
        self.order = order
        self.error: BaseException | None = None
        self.counts: BeforeMergeMigrationCounts | None = None
        self.node_ids: list[BeforeMergeNodeIds] = []

    @override
    async def count(
        self, *, reading: BeforeMergeReading, validation: BeforeMergeValidation, node_ids: BeforeMergeNodeIds
    ) -> BeforeMergeMigrationCounts:
        self.order.append(COUNT_MIGRATIONS)
        self.node_ids.append(node_ids)
        if self.error is not None:
            raise self.error
        return self.counts or BeforeMergeMigrationCounts(by_step=tuple(() for _ in validation.steps))


class RecordingBeforeMergeResultStore(BeforeMergeResultStore):
    """Keep the completed records of each merge, or fail the write with the given error."""

    def __init__(self, *, order: list[str], error: Exception | None = None) -> None:
        self.order = order
        self.error = error
        self.writes: list[tuple[str, BeforeMergeRecords]] = []

    @override
    async def store_done(self, *, branch: str, records: BeforeMergeRecords) -> None:
        self.order.append(STORE_BEFORE_MERGE)
        if self.error is not None:
            raise self.error
        self.writes.append((branch, records))


@dataclass(frozen=True)
class RecordedGateValidation:
    reading: BeforeMergeReading
    validation: BeforeMergeValidation
    application: CreatedMergeApplication | None
    user_id: str


class RecordingGateValidationRecorder(GateValidationRecorder):
    """Keeps what each call gave it, and reports the details as stored."""

    def __init__(self) -> None:
        self.records: list[RecordedGateValidation] = []

    @override
    async def record(
        self,
        *,
        reading: BeforeMergeReading,
        validation: BeforeMergeValidation,
        application: CreatedMergeApplication | None,
        user_id: str,
    ) -> bool:
        self.records.append(
            RecordedGateValidation(reading=reading, validation=validation, application=application, user_id=user_id)
        )
        return True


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


def failed_outcome(
    *, constraint_name: str, path: SchemaPath, total: int, causes: tuple[SchemaItemCause, ...] = ()
) -> ValidationOutcome:
    return ValidationOutcome(
        constraint_name=constraint_name,
        schema_path=path,
        result=SchemaChangeValidationResult.FAILED,
        error=None,
        failing_nodes_total=total,
        failing_node_ids=tuple(f"node-{index}" for index in range(total)),
        failing_node_details=tuple(f"serial='{NODE_VALUE}'" for _ in range(total)),
        causes=causes,
    )


def errored_outcome(*, constraint_name: str, path: SchemaPath) -> ValidationOutcome:
    return ValidationOutcome(
        constraint_name=constraint_name,
        schema_path=path,
        result=SchemaChangeValidationResult.ERROR,
        error=DATABASE_MESSAGE,
        failing_nodes_total=0,
        failing_node_ids=(),
        failing_node_details=(),
        causes=(),
    )


def passed_outcome(*, constraint_name: str, path: SchemaPath) -> ValidationOutcome:
    return ValidationOutcome(
        constraint_name=constraint_name,
        schema_path=path,
        result=SchemaChangeValidationResult.PASSED,
        error=None,
        failing_nodes_total=0,
        failing_node_ids=(),
        failing_node_details=(),
        causes=(),
    )


def planned_step(
    *,
    schema_change_id: str,
    version: int,
    summary: str,
    refusal: str | None = None,
    operations: tuple[SchemaOperation, ...] = (),
) -> PlannedStep:
    return PlannedStep(
        direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
        schema_change=StoredSchemaChange(
            schema_change_id=schema_change_id,
            version=version,
            applied_at=SCHEMA_CHANGE_APPLIED_AT,
            summary=summary,
            source=SchemaChangeSource.USER,
            operations=operations,
        ),
        operations=(),
        operation_positions=(),
        left_out=(),
        origin_schema=None,
        candidate=None,
        last_schema=None,
        replaced_constraints=frozenset(),
        refusal=refusal,
        checked=True,
        saves_schema=True,
    )
