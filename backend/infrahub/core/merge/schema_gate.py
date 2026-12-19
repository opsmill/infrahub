from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Never

from infrahub.core.schema_change.before_merge.models import BeforeMergeResult, BeforeMergeValidation
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.impact.impact_builder import ImpactValidationError
from infrahub.core.schema_change.record_errors import MERGE_RECORD_ERRORS, BeforeMergeSourceMissingError
from infrahub.exceptions import (
    MERGE_DETAILS_NOT_SAVED_ADVICE,
    MergeConflictsUnresolvedError,
    MergeConstraintsViolatedError,
    MergeRefusedError,
    MergeSchemaChangesRefusedError,
    describe_schema_change,
)
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.merge.conflict_gate import DataConflictGate
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema_change.before_merge.models import BeforeMergeReading
    from infrahub.core.schema_change.before_merge.protocols import (
        BeforeMergeCounter,
        BeforeMergeNodeIdSource,
        BeforeMergeReadingSource,
        BeforeMergeRecordSource,
        BeforeMergeResultStore,
        BeforeMergeValidator,
    )
    from infrahub.core.schema_change.merge_application_repository import CreatedMergeApplication
    from infrahub.core.schema_change.protocols import MergeApplicationStore
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.timestamp import Timestamp

log = get_logger()

MERGE_REFUSED_BY_VALIDATIONS_ADVICE = "Fix the objects that fail these validations, and merge again."


def build_refusal_text(
    *,
    steps: Sequence[PlannedStep],
    refusals: Sequence[str],
    validations: Mapping[str, Sequence[ValidationOutcome]],
) -> str:
    """Build the refusal text, one line for each refused step, each other refusal and each validation that did not pass.

    Each line names its schema change, and lines with the same text are listed once. A validation is described by
    what the schema change did, the total of failing objects and the causes, and a last line tells the user to fix
    the objects. The text holds no value of an object and no error of a validation.

    Args:
        steps: The planned steps in their order; a step is listed when it holds a refusal.
        refusals: The refusals that belong to no step.
        validations: The outcomes of the validations of each schema change, by the ID of the schema change.

    """
    lines = [f"Schema change {_describe_step(step=step)}: {step.refusal}" for step in steps if step.refusal is not None]
    lines.extend(refusals)
    validation_lines = [
        f"Schema change {_describe_step(step=step)}: {outcome.describe(operations=step.schema_change.operations)}"
        for step in steps
        for outcome in validations.get(step.schema_change.schema_change_id, ())
        if outcome.result != SchemaChangeValidationResult.PASSED
    ]
    if validation_lines:
        lines.extend([*validation_lines, MERGE_REFUSED_BY_VALIDATIONS_ADVICE])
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


class MergeSchemaGate:
    """Checks the schema changes of both sides of one merge before its first write, and stores the application of the merge."""

    def __init__(
        self,
        reader: BeforeMergeReadingSource,
        step_validator: BeforeMergeValidator,
        node_id_reader: BeforeMergeNodeIdSource,
        migration_counter: BeforeMergeCounter,
        record_builder: BeforeMergeRecordSource,
        result_store: BeforeMergeResultStore,
        conflict_gate: DataConflictGate,
        records: MergeApplicationStore,
        source_branch: Branch,
        destination_branch: Branch,
    ) -> None:
        self.reader = reader
        self.step_validator = step_validator
        self.node_id_reader = node_id_reader
        self.migration_counter = migration_counter
        self.record_builder = record_builder
        self.result_store = result_store
        self.conflict_gate = conflict_gate
        self.records = records
        self.source_branch = source_branch
        self.destination_branch = destination_branch

    async def check(self, *, merge_at: Timestamp, user_id: str) -> MergeSchemaGateResult:
        """Stop at the first refusal and record it in the application of the merge.

        A refused step or a change to a renamed field or kind comes first, then a data conflict, then a failed step
        validation, then a violation of a data constraint. An accepted merge gets an application only when its plan
        has steps.

        Raises:
            MergeSchemaChangesRefusedError: When a step, a rename or a step validation refuses the merge.
            MergeRefusedError: When the diff holds a conflict that the entry point of the merge does not accept.
            MergeConflictsUnresolvedError: When a conflict of the diff is not resolved.
            MergeConstraintsViolatedError: When the data changes violate a constraint and no step validation failed.
            ImpactValidationError: When a validation could not run and no step validation had failed.
            ValueError: When an accepted plan has no final schema for the data constraints.

        """
        await self.records.delete_unapplied_merge_applications(
            source_branch=self.source_branch.name, batch_size=SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
        )
        reading = await self.reader.read(source_branch=self.source_branch, destination_branch=self.destination_branch)
        plan = reading.plan.plan
        steps = (*plan.default_on_branch, *plan.branch_on_default)
        if plan.refusals or reading.merge_refusals:
            text = build_refusal_text(steps=steps, refusals=reading.merge_refusals, validations={})
            await self._refuse(
                refusal=MergeSchemaChangesRefusedError(text), steps=steps, merge_at=merge_at, user_id=user_id
            )

        try:
            await self.conflict_gate.check(source_branch=self.source_branch)
        except (MergeRefusedError, MergeConflictsUnresolvedError) as exc:
            await self._refuse(refusal=exc, steps=steps, merge_at=merge_at, user_id=user_id)

        refusal = await self._validation_refusal(reading=reading, steps=steps, user_id=user_id)
        if refusal is not None:
            await self._refuse(refusal=refusal, steps=steps, merge_at=merge_at, user_id=user_id)

        application = await self._create_application(steps=steps, merge_at=merge_at, user_id=user_id) if steps else None
        return MergeSchemaGateResult(
            plan=reading.plan,
            application_id=application.application_id if application else None,
            step_ids=application.step_ids if application else (),
        )

    async def _validation_refusal(
        self, *, reading: BeforeMergeReading, steps: Sequence[PlannedStep], user_id: str
    ) -> MergeSchemaChangesRefusedError | MergeConstraintsViolatedError | None:
        checked = await self.step_validator.validate_steps(reading=reading, user_id=user_id)
        try:
            constraints = await self.step_validator.validate_data(reading=reading)
        except ImpactValidationError:
            validation = BeforeMergeValidation(steps=checked, constraint_result=None)
            if not validation.has_failed_step:
                raise
            log.exception("merge.schema_gate.data_validation_failed", **self._branch_names())
            stored = False
        else:
            if constraints is None:
                raise ValueError("The plan of a merge that its checks accepted holds no schema for the default branch")
            validation = BeforeMergeValidation(steps=checked, constraint_result=constraints)
            if not validation.refuses_merge:
                return None
            stored = await self._store_result(reading=reading, validation=validation, user_id=user_id)
            if not validation.has_failed_step:
                return MergeConstraintsViolatedError(
                    violations=constraints.violations,
                    schema_conflicts=constraints.schema_conflicts,
                    result_stored=stored,
                )

        text = build_refusal_text(steps=steps, refusals=(), validations=validation.validations_by_schema_change)
        if not stored:
            text = f"{text}\n{MERGE_DETAILS_NOT_SAVED_ADVICE}"
        return MergeSchemaChangesRefusedError(text)

    async def _store_result(
        self, *, reading: BeforeMergeReading, validation: BeforeMergeValidation, user_id: str
    ) -> bool:
        try:
            node_ids = await self.node_id_reader.read(reading=reading)
            counts = await self.migration_counter.count(reading=reading, validation=validation, node_ids=node_ids)
            result = BeforeMergeResult(reading=reading, validation=validation, counts=counts)
            records = self.record_builder.build(result=result, user_id=user_id)
            await self.result_store.store_done(branch=self.source_branch.name, records=records)
        except* (*MERGE_RECORD_ERRORS, BeforeMergeSourceMissingError):
            log.exception("merge.schema_gate.result_not_stored", **self._branch_names())
        else:
            return True
        return False

    async def _create_application(
        self, *, steps: Sequence[PlannedStep], merge_at: Timestamp, user_id: str
    ) -> CreatedMergeApplication:
        return await self.records.create_merge_application(
            branch=self.destination_branch.name,
            source_branch=self.source_branch.name,
            at=merge_at,
            steps=steps,
            user_id=user_id,
        )

    async def _refuse(
        self,
        *,
        refusal: MergeRefusedError | MergeConflictsUnresolvedError | MergeConstraintsViolatedError,
        steps: Sequence[PlannedStep],
        merge_at: Timestamp,
        user_id: str,
    ) -> Never:
        # The user can only act on the refusal, so a failure to store the record of it must not replace it.
        try:
            application = await self._create_application(steps=steps, merge_at=merge_at, user_id=user_id)
        except MERGE_RECORD_ERRORS:
            log.exception("merge.schema_gate.refused_application_not_created", **self._branch_names())
            raise refusal from None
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
        return {"source_branch": self.source_branch.name, "destination_branch": self.destination_branch.name}
