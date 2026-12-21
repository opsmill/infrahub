from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple, Protocol

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES
from infrahub.core.schema_change.enums import SchemaChangeValidationResult
from infrahub.core.schema_change.validation_phrases import describe_validation_outcome
from infrahub.core.validators.models.validate_migration import SchemaValidateMigrationData
from infrahub.core.validators.tasks import schema_validate_migrations

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.constants import SchemaPathType
    from infrahub.core.models import SchemaItemCause, SchemaUpdateValidationResult
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.validators.model import SchemaViolation
    from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData

FAILING_NODE_DETAIL_SEPARATOR = "; "
"""Joins what one validation reported for one node in several violations."""


@dataclass(frozen=True)
class ValidationOutcome:
    """What one constraint gave on one schema path: whether it passed, and the nodes that fail it."""

    constraint_name: str
    schema_path: SchemaPath
    result: SchemaChangeValidationResult
    error: str | None
    """The text of the error of a validation that could not run; it can hold a message of the database."""

    failing_nodes_total: int
    """The number of distinct failing nodes, which can be higher than the number of IDs kept."""

    failing_node_ids: tuple[str, ...]
    """The IDs of the failing nodes in ascending order, up to the number of IDs kept."""

    failing_node_details: tuple[str, ...]
    """What the validation reported for the node at the same index of `failing_node_ids`; an empty text for none."""

    causes: tuple[SchemaItemCause, ...]
    """The operations that caused the validation, as the validation result gives them; empty when it gives none."""

    def describe(self, *, operations: Sequence[SchemaOperation]) -> str:
        """Return a sentence that a user reads, without the value of a node and without the error of the validation.

        Args:
            operations: The stored operations of the schema change that the validation checks, which name the causes;
                empty to name no cause.

        """
        return describe_validation_outcome(outcome=self, operations=operations)


class MigrationValidator(Protocol):
    """Validates constraints on the data of a branch, and returns one response for each constraint."""

    async def validate(self, *, message: SchemaValidateMigrationData) -> list[SchemaValidatorPathResponseData]: ...


class WorkflowMigrationValidator:
    """Validates constraints with the flow that validates the migrations of a schema."""

    async def validate(self, *, message: SchemaValidateMigrationData) -> list[SchemaValidatorPathResponseData]:
        return await schema_validate_migrations(message=message)


class _ConstraintKey(NamedTuple):
    """The fields that match a response with a constraint; the schema ID is not compared."""

    name: str
    path_type: SchemaPathType
    kind: str
    field_name: str | None
    property_name: str | None


class StepValidationRunner:
    """Validates the constraints of a schema validation on every node of a branch, and returns one outcome for each."""

    def __init__(self, migration_validator: MigrationValidator) -> None:
        self.migration_validator = migration_validator

    async def run(
        self,
        *,
        branch: Branch,
        schema: SchemaBranch,
        validation: SchemaUpdateValidationResult,
        skip: frozenset[SchemaPath],
        is_isolated: bool,
    ) -> list[ValidationOutcome]:
        """Return the outcome of each constraint of `validation`, ordered by schema kind, field, property and constraint name.

        Nothing is stored. Each outcome holds the causes of its constraint as `validation` gives them.

        Args:
            schema: The schema that the constraints are checked against.
            skip: The path of each constraint to leave out.
            is_isolated: Whether to read the default branch as it was when the branch was created or last rebased.

        """
        # A constraint restricted to a list of nodes would send that list as a parameter of the flow.
        constraints = [
            constraint.model_copy(update={"node_uuids": None})
            for constraint in validation.constraints
            if constraint.path not in skip
        ]
        if not constraints:
            return []

        responses = await self.migration_validator.validate(
            message=SchemaValidateMigrationData(
                branch=branch, schema_branch=schema, constraints=constraints, is_isolated=is_isolated
            )
        )
        causes_by_constraint = {
            self._key(name=constraint.constraint_name, path=constraint.path): tuple(constraint.causes)
            for constraint in constraints
        }
        return [
            self._outcome(
                response=response,
                causes=causes_by_constraint.get(
                    self._key(name=response.constraint_name, path=response.schema_path), ()
                ),
            )
            for response in sorted(responses, key=self._order)
        ]

    def _key(self, name: str, path: SchemaPath) -> _ConstraintKey:
        return _ConstraintKey(
            name=name,
            path_type=path.path_type,
            kind=path.schema_kind,
            field_name=path.field_name,
            property_name=path.property_name,
        )

    def _order(self, response: SchemaValidatorPathResponseData) -> tuple[str, str, str, str]:
        path = response.schema_path
        return path.schema_kind, path.field_name or "", path.property_name or "", response.constraint_name

    def _outcome(
        self, response: SchemaValidatorPathResponseData, causes: tuple[SchemaItemCause, ...]
    ) -> ValidationOutcome:
        if response.error is not None:
            return ValidationOutcome(
                constraint_name=response.constraint_name,
                schema_path=response.schema_path,
                result=SchemaChangeValidationResult.ERROR,
                error=response.error,
                failing_nodes_total=0,
                failing_node_ids=(),
                failing_node_details=(),
                causes=causes,
            )

        details_by_node = self._details_by_node(violations=response.violations)
        # The validation queries return their rows in no fixed order, so each calculation stores and pages the same nodes.
        kept_node_ids = tuple(sorted(details_by_node))[:SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES]
        return ValidationOutcome(
            constraint_name=response.constraint_name,
            schema_path=response.schema_path,
            result=SchemaChangeValidationResult.FAILED if details_by_node else SchemaChangeValidationResult.PASSED,
            error=None,
            failing_nodes_total=len(details_by_node),
            failing_node_ids=kept_node_ids,
            failing_node_details=tuple(
                FAILING_NODE_DETAIL_SEPARATOR.join(details_by_node[node_id]) for node_id in kept_node_ids
            ),
            causes=causes,
        )

    def _details_by_node(self, violations: Sequence[SchemaViolation]) -> dict[str, list[str]]:
        """Return what the violations report for each node, each detail once in the order of the violations."""
        details_by_node: dict[str, list[str]] = {}
        for violation in violations:
            details = details_by_node.setdefault(violation.node_id, [])
            if violation.detail and violation.detail not in details:
                details.append(violation.detail)
        return details_by_node
