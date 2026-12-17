from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.schema_change.before_merge.models import BeforeMergeResult
from infrahub.core.schema_change.before_merge.step_validator import BeforeMergeCheckerError
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.record_errors import RECORD_WRITE_ERRORS
from infrahub.exceptions import MergeSchemaChangesRefusedError, describe_schema_change
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.merge.conflict_gate import DataConflictGate
    from infrahub.core.merge.constraints import MergeConstraintValidationResult
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema_change.before_merge.protocols import (
        BeforeMergeCounter,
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
    constraint_result: MergeConstraintValidationResult
    result_stored: bool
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
        self.migration_counter = migration_counter
        self.record_builder = record_builder
        self.result_store = result_store
        self.conflict_gate = conflict_gate
        self.records = records
        self.source_branch = source_branch
        self.destination_branch = destination_branch

    async def check(self, *, merge_at: Timestamp, user_id: str) -> MergeSchemaGateResult:
        """Calculate and store the result under the diff lock before deciding which refusal to raise.

        A refused step takes precedence over changes to renamed fields or kinds, then data conflicts,
        then failed step validations. Only a plan with steps gets a merge application.

        Raises:
            MergeSchemaChangesRefusedError: When a step, a rename or a validation refuses the merge.
            ValueError: When an accepted plan has no final schema for the data constraints.

        """
        await self.records.delete_unapplied_merge_applications(
            source_branch=self.source_branch.name, batch_size=SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
        )
        reading = await self.reader.read(source_branch=self.source_branch, destination_branch=self.destination_branch)
        try:
            validation = await self.step_validator.validate(reading=reading, user_id=user_id)
        except BeforeMergeCheckerError as exc:
            # A checker that returned an error still supplies the outcomes for the merge refusal.
            validation = exc.validation
        counts = await self.migration_counter.count(reading=reading, validation=validation)
        result = BeforeMergeResult(reading=reading, validation=validation, counts=counts)
        records = self.record_builder.build(result=result, user_id=user_id)
        try:
            await self.result_store.store_done(branch=self.source_branch.name, records=records)
        except (*RECORD_WRITE_ERRORS, ValueError):
            log.exception("merge.schema_gate.result_not_stored", **self._branch_names())
            result_stored = False
        else:
            result_stored = True

        plan = reading.plan
        steps = (*plan.plan.default_on_branch, *plan.plan.branch_on_default)
        if plan.plan.refusals:
            await self._refuse(steps=steps, refusals=[], validations={}, merge_at=merge_at, user_id=user_id)
        if reading.merge_refusals:
            await self._refuse(
                steps=steps, refusals=reading.merge_refusals, validations={}, merge_at=merge_at, user_id=user_id
            )

        await self.conflict_gate.check(source_branch=self.source_branch)
        if any(item.status is SchemaChangeStepStatus.WOULD_FAIL for item in validation.steps):
            await self._refuse(
                steps=steps,
                refusals=[],
                validations=validation.validations_by_schema_change,
                merge_at=merge_at,
                user_id=user_id,
            )

        if validation.constraint_result is None:
            raise ValueError("The plan of a merge that its checks accepted holds no schema for the default branch")
        application = await self._create_application(steps=steps, merge_at=merge_at, user_id=user_id) if steps else None
        return MergeSchemaGateResult(
            plan=plan,
            constraint_result=validation.constraint_result,
            result_stored=result_stored,
            application_id=application.application_id if application else None,
            step_ids=application.step_ids if application else (),
        )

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
        steps: Sequence[PlannedStep],
        refusals: Sequence[str],
        validations: Mapping[str, Sequence[ValidationOutcome]],
        merge_at: Timestamp,
        user_id: str,
    ) -> None:
        """Store the application of the merge as refused, then raise the refusal.

        Raises:
            MergeSchemaChangesRefusedError: Always, with the text that the application stores as its error; a
                database error while storing the application is logged and does not replace it.

        """
        refusal = MergeSchemaChangesRefusedError(
            build_refusal_text(steps=steps, refusals=refusals, validations=validations)
        )
        # The user can only act on the refusal, so a failure to store the record of it must not replace it.
        try:
            application = await self._create_application(steps=steps, merge_at=merge_at, user_id=user_id)
        except RECORD_WRITE_ERRORS:
            log.exception("merge.schema_gate.refused_application_not_created", **self._branch_names())
            raise refusal from None
        try:
            await self.records.close_merge_application(
                application_id=application.application_id,
                status=SchemaChangeApplicationStatus.REFUSED,
                error=refusal.message,
                user_id=user_id,
            )
        except RECORD_WRITE_ERRORS:
            log.exception(
                "merge.schema_gate.refused_application_not_closed",
                application_id=application.application_id,
                **self._branch_names(),
            )
        raise refusal

    def _branch_names(self) -> dict[str, str]:
        return {"source_branch": self.source_branch.name, "destination_branch": self.destination_branch.name}
