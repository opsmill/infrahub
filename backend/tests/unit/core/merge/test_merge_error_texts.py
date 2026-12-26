from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.merge.orchestrator import build_merge_failed_error
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    GRAPH_MERGE_FAILED_REASON,
    MergeFailedError,
    MergeFinalCheckFailedError,
    MergeRefusedError,
    MergeSchemaStepFailedError,
)
from tests.unit.core.merge.helpers import (
    ASSET_TAG_PATH,
    DATABASE_MESSAGE,
    DEVICE_UNIQUENESS_PATH,
    NODE_VALUE,
    SERIAL_OPTIONAL_PATH,
    SERIAL_UNIQUE_PATH,
    errored_outcome,
    failed_outcome,
)

BRANCH_NAME = "branch-1"
FIRST_STEP_AT = Timestamp("2026-12-07T10:00:00.000001Z")
SECOND_STEP_AT = Timestamp("2026-12-07T10:00:00.000002Z")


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


def test_a_failed_merge_ends_with_its_advice_as_a_sentence() -> None:
    error = MergeFailedError(branch_name=BRANCH_NAME, reason="the final check failed", advice="Merge again.")

    assert error.message == "Failed to merge branch 'branch-1': the final check failed. Merge again."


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
            "the migration node.attribute.add on schema/InfraDevice/asset_tag. The merge was rolled back and the "
            "default branch is unchanged. Fix the cause and merge again."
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
            "its migrations. The merge was rolled back and the default branch is unchanged. Fix the cause and merge "
            "again."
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
            "(version 12) failed in the save of the schema. The merge was rolled back and the default branch is "
            "unchanged. Fix the cause and merge again."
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
            "the write of its status. The merge was rolled back and the default branch is unchanged. Fix the cause "
            "and merge again."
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
        expected=(
            "Failed to merge branch 'branch-1': the write of the schema changes of the default branch failed. The "
            "merge was rolled back and the default branch is unchanged. Fix the cause and merge again."
        ),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STEP_FAILURE_CASES])
def test_a_failed_step_gives_a_reason_that_names_its_schema_change_and_the_part_that_failed(
    case: StepFailureCase,
) -> None:
    cause = RuntimeError(f"Unable to convert the value '{NODE_VALUE}': {DATABASE_MESSAGE}")

    error = build_merge_failed_error(
        branch_name=BRANCH_NAME, error=raised_from(error=case.error, cause=cause), rolled_back=True
    )

    assert error.message == case.expected


def test_a_failure_that_was_not_rolled_back_tells_an_administrator_to_recover_the_merge() -> None:
    step_error = MergeSchemaStepFailedError(
        schema_change_summary="infradevice_asset_tag_add",
        version=3,
        failed_part="the save of the schema",
        schema_path=None,
        step_timestamps=[FIRST_STEP_AT],
    )

    error = build_merge_failed_error(branch_name=BRANCH_NAME, error=step_error, rolled_back=False)

    assert error.message == (
        "Failed to merge branch 'branch-1': the schema change 'infradevice_asset_tag_add' (version 3) failed in the "
        "save of the schema. The merge could not be rolled back. An administrator runs `infrahub recover merge`, or "
        "`infrahub recover merge --force` when it finds nothing to recover."
    )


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


def test_a_failed_final_check_gives_a_reason_that_describes_each_failed_validation_with_its_total() -> None:
    final_check_error = MergeFinalCheckFailedError(
        outcomes=[
            failed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH, total=2),
            failed_outcome(constraint_name="attribute.optional.update", path=SERIAL_OPTIONAL_PATH, total=1),
            errored_outcome(constraint_name="node.uniqueness_constraints.update", path=DEVICE_UNIQUENESS_PATH),
        ],
        differing_kinds=[],
        step_timestamps=[FIRST_STEP_AT],
    )

    error = build_merge_failed_error(branch_name=BRANCH_NAME, error=final_check_error, rolled_back=True)

    assert error.message == (
        "Failed to merge branch 'branch-1': the final check failed. "
        "The validation attribute.unique.update of the attribute 'serial' of 'InfraDevice' failed for 2 objects. "
        "The validation attribute.optional.update of the attribute 'serial' of 'InfraDevice' failed for 1 object. "
        "The validation node.uniqueness_constraints.update of the kind 'InfraDevice' could not run. "
        "The merge was rolled back and the default branch is unchanged. Fix the cause and merge again."
    )
    assert final_check_error.step_timestamps == (FIRST_STEP_AT,)
    assert [outcome.constraint_name for outcome in final_check_error.outcomes] == [
        "attribute.unique.update",
        "attribute.optional.update",
        "node.uniqueness_constraints.update",
    ]
    assert not isinstance(final_check_error, MergeFailedError)


@dataclass(frozen=True)
class GraphMergeFailureCase:
    name: str
    rolled_back: bool
    expected: str


GRAPH_MERGE_FAILURE_CASES: list[GraphMergeFailureCase] = [
    GraphMergeFailureCase(
        name="rolled_back",
        rolled_back=True,
        expected=(
            "Failed to merge branch 'branch-1': the merge of the branch's data failed, and the task log of the merge "
            "holds its error. The merge was rolled back and the default branch is unchanged. Fix the cause and merge "
            "again."
        ),
    ),
    GraphMergeFailureCase(
        name="not_rolled_back",
        rolled_back=False,
        expected=(
            "Failed to merge branch 'branch-1': the merge of the branch's data failed, and the task log of the merge "
            "holds its error. The merge could not be rolled back. An administrator runs `infrahub recover merge`, or "
            "`infrahub recover merge --force` when it finds nothing to recover."
        ),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in GRAPH_MERGE_FAILURE_CASES])
def test_a_failed_graph_merge_names_the_merge_of_the_data_and_points_to_the_task_log(
    case: GraphMergeFailureCase,
) -> None:
    graph_merge_error = raised_from(
        error=MergeFailedError(branch_name=BRANCH_NAME, reason=GRAPH_MERGE_FAILED_REASON),
        cause=RuntimeError(f"Unable to convert the value '{NODE_VALUE}': {DATABASE_MESSAGE}"),
    )

    error = build_merge_failed_error(branch_name=BRANCH_NAME, error=graph_merge_error, rolled_back=case.rolled_back)

    assert error.message == case.expected


@pytest.mark.parametrize(
    "cause",
    [
        pytest.param(RuntimeError(f"Unable to convert the value '{NODE_VALUE}'"), id="error_with_a_node_value"),
        pytest.param(RuntimeError(DATABASE_MESSAGE), id="error_with_a_database_message"),
        pytest.param(MergeRefusedError(f"The device {NODE_VALUE} refuses the merge"), id="error_with_its_own_message"),
    ],
)
def test_any_other_failure_gives_no_reason(cause: Exception) -> None:
    error = build_merge_failed_error(branch_name=BRANCH_NAME, error=cause, rolled_back=True)

    assert error.message == (
        "Failed to merge branch 'branch-1'. The merge was rolled back and the default branch is unchanged. Fix the "
        "cause and merge again."
    )
