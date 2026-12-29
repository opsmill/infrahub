from __future__ import annotations

from infrahub.core.rebase.refusals import describe_failed_rebase
from infrahub.exceptions import (
    MergeFinalCheckFailedError,
    MergeSchemaStepFailedError,
    RebaseSchemaChangeRecordsError,
)
from tests.unit.core.merge.helpers import SERIAL_OPTIONAL_PATH, SERIAL_UNIQUE_PATH, errored_outcome, failed_outcome

NEW_BRANCH_ADVICE = "Make the branch's changes again on a new branch."


def _failed_completion(*, cause: Exception) -> MergeSchemaStepFailedError:
    error = MergeSchemaStepFailedError(
        schema_change_summary=None,
        version=None,
        failed_part="the write of the schema changes of the branch",
        schema_path=None,
        step_timestamps=[],
    )
    error.__cause__ = cause
    return error


def test_failure_with_advice_of_its_own_replaces_the_advice_to_rebase_the_branch_again() -> None:
    error = _failed_completion(
        cause=RebaseSchemaChangeRecordsError(
            reason="The branch freed the kind name 'TestCar' and gave it to another kind.", advice=NEW_BRANCH_ADVICE
        )
    )

    failure = describe_failed_rebase(branch_name="atlanta", error=error)

    assert failure.rolled_back_text == (
        "Failed to rebase branch 'atlanta'. The branch freed the kind name 'TestCar' and gave it to another kind. "
        f"The rebase was rolled back and the branch is unchanged. {NEW_BRANCH_ADVICE}"
    )
    assert NEW_BRANCH_ADVICE not in failure.not_ended_text


def test_failure_whose_cause_is_not_known_to_be_safe_to_show_leaves_out_the_text_of_the_cause() -> None:
    failure = describe_failed_rebase(
        branch_name="atlanta", error=_failed_completion(cause=RuntimeError("serial = 'JX-4471'"))
    )

    assert failure.rolled_back_text == (
        "Failed to rebase branch 'atlanta': the write of the schema changes of the branch failed. "
        "The rebase was rolled back and the branch is unchanged. Rebase the branch again."
    )


def test_final_check_with_a_failed_validation_and_one_that_could_not_run_gives_the_advice_of_each() -> None:
    failure = describe_failed_rebase(
        branch_name="atlanta",
        error=MergeFinalCheckFailedError(
            outcomes=[
                failed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH, total=2),
                errored_outcome(constraint_name="attribute.optional.update", path=SERIAL_OPTIONAL_PATH),
            ],
            differing_kinds=(),
            step_timestamps=(),
        ),
    )

    assert failure.rolled_back_text == (
        "Failed to rebase branch 'atlanta': the final check failed. The validation attribute.unique.update of the "
        "attribute 'serial' of 'InfraDevice' failed for 2 objects. The validation attribute.optional.update of the "
        "attribute 'serial' of 'InfraDevice' could not run. The rebase was rolled back and the branch is unchanged. "
        "Fix the objects that fail these validations, and rebase the branch again. Rebase the branch again to run the "
        "validations that could not run."
    )
