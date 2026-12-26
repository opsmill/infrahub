from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.models import SchemaUpdateMigrationInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.enums import (
    SchemaChangeMigrationCountUnknownReason,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
    SchemaOperationSection,
)
from infrahub.core.schema_change.factory import build_schema_replay_planner
from infrahub.core.schema_change.impact.impact_builder import (
    ImpactValidationError,
    PlannedMigration,
    PlannedStepMigrationCounter,
    PlannedStepValidator,
)
from infrahub.core.schema_change.impact.migration_dependency import MigrationCountDependencyDetector
from infrahub.core.schema_change.impact.records import build_impact_step_records
from infrahub.core.schema_change.models import SchemaChangeStep
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.deciders.conflict import MERGE_UNRESOLVED_CONFLICT_ADVICE
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.timestamp import Timestamp
from tests.constants import TestKind
from tests.unit.core.schema_change.helpers import stated
from tests.unit.core.schema_change.replay.helpers import (
    add_element,
    remove_element,
    remove_kind,
    rename_kind,
    set_element_property,
    set_kind_property,
    stored_schema_change,
)
from tests.unit.core.schema_change.staging.helpers import (
    MigrationCountCall,
    RecordingMigrationCounter,
    RecordingStepValidator,
    StepValidationCall,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import PlannedStep

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
CALCULATED_AT = Timestamp("2026-03-02T10:00:00Z")
ATTRIBUTE_ADD = "node.attribute.add"
ATTRIBUTE_REMOVE = "node.attribute.remove"
NODE_REMOVE = "node.remove"
OPTIONAL_UPDATE = "attribute.optional.update"
REMOVE_WEIGHT = remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="weight")
REQUIRE_PART_NUMBER = set_element_property(
    kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", property_name="optional", value=False
)
ADD_SERIAL = add_element(
    kind=TestKind.DEVICE, section=ATTRIBUTES, definition={"name": "serial", "kind": "Text", "optional": True}
)
LABEL_TAG = set_kind_property(kind=TestKind.TAG, property_name="label", value="Label")
PART_NUMBER_OPTIONAL_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE,
    schema_kind=TestKind.DEVICE,
    field_name="part_number",
    property_name="optional",
)
WEIGHT_COUNTS = (
    MigrationKindCount(kind=f"Template{TestKind.DEVICE}", node_count=2, deleted_count=1),
    MigrationKindCount(kind=TestKind.DEVICE, node_count=12, deleted_count=12),
)
SERIAL_COUNTS = (MigrationKindCount(kind=TestKind.DEVICE, node_count=12, deleted_count=0),)
ATLANTA_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
DATABASE_ERROR = "Unable to connect to the database at bolt://database:7687"


def build_default_branch() -> Branch:
    return Branch(name="main", is_default=True)


def plan_directly(schema: SchemaBranch, *operations_by_schema_change: Sequence[SchemaOperation]) -> list[PlannedStep]:
    """Return the steps that apply these schema changes to the schema, one for each, as a staged schema change is planned."""
    steps = build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan_direction(
        direction=SchemaChangeStepDirection.DIRECT,
        saves_schema=True,
        base_schema=schema,
        target_schema=schema,
        target_changes=[],
        changes=[
            stored_schema_change(version=version, operations=operations)
            for version, operations in enumerate(operations_by_schema_change, start=1)
        ],
        resolutions=SchemaConflictResolutions(),
    )
    return list(steps)


def outcome(
    result: SchemaChangeValidationResult, *, error: str | None = None, failing_node_ids: tuple[str, ...] = ()
) -> ValidationOutcome:
    return ValidationOutcome(
        constraint_name=OPTIONAL_UPDATE,
        schema_path=PART_NUMBER_OPTIONAL_PATH,
        result=result,
        error=error,
        failing_nodes_total=len(failing_node_ids),
        failing_node_ids=failing_node_ids,
        failing_node_details=tuple("The node has no part number" for _ in failing_node_ids),
        causes=(stated(position=1),),
    )


PASSED = outcome(SchemaChangeValidationResult.PASSED)
FAILED = outcome(SchemaChangeValidationResult.FAILED, failing_node_ids=(ATLANTA_ID,))
NOT_RUN = outcome(SchemaChangeValidationResult.ERROR, error="The checker could not read the nodes")


@pytest.mark.parametrize("include_errors", [True, False], ids=["staged", "before_merge"])
def test_checker_errors_can_be_omitted_without_losing_status_or_causes(include_errors: bool) -> None:
    step = SchemaChangeStep(
        uuid="step",
        position=0,
        direction=SchemaChangeStepDirection.DIRECT if include_errors else SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
        status=SchemaChangeStepStatus.WOULD_FAIL,
        summary="Require part number",
        source_schema_change_id="change",
        left_out_operations=(),
        created_at=CALCULATED_AT.to_string(),
        updated_at=CALCULATED_AT.to_string(),
    )
    records = build_impact_step_records(
        step=step, migrations=(), validations=(NOT_RUN,), include_checker_errors=include_errors
    )
    (record,) = records.validations
    assert record.validation.error == (NOT_RUN.error if include_errors else None)
    assert record.validation.result is SchemaChangeValidationResult.ERROR
    assert record.causes == (stated(position=1),)


async def test_each_migration_keeps_its_counts_and_causes_in_candidate_order(
    equivalence_base_schema: SchemaBranch,
) -> None:
    (step,) = plan_directly(equivalence_base_schema, [REMOVE_WEIGHT, REQUIRE_PART_NUMBER, ADD_SERIAL])
    assert step.candidate is not None
    branch = build_default_branch()
    counter = RecordingMigrationCounter(kind_counts={ATTRIBUTE_REMOVE: WEIGHT_COUNTS, ATTRIBUTE_ADD: SERIAL_COUNTS})
    step_counter = PlannedStepMigrationCounter(
        dependency_detector=MigrationCountDependencyDetector(), migration_counter=counter
    )

    (migrations,) = await step_counter.count(steps=[step], branch=branch, scopes=None, at=CALCULATED_AT)

    assert [
        (planned.migration.migration_name, planned.migration.path.get_path(), planned.migration.causes)
        for planned in migrations
    ] == [
        (ATTRIBUTE_ADD, "schema/TestingDevice/serial", [stated(position=2)]),
        (ATTRIBUTE_REMOVE, "schema/TestingDevice/weight", [stated(position=0)]),
        (OPTIONAL_UPDATE, "schema/TestingDevice/part_number/optional", [stated(position=1)]),
    ]
    assert [planned.kind_counts for planned in migrations] == [SERIAL_COUNTS, WEIGHT_COUNTS, ()]
    assert [planned.migration for planned in migrations] == step.candidate.validation.migrations
    assert counter.calls == [
        MigrationCountCall(
            branch=branch,
            previous_schema=equivalence_base_schema,
            new_schema=step.candidate.schema,
            migrations=step.candidate.validation.migrations,
            at=CALCULATED_AT,
        )
    ]


async def test_impact_of_a_kind_removal_holds_the_removal_of_the_kind_as_its_migration(
    equivalence_base_schema: SchemaBranch,
) -> None:
    (step,) = plan_directly(equivalence_base_schema, [remove_kind(kind=TestKind.TAG)])
    assert step.candidate is not None
    step_counter = PlannedStepMigrationCounter(
        dependency_detector=MigrationCountDependencyDetector(),
        migration_counter=RecordingMigrationCounter(),
    )

    (migrations,) = await step_counter.count(steps=[step], branch=build_default_branch(), scopes=None, at=CALCULATED_AT)

    assert [(planned.migration.migration_name, planned.migration.path.get_path()) for planned in migrations] == [
        (NODE_REMOVE, f"schema/{TestKind.TAG}")
    ]


@dataclass(frozen=True)
class StepStatusCase:
    name: str
    outcomes: list[ValidationOutcome]
    status: SchemaChangeStepStatus


STEP_STATUS_CASES: list[StepStatusCase] = [
    StepStatusCase(name="every_validation_passed", outcomes=[PASSED, PASSED], status=SchemaChangeStepStatus.PASSES),
    StepStatusCase(name="no_validation", outcomes=[], status=SchemaChangeStepStatus.PASSES),
    StepStatusCase(name="a_validation_failed", outcomes=[PASSED, FAILED], status=SchemaChangeStepStatus.WOULD_FAIL),
    StepStatusCase(
        name="a_validation_could_not_run", outcomes=[NOT_RUN, PASSED], status=SchemaChangeStepStatus.WOULD_FAIL
    ),
]


@pytest.mark.parametrize("case", STEP_STATUS_CASES, ids=lambda case: case.name)
async def test_step_passes_only_when_every_validation_passed(
    equivalence_base_schema: SchemaBranch, case: StepStatusCase
) -> None:
    steps = plan_directly(equivalence_base_schema, [REQUIRE_PART_NUMBER])
    step_validator = PlannedStepValidator(validation_runner=RecordingStepValidator(outcomes=case.outcomes))

    validated = await step_validator.validate(steps=steps, branch=build_default_branch(), is_isolated=True)

    assert [(step.status, list(step.validations)) for step in validated] == [(case.status, case.outcomes)]


async def test_validations_read_the_branch_view_that_the_caller_asks_for(
    equivalence_base_schema: SchemaBranch,
) -> None:
    (step,) = plan_directly(equivalence_base_schema, [REQUIRE_PART_NUMBER])
    assert step.candidate is not None
    branch = build_default_branch()
    validator = RecordingStepValidator(outcomes=[PASSED])
    step_validator = PlannedStepValidator(validation_runner=validator)

    await step_validator.validate(steps=[step], branch=branch, is_isolated=False)

    assert validator.calls == [
        StepValidationCall(
            branch=branch,
            schema=step.candidate.schema,
            validation=step.candidate.validation,
            skip=step.replaced_constraints,
            is_isolated=False,
        )
    ]


async def test_each_step_is_built_from_the_schema_that_it_starts_from(
    equivalence_base_schema: SchemaBranch,
) -> None:
    first, second = plan_directly(equivalence_base_schema, [REMOVE_WEIGHT], [LABEL_TAG, ADD_SERIAL])
    assert first.candidate is not None
    assert second.candidate is not None
    counter = RecordingMigrationCounter(kind_counts={ATTRIBUTE_REMOVE: WEIGHT_COUNTS, ATTRIBUTE_ADD: SERIAL_COUNTS})
    step_counter = PlannedStepMigrationCounter(
        dependency_detector=MigrationCountDependencyDetector(),
        migration_counter=counter,
    )

    by_step = await step_counter.count(
        steps=[first, second],
        branch=build_default_branch(),
        scopes=[[frozenset({ATLANTA_ID})], [None]],
        at=CALCULATED_AT,
    )

    assert [
        [(planned.migration.migration_name, planned.kind_counts) for planned in migrations] for migrations in by_step
    ] == [[(ATTRIBUTE_REMOVE, WEIGHT_COUNTS)], [(ATTRIBUTE_ADD, SERIAL_COUNTS)]]
    assert [call.scopes for call in counter.calls] == [[frozenset({ATLANTA_ID})], [None]]
    assert [(call.previous_schema.get_hash(), call.new_schema.get_hash()) for call in counter.calls] == [
        (equivalence_base_schema.get_hash(), first.candidate.schema.get_hash()),
        (first.candidate.schema.get_hash(), second.candidate.schema.get_hash()),
    ]


async def test_a_migration_that_depends_on_an_earlier_one_is_not_counted_and_has_its_reason(
    equivalence_base_schema: SchemaBranch,
) -> None:
    rename_tag = rename_kind(kind=TestKind.TAG, namespace="Testing", name="Label")
    remove_description = remove_element(kind="TestingLabel", section=ATTRIBUTES, name="description")
    (step,) = plan_directly(equivalence_base_schema, [rename_tag, remove_description, REMOVE_WEIGHT])
    assert step.candidate is not None
    counter = RecordingMigrationCounter(kind_counts={ATTRIBUTE_REMOVE: WEIGHT_COUNTS})
    step_counter = PlannedStepMigrationCounter(
        migration_counter=counter,
        dependency_detector=MigrationCountDependencyDetector(),
    )

    scope_by_path = {
        "schema/TestingDevice/weight": frozenset({ATLANTA_ID}),
        "schema/TestingLabel/name": None,
        "schema/TestingLabel/description": frozenset(),
    }
    scopes = [scope_by_path[migration.path.get_path()] for migration in step.candidate.validation.migrations]
    (migrations,) = await step_counter.count(
        steps=[step], branch=build_default_branch(), scopes=[scopes], at=CALCULATED_AT
    )

    (call,) = counter.calls
    assert call.scopes == [scope_by_path[migration.path.get_path()] for migration in call.migrations]
    assert [planned.migration for planned in migrations] == step.candidate.validation.migrations
    assert {
        planned.migration.path.get_path(): (
            planned.migration.migration_name,
            planned.kind_counts,
            planned.kind_counts_unknown_reason,
        )
        for planned in migrations
    } == {
        "schema/TestingDevice/weight": (ATTRIBUTE_REMOVE, WEIGHT_COUNTS, None),
        "schema/TestingLabel/name": ("node.name.update", (), None),
        "schema/TestingLabel/description": (
            ATTRIBUTE_REMOVE,
            None,
            SchemaChangeMigrationCountUnknownReason.KIND_RENAMED,
        ),
    }
    assert [sorted(migration.path.get_path() for migration in call.migrations) for call in counter.calls] == [
        ["schema/TestingDevice/weight", "schema/TestingLabel/name"]
    ]


async def test_step_without_a_candidate_is_refused(equivalence_base_schema: SchemaBranch) -> None:
    label_missing_attribute = set_element_property(
        kind=TestKind.DEVICE, section=ATTRIBUTES, name="asset_tag", property_name="label", value="Asset tag"
    )
    (refused,) = plan_directly(equivalence_base_schema, [label_missing_attribute])
    assert refused.candidate is None
    validator = RecordingStepValidator()
    counter = RecordingMigrationCounter()
    step_validator = PlannedStepValidator(validation_runner=validator)
    step_counter = PlannedStepMigrationCounter(
        dependency_detector=MigrationCountDependencyDetector(), migration_counter=counter
    )

    with pytest.raises(
        ValueError, match=r"^The step of the schema change schema-change-1 has no candidate to build an impact from$"
    ):
        await step_validator.validate(steps=[refused], branch=build_default_branch(), is_isolated=True)

    with pytest.raises(
        ValueError, match=r"^The step of the schema change schema-change-1 has no candidate to build an impact from$"
    ):
        await step_counter.count(steps=[refused], branch=build_default_branch(), scopes=None, at=CALCULATED_AT)

    assert (validator.calls, counter.calls) == ([], [])


async def test_validations_that_raise_are_reported_as_the_validations_of_the_schema_change(
    equivalence_base_schema: SchemaBranch,
) -> None:
    steps = plan_directly(equivalence_base_schema, [REQUIRE_PART_NUMBER])
    error = RuntimeError(DATABASE_ERROR)
    step_validator = PlannedStepValidator(validation_runner=RecordingStepValidator(error=error))

    with pytest.raises(
        ImpactValidationError, match=r"^The validations of the schema change schema-change-1 could not run$"
    ) as raised:
        await step_validator.validate(steps=steps, branch=build_default_branch(), is_isolated=True)

    assert raised.value.__cause__ is error


async def test_migration_count_that_raises_lets_its_error_propagate(equivalence_base_schema: SchemaBranch) -> None:
    steps = plan_directly(equivalence_base_schema, [REMOVE_WEIGHT])
    error = RuntimeError(DATABASE_ERROR)
    step_counter = PlannedStepMigrationCounter(
        dependency_detector=MigrationCountDependencyDetector(),
        migration_counter=RecordingMigrationCounter(error=error),
    )

    with pytest.raises(RuntimeError, match=f"^{re.escape(DATABASE_ERROR)}$") as raised:
        await step_counter.count(steps=steps, branch=build_default_branch(), scopes=None, at=CALCULATED_AT)

    assert raised.value is error


WEIGHT_REMOVE_MIGRATION = SchemaUpdateMigrationInfo(
    migration_name=ATTRIBUTE_REMOVE,
    path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=TestKind.DEVICE, field_name="weight"),
)


@dataclass(frozen=True)
class ImpossiblePlannedMigrationCase:
    name: str
    kind_counts: tuple[MigrationKindCount, ...] | None
    kind_counts_unknown_reason: SchemaChangeMigrationCountUnknownReason | None
    message: str


IMPOSSIBLE_PLANNED_MIGRATION_CASES: list[ImpossiblePlannedMigrationCase] = [
    ImpossiblePlannedMigrationCase(
        name="counts_and_a_reason",
        kind_counts=WEIGHT_COUNTS,
        kind_counts_unknown_reason=SchemaChangeMigrationCountUnknownReason.KIND_RENAMED,
        message=(
            f"The planned migration {ATTRIBUTE_REMOVE} holds both counts by kind and a reason why it was not counted"
        ),
    ),
    ImpossiblePlannedMigrationCase(
        name="no_count_of_a_migration_with_no_node_to_change_and_a_reason",
        kind_counts=(),
        kind_counts_unknown_reason=SchemaChangeMigrationCountUnknownReason.KIND_RENAMED,
        message=(
            f"The planned migration {ATTRIBUTE_REMOVE} holds both counts by kind and a reason why it was not counted"
        ),
    ),
    ImpossiblePlannedMigrationCase(
        name="neither_counts_nor_a_reason",
        kind_counts=None,
        kind_counts_unknown_reason=None,
        message=(
            f"The planned migration {ATTRIBUTE_REMOVE} holds neither counts by kind nor a reason why it was not counted"
        ),
    ),
]


@pytest.mark.parametrize("case", IMPOSSIBLE_PLANNED_MIGRATION_CASES, ids=lambda case: case.name)
def test_planned_migration_with_counts_that_contradict_its_reason_is_refused(
    case: ImpossiblePlannedMigrationCase,
) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(case.message)}$"):
        PlannedMigration(
            migration=WEIGHT_REMOVE_MIGRATION,
            kind_counts=case.kind_counts,
            kind_counts_unknown_reason=case.kind_counts_unknown_reason,
        )
