from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic_core import to_jsonable_python

from infrahub.core.schema.basenode_schema import BaseNodeSchema
from infrahub.core.schema_change.enums import SchemaChangeInvalidOperationReason, SchemaOperationType
from infrahub.core.schema_change.models import StagedOperationProblem
from infrahub.core.schema_change.operations import PROPERTY_OPERATION_TYPES, KindName, read_kind_name
from infrahub.core.schema_change.protocols import StagedOperationFitChecker
from infrahub.core.schema_change.schema_elements import find_element, has_property, read_property, section_elements
from infrahub.exceptions import (
    SchemaNotFoundError,
    SchemaOperationTargetExistsError,
    SchemaOperationTargetNotFoundError,
    ValidationError,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import BaseModel, JsonValue

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.applier import PartialSchemaApplication, SchemaChangeApplier
    from infrahub.core.schema_change.operations import SchemaOperation


@dataclass(frozen=True)
class StagedOperationCheck:
    """Whether the operations of a staged schema change still fit the schema of their branch."""

    problems: tuple[StagedOperationProblem, ...]
    """One entry for each operation that no longer fits, ordered by position."""

    schema_error: str | None
    """Why the schema that the operations produce is not valid; set only when every operation fits."""

    schema: SchemaBranch | None
    """The processed schema that the operations produce; set only when there is no problem and no schema error."""

    def __post_init__(self) -> None:
        """Refuse a check that does not hold exactly one of operations that no longer fit, a schema error and a schema.

        Raises:
            ValueError: When the check holds none of the three, or more than one.

        """
        outcomes = (bool(self.problems), self.schema_error is not None, self.schema is not None)
        if outcomes.count(True) != 1:
            raise ValueError(
                "The check of a staged schema change holds exactly one of operations that no longer fit, "
                "a schema error and a schema"
            )


class StagedOperationChecker(StagedOperationFitChecker):
    """Compares the stored operations of a staged schema change with the schema of its branch, in memory."""

    def __init__(self, applier: SchemaChangeApplier) -> None:
        self.applier = applier

    def check(
        self,
        *,
        branch_schema: SchemaBranch,
        default_branch_schema: SchemaBranch,
        operations: Sequence[SchemaOperation],
    ) -> StagedOperationCheck:
        """Return the operations that no longer fit `branch_schema`, or the error of the schema they produce, or that schema.

        Each operation is compared with the schema after the operations before it, so an operation that an earlier
        one makes valid is not reported. `branch_schema` is unchanged.

        Args:
            operations: The operations in their stored order, so that the index of each is its stored position.

        Returns:
            The problems, where an operation whose previous value differs is still applied and one whose target or
            property is missing, or whose target already exists, is not. When every operation fits and processing the schema raises a
            `ValueError`, a `ValidationError` or a `SchemaNotFoundError`, the schema error is the text that a
            schema load shows for it. Otherwise the check holds the processed copy of `branch_schema` with the
            operations applied.

        """
        application = self.applier.start(target_schema=branch_schema)
        problems: list[StagedOperationProblem] = []
        for position, operation in enumerate(operations):
            try:
                if self._sets_missing_property(application=application, position=position, operation=operation):
                    problem = self._removed(position=position)
                else:
                    problem = self._changed_value(application=application, position=position, operation=operation)
                    self.applier.apply_operation(application=application, position=position, operation=operation)
            except SchemaOperationTargetNotFoundError:
                problem = self._removed(position=position)
            except SchemaOperationTargetExistsError as exc:
                problem = self._existing(application=application, branch_schema=branch_schema, error=exc)
            if problem is not None:
                problems.append(problem)
        if problems:
            return StagedOperationCheck(problems=tuple(problems), schema_error=None, schema=None)

        try:
            applied = self.applier.finish(application=application, default_branch_schema=default_branch_schema)
        except SchemaOperationTargetExistsError as exc:
            problem = self._existing(application=application, branch_schema=branch_schema, error=exc)
            return StagedOperationCheck(problems=(problem,), schema_error=None, schema=None)
        except (SchemaNotFoundError, ValidationError) as exc:
            return StagedOperationCheck(problems=(), schema_error=exc.message, schema=None)
        except ValueError as exc:
            return StagedOperationCheck(problems=(), schema_error=str(exc), schema=None)
        return StagedOperationCheck(problems=(), schema_error=None, schema=applied.schema)

    def _sets_missing_property(
        self, application: PartialSchemaApplication, position: int, operation: SchemaOperation
    ) -> bool:
        """Return whether the operation sets a property path that its target does not have.

        A branch that changes the kind of an attribute gives it the parameters of the new kind, without those of the
        kind that the operation was staged for.
        """
        if operation.operation_type not in PROPERTY_OPERATION_TYPES or operation.property_name is None:
            return False
        target = self.applier.get_target(application=application, position=position, operation=operation)
        return not has_property(holder=target, property_name=operation.property_name)

    def _removed(self, position: int) -> StagedOperationProblem:
        return StagedOperationProblem(
            position=position, reason=SchemaChangeInvalidOperationReason.ELEMENT_REMOVED, current_value=None
        )

    def _changed_value(
        self, application: PartialSchemaApplication, position: int, operation: SchemaOperation
    ) -> StagedOperationProblem | None:
        """Return the problem of an operation whose previous value is not what the schema holds, or none."""
        if not operation.has_previous_value:
            return None

        target = self.applier.get_target(application=application, position=position, operation=operation)
        current_value: JsonValue
        if operation.operation_type in PROPERTY_OPERATION_TYPES and operation.property_name is not None:
            current_value = to_jsonable_python(
                read_property(holder=target, property_name=operation.property_name), serialize_as_any=True
            )
            if current_value == operation.previous_value:
                return None
        elif operation.operation_type == SchemaOperationType.NODE_RENAME and isinstance(target, BaseNodeSchema):
            current_name = KindName(name=target.name, namespace=target.namespace)
            if read_kind_name(operation.previous_value) == current_name:
                return None
            current_value = current_name.to_value()
        else:
            return None

        return StagedOperationProblem(
            position=position, reason=SchemaChangeInvalidOperationReason.VALUE_CHANGED, current_value=current_value
        )

    def _existing(
        self,
        application: PartialSchemaApplication,
        branch_schema: SchemaBranch,
        error: SchemaOperationTargetExistsError,
    ) -> StagedOperationProblem:
        node = application.schema.get_node_or_generic_schema(name=error.kind, duplicate=False)
        existing: BaseModel = node
        if error.section is not None and error.element_name is not None:
            named = [
                element
                for element in section_elements(node=node, section=error.section)
                if element.name == error.element_name
            ]
            # After a rename, two elements have the name until the last operation; the branch holds one of them under it.
            branch_node = None
            if node.id is not None:
                try:
                    branch_node = branch_schema.get_by_id(id=node.id, duplicate=False)
                except SchemaNotFoundError:
                    branch_node = None
            on_branch = (
                find_element(node=branch_node, section=error.section, name=error.element_name)
                if branch_node is not None
                else None
            )
            kept = [element for element in named if on_branch is not None and element.id == on_branch.id]
            existing = next(iter(kept or named))
        definition: JsonValue = existing.model_dump(mode="json", exclude_unset=True, serialize_as_any=True)
        return StagedOperationProblem(
            position=error.position,
            reason=SchemaChangeInvalidOperationReason.ELEMENT_EXISTS,
            current_value=definition,
        )
