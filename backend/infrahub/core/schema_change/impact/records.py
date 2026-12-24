from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub_sdk.uuidt import UUIDT

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES
from infrahub.core.schema_change.enums import SchemaChangeMigrationStatus
from infrahub.core.schema_change.models import CausedMigration, SchemaChangeMigration, SchemaChangeValidation

if TYPE_CHECKING:
    from infrahub.core.models import SchemaItemCause
    from infrahub.core.schema_change.impact.impact_builder import PlannedMigration
    from infrahub.core.schema_change.models import SchemaChangeStep
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome


@dataclass(frozen=True)
class StepValidationRecord:
    """A validation with its failing nodes and the operations that caused it."""

    validation: SchemaChangeValidation
    causes: tuple[SchemaItemCause, ...]


@dataclass(frozen=True)
class ImpactStepRecords:
    """One step and the records that link to its schema change's operations."""

    step: SchemaChangeStep
    migrations: tuple[CausedMigration, ...]
    validations: tuple[StepValidationRecord, ...]


def build_impact_step_records(
    *,
    step: SchemaChangeStep,
    migrations: tuple[PlannedMigration, ...],
    validations: tuple[ValidationOutcome, ...],
    include_checker_errors: bool,
) -> ImpactStepRecords:
    return ImpactStepRecords(
        step=step,
        migrations=tuple(
            _migration(position=index, planned=planned, created_at=step.created_at)
            for index, planned in enumerate(migrations)
        ),
        validations=tuple(
            StepValidationRecord(
                validation=build_validation_record(
                    position=index,
                    outcome=outcome,
                    created_at=step.created_at,
                    error=outcome.error if include_checker_errors else None,
                ),
                causes=outcome.causes,
            )
            for index, outcome in enumerate(validations)
        ),
    )


def _migration(*, position: int, planned: PlannedMigration, created_at: str) -> CausedMigration:
    path = planned.migration.path
    return CausedMigration(
        migration=SchemaChangeMigration(
            uuid=str(UUIDT()),
            position=position,
            migration_name=planned.migration.migration_name,
            path_type=path.path_type,
            schema_kind=path.schema_kind,
            field_name=path.field_name,
            property_name=path.property_name,
            status=SchemaChangeMigrationStatus.PLANNED,
            kind_counts=() if planned.kind_counts is None else planned.kind_counts,
            kind_counts_unknown_reason=planned.kind_counts_unknown_reason,
            created_at=created_at,
            updated_at=created_at,
        ),
        causes=tuple(planned.migration.causes),
    )


def build_validation_record(
    *, error: str | None, position: int, outcome: ValidationOutcome, created_at: str
) -> SchemaChangeValidation:
    path = outcome.schema_path
    return SchemaChangeValidation(
        uuid=str(UUIDT()),
        position=position,
        constraint_name=outcome.constraint_name,
        path_type=path.path_type,
        schema_kind=path.schema_kind,
        field_name=path.field_name,
        property_name=path.property_name,
        result=outcome.result,
        error=error,
        failing_nodes_total=outcome.failing_nodes_total,
        failing_node_ids=outcome.failing_node_ids[:SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES],
        failing_node_details=outcome.failing_node_details[:SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES],
        created_at=created_at,
    )
