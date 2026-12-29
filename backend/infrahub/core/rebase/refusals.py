from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import ValidationError as PydanticValidationError

from infrahub.core.schema_change.enums import SchemaChangeValidationResult
from infrahub.core.schema_change.replay.refusals import CURRENT_SCHEMA_ADVICE
from infrahub.core.schema_change.validation_phrases import ValidationsAdvice
from infrahub.exceptions import (
    Error,
    MergeFinalCheckFailedError,
    MergeRefusedError,
    MergeSchemaStepFailedError,
    RebaseSchemaChangeRecordsError,
    SchemaAttributeRenameChainError,
    SchemaNameReusedError,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome

REBASE_REFUSED_BY_VALIDATIONS_ADVICE = ValidationsAdvice(
    failed="Fix the objects that fail these validations, and rebase the branch again.",
    could_not_run="Rebase the branch again to run the validations that could not run.",
)
"""What a user does about the validations of a rebase that did not pass, before its first write or after its last step."""

REBASE_DETAILS_NOT_SAVED_ADVICE = "The details could not be saved. Rebase the branch again to save them."
"""What a user does when Infrahub refused a rebase and could not store what its validations found."""

REBASE_UNRESOLVED_CONFLICT_ADVICE = (
    "Resolve this conflict in favor of the branch, in a proposed change or with the ResolveDiffConflict mutation, or "
    "update the schema so that both branches agree. Then rebase the branch again."
)
"""What a user does about a conflict on a schema property that has no selection, because a rebase keeps the side of the branch."""

# A new branch stores each schema load in order, and a merge applies a reused name when each change has a load of its own.
REUSED_NAME_REBASE_ADVICE = (
    "Make the branch's changes again on a new branch, and make each change that reuses a name in a separate "
    "schema load."
)
"""What a user does about schema changes that reuse a name, which the difference between two schemas cannot state."""

# A merge refuses a kind that takes the name under which its branch removed another kind, also in a later schema load.
REUSED_KIND_NAME_REBASE_ADVICE = (
    f"{REUSED_NAME_REBASE_ADVICE} To give the name of a kind that you remove to another kind, load three schema files "
    "in this order: the first renames the kind that you remove, the second removes it, and the third gives its "
    "earlier name to the other kind."
)
"""What a user does about a kind that takes the name of another kind, whether the branch renamed or removed that one."""

REBASE_AGAIN_ADVICE = "Rebase the branch again."
"""What a user does after a rebase that was undone."""

REBASE_NOT_ROLLED_BACK_OUTCOME = (
    "The rebase could not be rolled back, so the branch accepts no write. The merge watcher task, which runs each "
    "minute, rolls the rebase back, and so does the next rebase of the branch."
)
"""What happens to a branch whose rebase Infrahub could not roll back."""

REBASE_NOT_ENDED_OUTCOME = (
    "The rebase could not be ended, so the branch accepts no write. The merge watcher task, which runs each minute, "
    "ends the rebase, and so does the next rebase of the branch."
)
"""What happens to a branch whose rebase raised an error that Infrahub could neither undo nor finish."""


@dataclass(frozen=True)
class RebaseFailure:
    """What failed in a rebase after its first write to the graph, in texts that hold no value of a node and no message of the database."""

    reason: str
    """What failed, as one or more sentences."""

    advice: str = REBASE_AGAIN_ADVICE
    """What a user does once the rebase was undone."""

    @property
    def rolled_back_text(self) -> str:
        return f"{self.reason} The rebase was rolled back and the branch is unchanged. {self.advice}"

    @property
    def not_rolled_back_text(self) -> str:
        return f"{self.reason} {REBASE_NOT_ROLLED_BACK_OUTCOME}"

    @property
    def not_ended_text(self) -> str:
        return f"{self.reason} {REBASE_NOT_ENDED_OUTCOME}"


REBASE_STOPPED_FAILURE = RebaseFailure(reason="The rebase stopped before it ended.")
"""What failed in a rebase whose worker stopped."""


def describe_failed_rebase(*, branch_name: str, error: BaseException) -> RebaseFailure:
    """Return what failed in a rebase, with a reason only for a failed step, final check or write of the schema changes.

    The text of any other error is left out, because it can hold a value of a node or a message of the database.
    """
    failed = f"Failed to rebase branch '{branch_name}'"
    if isinstance(error.__cause__, RebaseSchemaChangeRecordsError):
        return RebaseFailure(reason=f"{failed}. {error.__cause__.message}")
    if isinstance(error, MergeSchemaStepFailedError | MergeFinalCheckFailedError):
        failed = f"{failed}: {error.message}"
    outcomes = error.outcomes if isinstance(error, MergeFinalCheckFailedError) else ()
    return RebaseFailure(
        reason=f"{failed.removesuffix('.')}.",
        advice=" ".join(REBASE_REFUSED_BY_VALIDATIONS_ADVICE.lines(outcomes=outcomes)) or REBASE_AGAIN_ADVICE,
    )


def _describe_error_on_one_line(*, error: Exception) -> str:
    """Return the text of an error on one line, without the input and the URL that a validation error of a model holds."""
    if isinstance(error, PydanticValidationError):
        details = "; ".join(
            f"{'.'.join(str(part) for part in detail['loc'])}: {detail['msg']}"
            for detail in error.errors(include_url=False, include_input=False)
        )
        return f"{error.title}: {details}"
    text = error.message if isinstance(error, Error) and error.message else str(error)
    return " ".join(text.split())


def _describe_schema_difference_error(*, branch_name: str, error: Exception) -> str:
    """Return why the difference between two schemas of a branch cannot be stated as schema changes, with the names that were reused."""
    if isinstance(error, SchemaAttributeRenameChainError):
        attributes = ", ".join(f"'{name}'" for name in error.attributes)
        return (
            f"The branch '{branch_name}' renamed the attributes {attributes} of '{error.kind}' so that one of them "
            "took the name that another one had."
        )
    if isinstance(error, SchemaNameReusedError):
        return f"The branch '{branch_name}' freed the kind name '{error.kind}' and gave it to another kind."
    return _describe_error_on_one_line(error=error)


def _advise_on_schema_difference_error(*, error: Exception) -> str:
    match error:
        case SchemaAttributeRenameChainError():
            return REUSED_NAME_REBASE_ADVICE
        case SchemaNameReusedError():
            return REUSED_KIND_NAME_REBASE_ADVICE
        case _:
            return CURRENT_SCHEMA_ADVICE


def _advise_new_branch(*, rebased_branch_name: str) -> str:
    return (
        f"Make the changes of the branch '{rebased_branch_name}' again on a new branch, which starts with the current "
        "schema of the default branch."
    )


def refuse_rebase_for_unstated_schema_changes(
    *, changed_branch_name: str, rebased_branch_name: str, error: Exception
) -> MergeRefusedError:
    """Refuse a rebase because the changes that a branch made to its schema before the upgrade cannot be stated as schema changes.

    Args:
        changed_branch_name: The branch that made these changes, which is the rebased branch or the default branch.
        rebased_branch_name: The branch whose changes the user makes again.
        error: What reading the last schema from before the upgrade, or building the difference that leads to it, raised.

    """
    reason = _describe_schema_difference_error(branch_name=changed_branch_name, error=error)
    if changed_branch_name == rebased_branch_name:
        advice = _advise_on_schema_difference_error(error=error)
    else:
        advice = _advise_new_branch(rebased_branch_name=rebased_branch_name)
    return MergeRefusedError(
        f"Infrahub did not store the schema changes that the branch '{changed_branch_name}' made before the upgrade of "
        f"Infrahub, and cannot calculate them from the schema of the branch. {reason.removesuffix('.')}. {advice}"
    )


def refuse_rebase_for_unreadable_start_schema(
    *, default_branch_name: str, rebased_branch_name: str, error: Exception
) -> MergeRefusedError:
    """Refuse a rebase because this version of Infrahub does not accept the schema that both branches started from.

    Args:
        error: What reading that schema raised.

    """
    return MergeRefusedError(
        f"This version of Infrahub does not accept the schema that the branch '{default_branch_name}' had when the "
        f"branch '{rebased_branch_name}' was created or last rebased. "
        f"{_describe_error_on_one_line(error=error).removesuffix('.')}. "
        f"{_advise_new_branch(rebased_branch_name=rebased_branch_name)}"
    )


def refuse_rebase_for_data_constraints(
    *, validations: Sequence[ValidationOutcome], has_stored_details: bool
) -> MergeRefusedError:
    """Refuse a rebase, and name each validation of the data that did not pass, its element and its number of failing nodes."""
    not_passed = [outcome for outcome in validations if outcome.result is not SchemaChangeValidationResult.PASSED]
    lines = [
        "Cannot rebase because data constraints failed.",
        *(outcome.describe(operations=()) for outcome in not_passed),
        *REBASE_REFUSED_BY_VALIDATIONS_ADVICE.lines(outcomes=not_passed),
    ]
    if not has_stored_details:
        lines.append(REBASE_DETAILS_NOT_SAVED_ADVICE)
    return MergeRefusedError("\n".join(lines))


def describe_rebase_ended_by_another_worker(*, branch_name: str) -> str:
    """Return the error of a rebase that another worker ended while it still ran."""
    return f"Failed to rebase branch '{branch_name}'. {REBASE_AGAIN_ADVICE}"


def describe_running_rebase(*, branch_name: str) -> str:
    """Return the refusal of a request on a branch while a rebase of the branch runs."""
    return f"A rebase of branch '{branch_name}' is running. Wait until the rebase task ends, then retry."


def describe_stopped_rebase(*, branch_name: str) -> str:
    """Return the refusal of a deletion of a branch whose rebase stopped before it ended."""
    return (
        f"A rebase of branch '{branch_name}' stopped before it ended. The next rebase of the branch ends the "
        "stopped rebase, and so does the merge watcher task, which runs each minute. Then retry."
    )


def _describe_rebase_that_runs_or_stopped(branch_name: str) -> str:
    return f"A rebase of branch '{branch_name}' is running, or it stopped and Infrahub has not ended it yet."


def describe_rebase_that_has_not_ended(*, branch_name: str) -> str:
    """Return the refusal of a merge of a branch that holds the start time of a rebase."""
    return f"{_describe_rebase_that_runs_or_stopped(branch_name)} Request the merge again once the rebase has ended."


def describe_write_refused_until_rebase_ends(*, branch_name: str) -> str:
    """Return the refusal of a write to a branch that holds the start time of a rebase."""
    return f"{_describe_rebase_that_runs_or_stopped(branch_name)} Send the request again once the rebase has ended."


def describe_work_left_out_of_finished_rebase(*, branch_name: str) -> str:
    """Return what the branch can lack once a process other than the one that ran the rebase finished it."""
    return (
        f"Infrahub finished the rebase of branch '{branch_name}' that had stopped, but the work that follows a rebase "
        "did not run. The values that Infrahub calculates from the changes of the default branch (display labels, "
        "human-friendly IDs and computed attributes) can be out of date on the branch. Another rebase of the branch "
        "recomputes only the values that the branch's own changes affect."
    )


def describe_status_that_refuses_a_rebase(*, branch_name: str, status: str) -> str:
    """Return the refusal of a rebase of a branch that is merged, deleted or in one of these operations."""
    return (
        f"The rebase of branch '{branch_name}' cannot start, because the status of the branch is {status}. "
        "The branch is unchanged."
    )


def describe_diff_that_ends_before_rebase(*, branch_name: str) -> str:
    """Return the refusal of a rebase whose diff ends before the rebase started."""
    return (
        f"The rebase of branch '{branch_name}' received a diff of the branch that ends before the rebase started, "
        "because other updates of that diff were in progress. The branch is unchanged. Rebase the branch again."
    )


def describe_lost_start_time(*, branch_name: str, started_at: str | None) -> str:
    """Return the error of a write of a rebase that another worker ended, for the log."""
    return f"Branch '{branch_name}' no longer holds the start time of the rebase that this write ends: {started_at}"


def describe_diff_deleted_before_rebase(*, branch_name: str) -> str:
    """Return the refusal of a rebase whose diff was deleted after the rebase updated it."""
    return (
        f"The diff of branch '{branch_name}' was deleted while the rebase of the branch started. The branch is "
        "unchanged. Rebase the branch again."
    )


def describe_validations_that_could_not_run(*, branch_name: str) -> str:
    """Return the refusal of a rebase whose validations raised an error, so that nothing tells whether the branch can be rebased."""
    return (
        f"The rebase of branch '{branch_name}' could not run the validations of its schema changes and its data. "
        "The branch is unchanged. Rebase the branch again. If the validations fail to run again, read the "
        "error in the log of the rebase task."
    )


def describe_start_time_not_later_than_branched_from(*, branch_name: str) -> str:
    """Return the refusal of a rebase whose start time is not later than the `branched_from` of the branch."""
    return (
        f"The rebase of branch '{branch_name}' cannot start, because the clock of this worker is behind the time at "
        "which the branch was created or last rebased. The branch is unchanged. Rebase the branch again."
    )
