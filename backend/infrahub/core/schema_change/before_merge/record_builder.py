from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub_sdk.uuidt import UUIDT

from infrahub.core.schema_change.enums import (
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
)
from infrahub.core.schema_change.impact.records import (
    ImpactStepRecords,
    build_impact_step_records,
    build_validation_record,
)
from infrahub.core.schema_change.models import (
    SchemaChangeImpact,
    SchemaChangeStep,
    SchemaChangeValidation,
    StoredLeftOutOperation,
)

if TYPE_CHECKING:
    from infrahub.core.schema_change.before_merge.models import BeforeMergeResult, BeforeMergeStepValidation
    from infrahub.core.schema_change.impact.impact_builder import PlannedMigration


@dataclass(frozen=True)
class BeforeMergeRecords:
    """A completed impact, its steps and the validations that belong directly to the impact."""

    impact: SchemaChangeImpact
    steps: tuple[ImpactStepRecords, ...]
    data_validations: tuple[SchemaChangeValidation, ...]


class BeforeMergeRecordBuilder:
    """Build the records of a pre-merge calculation in merge order."""

    def build(self, *, result: BeforeMergeResult, user_id: str) -> BeforeMergeRecords:
        """Keep node IDs in the validation records where the reader can filter them by permission."""
        facts = result.reading.facts
        calculated_at = facts.calculated_at.to_string()
        impact = SchemaChangeImpact(
            uuid=str(UUIDT()),
            impact_type=SchemaChangeImpactType.BEFORE_MERGE,
            branch=result.reading.source_branch.name,
            status=SchemaChangeImpactStatus.DONE,
            calculated_at=calculated_at,
            calculated_by=user_id,
            resolutions_hash=facts.resolutions_hash,
            refusals=result.reading.refusals,
            branched_from=facts.branched_from.to_string(),
            branch_version=facts.branch_version,
            default_branch_version=facts.default_branch_version,
            schema_hash=facts.schema_hash,
            default_branch_schema_hash=facts.default_branch_schema_hash,
            staged_schema_change_id=facts.staged_schema_change_id,
        )
        steps = zip(result.validation.steps, result.counts.by_step, strict=True)
        return BeforeMergeRecords(
            impact=impact,
            steps=tuple(
                self._step(position=position, checked=checked, migrations=migrations, created_at=calculated_at)
                for position, (checked, migrations) in enumerate(steps)
            ),
            data_validations=tuple(
                build_validation_record(error=None, position=position, outcome=outcome, created_at=calculated_at)
                for position, outcome in enumerate(result.validation.data_validations)
            ),
        )

    def _step(
        self,
        *,
        position: int,
        checked: BeforeMergeStepValidation,
        migrations: tuple[PlannedMigration, ...],
        created_at: str,
    ) -> ImpactStepRecords:
        step = checked.step
        return build_impact_step_records(
            step=SchemaChangeStep(
                uuid=str(UUIDT()),
                position=position,
                direction=step.direction,
                status=checked.status,
                summary=step.schema_change.summary,
                source_schema_change_id=step.schema_change.schema_change_id,
                left_out_operations=tuple(
                    StoredLeftOutOperation(position=item.position, operation=item.operation, reason=item.reason)
                    for item in step.left_out
                ),
                error=step.refusal,
                target_version=checked.target_version,
                created_at=created_at,
                updated_at=created_at,
            ),
            migrations=migrations,
            validations=checked.validations,
            include_checker_errors=False,
        )
