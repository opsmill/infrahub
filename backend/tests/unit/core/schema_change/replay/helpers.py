from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from infrahub.core.schema_change.applier import SchemaChangeApplier
from infrahub.core.schema_change.enums import (
    SchemaChangeSource,
    SchemaOperationNodeType,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.protocols import BranchDiffReader
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey, SchemaNameLineageBuilder
from infrahub.core.schema_change.replay.planner import StoredSchemaChange
from infrahub.core.schema_change.replay.validation_runner import MigrationValidator
from infrahub.core.schema_change.schema_processor import SchemaBranchProcessor

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence

    from pydantic import JsonValue

    from infrahub.core.diff.model.path import EnrichedDiffConflict, NodeDiffFieldSummary, TrackingId
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.enums import SchemaChangeLeftOutReason
    from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineage
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.validators.models.validate_migration import (
        SchemaValidateMigrationData,
        SchemaValidatorPathResponseData,
    )

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
RELATIONSHIPS = SchemaOperationSection.RELATIONSHIPS


def kind_key(kind: str) -> SchemaElementKey:
    return SchemaElementKey(kind=kind, section=None, name=None)


def attribute_key(kind: str, name: str) -> SchemaElementKey:
    return SchemaElementKey(kind=kind, section=ATTRIBUTES, name=name)


def relationship_key(kind: str, name: str) -> SchemaElementKey:
    return SchemaElementKey(kind=kind, section=RELATIONSHIPS, name=name)


def operation_key(operation: SchemaOperation) -> SchemaElementKey:
    """Return the kind or the element that an operation acts on, named as the operation names it."""
    return SchemaElementKey(kind=operation.kind, section=operation.section, name=operation.element_name)


def add_kind(
    *, kind: str, definition: dict[str, JsonValue], node_type: SchemaOperationNodeType = SchemaOperationNodeType.NODE
) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.NODE_ADD, kind=kind, node_type=node_type, value=definition
    )


def remove_kind(*, kind: str) -> SchemaOperation:
    return SchemaOperation(operation_type=SchemaOperationType.NODE_REMOVE, kind=kind)


def rename_kind(*, kind: str, namespace: str, name: str) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.NODE_RENAME, kind=kind, value={"name": name, "namespace": namespace}
    )


def set_kind_property(*, kind: str, property_name: str, value: JsonValue) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.NODE_PROPERTY, kind=kind, property_name=property_name, value=value
    )


def add_element(*, kind: str, section: SchemaOperationSection, definition: dict[str, JsonValue]) -> SchemaOperation:
    name = definition["name"]
    if not isinstance(name, str):
        raise TypeError("The definition of an added element needs a text name")
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_ADD, kind=kind, section=section, element_name=name, value=definition
    )


def remove_element(*, kind: str, section: SchemaOperationSection, name: str) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_REMOVE, kind=kind, section=section, element_name=name
    )


def set_element_property(
    *, kind: str, section: SchemaOperationSection, name: str, property_name: str, value: JsonValue
) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind=kind,
        section=section,
        element_name=name,
        property_name=property_name,
        value=value,
    )


def rename_element(*, kind: str, section: SchemaOperationSection, name: str, new_name: str) -> SchemaOperation:
    return set_element_property(kind=kind, section=section, name=name, property_name="name", value=new_name)


def stored_schema_change(
    *, version: int, operations: Sequence[SchemaOperation], source: SchemaChangeSource = SchemaChangeSource.USER
) -> StoredSchemaChange:
    """Return an applied schema change whose ID and summary are made from its version."""
    return StoredSchemaChange(
        schema_change_id=f"schema-change-{version}",
        version=version,
        summary=f"schema_change_{version}",
        source=source,
        operations=tuple(operations),
    )


def side_schema_changes(
    operations_by_schema_change: Sequence[Sequence[SchemaOperation]], *, first_version: int
) -> list[StoredSchemaChange]:
    """Return the applied schema changes of one side that hold these operations, in version order from `first_version`."""
    return [
        stored_schema_change(version=version, operations=operations)
        for version, operations in enumerate(operations_by_schema_change, start=first_version)
    ]


def schema_after(*, schema: SchemaBranch, schema_changes: Sequence[StoredSchemaChange]) -> SchemaBranch:
    """Return the schema that a side holds after its schema changes; `schema` is unchanged."""
    applier = SchemaChangeApplier(processor=SchemaBranchProcessor())
    for schema_change in schema_changes:
        schema = applier.apply(
            target_schema=schema, operations=schema_change.operations, default_branch_schema=schema
        ).schema
    return schema


@dataclass(frozen=True)
class StepSummary:
    """What a planned step applies, leaves out and refuses, without its schema change and its candidate."""

    operations: list[SchemaOperation] = field(default_factory=list)
    operation_positions: list[int] = field(default_factory=list)
    left_out: list[tuple[int, SchemaChangeLeftOutReason]] = field(default_factory=list)
    """The stored position and the reason of each operation that the step leaves out."""

    refusal: str | None = None
    checked: bool = True


def summarize_steps(steps: Sequence[PlannedStep]) -> list[StepSummary]:
    return [
        StepSummary(
            operations=list(step.operations),
            operation_positions=list(step.operation_positions),
            left_out=[(left_out.position, left_out.reason) for left_out in step.left_out],
            refusal=step.refusal,
            checked=step.checked,
        )
        for step in steps
    ]


def build_lineage(*operations_by_schema_change: Sequence[SchemaOperation]) -> SchemaNameLineage:
    """Return the lineage of one side whose schema changes hold these operations, in version order from 1."""
    return SchemaNameLineageBuilder().build(
        schema_changes=[
            stored_schema_change(version=version, operations=operations)
            for version, operations in enumerate(operations_by_schema_change, start=1)
        ]
    )


@dataclass(frozen=True)
class DiffRequest:
    diff_branch_name: str
    tracking_id: TrackingId


class FakeBranchDiffReader(BranchDiffReader):
    """Returns the conflicts and the field summaries it was built with, and keeps each request."""

    def __init__(
        self,
        *,
        conflicts: Sequence[tuple[str, EnrichedDiffConflict]] = (),
        field_summaries: Sequence[NodeDiffFieldSummary] = (),
    ) -> None:
        self.conflicts = list(conflicts)
        self.field_summaries = list(field_summaries)
        self.conflict_requests: list[DiffRequest] = []
        self.field_summary_requests: list[DiffRequest] = []

    async def get_all_conflicts_for_diff(
        self, *, diff_branch_name: str, tracking_id: TrackingId
    ) -> AsyncGenerator[tuple[str, EnrichedDiffConflict]]:
        self.conflict_requests.append(DiffRequest(diff_branch_name=diff_branch_name, tracking_id=tracking_id))
        for conflict in self.conflicts:
            yield conflict

    async def get_node_field_summaries(
        self, *, diff_branch_name: str, tracking_id: TrackingId
    ) -> list[NodeDiffFieldSummary]:
        self.field_summary_requests.append(DiffRequest(diff_branch_name=diff_branch_name, tracking_id=tracking_id))
        return list(self.field_summaries)


class RecordingMigrationValidator(MigrationValidator):
    """Returns the responses it was built with for the constraints it is asked to validate, and keeps each message."""

    def __init__(self, *, responses: Sequence[SchemaValidatorPathResponseData] = ()) -> None:
        self.responses = list(responses)
        self.messages: list[SchemaValidateMigrationData] = []

    async def validate(self, *, message: SchemaValidateMigrationData) -> list[SchemaValidatorPathResponseData]:
        self.messages.append(message)
        requested = {(constraint.constraint_name, constraint.path.get_path()) for constraint in message.constraints}
        return [
            response
            for response in self.responses
            if (response.constraint_name, response.schema_path.get_path()) in requested
        ]
