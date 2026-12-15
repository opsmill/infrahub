from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeValidationResult
from infrahub.core.schema_change.record_errors import RECORD_WRITE_ERRORS
from infrahub.exceptions import MergeSchemaChangesRefusedError, describe_schema_change
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.merge.before_merge_check import BeforeMergeCheck
    from infrahub.core.merge.conflict_gate import DataConflictGate
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema_change.merge_application_repository import CreatedMergeApplication
    from infrahub.core.schema_change.protocols import MergeApplicationStore, MergeSchemaPlanSource
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.renamed_field_detector import RenamedFieldChangeDetector
    from infrahub.core.schema_change.replay.renamed_kind_node_detector import RenamedKindNodeChangeDetector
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
    """The application of the merge; `None` when the plan has no step, so nothing is stored."""

    step_ids: tuple[str, ...]
    """The ID of each stored step: those applied to the branch first, then those applied to the default branch."""


class MergeSchemaGate:
    """Checks the schema changes of both sides of one merge before its first write, and stores the application of the merge."""

    def __init__(
        self,
        plan_builder: MergeSchemaPlanSource,
        renamed_field_detector: RenamedFieldChangeDetector,
        renamed_kind_detector: RenamedKindNodeChangeDetector,
        conflict_gate: DataConflictGate,
        before_merge_check: BeforeMergeCheck,
        records: MergeApplicationStore,
        source_branch: Branch,
        destination_branch: Branch,
    ) -> None:
        self.plan_builder = plan_builder
        self.renamed_field_detector = renamed_field_detector
        self.renamed_kind_detector = renamed_kind_detector
        self.conflict_gate = conflict_gate
        self.before_merge_check = before_merge_check
        self.records = records
        self.source_branch = source_branch
        self.destination_branch = destination_branch

    async def check(self, *, merge_at: Timestamp, user_id: str) -> MergeSchemaGateResult:
        """Refuse the merge for its schema changes or its data conflicts, or store its application and return its plan.

        The checks run in this order: the plan of the steps, a value changed on a field that the other side renamed
        together with a node changed whose kind the other side renamed, the data conflicts, then the validations of
        each schema change of the branch. The application of the previous
        merge of the branch is deleted first, unless it is applied. A plan with no step stores nothing.

        Args:
            merge_at: The timestamp of the merge, which the application takes.

        Raises:
            MergeSchemaChangesRefusedError: When a step is refused, a value changed on a renamed field, a node of a
                renamed kind changed, or a validation did not pass; the application is stored as refused with the text of the error.
            Exception: The refusal of the data conflict gate, as it is; no application is stored.

        """
        await self.records.delete_unapplied_merge_applications(
            source_branch=self.source_branch.name, batch_size=SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
        )
        plan = await self.plan_builder.build(
            source_branch=self.source_branch, destination_branch=self.destination_branch
        )
        steps = (*plan.plan.default_on_branch, *plan.plan.branch_on_default)

        if plan.plan.refusals:
            await self._refuse(steps=steps, refusals=[], validations={}, merge_at=merge_at, user_id=user_id)
        renamed_field_refusals = await self.renamed_field_detector.detect(plan=plan.plan, branch=self.source_branch)
        renamed_kind_refusals = await self.renamed_kind_detector.detect(
            plan=plan.plan, ancestor_schema=plan.ancestor_schema, branch=self.source_branch
        )
        if renamed_field_refusals or renamed_kind_refusals:
            await self._refuse(
                steps=steps,
                refusals=[
                    *(refusal.message for refusal in renamed_field_refusals),
                    *(refusal.message for refusal in renamed_kind_refusals),
                ],
                validations={},
                merge_at=merge_at,
                user_id=user_id,
            )

        await self.conflict_gate.check(source_branch=self.source_branch)
        if not steps:
            return MergeSchemaGateResult(plan=plan, application_id=None, step_ids=())

        outcomes = await self.before_merge_check.outcomes(
            branch=self.source_branch, default_branch=self.destination_branch, plan=plan, user_id=user_id
        )
        if any(
            outcome.result != SchemaChangeValidationResult.PASSED
            for step_outcomes in outcomes.values()
            for outcome in step_outcomes
        ):
            await self._refuse(steps=steps, refusals=[], validations=outcomes, merge_at=merge_at, user_id=user_id)

        application = await self._create_application(steps=steps, merge_at=merge_at, user_id=user_id)
        return MergeSchemaGateResult(
            plan=plan, application_id=application.application_id, step_ids=application.step_ids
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
