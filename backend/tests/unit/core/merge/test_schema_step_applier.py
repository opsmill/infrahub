from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.diff.parent_node_adder import DiffParentNodeAdder
from infrahub.core.diff.repository.deserializer import EnrichedDiffDeserializer
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.merge.operation_branches import OperationBranches
from infrahub.core.merge.schema_gate import MergeSchemaGateResult
from infrahub.core.merge.schema_step_applier import MergeSchemaStepApplier
from infrahub.core.merge.steps_completion import MergeCompletion
from infrahub.core.merge.steps_final_check import MergeFinalCheck
from infrahub.core.migrations.schema.models import SchemaApplyMigrationData
from infrahub.core.migrations.schema.node_scope import (
    BranchDiffNodesScope,
    CreatedNodesScope,
    MigrationNodeScopeResolver,
)
from infrahub.core.path import SchemaPath
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema_change.enums import SchemaChangeMigrationStatus, SchemaChangeValidationResult
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.merge_application_repository import SchemaChangeCopy
from infrahub.core.schema_change.models import SchemaChangeMigration
from infrahub.core.schema_change.replay.step_migrator import StepMigrator
from infrahub.core.schema_change.replay.step_runner import SchemaReplayStepRunner
from infrahub.core.schema_change.replay.step_schema_saver import SchemaCandidateSaver
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner, ValidationOutcome
from infrahub.core.schema_change.repository import AppliedSchemaChangeVersion
from infrahub.core.schema_change.version_resolver import SchemaChangeVersionResolver
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData
from infrahub.exceptions import (
    DatabaseError,
    MergeFailedError,
    MergeFinalCheckFailedError,
    MergeSchemaStepFailedError,
    MigrationError,
)
from infrahub.workflows.catalogue import SCHEMA_APPLY_MIGRATION
from tests.adapters.lock import LockTimeline, RecordingLockRegistry
from tests.adapters.migration_recorder import RecordingMigrationRecordCreator
from tests.adapters.workflow import ExecutionRecordingWorkflow
from tests.helpers.log import find_logged_events
from tests.helpers.merge_application_doubles import (
    APPLICATION_ID,
    COMPLETE_MERGE_APPLICATION,
    CREATE_FINAL_VALIDATION_RECORDS,
    GET_FAILED_MIGRATION,
    RecordingMergeApplicationStore,
)
from tests.helpers.unusable_database import UnusableDatabase
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    EXECUTE_SCHEMA_UPDATE,
    MARK_STEP_APPLIED,
    MARK_STEP_RUNNING,
    RecordingStepRecordStore,
    RegistryWritingStepSchemaUpdateExecutor,
    add_element,
    remove_element,
    set_element_property,
)

from .helpers import (
    COPY_PREVIOUS_METADATA,
    READ_HIGHEST_VERSION,
    VALIDATE_CONSTRAINTS,
    CheckpointingVersionReader,
    OrderRecordingMigrationValidator,
    RecordingSchemaVertexMetadataStore,
    build_merge_plan,
    default_branch_schema_after,
    step_ids_of,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.models import SchemaDiff
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "branch-1"
DEVICE = "TestingDevice"
USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
MERGE_AT = "2026-12-02T10:00:00.000000Z"
ATLANTA_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
BOSTON_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
LATEST_DEFAULT_BRANCH_SCHEMA_CHANGE_ID = "5b3e8f17-2c4a-4d69-b0e1-9a7c6d5f4e32"
GLOBAL_SCHEMA_LOCK_NAME = "global.schema"
LOCAL_SCHEMA_LOCK_NAME = "local.schema"

ADD_ASSET_TAG = add_element(
    kind=DEVICE, section=ATTRIBUTES, definition={"name": "asset_tag", "kind": "Text", "optional": True}
)
ADD_RACK_UNIT = add_element(
    kind=DEVICE, section=ATTRIBUTES, definition={"name": "rack_unit", "kind": "Number", "optional": True}
)
MAKE_PART_NUMBER_UNIQUE = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="part_number", property_name="unique", value=True
)
LIMIT_MANUFACTURER = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="manufacturer", property_name="parameters.max_length", value=40
)
REMOVE_WEIGHT = remove_element(kind=DEVICE, section=ATTRIBUTES, name="weight")

PART_NUMBER_UNIQUE_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind=DEVICE, field_name="part_number", property_name="unique"
)
ASSET_TAG_PATH = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=DEVICE, field_name="asset_tag")
PART_NUMBER_HAS_DUPLICATES = SchemaValidatorPathResponseData(
    constraint_name="attribute.unique.update",
    schema_path=PART_NUMBER_UNIQUE_PATH,
    violations=[
        SchemaViolation(
            node_id=node_id,
            node_kind=DEVICE,
            display_label=f"Device {node_id}",
            full_display_label=f"Device {node_id} ({DEVICE})",
            message=f"Node Device {node_id} is not compliant.",
            detail="part_number='PN-1'",
        )
        for node_id in (ATLANTA_ID, BOSTON_ID)
    ],
)
MIGRATION_FAILURE = "Neo.ClientError.Statement.SyntaxError near part_number='PN-1'"
SAVE_FAILURE = "Unable to connect to bolt://database:7687"
DUPLICATES_FINAL_CHECK_FAILURE = (
    "the final check failed. The validation attribute.unique.update of the attribute 'part_number' of "
    "'TestingDevice' failed for 2 objects."
)


class AdvancingClock:
    """Reads `start` first, then a time `interval_seconds` later at each reading; an interval of 0 always reads `start`."""

    def __init__(self, *, start: Timestamp, interval_seconds: int) -> None:
        self.next_reading = start
        self.interval_seconds = interval_seconds

    def __call__(self) -> Timestamp:
        reading = self.next_reading
        self.next_reading = reading.add(seconds=self.interval_seconds)
        return reading


@dataclass(frozen=True)
class ApplierHarness:
    """A step applier built on doubles that share `order`, the names of their calls in the order they were made."""

    applier: MergeSchemaStepApplier
    gate_result: MergeSchemaGateResult
    order: list[str]
    store: RecordingMergeApplicationStore
    step_records: RecordingStepRecordStore
    executor: RegistryWritingStepSchemaUpdateExecutor
    workflow: ExecutionRecordingWorkflow
    validator: OrderRecordingMigrationValidator
    metadata_store: RecordingSchemaVertexMetadataStore
    version_reader: CheckpointingVersionReader
    schema_manager: SchemaManager
    timeline: LockTimeline
    context: InfrahubContext
    destination_branch: Branch
    merge_at: Timestamp

    async def apply(self) -> SchemaDiff | None:
        return await self.applier.apply(
            gate_result=self.gate_result, merge_at=self.merge_at, context=self.context, user_id=USER_ID
        )

    @property
    def step_timestamps(self) -> list[Timestamp]:
        """The timestamp that each step was stored as running with, in the order that the steps started."""
        return [at for _, at in self.step_records.running_writes]

    @property
    def started_step_ids(self) -> list[str]:
        return [step_id for step_id, _ in self.step_records.running_writes]

    @property
    def apply_migration_messages(self) -> list[SchemaApplyMigrationData]:
        """The message of each execution of the migration workflow, which is the only workflow that a step starts."""
        messages = [
            call["parameters"]["message"] for call in self.workflow.get_execute_calls_for(SCHEMA_APPLY_MIGRATION)
        ]
        assert len(messages) == len(self.workflow.calls)
        assert all(isinstance(message, SchemaApplyMigrationData) for message in messages)
        return messages


@dataclass(frozen=True)
class DoubleBehaviour:
    """What the doubles of a harness return and raise; without a value, every call succeeds."""

    step_records: RecordingStepRecordStore | None = None
    """The step record store of the step runner, whose `order` the other doubles share."""

    executor_error: Exception | None = None
    """What the save of a schema raises."""

    migration_failure: Exception | None = None
    """What the migration workflow raises."""

    metadata_error: Exception | None = None
    """What the copy of the metadata of the schema vertices raises."""

    validator_responses: Sequence[SchemaValidatorPathResponseData] = ()
    """What the validations of the final check return."""

    validator_error: Exception | None = None
    """What the validations of the final check raise."""

    failed_migration: SchemaChangeMigration | None = None
    """The migration record that the store returns for a failed step."""

    failed_migration_error: Exception | None = None
    """What the read of the migration record of a failed step raises."""

    final_validation_error: Exception | None = None
    """What the write of the validation records of the final check raises."""

    completion_stored: bool = True
    """What the write of the schema changes of the default branch returns."""

    completion_error: Exception | None = None
    """What the write of the schema changes of the default branch raises."""

    highest_version: AppliedSchemaChangeVersion | None = None
    """The last applied schema change of the default branch."""


EVERY_CALL_SUCCEEDS = DoubleBehaviour()


def build_harness(
    plan: MergeSchemaPlan,
    *,
    default_branch_schema: SchemaBranch,
    behaviour: DoubleBehaviour = EVERY_CALL_SUCCEEDS,
    clock: Callable[[], Timestamp] | None = None,
    application_id: str | None = APPLICATION_ID,
) -> ApplierHarness:
    """Build the step applier of the merge of a branch whose plan is `plan`, with a registry that holds `default_branch_schema`.

    Args:
        clock: What the applier reads the current time from; by default, a clock that reads one second after the merge
            timestamp, then one second later at each reading.
        application_id: The application that the checks before the merge stored; none for a plan with no step.

    """
    step_records = behaviour.step_records or RecordingStepRecordStore(order=[])
    order = step_records.order
    timeline = LockTimeline()
    schema_manager = SchemaManager()
    schema_manager.set_schema_branch(name=DEFAULT_BRANCH_NAME, schema=default_branch_schema)
    executor = RegistryWritingStepSchemaUpdateExecutor(
        order=order, schema_manager=schema_manager, error=behaviour.executor_error
    )
    workflow = ExecutionRecordingWorkflow()
    workflow.execute_results[SCHEMA_APPLY_MIGRATION.name] = []
    if behaviour.migration_failure is not None:
        workflow.failures.append(behaviour.migration_failure)
    validator = OrderRecordingMigrationValidator(
        order=order, responses=behaviour.validator_responses, error=behaviour.validator_error
    )
    metadata_store = RecordingSchemaVertexMetadataStore(order=order, error=behaviour.metadata_error)
    store = RecordingMergeApplicationStore(order=order, timeline=timeline)
    store.failed_migration = behaviour.failed_migration
    store.failed_migration_error = behaviour.failed_migration_error
    store.final_validation_error = behaviour.final_validation_error
    store.completion_stored = behaviour.completion_stored
    store.completion_error = behaviour.completion_error
    version_reader = CheckpointingVersionReader(timeline=timeline, highest_version=behaviour.highest_version)
    db = UnusableDatabase()
    diff_repository = DiffRepository(db=db, deserializer=EnrichedDiffDeserializer(parent_adder=DiffParentNodeAdder()))
    source_branch = Branch(name=BRANCH_NAME, branched_from=plan.branched_from)
    destination_branch = Branch(name=DEFAULT_BRANCH_NAME, is_default=True)
    return ApplierHarness(
        applier=MergeSchemaStepApplier(
            step_runner=SchemaReplayStepRunner(
                schema_saver=SchemaCandidateSaver(
                    candidate_builder=build_schema_candidate_builder(), executor=executor, schema_manager=schema_manager
                ),
                step_migrator=StepMigrator(
                    migration_runner=SchemaUpdateMigrationRunner(
                        executor=MigrationExecutor.WORKFLOW,
                        record_store=RecordingMigrationRecordCreator(),
                        workflow=workflow,
                    )
                ),
                step_records=step_records,
            ),
            scope_resolver=MigrationNodeScopeResolver(db=db, diff_repository=diff_repository),
            records=store,
            metadata_store=metadata_store,
            final_check=MergeFinalCheck(
                validation_runner=StepValidationRunner(migration_validator=validator),
                records=store,
                schema_manager=schema_manager,
                target_branch=destination_branch,
            ),
            completion=MergeCompletion(
                records=store,
                version_resolver=SchemaChangeVersionResolver(
                    repository=version_reader, default_branch_name=DEFAULT_BRANCH_NAME
                ),
                lock_registry=RecordingLockRegistry(timeline=timeline),
                target_branch=destination_branch,
            ),
            schema_manager=schema_manager,
            branches=OperationBranches(source=source_branch, target=destination_branch),
            clock=clock or AdvancingClock(start=Timestamp(MERGE_AT).add(seconds=1), interval_seconds=1),
        ),
        gate_result=MergeSchemaGateResult(
            plan=plan,
            application_id=application_id,
            step_ids=step_ids_of(plan) if application_id else (),
        ),
        order=order,
        store=store,
        step_records=step_records,
        executor=executor,
        workflow=workflow,
        validator=validator,
        metadata_store=metadata_store,
        version_reader=version_reader,
        schema_manager=schema_manager,
        timeline=timeline,
        context=InfrahubContext(
            branch=BranchContext(name=DEFAULT_BRANCH_NAME),
            account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID),
        ),
        destination_branch=destination_branch,
        merge_at=Timestamp(MERGE_AT),
    )


def harness_of(
    base_schema: SchemaBranch,
    *,
    default_branch_changes: Sequence[Sequence[SchemaOperation]] = (),
    branch_changes: Sequence[Sequence[SchemaOperation]] = (),
    behaviour: DoubleBehaviour = EVERY_CALL_SUCCEEDS,
    clock: Callable[[], Timestamp] | None = None,
) -> ApplierHarness:
    """Build the step applier of the merge of a branch and a default branch that started from the base schema and made these schema changes."""
    plan = build_merge_plan(
        base_schema=base_schema, default_branch_changes=default_branch_changes, branch_changes=branch_changes
    )
    assert plan.plan.refusals == []
    return build_harness(
        plan,
        default_branch_schema=default_branch_schema_after(
            base_schema=base_schema, default_branch_changes=default_branch_changes
        ),
        behaviour=behaviour,
        clock=clock,
    )


def failed_migration_record(status: SchemaChangeMigrationStatus) -> SchemaChangeMigration:
    """Return the stored record of the migration that adds `asset_tag`, with the status of a migration that did not end."""
    return SchemaChangeMigration(
        uuid="7c9d2b41-5e63-4f08-a1b7-3d6e8f0a2c54",
        position=0,
        migration_name="node.attribute.add",
        path_type=SchemaPathType.ATTRIBUTE,
        schema_kind=DEVICE,
        field_name="asset_tag",
        status=status,
        created_at=MERGE_AT,
        updated_at=MERGE_AT,
    )


async def test_apply_without_an_application_does_nothing(equivalence_base_schema: SchemaBranch) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema)
    harness = build_harness(plan, default_branch_schema=equivalence_base_schema, application_id=None)

    schema_diff = await harness.apply()

    assert schema_diff is None
    assert harness.order == []
    assert harness.store.calls == []
    assert harness.timeline.events == []


async def test_apply_runs_the_steps_on_the_branch_then_those_on_the_default_branch_then_the_final_check_then_the_completion(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[ADD_ASSET_TAG]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE], [ADD_RACK_UNIT]],
    )

    await harness.apply()

    assert harness.order == [
        MARK_STEP_RUNNING,
        MARK_STEP_APPLIED,
        COPY_PREVIOUS_METADATA,
        MARK_STEP_RUNNING,
        EXECUTE_SCHEMA_UPDATE,
        MARK_STEP_APPLIED,
        MARK_STEP_RUNNING,
        EXECUTE_SCHEMA_UPDATE,
        MARK_STEP_APPLIED,
        VALIDATE_CONSTRAINTS,
        CREATE_FINAL_VALIDATION_RECORDS,
        COMPLETE_MERGE_APPLICATION,
    ]
    assert harness.started_step_ids == ["step-0", "step-1", "step-2"]
    assert harness.step_records.applied_writes == ["step-0", "step-1", "step-2"]
    assert harness.metadata_store.nbr_copies == 1
    assert [message.step_id for message in harness.apply_migration_messages] == ["step-0"]
    assert [update.step_id for update in harness.executor.updates] == ["step-1", "step-2"]


async def test_merge_whose_steps_save_no_schema_copies_no_metadata(equivalence_base_schema: SchemaBranch) -> None:
    harness = harness_of(equivalence_base_schema, default_branch_changes=[[ADD_ASSET_TAG]])

    await harness.apply()

    assert harness.metadata_store.nbr_copies == 0
    assert harness.started_step_ids == ["step-0"]
    assert harness.store.calls_of(COMPLETE_MERGE_APPLICATION) == [
        {
            "application_id": APPLICATION_ID,
            "default_branch": DEFAULT_BRANCH_NAME,
            "copies": [],
            "parent_id": None,
            "user_id": USER_ID,
        }
    ]


async def test_each_step_gets_a_later_timestamp_the_earlier_timestamps_and_the_nodes_of_its_direction(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[ADD_ASSET_TAG]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE], [ADD_RACK_UNIT]],
    )

    await harness.apply()

    first_at, second_at, third_at = harness.step_timestamps
    assert harness.merge_at < first_at < second_at < third_at
    (message,) = harness.apply_migration_messages
    assert message.branch is harness.destination_branch
    assert message.at == first_at
    assert message.node_scope == BranchDiffNodesScope(diff_branch=BRANCH_NAME)
    assert message.operation_ats == [harness.merge_at]
    first_save, second_save = harness.executor.updates
    created_on_the_default_branch = CreatedNodesScope(
        branches=[DEFAULT_BRANCH_NAME, "-global-"],
        created_from=Timestamp("2026-12-01T08:00:00.000001Z"),
        created_to=Timestamp(MERGE_AT),
    )
    assert (first_save.branch, first_save.at, first_save.node_scope, first_save.operation_ats) == (
        harness.destination_branch,
        second_at,
        created_on_the_default_branch,
        [harness.merge_at, first_at],
    )
    assert (second_save.branch, second_save.at, second_save.node_scope, second_save.operation_ats) == (
        harness.destination_branch,
        third_at,
        created_on_the_default_branch,
        [harness.merge_at, first_at, second_at],
    )
    assert (first_save.user_id, first_save.context) == (USER_ID, harness.context)


@dataclass(frozen=True)
class StepClockCase:
    name: str
    clock_start: str
    clock_interval_seconds: int
    expected_step_timestamps: list[str]


STEP_CLOCK_CASES: list[StepClockCase] = [
    StepClockCase(
        name="clock_that_reads_later_at_each_step_gives_each_step_its_reading",
        clock_start="2026-12-02T10:00:05.000000Z",
        clock_interval_seconds=1,
        expected_step_timestamps=["2026-12-02T10:00:05.000000Z", "2026-12-02T10:00:06.000000Z"],
    ),
    StepClockCase(
        name="clock_that_stops_after_the_merge_timestamp_gives_the_second_step_the_next_microsecond",
        clock_start="2026-12-02T10:00:05.000000Z",
        clock_interval_seconds=0,
        expected_step_timestamps=["2026-12-02T10:00:05.000000Z", "2026-12-02T10:00:05.000001Z"],
    ),
    StepClockCase(
        name="clock_that_reads_the_merge_timestamp_gives_each_step_the_next_microsecond",
        clock_start=MERGE_AT,
        clock_interval_seconds=0,
        expected_step_timestamps=["2026-12-02T10:00:00.000001Z", "2026-12-02T10:00:00.000002Z"],
    ),
    StepClockCase(
        name="clock_that_reads_earlier_than_the_merge_timestamp_gives_each_step_the_next_microsecond",
        clock_start="2026-12-02T09:59:00.000000Z",
        clock_interval_seconds=1,
        expected_step_timestamps=["2026-12-02T10:00:00.000001Z", "2026-12-02T10:00:00.000002Z"],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in STEP_CLOCK_CASES])
async def test_step_gets_the_reading_of_the_clock_or_the_microsecond_after_the_step_before_it(
    equivalence_base_schema: SchemaBranch, test_case: StepClockCase
) -> None:
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[ADD_ASSET_TAG]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE]],
        clock=AdvancingClock(start=Timestamp(test_case.clock_start), interval_seconds=test_case.clock_interval_seconds),
    )

    await harness.apply()

    assert harness.step_timestamps == [Timestamp(at) for at in test_case.expected_step_timestamps]


async def test_step_without_an_operation_is_not_run_and_gets_no_copy(equivalence_base_schema: SchemaBranch) -> None:
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[[REMOVE_WEIGHT], [ADD_RACK_UNIT]],
    )
    removal_on_branch, removal_on_default_branch, addition = (
        *harness.gate_result.plan.plan.default_on_branch,
        *harness.gate_result.plan.plan.branch_on_default,
    )
    assert (removal_on_branch.operations, removal_on_default_branch.operations) == ((), ())

    await harness.apply()

    assert harness.started_step_ids == ["step-2"]
    (completion,) = harness.store.calls_of(COMPLETE_MERGE_APPLICATION)
    assert completion["copies"] == [
        SchemaChangeCopy(step_id="step-2", version=1, operations=addition.operations, operation_positions=(0,))
    ]


async def test_final_check_validates_the_schema_after_the_last_step_against_the_schema_when_the_branch_was_created(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[LIMIT_MANUFACTURER]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE], [ADD_RACK_UNIT]],
        behaviour=DoubleBehaviour(
            validator_responses=[
                SchemaValidatorPathResponseData(
                    constraint_name="attribute.unique.update", schema_path=PART_NUMBER_UNIQUE_PATH
                )
            ]
        ),
    )

    await harness.apply()

    (message,) = harness.validator.messages
    final_schema = harness.schema_manager.get_schema_branch(name=DEFAULT_BRANCH_NAME)
    assert message.branch is harness.destination_branch
    assert message.is_isolated is True
    assert message.schema_branch is final_schema
    assert final_schema is harness.executor.updates[-1].candidate_schema
    assert sorted((constraint.constraint_name, constraint.path.get_path()) for constraint in message.constraints) == [
        ("attribute.parameters.max_length.update", "schema/TestingDevice/manufacturer/parameters.max_length"),
        ("attribute.unique.update", "schema/TestingDevice/part_number/unique"),
        ("node.attribute.add", "schema/TestingDevice/rack_unit"),
        ("node.uniqueness_constraints.update", "schema/TestingDevice/uniqueness_constraints"),
    ]
    assert [constraint.node_uuids for constraint in message.constraints] == [None, None, None, None]
    assert harness.store.calls_of(CREATE_FINAL_VALIDATION_RECORDS) == [
        {
            "application_id": APPLICATION_ID,
            "validations": [
                ValidationOutcome(
                    constraint_name="attribute.unique.update",
                    schema_path=PART_NUMBER_UNIQUE_PATH,
                    result=SchemaChangeValidationResult.PASSED,
                    error=None,
                    failing_nodes_total=0,
                    failing_node_ids=(),
                    failing_node_details=(),
                    causes=(),
                )
            ],
        }
    ]


async def test_completion_writes_one_copy_for_each_step_on_the_default_branch_while_it_holds_the_global_schema_lock(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[ADD_ASSET_TAG]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE], [ADD_RACK_UNIT]],
        behaviour=DoubleBehaviour(
            highest_version=AppliedSchemaChangeVersion(
                schema_change_id=LATEST_DEFAULT_BRANCH_SCHEMA_CHANGE_ID, version=7
            )
        ),
    )
    first_step, second_step = harness.gate_result.plan.plan.branch_on_default

    await harness.apply()

    assert harness.version_reader.branches_read == [DEFAULT_BRANCH_NAME]
    assert harness.store.calls_of(COMPLETE_MERGE_APPLICATION) == [
        {
            "application_id": APPLICATION_ID,
            "default_branch": DEFAULT_BRANCH_NAME,
            "copies": [
                SchemaChangeCopy(
                    step_id="step-1", version=8, operations=(MAKE_PART_NUMBER_UNIQUE,), operation_positions=(0,)
                ),
                SchemaChangeCopy(step_id="step-2", version=9, operations=(ADD_RACK_UNIT,), operation_positions=(0,)),
            ],
            "parent_id": LATEST_DEFAULT_BRANCH_SCHEMA_CHANGE_ID,
            "user_id": USER_ID,
        }
    ]
    assert (first_step.operations, second_step.operations) == ((MAKE_PART_NUMBER_UNIQUE,), (ADD_RACK_UNIT,))
    for lock_name in (GLOBAL_SCHEMA_LOCK_NAME, LOCAL_SCHEMA_LOCK_NAME):
        harness.timeline.assert_held_at_checkpoint(lock_name, READ_HIGHEST_VERSION)
        harness.timeline.assert_held_at_checkpoint(lock_name, COMPLETE_MERGE_APPLICATION)
    assert harness.timeline.currently_held() == set()


async def test_apply_returns_what_the_merge_changed_in_the_schema_of_the_default_branch(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[ADD_ASSET_TAG]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE], [ADD_RACK_UNIT]],
    )

    schema_diff = await harness.apply()

    assert schema_diff is not None
    assert (list(schema_diff.added), list(schema_diff.changed), list(schema_diff.removed)) == ([], [DEVICE], [])
    device_diff = schema_diff.changed[DEVICE].changed["attributes"]
    assert device_diff is not None
    assert (sorted(device_diff.added), sorted(device_diff.changed), sorted(device_diff.removed)) == (
        ["rack_unit"],
        ["part_number"],
        [],
    )


async def test_failed_final_check_raises_its_failed_outcomes_and_writes_no_copy(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[ADD_ASSET_TAG]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE]],
        behaviour=DoubleBehaviour(
            validator_responses=[
                PART_NUMBER_HAS_DUPLICATES,
                SchemaValidatorPathResponseData(constraint_name="node.attribute.add", schema_path=ASSET_TAG_PATH),
            ]
        ),
    )
    duplicates = ValidationOutcome(
        constraint_name="attribute.unique.update",
        schema_path=PART_NUMBER_UNIQUE_PATH,
        result=SchemaChangeValidationResult.FAILED,
        error=None,
        failing_nodes_total=2,
        failing_node_ids=(ATLANTA_ID, BOSTON_ID),
        failing_node_details=("part_number='PN-1'", "part_number='PN-1'"),
        causes=(),
    )

    with pytest.raises(MergeFinalCheckFailedError, match=rf"^{re.escape(DUPLICATES_FINAL_CHECK_FAILURE)}$") as exc_info:
        await harness.apply()

    error = exc_info.value
    assert not isinstance(error, MergeFailedError)
    assert error.outcomes == (duplicates,)
    assert len(harness.step_timestamps) == 2
    assert list(error.step_timestamps) == harness.step_timestamps
    (final_validations,) = harness.store.calls_of(CREATE_FINAL_VALIDATION_RECORDS)
    assert final_validations["application_id"] == APPLICATION_ID
    assert final_validations["validations"] == [
        ValidationOutcome(
            constraint_name="node.attribute.add",
            schema_path=ASSET_TAG_PATH,
            result=SchemaChangeValidationResult.PASSED,
            error=None,
            failing_nodes_total=0,
            failing_node_ids=(),
            failing_node_details=(),
            causes=(),
        ),
        duplicates,
    ]
    assert harness.store.calls_of(COMPLETE_MERGE_APPLICATION) == []
    assert harness.timeline.events == []


async def test_failed_save_of_a_step_raises_with_the_timestamps_of_the_steps_that_started(
    equivalence_base_schema: SchemaBranch,
) -> None:
    save_error = DatabaseError(message=SAVE_FAILURE)
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[ADD_ASSET_TAG]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE], [ADD_RACK_UNIT]],
        behaviour=DoubleBehaviour(executor_error=save_error),
    )

    with pytest.raises(
        MergeSchemaStepFailedError,
        match=r"^the schema revision 'schema_change_101' \(version 101\) failed in the save of the schema$",
    ) as exc_info:
        await harness.apply()

    error = exc_info.value
    assert error.__cause__ is save_error
    assert (error.schema_change_summary, error.version, error.failed_part, error.schema_path) == (
        "schema_change_101",
        101,
        "the save of the schema",
        None,
    )
    assert harness.started_step_ids == ["step-0", "step-1"]
    assert list(error.step_timestamps) == harness.step_timestamps
    assert harness.store.calls_of(GET_FAILED_MIGRATION) == [{"step_id": "step-1"}]
    assert harness.validator.messages == []
    assert harness.store.calls_of(CREATE_FINAL_VALIDATION_RECORDS) == []
    assert harness.store.calls_of(COMPLETE_MERGE_APPLICATION) == []


@dataclass(frozen=True)
class FailedMigrationCase:
    name: str
    record: SchemaChangeMigration | None
    """The migration record that the store returns for the failed step."""

    failed_part: str
    schema_path: SchemaPath | None
    message: str


FAILED_MIGRATION_CASES: list[FailedMigrationCase] = [
    FailedMigrationCase(
        name="migration_that_raised",
        record=failed_migration_record(status=SchemaChangeMigrationStatus.RUNNING),
        failed_part="the migration node.attribute.add",
        schema_path=ASSET_TAG_PATH,
        message=(
            "the schema revision 'schema_change_1' (version 1) failed in the migration node.attribute.add on "
            "schema/TestingDevice/asset_tag"
        ),
    ),
    FailedMigrationCase(
        name="migration_that_returned_errors",
        record=failed_migration_record(status=SchemaChangeMigrationStatus.FAILED),
        failed_part="the migration node.attribute.add",
        schema_path=ASSET_TAG_PATH,
        message=(
            "the schema revision 'schema_change_1' (version 1) failed in the migration node.attribute.add on "
            "schema/TestingDevice/asset_tag"
        ),
    ),
    FailedMigrationCase(
        name="no_record_of_the_migration",
        record=None,
        failed_part="its migrations",
        schema_path=None,
        message="the schema revision 'schema_change_1' (version 1) failed in its migrations",
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_MIGRATION_CASES])
async def test_step_that_fails_in_a_migration_names_the_migration_and_the_schema_path_of_its_stored_record(
    case: FailedMigrationCase, equivalence_base_schema: SchemaBranch
) -> None:
    migration_error = MigrationError(message=MIGRATION_FAILURE)
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[ADD_ASSET_TAG]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE]],
        behaviour=DoubleBehaviour(migration_failure=migration_error, failed_migration=case.record),
    )

    with pytest.raises(MergeSchemaStepFailedError, match=rf"^{re.escape(case.message)}$") as exc_info:
        await harness.apply()

    error = exc_info.value
    assert error.__cause__ is migration_error
    assert (error.failed_part, error.schema_path) == (case.failed_part, case.schema_path)
    assert harness.store.calls_of(GET_FAILED_MIGRATION) == [{"step_id": "step-0"}]
    assert harness.started_step_ids == ["step-0"]
    assert list(error.step_timestamps) == harness.step_timestamps
    assert harness.metadata_store.nbr_copies == 0


async def test_step_failure_names_no_migration_and_logs_the_error_when_its_migration_record_cannot_be_read(
    equivalence_base_schema: SchemaBranch, caplog: pytest.LogCaptureFixture
) -> None:
    migration_error = MigrationError(message=MIGRATION_FAILURE)
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[ADD_ASSET_TAG]],
        behaviour=DoubleBehaviour(
            migration_failure=migration_error, failed_migration_error=DatabaseError(message=SAVE_FAILURE)
        ),
    )

    with (
        caplog.at_level(logging.ERROR, logger="infrahub"),
        pytest.raises(
            MergeSchemaStepFailedError,
            match=r"^the schema revision 'schema_change_1' \(version 1\) failed in its migrations$",
        ) as exc_info,
    ):
        await harness.apply()

    error = exc_info.value
    assert error.__cause__ is migration_error
    assert list(error.step_timestamps) == harness.step_timestamps
    failed_reads = find_logged_events(
        caplog, event="Could not read the failed migration of a step of a merge", step_id="step-0"
    )
    assert len(failed_reads) == 1
    assert failed_reads[0]["exc_info"]


async def test_step_whose_status_is_not_stored_fails_in_the_write_of_its_status(
    equivalence_base_schema: SchemaBranch,
) -> None:
    harness = harness_of(
        equivalence_base_schema,
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE]],
        behaviour=DoubleBehaviour(step_records=RecordingStepRecordStore(order=[], running_stored=False)),
    )

    with pytest.raises(
        MergeSchemaStepFailedError,
        match=r"^the schema revision 'schema_change_101' \(version 101\) failed in the write of its status$",
    ) as exc_info:
        await harness.apply()

    error = exc_info.value
    assert list(error.step_timestamps) == harness.step_timestamps
    assert len(harness.step_timestamps) == 1
    assert harness.executor.updates == []
    assert harness.store.calls_of(GET_FAILED_MIGRATION) == []


async def test_failed_copy_of_the_metadata_raises_with_the_timestamps_of_the_steps_that_started(
    equivalence_base_schema: SchemaBranch,
) -> None:
    copy_error = DatabaseError(message=SAVE_FAILURE)
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[ADD_ASSET_TAG]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE]],
        behaviour=DoubleBehaviour(metadata_error=copy_error),
    )

    with pytest.raises(
        MergeSchemaStepFailedError, match=r"^the copy of the metadata of the schema failed$"
    ) as exc_info:
        await harness.apply()

    error = exc_info.value
    assert error.__cause__ is copy_error
    assert harness.started_step_ids == ["step-0"]
    assert list(error.step_timestamps) == harness.step_timestamps
    assert harness.executor.updates == []


@dataclass(frozen=True)
class UnfinishedFinalCheckCase:
    name: str
    validator_error: Exception | None
    final_validation_error: Exception | None


UNFINISHED_FINAL_CHECK_CASES: list[UnfinishedFinalCheckCase] = [
    UnfinishedFinalCheckCase(
        name="validations_raise", validator_error=DatabaseError(message=SAVE_FAILURE), final_validation_error=None
    ),
    UnfinishedFinalCheckCase(
        name="write_of_the_records_raises",
        validator_error=None,
        final_validation_error=DatabaseError(message=SAVE_FAILURE),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in UNFINISHED_FINAL_CHECK_CASES])
async def test_final_check_that_cannot_run_or_be_stored_raises_with_the_timestamps_of_every_step(
    case: UnfinishedFinalCheckCase, equivalence_base_schema: SchemaBranch
) -> None:
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[ADD_ASSET_TAG]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE]],
        behaviour=DoubleBehaviour(
            validator_error=case.validator_error, final_validation_error=case.final_validation_error
        ),
    )

    with pytest.raises(MergeSchemaStepFailedError, match=r"^the final check failed$") as exc_info:
        await harness.apply()

    error = exc_info.value
    assert error.__cause__ is (case.validator_error or case.final_validation_error)
    assert len(harness.step_timestamps) == 2
    assert list(error.step_timestamps) == harness.step_timestamps
    assert harness.store.calls_of(COMPLETE_MERGE_APPLICATION) == []


@dataclass(frozen=True)
class FailedCompletionCase:
    name: str
    completion_stored: bool
    completion_error: Exception | None


FAILED_COMPLETION_CASES: list[FailedCompletionCase] = [
    FailedCompletionCase(
        name="write_raises", completion_stored=True, completion_error=DatabaseError(message=SAVE_FAILURE)
    ),
    FailedCompletionCase(name="application_is_not_stored", completion_stored=False, completion_error=None),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_COMPLETION_CASES])
async def test_failed_completion_raises_with_the_timestamps_of_every_step(
    case: FailedCompletionCase, equivalence_base_schema: SchemaBranch
) -> None:
    harness = harness_of(
        equivalence_base_schema,
        default_branch_changes=[[ADD_ASSET_TAG]],
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE], [ADD_RACK_UNIT]],
        behaviour=DoubleBehaviour(completion_stored=case.completion_stored, completion_error=case.completion_error),
    )

    with pytest.raises(
        MergeSchemaStepFailedError, match=r"^the write of the schema changes of the default branch failed$"
    ) as exc_info:
        await harness.apply()

    error = exc_info.value
    assert error.__cause__ is case.completion_error
    assert (error.schema_change_summary, error.version, error.schema_path) == (None, None, None)
    assert len(harness.step_timestamps) == 3
    assert list(error.step_timestamps) == harness.step_timestamps
    assert len(harness.store.calls_of(COMPLETE_MERGE_APPLICATION)) == 1
    assert harness.timeline.currently_held() == set()
