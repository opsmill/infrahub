from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.rebase.refusals import (
    REUSED_NAME_REBASE_ADVICE,
    describe_failed_rebase,
    refuse_rebase_for_unstated_schema_changes,
)
from infrahub.core.schema_change.replay.refusals import CURRENT_SCHEMA_ADVICE
from infrahub.exceptions import (
    MergeSchemaStepFailedError,
    RebaseSchemaChangeRecordsError,
    SchemaAttributeRenameChainError,
    SchemaNameReusedError,
)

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
        advice=REUSED_NAME_REBASE_ADVICE,
    ),
    UnstatedSchemaChangesCase(
        name="schema_that_cannot_be_processed",
        error=ValueError("TestCar: the peer TestPerson does not exist."),
        reason="TestCar: the peer TestPerson does not exist.",
        advice=CURRENT_SCHEMA_ADVICE,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in UNSTATED_SCHEMA_CHANGES_CASES])
def test_refusal_for_schema_changes_that_were_not_stored_names_the_branch_the_reason_and_the_advice(
    test_case: UnstatedSchemaChangesCase,
) -> None:
    refusal = refuse_rebase_for_unstated_schema_changes(branch_name="atlanta", error=test_case.error)

    assert refusal.message == (
        "Infrahub did not store the schema changes that the branch 'atlanta' made before the upgrade of Infrahub, and "
        f"cannot calculate them from the schema of the branch. {test_case.reason} {test_case.advice}"
    )
