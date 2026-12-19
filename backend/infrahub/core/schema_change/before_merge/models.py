from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaChangeStepStatus, SchemaChangeValidationResult

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.merge.constraints import ConflictedField, MergeConstraintValidationResult
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.migrations.schema.node_scope import BranchDiffNodesScope, CreatedNodesScope
    from infrahub.core.models import SchemaUpdateConstraintInfo
    from infrahub.core.schema_change.impact.impact_builder import PlannedMigration
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.timestamp import Timestamp


@dataclass(frozen=True)
class BeforeMergeFacts:
    """The state of both branches when the calculation read them."""

    calculated_at: Timestamp
    branched_from: Timestamp
    schema_hash: str
    default_branch_schema_hash: str
    staged_schema_change_id: str | None
    resolutions_hash: str
    branch_version: int | None
    default_branch_version: int | None


@dataclass(frozen=True)
class BeforeMergeReading:
    """The merge plan, constraints and migration scopes read under the diff lock."""

    source_branch: Branch
    destination_branch: Branch
    plan: MergeSchemaPlan
    facts: BeforeMergeFacts
    refusals: tuple[str, ...]
    """Refusals safe to store, with node counts only."""

    merge_refusals: tuple[str, ...]
    """The merge's original messages, which can include node IDs."""

    constraints: tuple[SchemaUpdateConstraintInfo, ...]
    conflicted_fields: frozenset[ConflictedField]
    default_on_branch_scope: BranchDiffNodesScope
    branch_on_default_scope: CreatedNodesScope


@dataclass(frozen=True)
class BeforeMergeNodeIds:
    """The nodes selected for scoped migration counts in each direction."""

    default_on_branch: tuple[str, ...]
    branch_on_default: tuple[str, ...]


@dataclass(frozen=True)
class BeforeMergeStepValidation:
    """The validations and projected version of one planned step."""

    step: PlannedStep
    status: SchemaChangeStepStatus
    validations: tuple[ValidationOutcome, ...]
    target_version: int | None

    def __post_init__(self) -> None:
        if self.target_version is not None and not self.step.operations:
            raise ValueError("A step that applies no operation cannot hold a target version")


@dataclass(frozen=True)
class BeforeMergeValidation:
    """Step and data validations, with the constraint violations the merge reports."""

    steps: tuple[BeforeMergeStepValidation, ...]
    constraint_result: MergeConstraintValidationResult | None
    """Absent when the plan has no final schema or the data check raised after a step failed."""

    @property
    def data_validations(self) -> tuple[ValidationOutcome, ...]:
        return self.constraint_result.validations if self.constraint_result is not None else ()

    @property
    def has_failed_step(self) -> bool:
        return any(step.status is SchemaChangeStepStatus.WOULD_FAIL for step in self.steps)

    @property
    def refuses_merge(self) -> bool:
        return self.has_failed_step or (self.constraint_result is not None and bool(self.constraint_result.violations))

    @property
    def validations_by_schema_change(self) -> dict[str, tuple[ValidationOutcome, ...]]:
        """Index outcomes by the schema change ID used in the merge refusal."""
        return {item.step.schema_change.schema_change_id: item.validations for item in self.steps if item.validations}


@dataclass(frozen=True)
class BeforeMergeMigrationCounts:
    """Planned migrations by step position, including an empty tuple for a step without migrations."""

    by_step: tuple[tuple[PlannedMigration, ...], ...]


@dataclass(frozen=True)
class BeforeMergeResult:
    """What the schema checks found before a merge, including every validation they could run."""

    reading: BeforeMergeReading
    validation: BeforeMergeValidation
    counts: BeforeMergeMigrationCounts

    @property
    def is_refused(self) -> bool:
        """Return whether the plan or a validation would prevent the merge."""
        return (
            bool(self.reading.refusals)
            or any(
                step.status is SchemaChangeStepStatus.CONFLICT
                or any(outcome.result is not SchemaChangeValidationResult.PASSED for outcome in step.validations)
                for step in self.validation.steps
            )
            or any(
                outcome.result is not SchemaChangeValidationResult.PASSED
                for outcome in self.validation.data_validations
            )
        )


@dataclass(frozen=True)
class RequestedCalculation:
    """The task handling a request and whether the request started it."""

    started: bool
    task_id: str | None
