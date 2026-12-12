from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub.core.migrations.shared import MigrationKindCount
    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo
    from infrahub.core.schema_change.enums import SchemaChangeStepStatus
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.timestamp import Timestamp


@dataclass(frozen=True)
class PlannedMigration:
    """One migration that a step would run, with what it would change on each kind."""

    migration: SchemaUpdateMigrationInfo
    """The migration of the candidate of the step, whose causes name stored positions."""

    kind_counts: tuple[MigrationKindCount, ...]
    """One entry for each kind that has a node the migration would change."""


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
