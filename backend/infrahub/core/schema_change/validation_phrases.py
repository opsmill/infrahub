from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, assert_never

from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY
from infrahub.core.schema_change.enums import (
    SchemaChangeValidationResult,
    SchemaOperationNodeType,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.operation_names import operation_names_after_load

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from infrahub.core.models import SchemaItemCause
    from infrahub.core.path import SchemaPath
    from infrahub.core.schema_change.operation_names import OperationNames
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome


class OperationPhraser:
    """Names the operations of a schema change, and the causes of a validation, in phrases of a text that a user reads."""

    def __init__(self, *, quote_kinds: bool) -> None:
        self.quote_kinds = quote_kinds

    def causes(self, *, causes: Sequence[SchemaItemCause], operations: Sequence[OperationNames]) -> str:
        """Return the sentence that names the causes, or says that none is recorded.

        Args:
            operations: The names of the operations of the schema change, which the position of each cause indexes.

        """
        phrases = [self._cause(cause=cause, names=operations[cause.operation_position]) for cause in causes]
        if not phrases:
            return "No cause is recorded for this validation."
        if len(phrases) == 1:
            return f"Cause: {phrases[0]}."
        return f"Causes: {'; '.join(phrases)}."

    def kind(self, *, kind: str) -> str:
        return f"'{kind}'" if self.quote_kinds else kind

    def _cause(self, *, cause: SchemaItemCause, names: OperationNames) -> str:
        phrase = self._phrase(names=names)
        if cause.cause == SchemaOperationCause.DERIVED:
            return f"{phrase} (derived by schema processing)"
        return phrase

    def _phrase(self, *, names: OperationNames) -> str:
        operation = names.operation
        kind = self.kind(kind=names.kind)
        match operation.operation_type:
            case SchemaOperationType.NODE_ADD:
                phrase = f"the added {self._node_type(operation=operation)} {kind}"
            case SchemaOperationType.NODE_REMOVE:
                phrase = f"the removal of {kind}"
            case SchemaOperationType.NODE_RENAME:
                phrase = f"the rename of {self.kind(kind=operation.kind)} to {kind}"
            case SchemaOperationType.NODE_PROPERTY:
                phrase = f"the change of '{operation.property_name}' on {kind}"
            case SchemaOperationType.ELEMENT_ADD:
                phrase = f"the added {self._element(names=names)}"
            case SchemaOperationType.ELEMENT_REMOVE:
                phrase = f"the removed {self._element(names=names)}"
            case SchemaOperationType.ELEMENT_PROPERTY if operation.property_name == SCHEMA_ELEMENT_NAME_PROPERTY:
                phrase = (
                    f"the rename of the {self._element_type(operation=operation)} '{operation.element_name}' "
                    f"of {kind} to '{names.element_name}'"
                )
            case SchemaOperationType.ELEMENT_PROPERTY:
                phrase = f"the change of '{operation.property_name}' on the {self._element(names=names)}"
            case _ as unreachable:
                assert_never(unreachable)
        return phrase

    def _element(self, *, names: OperationNames) -> str:
        return f"{self._element_type(operation=names.operation)} '{names.element_name}' of {self.kind(kind=names.kind)}"

    def _node_type(self, *, operation: SchemaOperation) -> str:
        match operation.node_type:
            case SchemaOperationNodeType.NODE:
                return "node"
            case SchemaOperationNodeType.GENERIC:
                return "generic"
            case None:
                raise ValueError(f"Operation {operation.operation_type.value} requires 'node_type'")
            case _ as unreachable:
                assert_never(unreachable)

    def _element_type(self, *, operation: SchemaOperation) -> str:
        match operation.section:
            case SchemaOperationSection.ATTRIBUTES:
                return "attribute"
            case SchemaOperationSection.RELATIONSHIPS:
                return "relationship"
            case None:
                raise ValueError(f"Operation {operation.operation_type.value} requires 'section'")
            case _ as unreachable:
                assert_never(unreachable)


@dataclass(frozen=True)
class ValidationsAdvice:
    """What a user does about the validations that refuse an operation."""

    failed: str
    """What to do about the nodes that fail a validation."""

    could_not_run: str
    """What to do about a validation that raised an error, which names no failing node."""

    def lines(self, *, outcomes: Iterable[ValidationOutcome]) -> list[str]:
        """Return the advice for the outcomes that did not pass, one line for each of the two cases that they hold."""
        results = {outcome.result for outcome in outcomes}
        lines = []
        if SchemaChangeValidationResult.FAILED in results:
            lines.append(self.failed)
        if SchemaChangeValidationResult.ERROR in results:
            lines.append(self.could_not_run)
        return lines


def describe_validation_outcome(*, outcome: ValidationOutcome, operations: Sequence[SchemaOperation]) -> str:
    """Return a sentence that names the validation, the element that it checks and its failing nodes, then its causes.

    The sentence does not say what the failing nodes hold, because two checkers can report one validation for
    different reasons. It holds no value of a node and no error of the validation.

    Args:
        operations: The stored operations of the schema change that the validation checks, which the position of each
            cause indexes; empty when the causes name no schema change, and then no cause is named.

    """
    phraser = OperationPhraser(quote_kinds=True)
    validation = f"The validation {outcome.constraint_name} of {_target(path=outcome.schema_path, phraser=phraser)}"
    if outcome.error is not None:
        return f"{validation} could not run."
    total = outcome.failing_nodes_total
    sentence = f"{validation} failed for {total} {'object' if total == 1 else 'objects'}."
    causes = [cause for cause in outcome.causes if cause.operation_position < len(operations)]
    if not causes:
        return sentence
    named_operations = operation_names_after_load(operations=operations)
    return f"{sentence} {phraser.causes(causes=causes, operations=named_operations)}"


def _target(*, path: SchemaPath, phraser: OperationPhraser) -> str:
    kind = phraser.kind(kind=path.schema_kind)
    match path.path_type:
        case SchemaPathType.NODE:
            return f"the kind {kind}"
        case SchemaPathType.ATTRIBUTE:
            return f"the attribute '{path.field_name}' of {kind}"
        case SchemaPathType.RELATIONSHIP:
            return f"the relationship '{path.field_name}' of {kind}"
        case _ as unreachable:
            assert_never(unreachable)
