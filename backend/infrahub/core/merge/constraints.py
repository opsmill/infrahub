from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from infrahub.core.diff.model.diff import SchemaConflict
from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import VALIDATION_ERROR_NODE_ID, SchemaValidateMigrationData

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.core.branch import Branch
    from infrahub.core.diff.repository.repository import DiffRepository
    from infrahub.core.models import SchemaUpdateConstraintInfo
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.validators.constraint_merge import ConstraintInfoMerger
    from infrahub.core.validators.determiner import ConstraintValidatorDeterminer
    from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData

    MigrationValidator = Callable[[SchemaValidateMigrationData], Awaitable[list[SchemaValidatorPathResponseData]]]


@dataclass
class MergeConstraintValidationResult:
    violations: list[SchemaViolation] = field(default_factory=list)
    schema_conflicts: list[SchemaConflict] = field(default_factory=list)


@dataclass(frozen=True)
class ConflictedField:
    """A node field (identified by node id and field name) that has a diff conflict on the branch."""

    node_id: str
    field_name: str


async def gather_conflicted_fields(diff_repository: DiffRepository, branch_name: str) -> set[ConflictedField]:
    """Return the fields that have a diff conflict on the branch.

    A field with a diff conflict is reconciled by the conflict resolution applied during the merge, so
    a constraint violation reported on it would reflect the pre-resolution cross-branch state and must
    be skipped (see ``build_merge_constraint_result``).
    """
    conflicted_fields: set[ConflictedField] = set()
    async for conflict_path, _conflict in diff_repository.get_all_conflicts_for_diff(
        diff_branch_name=branch_name, tracking_id=BranchTrackingId(name=branch_name)
    ):
        # path_identifier is "data/<node_uuid>/<field>/...".
        path_parts = conflict_path.split("/")
        if len(path_parts) >= 3 and path_parts[0] == "data":
            conflicted_fields.add(ConflictedField(node_id=path_parts[1], field_name=path_parts[2]))
    return conflicted_fields


def build_merge_constraint_result(
    responses: list[SchemaValidatorPathResponseData],
    conflicted_fields: set[ConflictedField],
    branch: str,
) -> MergeConstraintValidationResult:
    """Collect constraint violations, skipping any whose field is reconciled by a diff conflict.

    A violation on a field that has a diff conflict reflects the pre-resolution cross-branch state; the
    conflict resolution applied during the merge reconciles that field, so flagging it here would be a
    spurious (and non-resolvable) violation and it is skipped.

    A validation that raised gives one violation, on the kind of its schema path and with its error as the message.
    """
    result = MergeConstraintValidationResult()
    for response in responses:
        field_name = response.schema_path.field_name
        violations = response.violations
        if response.error is not None:
            error_label = f"Error validating {response.constraint_name} on {response.schema_path.schema_kind}"
            violations = [
                SchemaViolation(
                    node_id=VALIDATION_ERROR_NODE_ID,
                    node_kind=response.schema_path.schema_kind,
                    display_label=error_label,
                    full_display_label=error_label,
                    message=response.error,
                )
            ]
        for violation in violations:
            if (
                field_name is not None
                and ConflictedField(node_id=violation.node_id, field_name=field_name) in conflicted_fields
            ):
                continue
            result.violations.append(violation)
            result.schema_conflicts.append(
                SchemaConflict(
                    name=response.schema_path.get_path(),
                    type=response.constraint_name,
                    kind=violation.node_kind,
                    id=violation.node_id,
                    path=response.schema_path.get_path(),
                    value=violation.message,
                    branch=branch,
                )
            )
    return result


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
    """Validate that merging a branch will not violate any schema/data constraint on the destination.

    The constraints are derived from both the data diff (e.g. a new value that breaks a uniqueness
    constraint) and the schema diff (e.g. a relationship becoming mandatory). A violation on a field
    that has a diff conflict is ignored: that field is reconciled by the conflict resolution applied
    during the merge, so its pre-resolution cross-branch state is not a real violation.
    """

    def __init__(
        self,
        branch: Branch,
        diff_repository: DiffRepository,
        determiner: ConstraintValidatorDeterminer,
        constraint_info_merger: ConstraintInfoMerger,
        migration_validator: MigrationValidator,
    ) -> None:
        self.branch = branch
        self.diff_repository = diff_repository
        self.determiner = determiner
        self.constraint_info_merger = constraint_info_merger
        self.migration_validator = migration_validator

    async def validate(
        self,
        candidate_schema: SchemaBranch,
        schema_diff_constraints: list[SchemaUpdateConstraintInfo],
        source_constraints: list[SchemaUpdateConstraintInfo],
    ) -> MergeConstraintValidationResult:
        """Check the source branch's schema changes against the destination's current data, and the rest as before.

        The other constraints keep reading the destination as it was when the branch was created or last rebased,
        because the candidate schema can hold the source's older value for a change made only on the destination.
        """
        node_field_summaries = await self.diff_repository.get_node_field_summaries(
            diff_branch_name=self.branch.name, tracking_id=BranchTrackingId(name=self.branch.name)
        )
        data_diff_constraints = await self.determiner.get_constraints(
            schema_branch=candidate_schema, node_diffs=node_field_summaries
        )
        current_data_constraints = self.constraint_info_merger.merge(candidate_schema, source_constraints)
        constraints = without_constraints(
            constraints=self.constraint_info_merger.merge(
                candidate_schema, data_diff_constraints, schema_diff_constraints
            ),
            excluded=current_data_constraints,
        )
        if not constraints and not current_data_constraints:
            return MergeConstraintValidationResult()

        responses: list[SchemaValidatorPathResponseData] = []
        if constraints:
            responses.extend(
                await self.migration_validator(
                    SchemaValidateMigrationData(
                        branch=self.branch, schema_branch=candidate_schema, constraints=constraints, is_isolated=True
                    )
                )
            )
        if current_data_constraints:
            responses.extend(
                await self.migration_validator(
                    SchemaValidateMigrationData(
                        branch=self.branch,
                        schema_branch=candidate_schema,
                        constraints=current_data_constraints,
                        is_isolated=False,
                    )
                )
            )
        conflicted_fields = await gather_conflicted_fields(
            diff_repository=self.diff_repository, branch_name=self.branch.name
        )
        return build_merge_constraint_result(
            responses=responses, conflicted_fields=conflicted_fields, branch=self.branch.name
        )
