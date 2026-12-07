from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Protocol, override

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STEP_VALIDATION_CONCURRENCY

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner, ValidationOutcome


class BeforeMergeCheck(Protocol):
    """Gives what the validations of each schema change of a branch find on the data that a merge would write."""

    async def outcomes(
        self, *, branch: Branch, default_branch: Branch, plan: MergeSchemaPlan, user_id: str
    ) -> dict[str, list[ValidationOutcome]]:
        """Return the outcomes of the validations of each schema change of the branch, by the ID of the schema change."""
        ...


class UnstoredBeforeMergeCheck(BeforeMergeCheck):
    """Validates each step that applies a schema change of a branch to the default branch, and stores nothing."""

    def __init__(self, validation_runner: StepValidationRunner) -> None:
        self.validation_runner = validation_runner

    @override
    async def outcomes(
        self, *, branch: Branch, default_branch: Branch, plan: MergeSchemaPlan, user_id: str
    ) -> dict[str, list[ValidationOutcome]]:
        """Return the outcomes of each step that applies a schema change of the branch, in the order of the steps.

        Each step is validated on every node that the branch reads, against the schema that the step gives, without
        the constraints that a later step replaces. A step with no constraint to validate gives no outcome.

        Raises:
            ValueError: When a step holds no candidate, as a refused step does, before any validation runs.

        """
        candidates = [self._candidate(step=step) for step in plan.plan.branch_on_default]
        semaphore = asyncio.Semaphore(SCHEMA_CHANGE_STEP_VALIDATION_CONCURRENCY)

        async def validate(step: PlannedStep, candidate: SchemaCandidate) -> list[ValidationOutcome]:
            async with semaphore:
                return await self.validation_runner.run(
                    branch=branch,
                    schema=candidate.schema,
                    validation=candidate.validation,
                    skip=step.replaced_constraints,
                    is_isolated=False,
                )

        steps = plan.plan.branch_on_default
        outcomes = await asyncio.gather(
            *(validate(step=step, candidate=candidate) for step, candidate in zip(steps, candidates, strict=True))
        )
        return {
            step.schema_change.schema_change_id: step_outcomes
            for step, step_outcomes in zip(steps, outcomes, strict=True)
        }

    def _candidate(self, *, step: PlannedStep) -> SchemaCandidate:
        if step.candidate is None:
            schema_change = step.schema_change
            raise ValueError(
                "The plan holds a step with no candidate to validate, for the schema change "
                f"{schema_change.summary} (version {schema_change.version})"
            )
        return step.candidate
