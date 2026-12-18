from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, assert_never

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_NOT_CALCULATED_ERROR
from infrahub.core.schema_change.enums import SchemaChangeInvalidOperationReason, SchemaChangeValidationResult

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.schema_change.protocols import ImpactCalculator, StagedImpactStore
    from infrahub.core.schema_change.repository import StagedSchemaChangeState
    from infrahub.core.schema_change.staging.calculator import StagedImpactOutcome
    from infrahub.core.timestamp import Timestamp

APPLY_REFUSED_BY_VALIDATIONS_ADVICE = "Fix the objects that fail these validations, and apply again."
APPLY_REFUSED_BY_VALIDATION_ERRORS_ADVICE = (
    "Apply again; when a validation still cannot run, read its error in the task log of the apply."
)
APPLY_REFUSED_AS_INVALID_ADVICE = "Stage the schema change again."


def build_apply_refusal_text(*, staged: StagedSchemaChangeState, outcome: StagedImpactOutcome) -> str | None:
    """Return why the impact of a staged schema change refuses its apply, or none when it refuses nothing.

    An invalid schema change gives one line for each operation that no longer fits the schema of the branch, for the
    error of the schema that the operations produce and for the refusal of the planned step. A valid one gives one
    line for each validation that did not pass, with the total of its failing nodes. Lines with the same text are
    listed once, and the last lines tell the user what to do: fix the failing nodes, apply again when a validation
    could not run, or both. The text holds no value of a node and no error of a validation.
    """
    invalid_lines = [
        f"The operation at position {problem.position} of the staged schema change no longer fits the schema of the "
        f"branch: {_describe_invalid_operation_reason(reason=problem.reason)}."
        for problem in outcome.invalid_operations
    ]
    if outcome.schema_error is not None:
        invalid_lines.append(f"The schema that the staged schema change produces is not valid: {outcome.schema_error}")
    if outcome.step is not None and outcome.step.refusal is not None:
        invalid_lines.append(outcome.step.refusal)
    if invalid_lines:
        return "\n".join(dict.fromkeys([*invalid_lines, APPLY_REFUSED_AS_INVALID_ADVICE]))

    not_passed = [
        validation for validation in outcome.validations if validation.result != SchemaChangeValidationResult.PASSED
    ]
    if not not_passed:
        return None
    advice_lines = []
    if any(validation.error is None for validation in not_passed):
        advice_lines.append(APPLY_REFUSED_BY_VALIDATIONS_ADVICE)
    if any(validation.error is not None for validation in not_passed):
        advice_lines.append(APPLY_REFUSED_BY_VALIDATION_ERRORS_ADVICE)
    validation_lines = [validation.describe(operations=staged.operations) for validation in not_passed]
    return "\n".join(dict.fromkeys([*validation_lines, *advice_lines]))


def _describe_invalid_operation_reason(*, reason: SchemaChangeInvalidOperationReason) -> str:
    match reason:
        case SchemaChangeInvalidOperationReason.ELEMENT_REMOVED:
            return "the kind, attribute or relationship that it changes is no longer in the schema"
        case SchemaChangeInvalidOperationReason.VALUE_CHANGED:
            return "the property that it changes no longer has the previous value stored in the operation"
        case SchemaChangeInvalidOperationReason.ELEMENT_EXISTS:
            return (
                "the kind, attribute or relationship that it adds, or the name that it renames a kind to, is already "
                "in the schema"
            )
        case _ as unreachable:
            assert_never(unreachable)


@dataclass(frozen=True)
class PlannedStagedUpdate:
    """The update of the schema of a branch that the impact of its staged schema change plans."""

    origin_schema: SchemaBranch
    """The schema of the branch before the apply, which a failed update restores."""

    candidate: SchemaCandidate


@dataclass(frozen=True)
class RefusedStagedUpdate:
    """The impact of the staged schema change refuses its apply."""

    text: str


@dataclass(frozen=True)
class UncalculatedStagedUpdate:
    """The impact of the staged schema change could not be calculated, so no update is planned."""

    error: str


type StagedUpdatePlan = PlannedStagedUpdate | RefusedStagedUpdate | UncalculatedStagedUpdate


class StagedApplyPlanner:
    """Calculates the impact of the schema change staged on a branch again, and plans the update that it allows."""

    def __init__(self, *, impacts: StagedImpactStore, calculator: ImpactCalculator) -> None:
        self.impacts = impacts
        self.calculator = calculator

    async def plan(
        self, *, staged: StagedSchemaChangeState, at: Timestamp, user_id: str, task_id: str
    ) -> StagedUpdatePlan:
        """Replace the impact of the staged schema change by a running one at `at`, calculate it, and plan the update.

        The caller must have started the running application of the apply, which the replacement allows.

        Args:
            task_id: Stored on the impact.

        Returns:
            The planned update; the refusal of an invalid schema change or of a validation that did not pass; or the
            error of a calculation that failed or that stored nothing.

        Raises:
            Exception: What the replacement of the impact or its calculation raised.

        """
        schema_change = staged.schema_change
        impact_id = await self.impacts.replace_staged_impact_for_apply(
            branch=schema_change.branch,
            schema_change_id=schema_change.uuid,
            at=at,
            user_id=user_id,
        )
        if impact_id is None:
            return UncalculatedStagedUpdate(error=SCHEMA_CHANGE_STAGED_APPLY_NOT_CALCULATED_ERROR)
        outcome = await self.calculator.calculate(
            branch_name=schema_change.branch, impact_id=impact_id, task_id=task_id
        )
        if not outcome.is_stored:
            return UncalculatedStagedUpdate(error=SCHEMA_CHANGE_STAGED_APPLY_NOT_CALCULATED_ERROR)

        refusal = build_apply_refusal_text(staged=staged, outcome=outcome)
        if refusal is not None:
            return RefusedStagedUpdate(text=refusal)
        if outcome.error is not None:
            return UncalculatedStagedUpdate(error=outcome.error)
        step = outcome.step
        if step is None or step.candidate is None or step.origin_schema is None:
            return UncalculatedStagedUpdate(error=SCHEMA_CHANGE_STAGED_APPLY_NOT_CALCULATED_ERROR)
        return PlannedStagedUpdate(origin_schema=step.origin_schema, candidate=step.candidate)
