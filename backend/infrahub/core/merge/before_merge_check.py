from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, override

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema_change.impact.impact_builder import PlannedStepValidator
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome


class BeforeMergeCheck(Protocol):
    """Gives what the validations of each schema change of a branch find on the data that a merge would write."""

    async def outcomes(
        self, *, branch: Branch, default_branch: Branch, plan: MergeSchemaPlan, user_id: str
    ) -> dict[str, list[ValidationOutcome]]:
        """Return the outcomes of the validations of each schema change of the branch, by the ID of the schema change."""
        ...


class UnstoredBeforeMergeCheck(BeforeMergeCheck):
    """Validates each step that applies a schema change of a branch to the default branch, and stores nothing."""

    def __init__(self, step_validator: PlannedStepValidator) -> None:
        self.step_validator = step_validator

    @override
    async def outcomes(
        self, *, branch: Branch, default_branch: Branch, plan: MergeSchemaPlan, user_id: str
    ) -> dict[str, list[ValidationOutcome]]:
        """Return the outcomes of each step that applies a schema change of the branch, in the order of the steps.

        Each step is validated on every node that the branch reads, against the schema that the step gives, without
        the constraints that a later step replaces. A step with no constraint to validate gives no outcome.

        Any error that a validation raises is raised as it is, and the validations that have not started do not start.

        Raises:
            ValueError: When a step holds no candidate, as a refused step does, before any validation runs.

        """
        steps = plan.plan.branch_on_default
        results = await self.step_validator.validate(steps=steps, branch=branch, is_isolated=False)
        return {
            step.schema_change.schema_change_id: list(result.validations)
            for step, result in zip(steps, results, strict=True)
        }
