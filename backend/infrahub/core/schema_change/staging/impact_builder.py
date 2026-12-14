from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.models import SchemaDiff
from infrahub.core.schema_change.enums import (
    SchemaChangeMigrationCountUnknownReason,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.migrations.shared import MigrationKindCount
    from infrahub.core.models import SchemaUpdateMigrationInfo
    from infrahub.core.schema_change.protocols import MigrationCounter, StepValidator
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.schema_change.staging.migration_dependency import MigrationCountDependencyDetector
    from infrahub.core.timestamp import Timestamp


@dataclass(frozen=True)
class PlannedMigration:
    """One migration that a step would run, with what it would change on each kind."""

    migration: SchemaUpdateMigrationInfo
    """The migration of the candidate of the step, whose causes name stored positions."""

    kind_counts: tuple[MigrationKindCount, ...]
    """One entry for each kind that has a node the migration would change; empty when the migration is not counted."""

    kind_counts_unknown_reason: SchemaChangeMigrationCountUnknownReason | None = None
    """Why the migration is not counted: it selects nodes by what a migration of an earlier phase writes."""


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
    schema_diff: SchemaDiff
    """What the steps change in the schema of the branch."""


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


class ImpactMigrationCountError(Exception):
    """The migrations of a planned step could not be counted."""


class SchemaChangeImpactBuilder:
    """Builds the impact of planned steps on a branch: what each would migrate, and whether its validations pass.

    It reads the nodes of the branch through its validation runner and its migration counter only, and stores nothing.
    """

    def __init__(
        self,
        validation_runner: StepValidator,
        migration_counter: MigrationCounter,
        dependency_detector: MigrationCountDependencyDetector,
    ) -> None:
        self.validation_runner = validation_runner
        self.migration_counter = migration_counter
        self.dependency_detector = dependency_detector

    async def build(
        self, *, steps: Sequence[PlannedStep], branch: Branch, is_isolated: bool, at: Timestamp
    ) -> BuiltImpact:
        """Return the impact of the steps on `branch`, with one built step for each, in their order.

        Args:
            is_isolated: Whether the validations read the default branch as it was when the branch was created or
                last rebased.
            at: The time at which the migrations are counted.

        Raises:
            ValueError: When a step has no candidate.
            ImpactValidationError: When the validations of a step raise; the error they raised is its cause.
            ImpactMigrationCountError: When the count of the migrations of a step raises; the error it raised is
                its cause.

        """
        built_steps: list[BuiltImpactStep] = []
        schema_diff = SchemaDiff()
        for step in steps:
            built_steps.append(await self._build_step(step=step, branch=branch, is_isolated=is_isolated, at=at))
            if step.candidate is not None:
                schema_diff += step.candidate.validation.diff
        return BuiltImpact(steps=tuple(built_steps), schema_diff=schema_diff)

    async def _build_step(self, step: PlannedStep, branch: Branch, is_isolated: bool, at: Timestamp) -> BuiltImpactStep:
        candidate = step.candidate
        if candidate is None or step.origin_schema is None:
            raise ValueError(
                f"The step of the schema change {step.schema_change.schema_change_id} has no candidate to build an impact from"
            )
        schema_change_id = step.schema_change.schema_change_id

        try:
            validations = await self.validation_runner.run(
                branch=branch,
                schema=candidate.schema,
                validation=candidate.validation,
                skip=step.replaced_constraints,
                is_isolated=is_isolated,
            )
        # The validations run in a workflow and read the database, so no narrower type covers what they raise.
        except Exception as exc:
            raise ImpactValidationError(
                f"The validations of the schema change {schema_change_id} could not run"
            ) from exc

        migrations = candidate.validation.migrations
        try:
            unknown_reasons = self.dependency_detector.detect(
                migrations=migrations, previous_schema=step.origin_schema, new_schema=candidate.schema
            )
            counted_positions = [position for position, reason in enumerate(unknown_reasons) if reason is None]
            kind_counts = await self.migration_counter.count(
                branch=branch,
                previous_schema=step.origin_schema,
                new_schema=candidate.schema,
                migrations=[migrations[position] for position in counted_positions],
                at=at,
            )
        # A count builds the queries of a migration and reads the database, so no narrower type covers what it raises.
        except Exception as exc:
            raise ImpactMigrationCountError(
                f"The migrations of the schema change {schema_change_id} could not be counted"
            ) from exc

        counts_by_position = dict(zip(counted_positions, kind_counts, strict=True))
        planned = tuple(
            PlannedMigration(
                migration=migration,
                kind_counts=counts_by_position.get(position, ()),
                kind_counts_unknown_reason=unknown_reasons[position],
            )
            for position, migration in enumerate(migrations)
        )

        has_passed = all(outcome.result is SchemaChangeValidationResult.PASSED for outcome in validations)
        return BuiltImpactStep(
            step=step,
            status=SchemaChangeStepStatus.PASSES if has_passed else SchemaChangeStepStatus.WOULD_FAIL,
            migrations=planned,
            validations=tuple(validations),
        )
