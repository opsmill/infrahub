from __future__ import annotations

import itertools
import json
from typing import TYPE_CHECKING, TypedDict

from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.models import SchemaItemCause
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeEdgeType,
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeInvalidOperationReason,
    SchemaChangeLeftOutReason,
    SchemaChangeMigrationCountUnknownReason,
    SchemaChangeMigrationStatus,
    SchemaChangeSource,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
    SchemaOperationNodeType,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.models import (
    SchemaChange,
    SchemaChangeApplication,
    SchemaChangeImpact,
    SchemaChangeMigration,
    SchemaChangeOperation,
    SchemaChangeStep,
    SchemaChangeValidation,
    SchemaChangeValidationSummary,
    SchemaOperationMigrationLink,
    StagedOperationProblem,
    StoredLeftOutOperation,
)
from infrahub.core.schema_change.operations import SchemaOperation

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

    from infrahub.core.query import CypherValue
    from infrahub.core.schema_change.impact.records import ImpactStepRecords

type RecordProperty = str | int | list[str]
type RecordProperties = dict[str, RecordProperty]


class RecordCauseProperties(TypedDict):
    operation_position: int
    cause: str


class MigrationCreateParameter(TypedDict):
    """One migration record to create: its properties, and its causes, which a vertex property cannot hold."""

    properties: RecordProperties
    causes: list[RecordCauseProperties]


class ValidationCreateParameter(TypedDict):
    """One validation record to create: its properties, and its causes, which a vertex property cannot hold."""

    properties: RecordProperties
    causes: list[RecordCauseProperties]


class ImpactStepParameter(TypedDict):
    properties: RecordProperties
    migrations: list[MigrationCreateParameter]
    validations: list[ValidationCreateParameter]


class SchemaChangeRecordSerializer:
    """Turn a schema change record into the properties a query writes, and the properties a query returns into a record.

    A field that is `None` is a property that is not set, so a text property can hold any text.
    `value` and `previous_value` of an operation are JSON text, so the JSON value `null` is apart
    from a value that is not set. A list field is always a property, an empty list when it holds nothing; a list
    of entries that are not texts is JSON text, `[]` when it holds nothing.
    """

    def schema_change_to_properties(self, record: SchemaChange) -> RecordProperties:
        return _without_unset(
            {
                "uuid": record.uuid,
                "branch": record.branch,
                "status": record.status.value,
                "source": record.source.value,
                "version": record.version,
                "summary": record.summary,
                "format_version": record.format_version,
                "applied_at": record.applied_at,
                "created_at": record.created_at,
                "created_by": record.created_by,
                "updated_at": record.updated_at,
                "updated_by": record.updated_by,
            }
        )

    def owned_schema_change_to_properties(self, record: SchemaChange) -> RecordProperties:
        """Return the properties of a schema change that an application owns, without its branch, so that no read of a branch selects it."""
        return {key: value for key, value in self.schema_change_to_properties(record=record).items() if key != "branch"}

    def schema_change_from_properties(self, properties: Mapping[str, CypherValue]) -> SchemaChange:
        """Build a schema change from the properties of its vertex.

        Raises:
            ValueError: When a property is missing or holds a value of another type.

        """
        reader = _PropertyReader(record=SchemaChange.__name__, properties=properties)
        return SchemaChange(
            uuid=reader.text("uuid"),
            branch=reader.text("branch"),
            status=SchemaChangeStatus(reader.text("status")),
            source=_read_source(reader.optional_text("source")),
            version=reader.optional_integer("version"),
            summary=reader.text("summary"),
            format_version=reader.integer("format_version"),
            applied_at=reader.optional_text("applied_at"),
            created_at=reader.text("created_at"),
            created_by=reader.text("created_by"),
            updated_at=reader.text("updated_at"),
            updated_by=reader.text("updated_by"),
        )

    def operation_to_properties(self, record: SchemaChangeOperation) -> RecordProperties:
        return _without_unset(
            {
                "uuid": record.uuid,
                "position": record.position,
                "operation_type": record.operation_type.value,
                "kind": record.kind,
                "node_type": record.node_type.value if record.node_type is not None else None,
                "section": record.section.value if record.section is not None else None,
                "element_name": record.element_name,
                "property_name": record.property_name,
                "value": record.value,
                "previous_value": record.previous_value,
                "created_at": record.created_at,
                "created_by": record.created_by,
            }
        )

    def operation_from_properties(self, properties: Mapping[str, CypherValue]) -> SchemaChangeOperation:
        """Build an operation record from the properties of its vertex.

        Raises:
            ValueError: When a property is missing or holds a value of another type.

        """
        reader = _PropertyReader(record=SchemaChangeOperation.__name__, properties=properties)
        node_type = reader.optional_text("node_type")
        section = reader.optional_text("section")
        return SchemaChangeOperation(
            uuid=reader.text("uuid"),
            position=reader.integer("position"),
            operation_type=SchemaOperationType(reader.text("operation_type")),
            kind=reader.text("kind"),
            node_type=SchemaOperationNodeType(node_type) if node_type is not None else None,
            section=SchemaOperationSection(section) if section is not None else None,
            element_name=reader.optional_text("element_name"),
            property_name=reader.optional_text("property_name"),
            value=reader.optional_text("value"),
            previous_value=reader.optional_text("previous_value"),
            created_at=reader.text("created_at"),
            created_by=reader.text("created_by"),
        )

    def operation_to_record(
        self, *, uuid: str, position: int, operation: SchemaOperation, created_at: str, created_by: str
    ) -> SchemaChangeOperation:
        return SchemaChangeOperation(
            uuid=uuid,
            position=position,
            operation_type=operation.operation_type,
            kind=operation.kind,
            node_type=operation.node_type,
            section=operation.section,
            element_name=operation.element_name,
            property_name=operation.property_name,
            value=json.dumps(operation.value) if operation.has_value else None,
            previous_value=json.dumps(operation.previous_value) if operation.has_previous_value else None,
            created_at=created_at,
            created_by=created_by,
        )

    def operations_from_properties(
        self, schema_change_id: str, properties: Sequence[Mapping[str, CypherValue]]
    ) -> tuple[SchemaOperation, ...]:
        """Build the operations of a schema change from the properties of their vertices, given in the order of position.

        Raises:
            ValueError: When a property is missing or holds a value of another type, or when the positions are not 0 to
                the number of operations minus 1, in order.

        """
        records = [self.operation_from_properties(properties=item) for item in properties]
        positions = [record.position for record in records]
        if positions != list(range(len(records))):
            raise ValueError(
                f"The operations of the schema change {schema_change_id} are at the positions {positions}, "
                f"not 0 to {len(records) - 1} in order"
            )
        return tuple(self.record_to_operation(record=record) for record in records)

    def record_to_operation(self, record: SchemaChangeOperation) -> SchemaOperation:
        """Build the operation of a record, setting `value` and `previous_value` only when the record holds them."""
        fields: dict[str, JsonValue] = {"operation_type": record.operation_type.value, "kind": record.kind}
        if record.node_type is not None:
            fields["node_type"] = record.node_type.value
        if record.section is not None:
            fields["section"] = record.section.value
        if record.element_name is not None:
            fields["element_name"] = record.element_name
        if record.property_name is not None:
            fields["property_name"] = record.property_name
        if record.value is not None:
            fields["value"] = json.loads(record.value)
        if record.previous_value is not None:
            fields["previous_value"] = json.loads(record.previous_value)
        return SchemaOperation.model_validate(fields)

    def application_to_properties(self, record: SchemaChangeApplication) -> RecordProperties:
        return _without_unset(
            {
                "uuid": record.uuid,
                "target_branch": record.target_branch,
                "application_type": record.application_type.value,
                "source_branch": record.source_branch,
                "branched_from": record.branched_from,
                "status": record.status.value,
                "at": record.at,
                "error": record.error,
                "branch_schema_changed_at": record.branch_schema_changed_at,
                "created_at": record.created_at,
                "created_by": record.created_by,
                "updated_at": record.updated_at,
                "updated_by": record.updated_by,
            }
        )

    def application_from_properties(self, properties: Mapping[str, CypherValue]) -> SchemaChangeApplication:
        """Build an application from the properties of its vertex.

        Raises:
            ValueError: When a property is missing or holds a value of another type.

        """
        reader = _PropertyReader(record=SchemaChangeApplication.__name__, properties=properties)
        return SchemaChangeApplication(
            uuid=reader.text("uuid"),
            target_branch=reader.text("target_branch"),
            application_type=SchemaChangeApplicationType(reader.text("application_type")),
            source_branch=reader.optional_text("source_branch"),
            branched_from=reader.optional_text("branched_from"),
            status=SchemaChangeApplicationStatus(reader.text("status")),
            at=reader.text("at"),
            error=reader.optional_text("error"),
            branch_schema_changed_at=reader.optional_text("branch_schema_changed_at"),
            created_at=reader.text("created_at"),
            created_by=reader.text("created_by"),
            updated_at=reader.text("updated_at"),
            updated_by=reader.text("updated_by"),
        )

    def impact_step_to_create_parameter(self, *, records: ImpactStepRecords) -> ImpactStepParameter:
        return ImpactStepParameter(
            properties=self.step_to_properties(record=records.step),
            migrations=[
                self.migration_to_create_parameter(record=row.migration, causes=row.causes)
                for row in records.migrations
            ],
            validations=[
                self.validation_to_create_parameter(record=row.validation, causes=row.causes)
                for row in records.validations
            ],
        )

    def step_to_properties(self, record: SchemaChangeStep) -> RecordProperties:
        return _without_unset(
            {
                "uuid": record.uuid,
                "position": record.position,
                "direction": record.direction.value,
                "target_version": record.target_version,
                "status": record.status.value,
                "at": record.at,
                "summary": record.summary,
                "source_schema_change_id": record.source_schema_change_id,
                "left_out_operations": self.left_out_operations_to_text(left_out=record.left_out_operations),
                "error": record.error,
                "created_at": record.created_at,
                "updated_at": record.updated_at,
            }
        )

    def step_from_properties(self, properties: Mapping[str, CypherValue]) -> SchemaChangeStep:
        """Build a step from the properties of its vertex.

        Raises:
            ValueError: When a property is missing or holds a value of another type, or when the left-out operations
                cannot be read.

        """
        reader = _PropertyReader(record=SchemaChangeStep.__name__, properties=properties)
        return SchemaChangeStep(
            uuid=reader.text("uuid"),
            position=reader.integer("position"),
            direction=SchemaChangeStepDirection(reader.text("direction")),
            target_version=reader.optional_integer("target_version"),
            status=SchemaChangeStepStatus(reader.text("status")),
            at=reader.optional_text("at"),
            summary=reader.text("summary"),
            source_schema_change_id=reader.text("source_schema_change_id"),
            left_out_operations=self.left_out_operations_from_text(text=reader.text("left_out_operations")),
            error=reader.optional_text("error"),
            created_at=reader.text("created_at"),
            updated_at=reader.text("updated_at"),
        )

    def left_out_operations_from_text(self, text: str) -> tuple[StoredLeftOutOperation, ...]:
        """Build the operations that a step did not apply from the JSON text that the step stores.

        Raises:
            ValueError: When the text is not a JSON list of entries that each hold a position, an operation and a reason.

        """
        entries: JsonValue = json.loads(text)
        if not isinstance(entries, list):
            raise ValueError("The left-out operations of a SchemaChangeStep are not a list")
        return tuple(_read_left_out_operation(entry=entry) for entry in entries)

    def left_out_operations_to_text(self, left_out: Sequence[StoredLeftOutOperation]) -> str:
        """Build the JSON text that a step stores for the operations that it did not apply, in the order given.

        An operation holds `value` or `previous_value` only when it was given one, so that a value given as `None`
        is read back as given.
        """
        return json.dumps(
            [
                {
                    "position": entry.position,
                    "operation": entry.operation.model_dump(mode="json", exclude_unset=True),
                    "reason": entry.reason.value,
                }
                for entry in left_out
            ]
        )

    def migration_to_properties(self, record: SchemaChangeMigration) -> RecordProperties:
        return _without_unset(
            {
                "uuid": record.uuid,
                "position": record.position,
                "migration_name": record.migration_name,
                "path_type": record.path_type.value,
                "schema_kind": record.schema_kind,
                "field_name": record.field_name,
                "property_name": record.property_name,
                "status": record.status.value,
                "nbr_migrations_executed": record.nbr_migrations_executed,
                "errors": list(record.errors),
                "kind_counts": self.kind_counts_to_text(kind_counts=record.kind_counts),
                "kind_counts_unknown_reason": (
                    record.kind_counts_unknown_reason.value if record.kind_counts_unknown_reason is not None else None
                ),
                "created_at": record.created_at,
                "updated_at": record.updated_at,
            }
        )

    def migration_from_properties(self, properties: Mapping[str, CypherValue]) -> SchemaChangeMigration:
        """Build a migration record from the properties of its vertex.

        Raises:
            ValueError: When a property is missing or holds a value of another type, or when the counts by kind
                cannot be read or are not ordered by kind with each kind once.

        """
        reader = _PropertyReader(record=SchemaChangeMigration.__name__, properties=properties)
        return SchemaChangeMigration(
            uuid=reader.text("uuid"),
            position=reader.integer("position"),
            migration_name=reader.text("migration_name"),
            path_type=SchemaPathType(reader.text("path_type")),
            schema_kind=reader.text("schema_kind"),
            field_name=reader.optional_text("field_name"),
            property_name=reader.optional_text("property_name"),
            status=SchemaChangeMigrationStatus(reader.text("status")),
            nbr_migrations_executed=reader.optional_integer("nbr_migrations_executed"),
            errors=reader.texts("errors"),
            kind_counts=self.kind_counts_from_text(text=reader.text("kind_counts")),
            kind_counts_unknown_reason=(
                SchemaChangeMigrationCountUnknownReason(reason)
                if (reason := reader.optional_text("kind_counts_unknown_reason")) is not None
                else None
            ),
            created_at=reader.text("created_at"),
            updated_at=reader.text("updated_at"),
        )

    def kind_counts_to_text(self, kind_counts: Sequence[MigrationKindCount]) -> str:
        """Build the JSON text that a migration record stores for its counts, in the order of the record."""
        return json.dumps(
            [
                {"kind": entry.kind, "node_count": entry.node_count, "deleted_count": entry.deleted_count}
                for entry in kind_counts
            ]
        )

    def kind_counts_from_text(self, text: str) -> tuple[MigrationKindCount, ...]:
        """Build the counts of a migration record from the JSON text that it stores, in the order stored.

        Raises:
            ValueError: When the text is not a JSON list of entries that each hold a kind and two counts.

        """
        entries: JsonValue = json.loads(text)
        if not isinstance(entries, list):
            raise ValueError("The counts by kind of a SchemaChangeMigration are not a list")
        return tuple(_read_kind_count(entry=entry) for entry in entries)

    def validation_to_properties(self, record: SchemaChangeValidation) -> RecordProperties:
        return _without_unset(
            {
                "uuid": record.uuid,
                "position": record.position,
                "constraint_name": record.constraint_name,
                "path_type": record.path_type.value,
                "schema_kind": record.schema_kind,
                "field_name": record.field_name,
                "property_name": record.property_name,
                "result": record.result.value,
                "error": record.error,
                "failing_nodes_total": record.failing_nodes_total,
                "failing_node_ids": list(record.failing_node_ids),
                "failing_node_details": list(record.failing_node_details),
                "created_at": record.created_at,
            }
        )

    def validation_summary_from_properties(
        self, properties: Mapping[str, CypherValue]
    ) -> SchemaChangeValidationSummary:
        """Build a validation record without its failing nodes from the properties of its vertex.

        Raises:
            ValueError: When a property is missing or holds a value of another type.

        """
        reader = _PropertyReader(record=SchemaChangeValidation.__name__, properties=properties)
        return SchemaChangeValidationSummary(
            uuid=reader.text("uuid"),
            position=reader.integer("position"),
            constraint_name=reader.text("constraint_name"),
            path_type=SchemaPathType(reader.text("path_type")),
            schema_kind=reader.text("schema_kind"),
            field_name=reader.optional_text("field_name"),
            property_name=reader.optional_text("property_name"),
            result=SchemaChangeValidationResult(reader.text("result")),
            error=reader.optional_text("error"),
            failing_nodes_total=reader.integer("failing_nodes_total"),
            created_at=reader.text("created_at"),
        )

    def impact_to_properties(self, record: SchemaChangeImpact) -> RecordProperties:
        return _without_unset(
            {
                "uuid": record.uuid,
                "impact_type": record.impact_type.value,
                "stage": record.stage,
                "branch": record.branch,
                "status": record.status.value,
                "error": record.error,
                "task_id": record.task_id,
                "calculated_at": record.calculated_at,
                "calculated_by": record.calculated_by,
                "branch_version": record.branch_version,
                "default_branch_version": record.default_branch_version,
                "branched_from": record.branched_from,
                "schema_hash": record.schema_hash,
                "default_branch_schema_hash": record.default_branch_schema_hash,
                "staged_schema_change_id": record.staged_schema_change_id,
                "invalid_operations": self.invalid_operations_to_text(problems=record.invalid_operations),
                "schema_error": record.schema_error,
                "resolutions_hash": record.resolutions_hash,
                "refusals": list(record.refusals),
            }
        )

    def impact_from_properties(self, properties: Mapping[str, CypherValue]) -> SchemaChangeImpact:
        """Build an impact from the properties of its vertex.

        Raises:
            ValueError: When a property is missing or holds a value of another type, when the invalid operations
                cannot be read, or when the fields do not fit the status of the impact.

        """
        reader = _PropertyReader(record=SchemaChangeImpact.__name__, properties=properties)
        return SchemaChangeImpact(
            uuid=reader.text("uuid"),
            impact_type=SchemaChangeImpactType(reader.text("impact_type")),
            stage=reader.optional_text("stage"),
            branch=reader.text("branch"),
            status=SchemaChangeImpactStatus(reader.text("status")),
            error=reader.optional_text("error"),
            task_id=reader.optional_text("task_id"),
            calculated_at=reader.text("calculated_at"),
            calculated_by=reader.text("calculated_by"),
            branch_version=reader.optional_integer("branch_version"),
            default_branch_version=reader.optional_integer("default_branch_version"),
            branched_from=reader.optional_text("branched_from"),
            schema_hash=reader.optional_text("schema_hash"),
            default_branch_schema_hash=reader.optional_text("default_branch_schema_hash"),
            staged_schema_change_id=reader.optional_text("staged_schema_change_id"),
            invalid_operations=self.invalid_operations_from_text(text=reader.text("invalid_operations")),
            schema_error=reader.optional_text("schema_error"),
            resolutions_hash=reader.text("resolutions_hash"),
            refusals=reader.texts("refusals"),
        )

    def invalid_operations_to_text(self, problems: Sequence[StagedOperationProblem]) -> str:
        """Build the JSON text that an impact stores for its invalid operations, in the order given."""
        return json.dumps(
            [
                {"position": problem.position, "reason": problem.reason.value, "current_value": problem.current_value}
                for problem in problems
            ]
        )

    def invalid_operations_from_text(self, text: str) -> tuple[StagedOperationProblem, ...]:
        """Build the invalid operations of an impact from the JSON text that it stores.

        Raises:
            ValueError: When the text is not a JSON list of entries that each hold a position, a reason and a current
                value.

        """
        entries: JsonValue = json.loads(text)
        if not isinstance(entries, list):
            raise ValueError("The invalid operations of a SchemaChangeImpact are not a list")
        return tuple(_read_invalid_operation(entry=entry) for entry in entries)

    def migration_to_create_parameter(
        self, record: SchemaChangeMigration, causes: Sequence[SchemaItemCause]
    ) -> MigrationCreateParameter:
        return MigrationCreateParameter(
            properties=self.migration_to_properties(record=record),
            causes=[
                RecordCauseProperties(operation_position=cause.operation_position, cause=cause.cause.value)
                for cause in causes
            ],
        )

    def validation_to_create_parameter(
        self, record: SchemaChangeValidation, causes: Sequence[SchemaItemCause]
    ) -> ValidationCreateParameter:
        return ValidationCreateParameter(
            properties=self.validation_to_properties(record=record),
            causes=[
                RecordCauseProperties(operation_position=cause.operation_position, cause=cause.cause.value)
                for cause in causes
            ],
        )

    def migration_link_from_properties(
        self,
        link_properties: Mapping[str, CypherValue],
        migration_properties: Mapping[str, CypherValue],
        causes: Sequence[Mapping[str, CypherValue]],
    ) -> SchemaOperationMigrationLink:
        """Build a link from the properties of its edge, those of the migration record at its end, and its causes.

        Raises:
            ValueError: When a property is missing or holds a value of another type.

        """
        reader = _PropertyReader(
            record=SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_MIGRATION.value, properties=link_properties
        )
        return SchemaOperationMigrationLink(
            cause=SchemaOperationCause(reader.text("cause")),
            migration=self.migration_from_properties(properties=migration_properties),
            causes=self.causes_from_properties(causes=causes),
        )

    def causes_from_properties(self, causes: Sequence[Mapping[str, CypherValue]]) -> tuple[SchemaItemCause, ...]:
        """Build the causes of a record from the position of each operation that caused it and the cause on its edge.

        The causes are given, and returned, in the order of the position of their operation.

        Raises:
            ValueError: When a position or a cause is missing or holds a value of another type, or when the positions
                are not in ascending order.

        """
        readers = [_PropertyReader(record=SchemaItemCause.__name__, properties=cause) for cause in causes]
        built = tuple(
            SchemaItemCause(
                operation_position=reader.integer("position"), cause=SchemaOperationCause(reader.text("cause"))
            )
            for reader in readers
        )
        positions = [cause.operation_position for cause in built]
        if any(earlier >= later for earlier, later in itertools.pairwise(positions)):
            raise ValueError(f"The causes of a record are at the positions {positions}, not in ascending order")
        return built


def _without_unset(properties: Mapping[str, RecordProperty | None]) -> RecordProperties:
    return {key: value for key, value in properties.items() if value is not None}


def _read_left_out_operation(entry: JsonValue) -> StoredLeftOutOperation:
    if not isinstance(entry, dict):
        raise ValueError("A left-out operation of a SchemaChangeStep is not a mapping")
    position = entry.get("position")
    stored_operation = entry.get("operation")
    reason = entry.get("reason")
    if not isinstance(position, int) or isinstance(position, bool):
        raise ValueError("The position of a left-out operation of a SchemaChangeStep is not an integer")
    if not isinstance(stored_operation, dict):
        raise ValueError("The operation of a left-out operation of a SchemaChangeStep is not a mapping")
    if not isinstance(reason, str):
        raise ValueError("The reason of a left-out operation of a SchemaChangeStep is not a text")
    return StoredLeftOutOperation(
        position=position,
        operation=SchemaOperation.model_validate(stored_operation),
        reason=SchemaChangeLeftOutReason(reason),
    )


def _read_invalid_operation(entry: JsonValue) -> StagedOperationProblem:
    if not isinstance(entry, dict):
        raise ValueError("An invalid operation of a SchemaChangeImpact is not a mapping")
    position = entry.get("position")
    reason = entry.get("reason")
    if not isinstance(position, int) or isinstance(position, bool):
        raise ValueError("The position of an invalid operation of a SchemaChangeImpact is not an integer")
    if not isinstance(reason, str):
        raise ValueError("The reason of an invalid operation of a SchemaChangeImpact is not a text")
    if "current_value" not in entry:
        raise ValueError("An invalid operation of a SchemaChangeImpact has no current value")
    return StagedOperationProblem(
        position=position,
        reason=SchemaChangeInvalidOperationReason(reason),
        current_value=entry["current_value"],
    )


def _read_kind_count(entry: JsonValue) -> MigrationKindCount:
    if not isinstance(entry, dict):
        raise ValueError("A count of a SchemaChangeMigration is not a mapping")
    kind = entry.get("kind")
    if not isinstance(kind, str):
        raise ValueError("The kind of a count of a SchemaChangeMigration is not a text")
    return MigrationKindCount(
        kind=kind,
        node_count=_read_count(entry=entry, key="node_count"),
        deleted_count=_read_count(entry=entry, key="deleted_count"),
    )


def _read_count(entry: Mapping[str, JsonValue], key: str) -> int:
    value = entry.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"The {key} of a count of a SchemaChangeMigration is not an integer")
    return value


def _read_source(value: str | None) -> SchemaChangeSource:
    # Schema changes stored before the source was recorded all came from a user's load or mutation.
    if value is None:
        return SchemaChangeSource.USER
    return SchemaChangeSource(value)


class _PropertyReader:
    def __init__(self, record: str, properties: Mapping[str, CypherValue]) -> None:
        self.record = record
        self.properties = properties

    def text(self, key: str) -> str:
        value = self.optional_text(key)
        if value is None:
            raise ValueError(f"The property {key} of a {self.record} is not set")
        return value

    def optional_text(self, key: str) -> str | None:
        value = self.properties.get(key)
        if value is None or isinstance(value, str):
            return value
        raise ValueError(f"The property {key} of a {self.record} is not a text")

    def integer(self, key: str) -> int:
        value = self.optional_integer(key)
        if value is None:
            raise ValueError(f"The property {key} of a {self.record} is not set")
        return value

    def optional_integer(self, key: str) -> int | None:
        value = self.properties.get(key)
        if value is None or (isinstance(value, int) and not isinstance(value, bool)):
            return value
        raise ValueError(f"The property {key} of a {self.record} is not an integer")

    def texts(self, key: str) -> tuple[str, ...]:
        value = self.properties.get(key)
        if not isinstance(value, list):
            raise ValueError(f"The property {key} of a {self.record} is not a list")
        texts: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise ValueError(f"The property {key} of a {self.record} holds an item that is not a text")
            texts.append(item)
        return tuple(texts)
