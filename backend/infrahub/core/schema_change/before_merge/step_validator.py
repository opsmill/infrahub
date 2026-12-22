from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from infrahub.core.schema_change.before_merge.models import BeforeMergeStepValidation
from infrahub.core.schema_change.enums import SchemaChangeStepDirection, SchemaChangeStepStatus
from infrahub.core.schema_change.impact.impact_builder import ImpactValidationError, PlannedStepValidation
from infrahub.core.schema_change.version_resolver import FIRST_SCHEMA_CHANGE_VERSION

if TYPE_CHECKING:
    from infrahub.core.merge.before_merge_check import BeforeMergeCheck
    from infrahub.core.merge.constraints import MergeConstraintValidationResult
    from infrahub.core.schema_change.before_merge.models import BeforeMergeReading
    from infrahub.core.schema_change.before_merge.protocols import DataConstraintValidator
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome


class BeforeMergeStepValidator:
    """Validate the steps with candidates and check the data diff against the final schema."""

    def __init__(self, *, before_merge_check: BeforeMergeCheck, constraint_validator: DataConstraintValidator) -> None:
        self.before_merge_check = before_merge_check
        self.constraint_validator = constraint_validator

    async def validate_data(self, *, reading: BeforeMergeReading) -> MergeConstraintValidationResult | None:
        """Check the data changes when the plan has a final schema.

        Raises:
            ImpactValidationError: When the validation call itself fails.

        """
        schema = reading.plan.plan.final_schema
        if schema is None:
            return None
        try:
            return await self.constraint_validator.validate(
                constraints=reading.constraints, conflicted_fields=reading.conflicted_fields, schema=schema
            )
        # Workflow and database failures have no common narrower exception.
        except Exception as exc:
            raise ImpactValidationError("The validations of the data changes could not run") from exc

    async def validate_steps(
        self, *, reading: BeforeMergeReading, user_id: str
    ) -> tuple[BeforeMergeStepValidation, ...]:
        """Report each step in merge order, including any checker errors.

        Raises:
            ImpactValidationError: When the validation call itself fails.

        """
        plan = reading.plan.plan
        candidates = tuple(step for step in plan.branch_on_default if step.candidate is not None and step.operations)
        outcomes: dict[str, list[ValidationOutcome]] = {}
        if candidates:
            checked_plan = replace(reading.plan, plan=replace(plan, branch_on_default=candidates))
            try:
                outcomes = await self.before_merge_check.outcomes(
                    branch=reading.source_branch,
                    default_branch=reading.destination_branch,
                    plan=checked_plan,
                    user_id=user_id,
                )
            # Workflow and database failures have no common narrower exception.
            except Exception as exc:
                raise ImpactValidationError("The validations of the schema changes could not run") from exc

        version = reading.facts.default_branch_version
        next_version = FIRST_SCHEMA_CHANGE_VERSION if version is None else version + 1
        steps = []
        for step in (*plan.default_on_branch, *plan.branch_on_default):
            target_version = None
            validations: tuple[ValidationOutcome, ...] = ()
            if not step.checked:
                status = SchemaChangeStepStatus.NOT_CHECKED
            elif step.refusal is not None:
                status = SchemaChangeStepStatus.CONFLICT
            elif not step.operations:
                status = SchemaChangeStepStatus.SKIPPED
            elif step.direction is SchemaChangeStepDirection.DEFAULT_ON_BRANCH:
                status = SchemaChangeStepStatus.PASSES
            else:
                validations = tuple(outcomes.get(step.schema_change.schema_change_id, ()))
                status = PlannedStepValidation(validations=validations).status
                target_version = next_version
                next_version += 1
            steps.append(
                BeforeMergeStepValidation(
                    step=step, status=status, validations=validations, target_version=target_version
                )
            )
        return tuple(steps)
