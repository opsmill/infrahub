from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.migrations.schema.models import SchemaApplyMigrationData
from infrahub.core.migrations.schema.node_scope import BranchDiffNodesScope, CreatedNodesScope
from infrahub.core.schema.cleared_fields import SchemaFieldClearer
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema_change.candidate import SchemaCandidateBuilder
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.schema_change.cause_linker import SchemaCauseLinker
from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaChangeStepDirection
from infrahub.core.schema_change.factory import build_schema_candidate_builder, build_schema_replay_planner
from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.deciders.conflict import MERGE_UNRESOLVED_CONFLICT_ADVICE
from infrahub.core.schema_change.replay.step_migrator import StepMigrator
from infrahub.core.schema_change.replay.step_runner import SchemaReplayStepRunner, StepRun
from infrahub.core.schema_change.replay.step_schema_saver import SchemaCandidateSaver
from infrahub.core.schema_change.schema_processor import SchemaBranchProcessor
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import DatabaseError, MigrationError, SchemaChangeStepNotFoundError, ValidationError
from infrahub.workflows.catalogue import SCHEMA_APPLY_MIGRATION
from tests.adapters.migration_recorder import RecordingMigrationRecordCreator
from tests.adapters.workflow import ExecutionRecordingWorkflow
from tests.unit.core.schema_change.helpers import ApplierCall, derived, stated
from tests.unit.core.schema_change.replay.helpers import (
    APPLY_OPERATIONS,
    ATTRIBUTES,
    BRANCH_FIRST_VERSION,
    EXECUTE_SCHEMA_UPDATE,
    MARK_STEP_APPLIED,
    MARK_STEP_RUNNING,
    STEP_RECORD_STORE_ERROR,
    FailingStepRecordStore,
    OrderRecordingSchemaChangeApplier,
    RecordingStepRecordStore,
    RecordingStepSchemaUpdateExecutor,
    RegistryWrite,
    RegistryWritingStepSchemaUpdateExecutor,
    add_element,
    remove_element,
    schema_after,
    set_element_property,
    stored_schema_change,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import PlannedStep

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "branch-1"
DEVICE = "TestingDevice"
STEP_ID = "c81f4a26-7e59-4d03-b6a2-5f9e1d3c8b47"
USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
MERGE_AT = "2026-12-07T10:00:00.000000Z"
EARLIER_STEP_AT = "2026-12-07T10:00:01.000000Z"
STEP_AT = "2026-12-07T10:00:02.000000Z"
MIGRATION_ERRORS = ["The migration node.attribute.add failed on 2 nodes", "The migration could not read TestingDevice"]
SAVE_ERROR = "Unable to save the schema of the branch"

BRANCH_ON_DEFAULT = SchemaChangeStepDirection.BRANCH_ON_DEFAULT
DEFAULT_ON_BRANCH = SchemaChangeStepDirection.DEFAULT_ON_BRANCH

ADD_ASSET_TAG = add_element(
    kind=DEVICE, section=ATTRIBUTES, definition={"name": "asset_tag", "kind": "Text", "optional": True}
)
REMOVE_WEIGHT = remove_element(kind=DEVICE, section=ATTRIBUTES, name="weight")
LABEL_HEIGHT = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="height", property_name="label", value="Rack units"
)
MAKE_PART_NUMBER_UNIQUE = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="part_number", property_name="unique", value=True
)
MAKE_MANUFACTURER_BRANCH_AGNOSTIC = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="manufacturer", property_name="branch", value="agnostic"
)

CREATED_NODES = CreatedNodesScope(
    branches=[DEFAULT_BRANCH_NAME],
    created_from=Timestamp("2026-12-01T08:00:00.000001Z"),
    created_to=Timestamp(MERGE_AT),
)
BRANCH_DIFF_NODES = BranchDiffNodesScope(diff_branch=BRANCH_NAME)


@dataclass(frozen=True)
class StepRunnerHarness:
    """A step runner built on doubles that share `order`, the names of their calls in the order they were made."""

    runner: SchemaReplayStepRunner
    order: list[str]
    step_records: RecordingStepRecordStore
    executor: RecordingStepSchemaUpdateExecutor
    applier: OrderRecordingSchemaChangeApplier
    workflow: ExecutionRecordingWorkflow
    registry_schema: SchemaBranch
    """The schema that the registry holds for the default branch."""

    context: InfrahubContext
    target_branch: Branch

    @property
    def apply_migration_messages(self) -> list[SchemaApplyMigrationData]:
        """The message of each execution of the migration workflow, which is the only workflow that the runner starts."""
        messages = [
            call["parameters"]["message"] for call in self.workflow.get_execute_calls_for(SCHEMA_APPLY_MIGRATION)
        ]
        assert len(messages) == len(self.workflow.calls)
        assert all(isinstance(message, SchemaApplyMigrationData) for message in messages)
        return messages


def build_harness(
    *,
    registry_schema: SchemaBranch,
    step_records: RecordingStepRecordStore | None = None,
    executor_error: Exception | None = None,
    migration_errors: Sequence[str] = (),
    migration_failure: Exception | None = None,
) -> StepRunnerHarness:
    """Build a step runner whose registry holds `registry_schema` for the default branch.

    Args:
        step_records: The step record store, whose `order` the other doubles share; one that stores every step when
            not given.
        executor_error: What the save of a schema raises.
        migration_errors: What the migration workflow returns.
        migration_failure: What the migration workflow raises.

    """
    step_records = step_records or RecordingStepRecordStore(order=[])
    order = step_records.order
    executor = RecordingStepSchemaUpdateExecutor(order=order, error=executor_error)
    applier = OrderRecordingSchemaChangeApplier(processor=SchemaBranchProcessor(), order=order)
    workflow = ExecutionRecordingWorkflow()
    workflow.execute_results[SCHEMA_APPLY_MIGRATION.name] = list(migration_errors)
    if migration_failure is not None:
        workflow.failures.append(migration_failure)
    schema_manager = SchemaManager()
    schema_manager.set_schema_branch(name=DEFAULT_BRANCH_NAME, schema=registry_schema)
    return StepRunnerHarness(
        runner=SchemaReplayStepRunner(
            schema_saver=SchemaCandidateSaver(
                candidate_builder=SchemaCandidateBuilder(
                    clearer=SchemaFieldClearer(),
                    operation_builder=SchemaOperationBuilder(),
                    applier=applier,
                    comparer=SchemaCandidateComparer(),
                    linker=SchemaCauseLinker(),
                ),
                executor=executor,
                schema_manager=schema_manager,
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
        order=order,
        step_records=step_records,
        executor=executor,
        applier=applier,
        workflow=workflow,
        registry_schema=registry_schema,
        context=InfrahubContext(
            branch=BranchContext(name=DEFAULT_BRANCH_NAME),
            account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID),
        ),
        target_branch=Branch(name=DEFAULT_BRANCH_NAME),
    )


async def run_step(
    harness: StepRunnerHarness,
    step: PlannedStep,
    *,
    node_scope: MigrationNodeScope = CREATED_NODES,
    operation_ats: Sequence[str] = (MERGE_AT, EARLIER_STEP_AT),
) -> StepRun:
    return await harness.runner.run(
        step_id=STEP_ID,
        step=step,
        target_branch=harness.target_branch,
        at=Timestamp(STEP_AT),
        node_scope=node_scope,
        operation_ats=[Timestamp(operation_at) for operation_at in operation_ats],
        context=harness.context,
        user_id=USER_ID,
    )


def default_branch_registry_schema(base_schema: SchemaBranch) -> SchemaBranch:
    """Return the schema that the registry holds for the default branch: the base schema with a label that only it has."""
    return schema_after(schema=base_schema, schema_changes=[stored_schema_change(version=1, operations=[LABEL_HEIGHT])])


def plan_step(
    *,
    schema: SchemaBranch,
    operations: Sequence[SchemaOperation],
    saves_schema: bool,
    direction: SchemaChangeStepDirection | None = None,
    source: SchemaChangeSource = SchemaChangeSource.USER,
) -> PlannedStep:
    """Plan the one step of a schema change with these operations on a schema whose side made no schema change."""
    if direction is None:
        direction = BRANCH_ON_DEFAULT if saves_schema else DEFAULT_ON_BRANCH
    (step,) = build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan_direction(
        direction=direction,
        saves_schema=saves_schema,
        base_schema=schema,
        target_schema=schema,
        target_changes=[],
        changes=[stored_schema_change(version=BRANCH_FIRST_VERSION, operations=operations, source=source)],
        resolutions=SchemaConflictResolutions(),
    )
    assert step.refusal is None
    return step


def plan_step_without_operation(*, schema: SchemaBranch, saves_schema: bool) -> PlannedStep:
    """Plan the one step of a schema change that removes an attribute which the other side removed too."""
    removal = stored_schema_change(version=BRANCH_FIRST_VERSION, operations=[REMOVE_WEIGHT])
    (step,) = build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan_direction(
        direction=BRANCH_ON_DEFAULT if saves_schema else DEFAULT_ON_BRANCH,
        saves_schema=saves_schema,
        base_schema=schema,
        target_schema=schema_after(schema=schema, schema_changes=[removal]),
        target_changes=[stored_schema_change(version=1, operations=[REMOVE_WEIGHT])],
        changes=[removal],
        resolutions=SchemaConflictResolutions(),
    )
    assert step.operations == ()
    return step


@pytest.fixture(scope="module")
def default_branch_registry(equivalence_base_schema: SchemaBranch) -> SchemaBranch:
    """The registry schema of the default branch, built once for the module, so no test may change it."""
    return default_branch_registry_schema(equivalence_base_schema)


@pytest.fixture(scope="module")
def step_saving_asset_tag(equivalence_base_schema: SchemaBranch) -> PlannedStep:
    """The planned step that adds an attribute and saves the schema, built once for the module, so no test may change it."""
    return plan_step(schema=equivalence_base_schema, operations=[ADD_ASSET_TAG], saves_schema=True)


@pytest.fixture(scope="module")
def step_migrating_asset_tag(equivalence_base_schema: SchemaBranch) -> PlannedStep:
    """The planned step that adds an attribute and only migrates, built once for the module, so no test may change it."""
    return plan_step(schema=equivalence_base_schema, operations=[ADD_ASSET_TAG], saves_schema=False)


async def test_step_that_saves_the_schema_is_marked_running_then_built_then_saved_then_marked_applied(
    default_branch_registry: SchemaBranch, step_saving_asset_tag: PlannedStep
) -> None:
    step = step_saving_asset_tag
    harness = build_harness(registry_schema=default_branch_registry)

    step_run = await run_step(harness, step)

    assert step_run == StepRun(step_id=STEP_ID, at=Timestamp(STEP_AT))
    assert harness.order == [MARK_STEP_RUNNING, APPLY_OPERATIONS, EXECUTE_SCHEMA_UPDATE, MARK_STEP_APPLIED]
    assert harness.step_records.running_writes == [(STEP_ID, Timestamp(STEP_AT))]
    assert harness.step_records.applied_writes == [STEP_ID]
    assert harness.workflow.calls == []


@pytest.mark.parametrize(
    "direction",
    [DEFAULT_ON_BRANCH, SchemaChangeStepDirection.DIRECT],
    ids=lambda direction: direction.value,
)
async def test_step_that_saves_the_schema_builds_its_candidate_on_the_registry_schema_of_the_target_branch(
    direction: SchemaChangeStepDirection, equivalence_base_schema: SchemaBranch, default_branch_registry: SchemaBranch
) -> None:
    step = plan_step(schema=equivalence_base_schema, operations=[ADD_ASSET_TAG], saves_schema=True, direction=direction)
    harness = build_harness(registry_schema=default_branch_registry)

    await run_step(harness, step)

    assert harness.applier.calls == [
        ApplierCall(
            target_schema=harness.registry_schema,
            operations=[ADD_ASSET_TAG],
            default_branch_schema=harness.registry_schema,
        )
    ]
    (update,) = harness.executor.updates
    assert update.origin_schema is not harness.registry_schema
    assert update.origin_schema.get_hash() == harness.registry_schema.get_hash()
    assert update.rollback_schema is update.origin_schema
    saved_device = update.candidate_schema.get(name=DEVICE, duplicate=False)
    assert saved_device.get_attribute(name="asset_tag").kind == "Text"
    assert saved_device.get_attribute(name="height").label == "Rack units"
    assert step.candidate is not None
    assert step.candidate.schema.get(name=DEVICE, duplicate=False).get_attribute(name="height").label == "Height"
    assert harness.registry_schema.get(name=DEVICE, duplicate=False).get_attribute_or_none(name="asset_tag") is None


async def test_step_that_saves_the_schema_compares_its_candidate_with_the_schema_from_before_the_save(
    equivalence_base_schema: SchemaBranch,
) -> None:
    step = plan_step(schema=equivalence_base_schema, operations=[REMOVE_WEIGHT], saves_schema=True)
    registry_schema = default_branch_registry_schema(equivalence_base_schema)
    attribute_names_before = registry_schema.get(name=DEVICE, duplicate=False).attribute_names
    assert "weight" in attribute_names_before
    schema_manager = SchemaManager()
    schema_manager.set_schema_branch(name=DEFAULT_BRANCH_NAME, schema=registry_schema)
    executor = RegistryWritingStepSchemaUpdateExecutor(
        order=[], schema_manager=schema_manager, write=RegistryWrite.CHANGED_KINDS
    )
    runner = SchemaReplayStepRunner(
        schema_saver=SchemaCandidateSaver(
            candidate_builder=build_schema_candidate_builder(), executor=executor, schema_manager=schema_manager
        ),
        step_migrator=StepMigrator(
            migration_runner=SchemaUpdateMigrationRunner(
                executor=MigrationExecutor.WORKFLOW,
                record_store=RecordingMigrationRecordCreator(),
                workflow=ExecutionRecordingWorkflow(),
            )
        ),
        step_records=RecordingStepRecordStore(order=[]),
    )

    await runner.run(
        step_id=STEP_ID,
        step=step,
        target_branch=Branch(name=DEFAULT_BRANCH_NAME),
        at=Timestamp(STEP_AT),
        node_scope=CREATED_NODES,
        operation_ats=[Timestamp(MERGE_AT)],
        context=InfrahubContext(
            branch=BranchContext(name=DEFAULT_BRANCH_NAME),
            account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID),
        ),
        user_id=USER_ID,
    )

    assert executor.origin_attribute_names_after_the_save == [{DEVICE: attribute_names_before}]
    assert "weight" not in registry_schema.get(name=DEVICE, duplicate=False).attribute_names


async def test_step_that_saves_the_schema_gives_the_save_its_timestamp_its_scope_and_the_earlier_timestamps(
    default_branch_registry: SchemaBranch, step_saving_asset_tag: PlannedStep
) -> None:
    step = step_saving_asset_tag
    harness = build_harness(registry_schema=default_branch_registry)

    await run_step(harness, step, node_scope=CREATED_NODES, operation_ats=[MERGE_AT, EARLIER_STEP_AT])

    (update,) = harness.executor.updates
    assert update.branch is harness.target_branch
    assert update.context is harness.context
    assert (update.at, update.user_id, update.step_id, update.manage_rollback) == (
        Timestamp(STEP_AT),
        USER_ID,
        STEP_ID,
        False,
    )
    assert update.node_scope == CREATED_NODES
    assert update.operation_ats == [Timestamp(MERGE_AT), Timestamp(EARLIER_STEP_AT)]
    assert (update.diff.all, update.limit) == ([DEVICE], [DEVICE])
    assert [(migration.migration_name, migration.path.get_path()) for migration in update.migrations] == [
        ("node.attribute.add", "schema/TestingDevice/asset_tag")
    ]


async def test_step_that_only_migrates_runs_the_migrations_of_its_planned_candidate_and_saves_nothing(
    equivalence_base_schema: SchemaBranch, default_branch_registry: SchemaBranch, step_migrating_asset_tag: PlannedStep
) -> None:
    step = step_migrating_asset_tag
    harness = build_harness(registry_schema=default_branch_registry)

    step_run = await run_step(harness, step, node_scope=BRANCH_DIFF_NODES, operation_ats=[MERGE_AT, EARLIER_STEP_AT])

    assert step_run == StepRun(step_id=STEP_ID, at=Timestamp(STEP_AT))
    assert harness.order == [MARK_STEP_RUNNING, MARK_STEP_APPLIED]
    assert harness.step_records.running_writes == [(STEP_ID, Timestamp(STEP_AT))]
    assert harness.step_records.applied_writes == [STEP_ID]
    assert harness.applier.calls == []
    assert harness.executor.updates == []
    assert harness.workflow.contexts == [harness.context]
    (message,) = harness.apply_migration_messages
    assert step.candidate is not None
    assert message.branch is harness.target_branch
    assert message.previous_schema is equivalence_base_schema
    assert message.new_schema is step.candidate.schema
    assert [(migration.migration_name, migration.path.get_path()) for migration in message.migrations] == [
        ("node.attribute.add", "schema/TestingDevice/asset_tag")
    ]
    assert (message.at, message.user_id, message.step_id) == (Timestamp(STEP_AT), USER_ID, STEP_ID)
    assert message.node_scope == BRANCH_DIFF_NODES
    assert message.operation_ats == [Timestamp(MERGE_AT), Timestamp(EARLIER_STEP_AT)]


async def test_step_that_only_migrates_a_change_without_migration_starts_no_migration_workflow(
    equivalence_base_schema: SchemaBranch, default_branch_registry: SchemaBranch
) -> None:
    step = plan_step(schema=equivalence_base_schema, operations=[LABEL_HEIGHT], saves_schema=False)
    harness = build_harness(registry_schema=default_branch_registry)

    step_run = await run_step(harness, step)

    assert step.candidate is not None
    assert step.candidate.validation.migrations == []
    assert step_run == StepRun(step_id=STEP_ID, at=Timestamp(STEP_AT))
    assert harness.order == [MARK_STEP_RUNNING, MARK_STEP_APPLIED]
    assert harness.workflow.calls == []


async def test_step_that_only_migrates_compares_its_candidate_with_the_schema_of_the_step_before_it(
    equivalence_base_schema: SchemaBranch,
    default_branch_registry: SchemaBranch,
) -> None:
    first_step, second_step = build_schema_replay_planner(
        unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE
    ).plan_direction(
        direction=DEFAULT_ON_BRANCH,
        saves_schema=False,
        base_schema=equivalence_base_schema,
        target_schema=equivalence_base_schema,
        target_changes=[],
        changes=[
            stored_schema_change(version=1, operations=[ADD_ASSET_TAG]),
            stored_schema_change(version=2, operations=[REMOVE_WEIGHT]),
        ],
        resolutions=SchemaConflictResolutions(),
    )
    harness = build_harness(registry_schema=default_branch_registry)

    await run_step(harness, second_step)

    (message,) = harness.apply_migration_messages
    assert first_step.candidate is not None
    assert second_step.candidate is not None
    assert message.previous_schema is first_step.candidate.schema
    assert message.new_schema is second_step.candidate.schema
    assert [(migration.migration_name, migration.path.get_path()) for migration in message.migrations] == [
        ("node.attribute.remove", "schema/TestingDevice/weight")
    ]


@dataclass(frozen=True)
class RunningWriteFailureCase:
    name: str
    store_class: type[RecordingStepRecordStore]
    running_stored: bool
    error: type[Exception]
    message: str


@pytest.mark.parametrize("saves_schema", [True, False], ids=["step_that_saves_the_schema", "step_that_only_migrates"])
@pytest.mark.parametrize(
    "test_case",
    [
        pytest.param(tc, id=tc.name)
        for tc in [
            RunningWriteFailureCase(
                name="write_that_raises",
                store_class=FailingStepRecordStore,
                running_stored=True,
                error=DatabaseError,
                message=rf"^{STEP_RECORD_STORE_ERROR}$",
            ),
            RunningWriteFailureCase(
                name="step_that_is_not_stored",
                store_class=RecordingStepRecordStore,
                running_stored=False,
                error=SchemaChangeStepNotFoundError,
                message=rf"^The step {STEP_ID} is not a step of a running application, so its status 'running' was not written\.$",
            ),
        ]
    ],
)
async def test_failed_write_of_the_running_status_raises_before_the_step_builds_saves_or_migrates(
    test_case: RunningWriteFailureCase,
    saves_schema: bool,
    equivalence_base_schema: SchemaBranch,
    default_branch_registry: SchemaBranch,
) -> None:
    step = plan_step(schema=equivalence_base_schema, operations=[ADD_ASSET_TAG], saves_schema=saves_schema)
    harness = build_harness(
        registry_schema=default_branch_registry,
        step_records=test_case.store_class(order=[], running_stored=test_case.running_stored),
    )

    with pytest.raises(test_case.error, match=test_case.message):
        await run_step(harness, step)

    assert harness.order == [MARK_STEP_RUNNING]
    assert harness.step_records.running_writes == [(STEP_ID, Timestamp(STEP_AT))]
    assert harness.applier.calls == []
    assert harness.executor.updates == []
    assert harness.workflow.calls == []


@pytest.mark.parametrize("saves_schema", [True, False], ids=["step_that_saves_the_schema", "step_that_only_migrates"])
async def test_step_with_no_operation_to_apply_writes_no_status_and_runs_nothing(
    saves_schema: bool, equivalence_base_schema: SchemaBranch, default_branch_registry: SchemaBranch
) -> None:
    step = plan_step_without_operation(schema=equivalence_base_schema, saves_schema=saves_schema)
    harness = build_harness(registry_schema=default_branch_registry)

    step_run = await run_step(harness, step)

    assert step_run == StepRun(step_id=STEP_ID, at=Timestamp(STEP_AT))
    assert harness.order == []
    assert harness.applier.calls == []
    assert harness.executor.updates == []
    assert harness.workflow.calls == []


async def test_step_that_leaves_out_its_first_operation_saves_migrations_whose_causes_name_the_stored_positions(
    equivalence_base_schema: SchemaBranch,
) -> None:
    default_branch_changes = [stored_schema_change(version=1, operations=[REMOVE_WEIGHT])]
    default_branch_schema = schema_after(schema=equivalence_base_schema, schema_changes=default_branch_changes)
    (step,) = build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan_direction(
        direction=BRANCH_ON_DEFAULT,
        saves_schema=True,
        base_schema=equivalence_base_schema,
        target_schema=default_branch_schema,
        target_changes=default_branch_changes,
        changes=[
            stored_schema_change(
                version=BRANCH_FIRST_VERSION, operations=[REMOVE_WEIGHT, ADD_ASSET_TAG, MAKE_PART_NUMBER_UNIQUE]
            )
        ],
        resolutions=SchemaConflictResolutions(),
    )
    harness = build_harness(registry_schema=default_branch_schema)

    await run_step(harness, step)

    assert (step.operations, step.operation_positions) == ((ADD_ASSET_TAG, MAKE_PART_NUMBER_UNIQUE), (1, 2))
    (update,) = harness.executor.updates
    assert sorted(
        [(migration.migration_name, migration.path.get_path(), migration.causes) for migration in update.migrations]
    ) == [
        ("attribute.unique.update", "schema/TestingDevice/part_number/unique", [stated(2)]),
        ("node.attribute.add", "schema/TestingDevice/asset_tag", [stated(1)]),
        ("node.uniqueness_constraints.update", "schema/TestingDevice/uniqueness_constraints", [derived(2)]),
    ]


async def test_error_of_the_save_is_raised_as_it_is_and_the_step_is_not_marked_applied(
    default_branch_registry: SchemaBranch, step_saving_asset_tag: PlannedStep
) -> None:
    step = step_saving_asset_tag
    error = DatabaseError(message=SAVE_ERROR)
    harness = build_harness(registry_schema=default_branch_registry, executor_error=error)

    with pytest.raises(DatabaseError, match=rf"^{re.escape(SAVE_ERROR)}$") as raised:
        await run_step(harness, step)

    assert raised.value is error
    assert harness.order == [MARK_STEP_RUNNING, APPLY_OPERATIONS, EXECUTE_SCHEMA_UPDATE]
    assert harness.step_records.applied_writes == []


async def test_errors_that_the_migrations_of_a_step_that_only_migrates_return_raise_a_migration_error(
    default_branch_registry: SchemaBranch, step_migrating_asset_tag: PlannedStep
) -> None:
    step = step_migrating_asset_tag
    harness = build_harness(registry_schema=default_branch_registry, migration_errors=MIGRATION_ERRORS)

    with pytest.raises(
        MigrationError,
        match=r"^The migration node\.attribute\.add failed on 2 nodes,\nThe migration could not read TestingDevice$",
    ):
        await run_step(harness, step)

    assert harness.order == [MARK_STEP_RUNNING]
    assert len(harness.apply_migration_messages) == 1
    assert harness.step_records.applied_writes == []


async def test_error_that_the_migrations_of_a_step_that_only_migrates_raise_is_raised_as_it_is(
    default_branch_registry: SchemaBranch, step_migrating_asset_tag: PlannedStep
) -> None:
    step = step_migrating_asset_tag
    error = DatabaseError(message=SAVE_ERROR)
    harness = build_harness(registry_schema=default_branch_registry, migration_failure=error)

    with pytest.raises(DatabaseError, match=rf"^{re.escape(SAVE_ERROR)}$") as raised:
        await run_step(harness, step)

    assert raised.value is error
    assert harness.order == [MARK_STEP_RUNNING]
    assert len(harness.apply_migration_messages) == 1
    assert harness.step_records.applied_writes == []


@dataclass(frozen=True)
class UnstoredStepRecordCase:
    name: str
    saves_schema: bool
    expected_order: list[str]
    expected_schema_updates: int
    expected_migration_messages: int


UNSTORED_STEP_RECORD_CASES: list[UnstoredStepRecordCase] = [
    UnstoredStepRecordCase(
        name="step_that_saves_the_schema",
        saves_schema=True,
        expected_order=[MARK_STEP_RUNNING, APPLY_OPERATIONS, EXECUTE_SCHEMA_UPDATE, MARK_STEP_APPLIED],
        expected_schema_updates=1,
        expected_migration_messages=0,
    ),
    UnstoredStepRecordCase(
        name="step_that_only_migrates",
        saves_schema=False,
        expected_order=[MARK_STEP_RUNNING, MARK_STEP_APPLIED],
        expected_schema_updates=0,
        expected_migration_messages=1,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in UNSTORED_STEP_RECORD_CASES])
async def test_step_whose_record_is_not_stored_when_it_ends_raises_after_it_ran(
    test_case: UnstoredStepRecordCase, equivalence_base_schema: SchemaBranch, default_branch_registry: SchemaBranch
) -> None:
    step = plan_step(schema=equivalence_base_schema, operations=[ADD_ASSET_TAG], saves_schema=test_case.saves_schema)
    harness = build_harness(
        registry_schema=default_branch_registry,
        step_records=RecordingStepRecordStore(order=[], applied_stored=False),
    )

    with pytest.raises(
        SchemaChangeStepNotFoundError,
        match=rf"^The step {STEP_ID} is not a step of a running application, so its status 'applied' was not written\.$",
    ):
        await run_step(harness, step)

    assert harness.order == test_case.expected_order
    assert len(harness.executor.updates) == test_case.expected_schema_updates
    assert len(harness.apply_migration_messages) == test_case.expected_migration_messages


async def test_step_that_only_migrates_without_a_planned_candidate_raises_before_any_write(
    default_branch_registry: SchemaBranch, step_migrating_asset_tag: PlannedStep
) -> None:
    step = replace(step_migrating_asset_tag, candidate=None)
    harness = build_harness(registry_schema=default_branch_registry)

    with pytest.raises(
        ValueError,
        match=r"^The step of the schema change schema_change_101 \(version 101\) has no candidate to migrate$",
    ):
        await run_step(harness, step)

    assert harness.order == []
    assert harness.workflow.calls == []


@pytest.mark.parametrize("source", [SchemaChangeSource.CORE_SCHEMA_UPDATE, SchemaChangeSource.UPGRADE])
async def test_step_of_an_upgrade_of_infrahub_saves_a_change_to_a_property_that_has_no_migration(
    source: SchemaChangeSource,
    equivalence_base_schema: SchemaBranch,
    default_branch_registry: SchemaBranch,
) -> None:
    step = plan_step(
        schema=equivalence_base_schema,
        operations=[MAKE_MANUFACTURER_BRANCH_AGNOSTIC],
        saves_schema=True,
        source=source,
    )
    harness = build_harness(registry_schema=default_branch_registry)

    await run_step(harness, step)

    (update,) = harness.executor.updates
    manufacturer = update.candidate_schema.get(name=DEVICE, duplicate=False).get_attribute(name="manufacturer")
    assert manufacturer.branch is not None
    assert manufacturer.branch.value == "agnostic"
    assert update.migrations == []
    assert harness.order == [MARK_STEP_RUNNING, APPLY_OPERATIONS, EXECUTE_SCHEMA_UPDATE, MARK_STEP_APPLIED]


async def test_step_whose_candidate_on_the_registry_schema_has_an_error_raises_and_saves_nothing(
    equivalence_base_schema: SchemaBranch,
    default_branch_registry: SchemaBranch,
) -> None:
    planned = plan_step(
        schema=equivalence_base_schema,
        operations=[MAKE_MANUFACTURER_BRANCH_AGNOSTIC],
        saves_schema=True,
        source=SchemaChangeSource.CORE_SCHEMA_UPDATE,
    )
    step = replace(planned, schema_change=replace(planned.schema_change, source=SchemaChangeSource.USER))
    harness = build_harness(registry_schema=default_branch_registry)

    with pytest.raises(ValidationError, match=r"^'not_supported': TestingDevice manufacturer None$"):
        await run_step(harness, step)

    assert harness.order == [MARK_STEP_RUNNING, APPLY_OPERATIONS]
    assert harness.executor.updates == []
    assert harness.step_records.applied_writes == []
