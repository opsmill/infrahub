from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from infrahub.core.diff.model.diff import SchemaConflict
from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.replay.validation_runner import build_validation_outcome
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import VALIDATION_ERROR_NODE_ID, SchemaValidateMigrationData
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from collections.abc import Set as AbstractSet

    from infrahub.core.branch import Branch
    from infrahub.core.models import SchemaUpdateConstraintInfo
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.protocols import BranchDiffReader
    from infrahub.core.schema_change.replay.kind_renames import PlannedKindRenames
    from infrahub.core.schema_change.replay.planner import SchemaReplayPlan
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.validators.constraint_merge import ConstraintInfoMerger
    from infrahub.core.validators.determiner import ConstraintValidatorDeterminer
    from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData

    MigrationValidator = Callable[[SchemaValidateMigrationData], Awaitable[list[SchemaValidatorPathResponseData]]]


log = get_logger()


@dataclass
class MergeConstraintValidationResult:
    violations: list[SchemaViolation] = field(default_factory=list)
    schema_conflicts: list[SchemaConflict] = field(default_factory=list)
    validations: tuple[ValidationOutcome, ...] = ()


@dataclass(frozen=True)
class ConflictedField:
    """A node field (identified by node id and field name) that has a diff conflict on the branch."""

    node_id: str
    field_name: str


async def gather_conflicted_fields(diff_repository: BranchDiffReader, branch_name: str) -> set[ConflictedField]:
    """Return the fields that have a diff conflict on the branch.

    A field with a diff conflict is reconciled by the conflict resolution applied during the merge, so
    a constraint violation reported on it would reflect the pre-resolution cross-branch state and must
    be skipped (see ``build_merge_constraint_result``).
    """
    conflicted_fields: set[ConflictedField] = set()
    async for conflict_path, _conflict in diff_repository.get_data_conflicts_for_diff(
        diff_branch_name=branch_name, tracking_id=BranchTrackingId(name=branch_name)
    ):
        if conflict_path.field_name is not None:
            conflicted_fields.add(ConflictedField(node_id=conflict_path.node_id, field_name=conflict_path.field_name))
    return conflicted_fields


def report_validation_error(response: SchemaValidatorPathResponseData) -> str:
    """Log the error of a validation that raised, and return a text for the user that names its constraint and kind.

    The returned text holds no part of the error, which can hold a value of a node or a message of the database.
    """
    log.error(
        "A constraint validation raised an error",
        constraint_name=response.constraint_name,
        kind=response.schema_path.schema_kind,
        error=response.error,
    )
    return f"Error validating {response.constraint_name} on {response.schema_path.schema_kind}"


def _without_conflicted_fields(
    response: SchemaValidatorPathResponseData, conflicted_fields: AbstractSet[ConflictedField]
) -> SchemaValidatorPathResponseData:
    field_name = response.schema_path.field_name
    if field_name is None or not conflicted_fields or not response.violations:
        return response
    violations = [
        violation
        for violation in response.violations
        if ConflictedField(node_id=violation.node_id, field_name=field_name) not in conflicted_fields
    ]
    return response.model_copy(update={"violations": violations})


def build_merge_constraint_result(
    responses: list[SchemaValidatorPathResponseData],
    conflicted_fields: AbstractSet[ConflictedField],
    branch: str,
) -> MergeConstraintValidationResult:
    """Collect constraint violations, skipping any whose field is reconciled by a diff conflict.

    A violation on a field that has a diff conflict reflects the pre-resolution cross-branch state; the
    conflict resolution applied during the merge reconciles that field, so flagging it here would be a
    spurious (and non-resolvable) violation and it is skipped.

    A validation that raised gives one violation, on the kind of its schema path, with a message that names the
    constraint and the kind. The error itself is logged and is not part of the message.
    """
    validations: list[ValidationOutcome] = []
    all_violations: list[SchemaViolation] = []
    schema_conflicts: list[SchemaConflict] = []
    for original in responses:
        response = _without_conflicted_fields(response=original, conflicted_fields=conflicted_fields)
        validations.append(build_validation_outcome(response=response, causes=()))
        violations = response.violations
        if response.error is not None:
            error_label = report_validation_error(response=response)
            violations = [
                SchemaViolation(
                    node_id=VALIDATION_ERROR_NODE_ID,
                    node_kind=response.schema_path.schema_kind,
                    display_label=error_label,
                    full_display_label=error_label,
                    message=error_label,
                )
            ]
        all_violations.extend(violations)
        path = response.schema_path.get_path()
        schema_conflicts.extend(
            SchemaConflict(
                name=path,
                type=response.constraint_name,
                kind=violation.node_kind,
                id=violation.node_id,
                path=path,
                value=violation.message,
                branch=branch,
            )
            for violation in violations
        )
    return MergeConstraintValidationResult(
        violations=all_violations, schema_conflicts=schema_conflicts, validations=tuple(validations)
    )


def without_constraints(
    constraints: list[SchemaUpdateConstraintInfo], excluded: list[SchemaUpdateConstraintInfo]
) -> list[SchemaUpdateConstraintInfo]:
    """Return the constraints that ``excluded`` does not hold, matched by constraint name and schema path."""
    excluded_keys = {(constraint.constraint_name, constraint.path.get_path()) for constraint in excluded}
    return [
        constraint
        for constraint in constraints
        if (constraint.constraint_name, constraint.path.get_path()) not in excluded_keys
    ]


class MergeConstraintValidator:
    """Validate that the data changes of a branch will not violate any constraint of the schema on the destination.

    The constraints are derived from the data diff (e.g. a new value that breaks a uniqueness constraint). The diff
    nodes of the kinds that store the schema give no constraint. A violation on a field that has a diff conflict is
    ignored: that field is reconciled by the conflict resolution applied during the merge, so its pre-resolution
    cross-branch state is not a real violation.
    """

    def __init__(
        self,
        branch: Branch,
        diff_repository: BranchDiffReader,
        determiner: ConstraintValidatorDeterminer,
        constraint_info_merger: ConstraintInfoMerger,
        migration_validator: MigrationValidator,
        kind_renames: PlannedKindRenames,
    ) -> None:
        self.branch = branch
        self.diff_repository = diff_repository
        self.determiner = determiner
        self.constraint_info_merger = constraint_info_merger
        self.migration_validator = migration_validator
        self.kind_renames = kind_renames

    async def read_constraints(
        self, plan: SchemaReplayPlan
    ) -> tuple[tuple[SchemaUpdateConstraintInfo, ...], frozenset[ConflictedField]]:
        """Read the constraints and conflicted fields of the data diff under the diff lock.

        Raises:
            ValueError: When the plan holds no schema for the default branch.

        """
        candidate_schema = plan.final_schema
        if candidate_schema is None:
            raise ValueError("The plan of a merge that its checks accepted holds no schema for the default branch")
        # The diff names a kind as the branch does, while the schema of the plan has the default branch's names.
        renamed_kinds = self.kind_renames.renamed_by_default_branch(plan=plan)
        node_field_summaries = [
            replace(summary, kind=renamed_kinds.get(summary.kind, summary.kind))
            for summary in await self.diff_repository.get_node_field_summaries(
                diff_branch_name=self.branch.name, tracking_id=BranchTrackingId(name=self.branch.name)
            )
            if summary.kind not in INTERNAL_SCHEMA_NODE_KINDS
        ]
        constraints = self.constraint_info_merger.merge(
            candidate_schema,
            await self.determiner.get_constraints(schema_branch=candidate_schema, node_diffs=node_field_summaries),
        )
        if not constraints:
            return (), frozenset()
        conflicted_fields = await gather_conflicted_fields(
            diff_repository=self.diff_repository, branch_name=self.branch.name
        )
        return tuple(constraints), frozenset(conflicted_fields)

    async def validate(
        self,
        *,
        constraints: tuple[SchemaUpdateConstraintInfo, ...],
        conflicted_fields: frozenset[ConflictedField],
        schema: SchemaBranch,
    ) -> MergeConstraintValidationResult:
        """Check the constraints against the final schema using the branch's isolated view of the data."""
        if not constraints:
            return MergeConstraintValidationResult()

        responses = await self.migration_validator(
            SchemaValidateMigrationData(
                branch=self.branch, schema_branch=schema, constraints=list(constraints), is_isolated=True
            )
        )
        return build_merge_constraint_result(
            responses=responses, conflicted_fields=conflicted_fields, branch=self.branch.name
        )
