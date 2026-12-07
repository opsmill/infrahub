from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple, assert_never

from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY
from infrahub.core.schema_change.enums import SchemaOperationNodeType, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operation_names import operation_names_after_load
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.models import SchemaItemCause, SchemaUpdateConstraintInfo
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema_change.operation_names import OperationNames
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData

MESSAGE_SEPARATOR = ",\n"
"""Joins the messages of the failing nodes of one validation."""

log = get_logger()


class _ValidationKey(NamedTuple):
    """The fields that match a response of the validation workflow with a validation; the schema ID is not compared."""

    name: str
    path_type: SchemaPathType
    kind: str
    field_name: str | None
    property_name: str | None


class ValidationRefusalRenderer:
    """Writes the refusal of a schema load or check: each failed validation, led by a line that names its causes."""

    def render(
        self,
        *,
        responses: Sequence[SchemaValidatorPathResponseData],
        constraints: Sequence[SchemaUpdateConstraintInfo],
        operations: Sequence[SchemaOperation],
    ) -> str | None:
        """Return the refusal text, or `None` when no response holds a violation or an error.

        Args:
            constraints: The validations of the candidate, each with its causes, which a line names in their order.
            operations: The operations of the candidate, which the position of each cause indexes.

        """
        causes_by_validation = {
            self._key(name=constraint.constraint_name, path=constraint.path): constraint.causes
            for constraint in constraints
        }
        failed = sorted((response for response in responses if response.has_failed), key=self._order)
        if not failed:
            return None
        named_operations = operation_names_after_load(operations=operations)
        return "\n".join(
            self._block(
                response=response,
                causes=self._causes_of(response=response, causes_by_validation=causes_by_validation),
                operations=named_operations,
            )
            for response in failed
        )

    def _causes_of(
        self,
        response: SchemaValidatorPathResponseData,
        causes_by_validation: dict[_ValidationKey, list[SchemaItemCause]],
    ) -> list[SchemaItemCause]:
        causes = causes_by_validation.get(self._key(name=response.constraint_name, path=response.schema_path))
        if causes is None:
            log.warning(
                "A failed validation matches no validation of the schema candidate",
                validation_name=response.constraint_name,
                schema_path=response.schema_path.get_path(),
            )
            return []
        return causes

    def _key(self, name: str, path: SchemaPath) -> _ValidationKey:
        return _ValidationKey(
            name=name,
            path_type=path.path_type,
            kind=path.schema_kind,
            field_name=path.field_name,
            property_name=path.property_name,
        )

    def _order(self, response: SchemaValidatorPathResponseData) -> tuple[str, str, str, str]:
        path = response.schema_path
        return path.schema_kind, path.field_name or "", path.property_name or "", response.constraint_name

    def _block(
        self,
        response: SchemaValidatorPathResponseData,
        causes: Sequence[SchemaItemCause],
        operations: Sequence[OperationNames],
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

    def _causes(self, causes: Sequence[SchemaItemCause], operations: Sequence[OperationNames]) -> str:
        phrases = [self._cause(cause=cause, names=operations[cause.operation_position]) for cause in causes]
        if not phrases:
            return "No cause is recorded for this validation."
        if len(phrases) == 1:
            return f"Cause: {phrases[0]}."
        return f"Causes: {'; '.join(phrases)}."

    def _cause(self, cause: SchemaItemCause, names: OperationNames) -> str:
        phrase = self._phrase(names=names)
        if cause.cause == SchemaOperationCause.DERIVED:
            return f"{phrase} (derived by schema processing)"
        return phrase

    def _phrase(self, names: OperationNames) -> str:
        operation = names.operation
        match operation.operation_type:
            case SchemaOperationType.NODE_ADD:
                phrase = f"the added {self._node_type(operation=operation)} {names.kind}"
            case SchemaOperationType.NODE_REMOVE:
                phrase = f"the removal of {names.kind}"
            case SchemaOperationType.NODE_RENAME:
                phrase = f"the rename of {operation.kind} to {names.kind}"
            case SchemaOperationType.NODE_PROPERTY:
                phrase = f"the change of '{operation.property_name}' on {names.kind}"
            case SchemaOperationType.ELEMENT_ADD:
                phrase = f"the added {self._element(names=names)}"
            case SchemaOperationType.ELEMENT_REMOVE:
                phrase = f"the removed {self._element(names=names)}"
            case SchemaOperationType.ELEMENT_PROPERTY if operation.property_name == SCHEMA_ELEMENT_NAME_PROPERTY:
                phrase = (
                    f"the rename of the {self._element_type(operation=operation)} '{operation.element_name}' "
                    f"of {names.kind} to '{names.element_name}'"
                )
            case SchemaOperationType.ELEMENT_PROPERTY:
                phrase = f"the change of '{operation.property_name}' on the {self._element(names=names)}"
            case _ as unreachable:
                assert_never(unreachable)
        return phrase

    def _element(self, names: OperationNames) -> str:
        return f"{self._element_type(operation=names.operation)} '{names.element_name}' of {names.kind}"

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
