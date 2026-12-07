from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.merge.orchestrator import build_merge_failed_error
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.enums import (
    SchemaChangeSource,
    SchemaChangeStepDirection,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.replay.planner import PlannedStep, StoredSchemaChange
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    MergeFailedError,
    MergeFinalCheckFailedError,
    MergeRefusedError,
    MergeSchemaChangesRefusedError,
    MergeSchemaStepFailedError,
)

BRANCH_NAME = "branch-1"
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
FIRST_STEP_AT = Timestamp("2026-12-07T10:00:00.000001Z")
SECOND_STEP_AT = Timestamp("2026-12-07T10:00:00.000002Z")


def failed_outcome(*, constraint_name: str, path: SchemaPath, total: int) -> ValidationOutcome:
    return ValidationOutcome(
        constraint_name=constraint_name,
        schema_path=path,
        result=SchemaChangeValidationResult.FAILED,
        error=None,
        failing_nodes_total=total,
        failing_node_ids=tuple(f"node-{index}" for index in range(total)),
        failing_node_details=tuple(f"serial='{NODE_VALUE}'" for _ in range(total)),
        causes=(),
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


def planned_step(*, schema_change_id: str, version: int, summary: str, refusal: str | None = None) -> PlannedStep:
    return PlannedStep(
        direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
        schema_change=StoredSchemaChange(
            schema_change_id=schema_change_id,
            version=version,
            summary=summary,
            source=SchemaChangeSource.USER,
            operations=(),
        ),
        operations=(),
        operation_positions=(),
        left_out=(),
        origin_schema=None,
        candidate=None,
        replaced_constraints=frozenset(),
        refusal=refusal,
        checked=True,
        saves_schema=True,
    )


def raised_from(error: Exception, cause: Exception) -> Exception:
    """Return the error as a step raises it: chained to the error that caused it."""
    try:
        raise error from cause
    except type(error) as raised:
        return raised


def test_a_failed_merge_without_a_reason_names_the_branch_only() -> None:
    assert MergeFailedError(branch_name=BRANCH_NAME).message == "Failed to merge branch 'branch-1'"


def test_a_failed_merge_appends_its_reason() -> None:
    error = MergeFailedError(branch_name=BRANCH_NAME, reason="the final check failed")

    assert error.message == "Failed to merge branch 'branch-1': the final check failed"
    assert str(error) == "Failed to merge branch 'branch-1': the final check failed"


@dataclass(frozen=True)
class StepFailureCase:
    name: str
    error: MergeSchemaStepFailedError
    expected: str


STEP_FAILURE_CASES: list[StepFailureCase] = [
    StepFailureCase(
        name="migration_with_its_name_and_schema_path",
        error=MergeSchemaStepFailedError(
            schema_change_summary="infradevice_asset_tag_add",
            version=3,
            failed_part="the migration node.attribute.add",
            schema_path=ASSET_TAG_PATH,
            step_timestamps=[FIRST_STEP_AT, SECOND_STEP_AT],
        ),
        expected=(
            "Failed to merge branch 'branch-1': the schema change 'infradevice_asset_tag_add' (version 3) failed in "
            "the migration node.attribute.add on schema/InfraDevice/asset_tag"
        ),
    ),
    StepFailureCase(
        name="migrations_without_a_stored_record",
        error=MergeSchemaStepFailedError(
            schema_change_summary="infradevice_asset_tag_add",
            version=3,
            failed_part="its migrations",
            schema_path=None,
            step_timestamps=[FIRST_STEP_AT],
        ),
        expected=(
            "Failed to merge branch 'branch-1': the schema change 'infradevice_asset_tag_add' (version 3) failed in "
            "its migrations"
        ),
    ),
    StepFailureCase(
        name="save_of_the_schema",
        error=MergeSchemaStepFailedError(
            schema_change_summary="infradevice_serial_update_and_2_more",
            version=12,
            failed_part="the save of the schema",
            schema_path=None,
            step_timestamps=[FIRST_STEP_AT],
        ),
        expected=(
            "Failed to merge branch 'branch-1': the schema change 'infradevice_serial_update_and_2_more' "
            "(version 12) failed in the save of the schema"
        ),
    ),
    StepFailureCase(
        name="write_of_the_status_of_the_step",
        error=MergeSchemaStepFailedError(
            schema_change_summary="infradevice_serial_update",
            version=1,
            failed_part="the write of its status",
            schema_path=None,
            step_timestamps=[],
        ),
        expected=(
            "Failed to merge branch 'branch-1': the schema change 'infradevice_serial_update' (version 1) failed in "
            "the write of its status"
        ),
    ),
    StepFailureCase(
        name="write_of_the_copies_which_belongs_to_no_schema_change",
        error=MergeSchemaStepFailedError(
            schema_change_summary=None,
            version=None,
            failed_part="the write of the schema changes of the default branch",
            schema_path=None,
            step_timestamps=[FIRST_STEP_AT, SECOND_STEP_AT],
        ),
        expected=("Failed to merge branch 'branch-1': the write of the schema changes of the default branch failed"),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STEP_FAILURE_CASES])
def test_a_failed_step_gives_a_reason_that_names_its_schema_change_and_the_part_that_failed(
    case: StepFailureCase,
) -> None:
    cause = RuntimeError(f"Unable to convert the value '{NODE_VALUE}': {DATABASE_MESSAGE}")

    error = build_merge_failed_error(branch_name=BRANCH_NAME, error=raised_from(error=case.error, cause=cause))

    assert error.message == case.expected


def test_a_failed_step_keeps_the_timestamps_of_the_steps_that_started() -> None:
    error = MergeSchemaStepFailedError(
        schema_change_summary="infradevice_asset_tag_add",
        version=3,
        failed_part="the save of the schema",
        schema_path=None,
        step_timestamps=[FIRST_STEP_AT, SECOND_STEP_AT],
    )

    assert error.step_timestamps == (FIRST_STEP_AT, SECOND_STEP_AT)
    assert not isinstance(error, MergeFailedError)


def test_a_failed_final_check_gives_a_reason_that_lists_each_failed_constraint_with_its_path_and_total() -> None:
    final_check_error = MergeFinalCheckFailedError(
        outcomes=[
            failed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH, total=2),
            failed_outcome(constraint_name="attribute.optional.update", path=SERIAL_OPTIONAL_PATH, total=1),
            errored_outcome(constraint_name="node.uniqueness_constraints.update", path=DEVICE_UNIQUENESS_PATH),
        ],
        step_timestamps=[FIRST_STEP_AT],
    )

    error = build_merge_failed_error(branch_name=BRANCH_NAME, error=final_check_error)

    assert error.message == (
        "Failed to merge branch 'branch-1': the final check failed: "
        "attribute.unique.update on schema/InfraDevice/serial/unique failed for 2 nodes; "
        "attribute.optional.update on schema/InfraDevice/serial/optional failed for 1 node; "
        "node.uniqueness_constraints.update on schema/InfraDevice/uniqueness_constraints could not run"
    )
    assert final_check_error.step_timestamps == (FIRST_STEP_AT,)
    assert [outcome.constraint_name for outcome in final_check_error.outcomes] == [
        "attribute.unique.update",
        "attribute.optional.update",
        "node.uniqueness_constraints.update",
    ]
    assert not isinstance(final_check_error, MergeFailedError)


@pytest.mark.parametrize(
    "cause",
    [
        pytest.param(RuntimeError(f"Unable to convert the value '{NODE_VALUE}'"), id="error_with_a_node_value"),
        pytest.param(RuntimeError(DATABASE_MESSAGE), id="error_with_a_database_message"),
        pytest.param(MergeRefusedError(f"The device {NODE_VALUE} refuses the merge"), id="error_with_its_own_message"),
    ],
)
def test_any_other_failure_gives_no_reason(cause: Exception) -> None:
    error = build_merge_failed_error(branch_name=BRANCH_NAME, error=cause)

    assert error.message == "Failed to merge branch 'branch-1'"


def test_a_refusal_lists_each_refused_step_then_each_refusal_of_the_merge_as_a_whole() -> None:
    error = MergeSchemaChangesRefusedError(
        steps=[
            planned_step(schema_change_id="schema-change-1", version=4, summary="infradevice_serial_update"),
            planned_step(
                schema_change_id="schema-change-2",
                version=5,
                summary="infradevice_asset_tag_add",
                refusal=(
                    "Both branches add the attribute 'asset_tag' of InfraDevice. Remove it on the branch, or rename "
                    "it on the branch."
                ),
            ),
            planned_step(
                schema_change_id="schema-change-3",
                version=6,
                summary="infradevice_rack_remove",
                refusal=(
                    "The default branch removed the attribute 'rack' of InfraDevice, which the branch changes. "
                    "Remove it on the branch as well."
                ),
            ),
        ],
        refusals=["The default branch renamed the attribute 'model' of InfraDevice, whose value the branch changed."],
        validations={},
    )

    assert error.message == (
        "Schema change 'infradevice_asset_tag_add' (version 5): Both branches add the attribute 'asset_tag' of "
        "InfraDevice. Remove it on the branch, or rename it on the branch.\n"
        "Schema change 'infradevice_rack_remove' (version 6): The default branch removed the attribute 'rack' of "
        "InfraDevice, which the branch changes. Remove it on the branch as well.\n"
        "The default branch renamed the attribute 'model' of InfraDevice, whose value the branch changed."
    )
    assert isinstance(error, MergeRefusedError)


def test_a_refusal_lists_each_validation_that_did_not_pass_with_its_schema_change_path_and_total() -> None:
    error = MergeSchemaChangesRefusedError(
        steps=[
            planned_step(schema_change_id="schema-change-1", version=4, summary="infradevice_serial_update"),
            planned_step(schema_change_id="schema-change-2", version=5, summary="infradevice_asset_tag_add"),
            planned_step(schema_change_id="schema-change-3", version=6, summary="infradevice_rack_remove"),
        ],
        refusals=[],
        validations={
            "schema-change-3": [
                errored_outcome(constraint_name="node.uniqueness_constraints.update", path=DEVICE_UNIQUENESS_PATH)
            ],
            "schema-change-1": [
                passed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH),
                failed_outcome(constraint_name="attribute.optional.update", path=SERIAL_OPTIONAL_PATH, total=12),
            ],
            "schema-change-2": [passed_outcome(constraint_name="attribute.unique.update", path=ASSET_TAG_PATH)],
        },
    )

    assert error.message == (
        "Schema change 'infradevice_serial_update' (version 4): attribute.optional.update on "
        "schema/InfraDevice/serial/optional failed for 12 nodes\n"
        "Schema change 'infradevice_rack_remove' (version 6): node.uniqueness_constraints.update on "
        "schema/InfraDevice/uniqueness_constraints could not run"
    )


def test_a_refusal_with_nothing_to_list_cannot_be_built() -> None:
    with pytest.raises(ValueError, match=r"^Could not build validation error message$"):
        MergeSchemaChangesRefusedError(
            steps=[planned_step(schema_change_id="schema-change-1", version=4, summary="infradevice_serial_update")],
            refusals=[],
            validations={
                "schema-change-1": [passed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH)]
            },
        )
