from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from infrahub.core.constants import SchemaPathType
from infrahub.core.schema_change.operation_names import operation_names_after_load
from infrahub.core.schema_change.validation_phrases import OperationPhraser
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
            f"{OperationPhraser(quote_kinds=False).causes(causes=causes, operations=operations)}"
        )
        return f"{line}\n{MESSAGE_SEPARATOR.join(response.get_messages())}"

    def _target(self, path: SchemaPath) -> str:
        if path.path_type == SchemaPathType.NODE:
            return path.schema_kind
        return f"{path.schema_kind}.{path.field_name}"
