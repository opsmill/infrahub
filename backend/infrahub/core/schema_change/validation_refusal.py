from __future__ import annotations

from typing import TYPE_CHECKING, assert_never

from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.schema_change.enums import SchemaOperationNodeType, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operations import read_kind_name

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.models import SchemaItemCause, SchemaUpdateConstraintInfo
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData

MESSAGE_SEPARATOR = ",\n"
"""Joins the messages of the failing nodes of one validation."""

type _ValidationKey = tuple[str, SchemaPathType, str, str | None, str | None]


class ValidationRefusalRenderer:
    """Writes the refusal of a schema load or check: each failed validation, led by a line that names its causes."""

    def render(
        self,
        *,
        responses: Sequence[SchemaValidatorPathResponseData],
        constraints: Sequence[SchemaUpdateConstraintInfo],
        operations: Sequence[SchemaOperation],
    ) -> str | None:
        """Return the refusal text, or `None` when no response holds a violation.

        Args:
            constraints: The validations of the candidate, each with its causes.
            operations: The operations of the candidate, which the position of each cause indexes.

        """
        causes_by_validation = {
            self._key(name=constraint.constraint_name, path=constraint.path): constraint.causes
            for constraint in constraints
        }
        failed = sorted((response for response in responses if response.violations), key=self._order)
        if not failed:
            return None
        return "\n".join(
            self._block(
                response=response,
                causes=causes_by_validation.get(
                    self._key(name=response.constraint_name, path=response.schema_path), []
                ),
                operations=operations,
            )
            for response in failed
        )

    def _key(self, name: str, path: SchemaPath) -> _ValidationKey:
        return name, path.path_type, path.schema_kind, path.field_name, path.property_name

    def _order(self, response: SchemaValidatorPathResponseData) -> tuple[str, str, str, str]:
        path = response.schema_path
        return path.schema_kind, path.field_name or "", path.property_name or "", response.constraint_name

    def _block(
        self,
        response: SchemaValidatorPathResponseData,
        causes: Sequence[SchemaItemCause],
        operations: Sequence[SchemaOperation],
    ) -> str:
        line = (
            f"{response.constraint_name} on {self._target(path=response.schema_path)} failed. "
            f"{self._causes(causes=causes, operations=operations)}"
        )
        return f"{line}\n{MESSAGE_SEPARATOR.join(response.get_messages())}"

    def _target(self, path: SchemaPath) -> str:
        if path.path_type == SchemaPathType.NODE:
            return path.schema_kind
        return f"{path.schema_kind}.{path.field_name}"

    def _causes(self, causes: Sequence[SchemaItemCause], operations: Sequence[SchemaOperation]) -> str:
        phrases = [
            self._cause(cause=cause, operation=operations[cause.operation_position])
            for cause in sorted(causes, key=lambda cause: cause.operation_position)
        ]
        if not phrases:
            return "No cause is recorded for this validation."
        if len(phrases) == 1:
            return f"Cause: {phrases[0]}."
        return f"Causes: {'; '.join(phrases)}."

    def _cause(self, cause: SchemaItemCause, operation: SchemaOperation) -> str:
        phrase = self._phrase(operation=operation)
        if cause.cause == SchemaOperationCause.DERIVED:
            return f"{phrase} (derived by schema processing)"
        return phrase

    def _phrase(self, operation: SchemaOperation) -> str:
        # The names come from the operation, so a renamed kind or element appears under its name before the load.
        match operation.operation_type:
            case SchemaOperationType.NODE_ADD:
                phrase = f"the added {self._node_type(operation=operation)} {operation.kind}"
            case SchemaOperationType.NODE_REMOVE:
                phrase = f"the removal of {operation.kind}"
            case SchemaOperationType.NODE_RENAME:
                phrase = f"the rename of {operation.kind} to {self._kind_after_rename(operation=operation)}"
            case SchemaOperationType.NODE_PROPERTY:
                phrase = f"the change of '{operation.property_name}' on {operation.kind}"
            case SchemaOperationType.ELEMENT_ADD:
                phrase = f"the added {self._element(operation=operation)}"
            case SchemaOperationType.ELEMENT_REMOVE:
                phrase = f"the removed {self._element(operation=operation)}"
            case SchemaOperationType.ELEMENT_PROPERTY:
                phrase = f"the change of '{operation.property_name}' on the {self._element(operation=operation)}"
            case _ as unreachable:
                assert_never(unreachable)
        return phrase

    def _element(self, operation: SchemaOperation) -> str:
        return f"{self._element_type(operation=operation)} '{operation.element_name}' of {operation.kind}"

    def _node_type(self, operation: SchemaOperation) -> str:
        match operation.node_type:
            case SchemaOperationNodeType.NODE:
                return "node"
            case SchemaOperationNodeType.GENERIC:
                return "generic"
            case None:
                raise ValueError(f"Operation {operation.operation_type.value} requires 'node_type'")
            case _ as unreachable:
                assert_never(unreachable)

    def _kind_after_rename(self, operation: SchemaOperation) -> str:
        kind_name = read_kind_name(value=operation.value)
        if kind_name is None:
            raise ValueError(f"Operation {operation.operation_type.value} requires the kind name after the rename")
        return kind_name.kind

    def _element_type(self, operation: SchemaOperation) -> str:
        match operation.section:
            case SchemaOperationSection.ATTRIBUTES:
                return "attribute"
            case SchemaOperationSection.RELATIONSHIPS:
                return "relationship"
            case None:
                raise ValueError(f"Operation {operation.operation_type.value} requires 'section'")
            case _ as unreachable:
                assert_never(unreachable)
