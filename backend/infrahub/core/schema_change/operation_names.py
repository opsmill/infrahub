from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operations import read_kind_name

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema_change.operations import SchemaOperation


class _ElementKey(NamedTuple):
    """An attribute or a relationship of a kind, named as an operation holds it, before the load."""

    kind: str
    section: SchemaOperationSection | None
    element_name: str | None


@dataclass(frozen=True)
class OperationNames:
    """An operation, with the kind and the attribute or relationship that it acts on named as after the load."""

    operation: SchemaOperation
    kind: str
    element_name: str | None


def operation_names_after_load(*, operations: Sequence[SchemaOperation]) -> list[OperationNames]:
    """Return the names after the load of the kind and the element of each operation, in the order of the operations.

    The kind and the element name of an operation are translated through the renames of the load, except the kind of an
    added kind and the name of an added element: they already hold their names after the load, which another target can
    have held before it. A removed kind or element is never renamed, so it keeps its name.
    """
    kinds_after: dict[str, str] = {}
    element_names_after: dict[_ElementKey, str] = {}
    for operation in operations:
        if operation.operation_type == SchemaOperationType.NODE_RENAME:
            kind_name = read_kind_name(value=operation.value)
            if kind_name is not None:
                kinds_after[operation.kind] = kind_name.kind
        elif (
            operation.operation_type == SchemaOperationType.ELEMENT_PROPERTY
            and operation.property_name == SCHEMA_ELEMENT_NAME_PROPERTY
            and isinstance(operation.value, str)
        ):
            element_names_after[_element_key(operation=operation)] = operation.value

    names: list[OperationNames] = []
    for operation in operations:
        kind = operation.kind
        if operation.operation_type != SchemaOperationType.NODE_ADD:
            kind = kinds_after.get(operation.kind, operation.kind)
        element_name = operation.element_name
        if operation.operation_type in {SchemaOperationType.ELEMENT_PROPERTY, SchemaOperationType.ELEMENT_REMOVE}:
            element_name = element_names_after.get(_element_key(operation=operation), operation.element_name)
        names.append(OperationNames(operation=operation, kind=kind, element_name=element_name))
    return names


def _element_key(operation: SchemaOperation) -> _ElementKey:
    return _ElementKey(kind=operation.kind, section=operation.section, element_name=operation.element_name)
