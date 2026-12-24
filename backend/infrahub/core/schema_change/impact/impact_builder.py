from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STEP_VALIDATION_CONCURRENCY
from infrahub.core.schema_change.enums import (
    SchemaChangeMigrationCountUnknownReason,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.impact.migration_dependency import MigrationCountHistory

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.migrations.query.selection import MigrationKindCount
    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.schema_change.impact.migration_dependency import MigrationCountDependencyDetector
    from infrahub.core.schema_change.protocols import MigrationCounter, StepValidator
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.timestamp import Timestamp


@dataclass(frozen=True)
class PlannedMigration:
    """One migration that a step would run, with what it would change on each kind."""

    migration: SchemaUpdateMigrationInfo
    """The migration of the candidate of the step, whose causes name stored positions."""

    kind_counts: tuple[MigrationKindCount, ...] | None
    """One entry for each kind that has a node the migration would change; none when the migration is not counted."""

    kind_counts_unknown_reason: SchemaChangeMigrationCountUnknownReason | None = None
    """Why the migration is not counted: it selects nodes by what a migration that runs before it writes."""

    def __post_init__(self) -> None:
        """Refuse counts together with a reason why the migration is not counted, and neither of them.

        Raises:
            ValueError: When the migration holds both counts and a reason, or neither.

        """
        if self.kind_counts is not None and self.kind_counts_unknown_reason is not None:
            raise ValueError(
                f"The planned migration {self.migration.migration_name} holds both counts by kind and a reason why it "
                "was not counted"
            )
        if self.kind_counts is None and self.kind_counts_unknown_reason is None:
            raise ValueError(
                f"The planned migration {self.migration.migration_name} holds neither counts by kind nor a reason why "
                "it was not counted"
            )


@dataclass(frozen=True)
class BuiltImpactStep:
    """What one planned step would run on a branch, and whether its validations pass."""

    step: PlannedStep
    status: SchemaChangeStepStatus
    """`passes` when every validation passed, and `would_fail` otherwise."""

    migrations: tuple[PlannedMigration, ...]
    """The migrations of the candidate of the step, in their order."""

    validations: tuple[ValidationOutcome, ...]


@dataclass(frozen=True)
class BuiltImpact:
    """An impact that is calculated and not stored yet."""

    steps: tuple[BuiltImpactStep, ...]


@dataclass(frozen=True)
class ImpactCalculationFacts:
    """What a calculation read from its branch, which tells later whether the impact is out of date."""

    calculated_at: Timestamp
    """The time at which the calculation read the branch and its schema."""

    branched_from: Timestamp
    """The `branched_from` of the branch at `calculated_at`."""

    schema_hash: str
    """The hash of the schema of the branch at `calculated_at`."""


class ImpactValidationError(Exception):
    """The validations of a planned step could not run."""


def _step_schemas(step: PlannedStep) -> tuple[SchemaBranch, SchemaCandidate]:
    if step.candidate is None or step.origin_schema is None:
        raise ValueError(
            f"The step of the schema change {step.schema_change.schema_change_id} has no candidate to build an impact from"
        )
    return step.origin_schema, step.candidate


@dataclass(frozen=True)
class PlannedStepValidation:
    """The outcomes of one planned step in constraint order."""

    validations: tuple[ValidationOutcome, ...]

    @property
    def status(self) -> SchemaChangeStepStatus:
        if all(outcome.result is SchemaChangeValidationResult.PASSED for outcome in self.validations):
            return SchemaChangeStepStatus.PASSES
        return SchemaChangeStepStatus.WOULD_FAIL


class PlannedStepValidator:
    """Validate the constraints of each planned step against the requested branch view."""

    def __init__(self, validation_runner: StepValidator) -> None:
        self.validation_runner = validation_runner

    async def validate(
        self, *, steps: Sequence[PlannedStep], branch: Branch, is_isolated: bool
    ) -> tuple[PlannedStepValidation, ...]:
        """Check candidates before starting any work and return outcomes in step order.

        Raises:
            ValueError: When a step has no candidate.
            ImpactValidationError: When the isolated validation fails.

        """
        candidates = [_step_schemas(step)[1] for step in steps]

        async def run(step: PlannedStep, candidate: SchemaCandidate) -> PlannedStepValidation:
            outcomes = await self.validation_runner.run(
                branch=branch,
                schema=candidate.schema,
                validation=candidate.validation,
                skip=step.replaced_constraints,
                is_isolated=is_isolated,
            )
            return PlannedStepValidation(validations=tuple(outcomes))

        pairs = zip(steps, candidates, strict=True)
        if is_isolated:
            results = []
            for step, candidate in pairs:
                try:
                    results.append(await run(step, candidate))
                # Workflow and database failures have no narrower common exception.
                except Exception as exc:
                    raise ImpactValidationError(
                        f"The validations of the schema change {step.schema_change.schema_change_id} could not run"
                    ) from exc
            return tuple(results)

        semaphore = asyncio.Semaphore(SCHEMA_CHANGE_STEP_VALIDATION_CONCURRENCY)
        failed = False

        async def validate_one(step: PlannedStep, candidate: SchemaCandidate) -> PlannedStepValidation:
            nonlocal failed
            async with semaphore:
                # A waiter can acquire the permit before the task group cancels its siblings.
                if failed:
                    return PlannedStepValidation(validations=())
                try:
                    return await run(step, candidate)
                except Exception:
                    failed = True
                    raise

        try:
            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(validate_one(step, candidate)) for step, candidate in pairs]
        except ExceptionGroup as errors:
            raise errors.exceptions[0] from errors
        return tuple(task.result() for task in tasks)


class PlannedStepMigrationCounter:
    """Count the migrations of each step whose selections are known before the step runs."""

    def __init__(
        self, migration_counter: MigrationCounter, dependency_detector: MigrationCountDependencyDetector
    ) -> None:
        self.migration_counter = migration_counter
        self.dependency_detector = dependency_detector

    async def count(
        self,
        *,
        steps: Sequence[PlannedStep],
        branch: Branch,
        at: Timestamp,
        scopes: Sequence[Sequence[frozenset[str] | None]] | None,
    ) -> tuple[tuple[PlannedMigration, ...], ...]:
        """Count in step and migration order, over all nodes when no scopes are supplied."""
        per_step = scopes if scopes is not None else [None] * len(steps)
        history = MigrationCountHistory()
        results = [
            await self._count_step(step=step, branch=branch, at=at, scopes=step_scopes, history=history)
            for step, step_scopes in zip(steps, per_step, strict=True)
        ]
        return tuple(results)

    async def _count_step(
        self,
        *,
        step: PlannedStep,
        branch: Branch,
        at: Timestamp,
        scopes: Sequence[frozenset[str] | None] | None,
        history: MigrationCountHistory,
    ) -> tuple[PlannedMigration, ...]:
        previous_schema, candidate = _step_schemas(step)
        migrations = candidate.validation.migrations
        if scopes is not None and len(scopes) != len(migrations):
            raise ValueError("A scoped step needs one scope for each migration")
        unknown_reasons = self.dependency_detector.detect(
            migrations=migrations, previous_schema=previous_schema, new_schema=candidate.schema, history=history
        )
        counted_positions = [position for position, reason in enumerate(unknown_reasons) if reason is None]
        kind_counts = await self.migration_counter.count(
            branch=branch,
            previous_schema=previous_schema,
            new_schema=candidate.schema,
            migrations=[migrations[position] for position in counted_positions],
            at=at,
            scopes=[scopes[position] for position in counted_positions] if scopes is not None else None,
        )

        counts_by_position = dict(zip(counted_positions, kind_counts, strict=True))
        return tuple(
            PlannedMigration(
                migration=migration,
                kind_counts=counts_by_position.get(position),
                kind_counts_unknown_reason=unknown_reasons[position],
            )
            for position, migration in enumerate(migrations)
        )
