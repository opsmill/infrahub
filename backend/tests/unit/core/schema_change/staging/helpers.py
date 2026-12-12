from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.schema_change.protocols import MigrationCounter, StepValidator

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.migrations.shared import MigrationKindCount
    from infrahub.core.models import SchemaUpdateMigrationInfo, SchemaUpdateValidationResult
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.timestamp import Timestamp


@dataclass(frozen=True)
class StepValidationCall:
    branch: Branch
    schema: SchemaBranch
    validation: SchemaUpdateValidationResult
    skip: frozenset[SchemaPath]
    is_isolated: bool


class RecordingStepValidator(StepValidator):
    """Returns the outcomes it was built with, or raises the error it was built with, and keeps each call."""

    def __init__(self, *, outcomes: Sequence[ValidationOutcome] = (), error: Exception | None = None) -> None:
        self.outcomes = list(outcomes)
        self.error = error
        self.calls: list[StepValidationCall] = []

    async def run(
        self,
        *,
        branch: Branch,
        schema: SchemaBranch,
        validation: SchemaUpdateValidationResult,
        skip: frozenset[SchemaPath],
        is_isolated: bool,
    ) -> list[ValidationOutcome]:
        self.calls.append(
            StepValidationCall(branch=branch, schema=schema, validation=validation, skip=skip, is_isolated=is_isolated)
        )
        if self.error is not None:
            raise self.error
        return list(self.outcomes)


@dataclass(frozen=True)
class MigrationCountCall:
    branch: Branch
    previous_schema: SchemaBranch
    new_schema: SchemaBranch
    migrations: list[SchemaUpdateMigrationInfo]
    at: Timestamp


class RecordingMigrationCounter(MigrationCounter):
    """Returns the counts it was built with for each migration, by migration name, and keeps each call.

    A migration whose name it does not hold changes no node. With an error, it raises it instead.
    """

    def __init__(
        self,
        *,
        kind_counts: Mapping[str, tuple[MigrationKindCount, ...]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.kind_counts = dict(kind_counts or {})
        self.error = error
        self.calls: list[MigrationCountCall] = []

    async def count(
        self,
        *,
        branch: Branch,
        previous_schema: SchemaBranch,
        new_schema: SchemaBranch,
        migrations: Sequence[SchemaUpdateMigrationInfo],
        at: Timestamp,
    ) -> list[tuple[MigrationKindCount, ...]]:
        self.calls.append(
            MigrationCountCall(
                branch=branch,
                previous_schema=previous_schema,
                new_schema=new_schema,
                migrations=list(migrations),
                at=at,
            )
        )
        if self.error is not None:
            raise self.error
        return [self.kind_counts.get(migration.migration_name, ()) for migration in migrations]
