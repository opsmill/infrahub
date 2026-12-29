from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Never, Protocol

from infrahub.core.schema_change.before_merge.models import BeforeMergeValidation
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.impact.impact_builder import ImpactValidationError
from infrahub.core.schema_change.record_errors import MERGE_RECORD_ERRORS
from infrahub.core.schema_change.validation_phrases import ValidationsAdvice
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    MergeConflictsUnresolvedError,
    MergeConstraintsViolatedError,
    MergeRefusedError,
    MergeSchemaChangesRefusedError,
    describe_schema_change,
)
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.merge.conflict_gate import DataConflictGate
    from infrahub.core.merge.operation_branches import OperationBranches
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema_change.before_merge.models import BeforeMergeReading
    from infrahub.core.schema_change.before_merge.protocols import BeforeMergeReadingSource, BeforeMergeValidator
    from infrahub.core.schema_change.merge_application_repository import CreatedMergeApplication
    from infrahub.core.schema_change.protocols import MergeApplicationStore
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome

log = get_logger()

MERGE_REFUSED_BY_VALIDATIONS_ADVICE = ValidationsAdvice(
    failed="Fix the objects that fail these validations, and merge again.",
    could_not_run="Merge again to run the validations that could not run.",
)


def build_refusal_text(
    *,
    steps: Sequence[PlannedStep],
    refusals: Sequence[str],
    validations: Mapping[str, Sequence[ValidationOutcome]],
    validations_advice: ValidationsAdvice,
) -> str:
    """Build the refusal text, one line for each refused step, each other refusal and each validation that did not pass.

    Each line names its schema change, and lines with the same text are listed once. A validation is described by
    what the schema change did, the total of failing objects and the causes, and the last lines give the advice. The
    text holds no value of an object and no error of a validation.

    Args:
        steps: The planned steps in their order; a step is listed when it holds a refusal.
        refusals: The refusals that belong to no step.
        validations: The outcomes of the validations of each schema change, by the ID of the schema change.
        validations_advice: What the user does about a validation that did not pass.

    """
    lines = [f"Schema change {_describe_step(step=step)}: {step.refusal}" for step in steps if step.refusal is not None]
    lines.extend(refusals)
    not_passed = [
        (step, outcome)
        for step in steps
        for outcome in validations.get(step.schema_change.schema_change_id, ())
        if outcome.result != SchemaChangeValidationResult.PASSED
    ]
    lines.extend(
        f"Schema change {_describe_step(step=step)}: {outcome.describe(operations=step.schema_change.operations)}"
        for step, outcome in not_passed
    )
    lines.extend(validations_advice.lines(outcomes=[outcome for _, outcome in not_passed]))
    return "\n".join(dict.fromkeys(lines))


def _describe_step(step: PlannedStep) -> str:
    return describe_schema_change(summary=step.schema_change.summary, version=step.schema_change.version)


@dataclass(frozen=True)
class MergeSchemaGateResult:
    """What the checks of the schema changes of a merge planned and stored before the first write of the merge."""

    plan: MergeSchemaPlan
    application_id: str | None
    """The application of the merge, absent when the plan has no step."""

    step_ids: tuple[str, ...]
    """The ID of each stored step: those applied to the branch first, then those applied to the default branch."""


class GateValidationRecorder(Protocol):
    """Records what the validations of an operation found before its first write."""

    async def record(
        self,
        *,
        reading: BeforeMergeReading,
        validation: BeforeMergeValidation,
        application: CreatedMergeApplication | None,
        user_id: str,
    ) -> bool:
        """Record the validation, and return whether its details are stored.

        Args:
            application: The application of the operation, or none when the plan has no step or the application could
                not be created.

        """
        ...


class DataConstraintsRefusal(Protocol):
    """Builds the refusal of an operation whose data violates a constraint."""

    def __call__(
        self, *, validations: Sequence[ValidationOutcome], has_stored_details: bool
    ) -> MergeRefusedError | MergeConstraintsViolatedError:
        """Return the error to raise.

        Args:
            validations: The outcome of each validation of the data, including those that passed.
            has_stored_details: Whether the details of the validations are stored.

        """
        ...


def refuse_merge_for_data_constraints(
    *,
    validations: Sequence[ValidationOutcome],  # noqa: ARG001
    has_stored_details: bool,
) -> MergeConstraintsViolatedError:
    """Refuse a merge, and name no validation, because the pre-merge result of the branch shows them."""
    return MergeConstraintsViolatedError(result_stored=has_stored_details)


class MergeSchemaGate:
    """Checks the schema changes of both sides of one merge before its first write, and stores the application of the merge."""

    def __init__(
        self,
        reader: BeforeMergeReadingSource,
        step_validator: BeforeMergeValidator,
        validation_recorder: GateValidationRecorder,
        conflict_gate: DataConflictGate,
        records: MergeApplicationStore,
        branches: OperationBranches,
        validations_advice: ValidationsAdvice,
        details_not_saved_advice: str,
        data_constraints_refusal: DataConstraintsRefusal,
    ) -> None:
        self.reader = reader
        self.step_validator = step_validator
        self.validation_recorder = validation_recorder
        self.conflict_gate = conflict_gate
        self.records = records
        self.branches = branches
        self.validations_advice = validations_advice
        self.details_not_saved_advice = details_not_saved_advice
        self.data_constraints_refusal = data_constraints_refusal

    async def check(self, *, merge_at: Timestamp, user_id: str) -> MergeSchemaGateResult:
        """Stop at the first refusal and record it in the application of the merge.

        Schema changes that cannot be given come first, before any step is planned, then a refused step or a change to
        a renamed field or kind, then a data conflict, then a failed step validation, then a violation of a data
        constraint. An accepted merge gets an application only when its plan has steps.

        Raises:
            MergeSchemaChangesRefusedError: When a step, a rename or a step validation refuses the merge.
            MergeRefusedError: When the schema changes of a branch cannot be given, when the diff holds a conflict that
                the entry point of the operation does not accept, or when the data violates a constraint and the
                refusal of the operation names it.
            MergeConflictsUnresolvedError: When a conflict of the diff is not resolved.
            MergeConstraintsViolatedError: When the data changes violate a constraint and no step validation failed.
            ImpactValidationError: When a validation could not run and no step validation had failed.
            ValueError: When an accepted plan has no final schema for the data constraints.

        """
        await self.records.delete_unapplied_merge_applications(
            branch=self.branches.user_branch.name, batch_size=SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
        )
        try:
            reading = await self.reader.read(
                branch=self.branches.user_branch, default_branch=self.branches.default_branch, at=merge_at
            )
        except MergeRefusedError as exc:
            await self._refuse(refusal=exc, steps=(), merge_at=merge_at, user_id=user_id)
        plan = reading.plan.plan
        steps = (*plan.default_on_branch, *plan.branch_on_default)
        if plan.refusals or reading.merge_refusals:
            text = build_refusal_text(
                steps=steps,
                refusals=reading.merge_refusals,
                validations={},
                validations_advice=self.validations_advice,
            )
            await self._refuse(
                refusal=MergeSchemaChangesRefusedError(text), steps=steps, merge_at=merge_at, user_id=user_id
            )

        try:
            await self.conflict_gate.check(branch=self.branches.user_branch)
        except (MergeRefusedError, MergeConflictsUnresolvedError) as exc:
            await self._refuse(refusal=exc, steps=steps, merge_at=merge_at, user_id=user_id)

        validation = await self._validate(reading=reading, user_id=user_id)
        if validation.refuses_merge:
            await self._refuse_by_validations(
                reading=reading, validation=validation, steps=steps, merge_at=merge_at, user_id=user_id
            )

        application = await self._create_application(steps=steps, merge_at=merge_at, user_id=user_id) if steps else None
        await self.validation_recorder.record(
            reading=reading, validation=validation, application=application, user_id=user_id
        )
        return MergeSchemaGateResult(
            plan=reading.plan,
            application_id=application.application_id if application else None,
            step_ids=application.step_ids if application else (),
        )

    async def _validate(self, *, reading: BeforeMergeReading, user_id: str) -> BeforeMergeValidation:
        """Validate the steps, then the data.

        Returns:
            The outcomes, with no constraint result when the data validation raised after a step failed.

        Raises:
            ImpactValidationError: When a validation could not run and no step validation had failed.
            ValueError: When the plan has no final schema for the data constraints.

        """
        checked = await self.step_validator.validate_steps(reading=reading, user_id=user_id)
        try:
            constraints = await self.step_validator.validate_data(reading=reading)
        except ImpactValidationError:
            validation = BeforeMergeValidation(steps=checked, constraint_result=None)
            if not validation.has_failed_step:
                raise
            log.exception("merge.schema_gate.data_validation_failed", **self._branch_names())
            return validation
        if constraints is None:
            raise ValueError("The plan of a merge that its checks accepted holds no schema for the default branch")
        return BeforeMergeValidation(steps=checked, constraint_result=constraints)

    async def _refuse_by_validations(
        self,
        *,
        reading: BeforeMergeReading,
        validation: BeforeMergeValidation,
        steps: Sequence[PlannedStep],
        merge_at: Timestamp,
        user_id: str,
    ) -> Never:
        """Record the validation once the application exists, then raise the refusal, which says whether its details are stored."""
        application = await self._create_refused_application(steps=steps, merge_at=merge_at, user_id=user_id)
        has_stored_details = validation.constraint_result is not None and await self.validation_recorder.record(
            reading=reading, validation=validation, application=application, user_id=user_id
        )
        refusal = self._validation_refusal(steps=steps, validation=validation, has_stored_details=has_stored_details)
        await self._raise_refusal(refusal=refusal, application=application, user_id=user_id)

    def _validation_refusal(
        self, *, steps: Sequence[PlannedStep], validation: BeforeMergeValidation, has_stored_details: bool
    ) -> MergeRefusedError | MergeConstraintsViolatedError:
        if not validation.has_failed_step:
            return self.data_constraints_refusal(
                validations=validation.data_validations, has_stored_details=has_stored_details
            )
        text = build_refusal_text(
            steps=steps,
            refusals=(),
            validations=validation.validations_by_schema_change,
            validations_advice=self.validations_advice,
        )
        if not has_stored_details:
            text = f"{text}\n{self.details_not_saved_advice}"
        return MergeSchemaChangesRefusedError(text)

    async def _refuse(
        self,
        *,
        refusal: MergeRefusedError | MergeConflictsUnresolvedError,
        steps: Sequence[PlannedStep],
        merge_at: Timestamp,
        user_id: str,
    ) -> Never:
        application = await self._create_refused_application(steps=steps, merge_at=merge_at, user_id=user_id)
        await self._raise_refusal(refusal=refusal, application=application, user_id=user_id)

    async def _create_application(
        self, *, steps: Sequence[PlannedStep], merge_at: Timestamp, user_id: str
    ) -> CreatedMergeApplication:
        return await self.records.create_merge_application(
            target_branch=self.branches.target.name,
            source_branch=self.branches.source.name,
            branched_from=Timestamp(self.branches.user_branch.get_branched_from()),
            at=merge_at,
            steps=steps,
            user_id=user_id,
        )

    async def _create_refused_application(
        self, *, steps: Sequence[PlannedStep], merge_at: Timestamp, user_id: str
    ) -> CreatedMergeApplication | None:
        """Create the application of a merge that is being refused, or return none after logging why it could not be created."""
        # The user can only act on the refusal, so a failure to store the record of it must not replace it.
        try:
            return await self._create_application(steps=steps, merge_at=merge_at, user_id=user_id)
        except MERGE_RECORD_ERRORS:
            log.exception("merge.schema_gate.refused_application_not_created", **self._branch_names())
            return None

    async def _raise_refusal(
        self,
        *,
        refusal: MergeRefusedError | MergeConflictsUnresolvedError | MergeConstraintsViolatedError,
        application: CreatedMergeApplication | None,
        user_id: str,
    ) -> Never:
        """Close the application, when there is one, with the text of the refusal, then raise the refusal."""
        if application is None:
            raise refusal
        try:
            await self.records.close_merge_application(
                application_id=application.application_id,
                status=SchemaChangeApplicationStatus.REFUSED,
                error=refusal.message,
                user_id=user_id,
            )
        except MERGE_RECORD_ERRORS:
            log.exception(
                "merge.schema_gate.refused_application_not_closed",
                application_id=application.application_id,
                **self._branch_names(),
            )
        raise refusal

    def _branch_names(self) -> dict[str, str]:
        return {"source_branch": self.branches.source.name, "destination_branch": self.branches.target.name}
