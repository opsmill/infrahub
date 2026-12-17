from __future__ import annotations

from dataclasses import replace
from itertools import chain
from typing import TYPE_CHECKING

from infrahub.core.schema_change.before_merge.models import BeforeMergeStepValidation, BeforeMergeValidation
from infrahub.core.schema_change.enums import (
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.impact.impact_builder import ImpactValidationError, PlannedStepValidation
from infrahub.core.schema_change.version_resolver import FIRST_SCHEMA_CHANGE_VERSION

if TYPE_CHECKING:
    from infrahub.core.merge.before_merge_check import BeforeMergeCheck
    from infrahub.core.merge.constraints import MergeConstraintValidationResult
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.before_merge.models import BeforeMergeReading
    from infrahub.core.schema_change.before_merge.protocols import DataConstraintValidator
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome


class BeforeMergeCheckerError(ImpactValidationError):
    """A checker returned an error among the outcomes that determine the merge refusal."""

    def __init__(self, *, constraint_name: str, validation: BeforeMergeValidation) -> None:
        super().__init__(f"The validation of {constraint_name} could not run")
        self.validation = validation


class BeforeMergeStepValidator:
    """Validate the steps with candidates and check the data diff against the final schema."""

    def __init__(self, *, before_merge_check: BeforeMergeCheck, constraint_validator: DataConstraintValidator) -> None:
        self.before_merge_check = before_merge_check
        self.constraint_validator = constraint_validator

    async def validate(self, *, reading: BeforeMergeReading, user_id: str) -> BeforeMergeValidation:
        """Validate all available steps and data constraints.

        Raises:
            BeforeMergeCheckerError: When a checker reports an error in the completed outcomes.
            ImpactValidationError: When the validation call itself fails.

        """
        steps = await self._validate_steps(reading=reading, user_id=user_id)
        schema = reading.plan.plan.final_schema
        result = None
        if schema is not None:
            result = await self._validate_data(reading=reading, schema=schema)
        validation = BeforeMergeValidation(
            steps=steps, data_validations=result.validations if result is not None else (), constraint_result=result
        )
        step_outcomes = chain.from_iterable(step.validations for step in steps)
        for outcome in chain(step_outcomes, validation.data_validations):
            if outcome.result is SchemaChangeValidationResult.ERROR:
                raise BeforeMergeCheckerError(constraint_name=outcome.constraint_name, validation=validation)
        return validation

    async def _validate_data(
        self, *, reading: BeforeMergeReading, schema: SchemaBranch
    ) -> MergeConstraintValidationResult:
        try:
            return await self.constraint_validator.validate(
                constraints=reading.constraints, conflicted_fields=reading.conflicted_fields, schema=schema
            )
        # Workflow and database failures have no common narrower exception.
        except Exception as exc:
            raise ImpactValidationError("The validations of the data changes could not run") from exc

    async def _validate_steps(
        self, *, reading: BeforeMergeReading, user_id: str
    ) -> tuple[BeforeMergeStepValidation, ...]:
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
