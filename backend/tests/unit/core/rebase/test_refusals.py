from __future__ import annotations

from dataclasses import dataclass

import pytest
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from infrahub.core.rebase.refusals import (
    REUSED_KIND_NAME_REBASE_ADVICE,
    REUSED_NAME_REBASE_ADVICE,
    describe_failed_rebase,
    refuse_rebase_for_unreadable_start_schema,
    refuse_rebase_for_unstated_schema_changes,
)
from infrahub.core.schema_change.replay.refusals import CURRENT_SCHEMA_ADVICE
from infrahub.exceptions import (
    MergeFinalCheckFailedError,
    MergeSchemaStepFailedError,
    RebaseSchemaChangeRecordsError,
    SchemaAttributeRenameChainError,
    SchemaNameReusedError,
    SchemaNotFoundError,
)
from tests.unit.core.merge.helpers import SERIAL_OPTIONAL_PATH, SERIAL_UNIQUE_PATH, errored_outcome, failed_outcome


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


def test_failure_to_write_the_schema_changes_of_the_branch_gives_the_text_of_its_cause() -> None:
    error = _failed_completion(
        cause=RebaseSchemaChangeRecordsError("The schema change records of the branch atlanta could not be written.")
    )

    failure = describe_failed_rebase(branch_name="atlanta", error=error)

    assert failure.rolled_back_text == (
        "Failed to rebase branch 'atlanta'. The schema change records of the branch atlanta could not be written. "
        "The rebase was rolled back and the branch is unchanged. Rebase the branch again."
    )


def test_failure_whose_cause_is_not_known_to_be_safe_to_show_leaves_out_the_text_of_the_cause() -> None:
    failure = describe_failed_rebase(
        branch_name="atlanta", error=_failed_completion(cause=RuntimeError("serial = 'JX-4471'"))
    )

    assert failure.rolled_back_text == (
        "Failed to rebase branch 'atlanta': the write of the schema changes of the branch failed. "
        "The rebase was rolled back and the branch is unchanged. Rebase the branch again."
    )


class Gauge(BaseModel):
    count: int


def _error_of_a_model() -> PydanticValidationError:
    with pytest.raises(PydanticValidationError) as raised:
        Gauge.model_validate({"count": "many"})
    return raised.value


@dataclass(frozen=True)
class UnstatedSchemaChangesCase:
    name: str
    error: Exception
    reason: str
    advice: str


UNSTATED_SCHEMA_CHANGES_CASES = [
    UnstatedSchemaChangesCase(
        name="attributes_that_exchange_their_names",
        error=SchemaAttributeRenameChainError(kind="TestCar", attributes=["color", "finish"]),
        reason=(
            "The branch 'atlanta' renamed the attributes 'color', 'finish' of 'TestCar' so that one of them took the "
            "name that another one had."
        ),
        advice=REUSED_NAME_REBASE_ADVICE,
    ),
    UnstatedSchemaChangesCase(
        name="kind_that_takes_the_name_of_another_kind",
        error=SchemaNameReusedError(kind="TestCar"),
        reason="The branch 'atlanta' freed the kind name 'TestCar' and gave it to another kind.",
        advice=REUSED_KIND_NAME_REBASE_ADVICE,
    ),
    UnstatedSchemaChangesCase(
        name="schema_that_cannot_be_processed",
        error=ValueError("TestCar: the peer TestPerson does not exist."),
        reason="TestCar: the peer TestPerson does not exist.",
        advice=CURRENT_SCHEMA_ADVICE,
    ),
    UnstatedSchemaChangesCase(
        name="kind_that_the_schema_does_not_hold",
        error=SchemaNotFoundError(branch_name="atlanta", identifier="TestCar"),
        reason="Unable to find the schema TestCar in the database.",
        advice=CURRENT_SCHEMA_ADVICE,
    ),
    UnstatedSchemaChangesCase(
        name="value_that_a_model_of_the_schema_refuses",
        error=_error_of_a_model(),
        reason="Gauge: count: Input should be a valid integer, unable to parse string as an integer.",
        advice=CURRENT_SCHEMA_ADVICE,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in UNSTATED_SCHEMA_CHANGES_CASES])
def test_refusal_for_schema_changes_that_were_not_stored_names_the_branch_the_reason_and_the_advice(
    test_case: UnstatedSchemaChangesCase,
) -> None:
    refusal = refuse_rebase_for_unstated_schema_changes(
        changed_branch_name="atlanta", rebased_branch_name="atlanta", error=test_case.error
    )

    assert refusal.message == (
        "Infrahub did not store the schema changes that the branch 'atlanta' made before the upgrade of Infrahub, and "
        f"cannot calculate them from the schema of the branch. {test_case.reason} {test_case.advice}"
    )


def test_refusal_for_schema_changes_of_the_default_branch_tells_the_user_to_make_those_of_the_rebased_branch_again() -> (
    None
):
    refusal = refuse_rebase_for_unstated_schema_changes(
        changed_branch_name="main",
        rebased_branch_name="atlanta",
        error=SchemaAttributeRenameChainError(kind="TestCar", attributes=["color", "finish"]),
    )

    assert refusal.message == (
        "Infrahub did not store the schema changes that the branch 'main' made before the upgrade of Infrahub, and "
        "cannot calculate them from the schema of the branch. The branch 'main' renamed the attributes 'color', "
        "'finish' of 'TestCar' so that one of them took the name that another one had. Make the changes of the branch "
        "'atlanta' again on a new branch, which starts with the current schema of the default branch."
    )


def test_refusal_for_a_start_schema_that_is_not_accepted_gives_the_message_of_the_error_on_one_line() -> None:
    refusal = refuse_rebase_for_unreadable_start_schema(
        default_branch_name="main",
        rebased_branch_name="atlanta",
        error=SchemaNotFoundError(branch_name="main", identifier="TestCar"),
    )

    assert refusal.message == (
        "This version of Infrahub does not accept the schema that the branch 'main' had when the branch 'atlanta' was "
        "created or last rebased. Unable to find the schema TestCar in the database. Make the changes of the branch "
        "'atlanta' again on a new branch, which starts with the current schema of the default branch."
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
