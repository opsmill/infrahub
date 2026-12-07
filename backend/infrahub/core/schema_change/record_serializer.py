from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeEdgeType,
    SchemaChangeImpactType,
    SchemaChangeLeftOutReason,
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
    SchemaOperationMigrationLink,
)
from infrahub.core.schema_change.operations import SchemaOperation

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

    from infrahub.core.models import SchemaItemCause
    from infrahub.core.query import CypherValue

type RecordProperty = str | int | list[str]
type RecordProperties = dict[str, RecordProperty]


class MigrationCauseProperties(TypedDict):
    operation_position: int
    cause: str


class MigrationCreateParameter(TypedDict):
    """One migration record to create: its properties, and its causes, which a vertex property cannot hold."""

    properties: RecordProperties
    causes: list[MigrationCauseProperties]


class ValidationCreateParameter(TypedDict):
    """One validation record to create: its properties, and its causes, which a vertex property cannot hold."""

    properties: RecordProperties
    causes: list[MigrationCauseProperties]


@dataclass(frozen=True)
class StoredLeftOutOperation:
    """One operation of a schema change that a step did not apply, with its position in that schema change."""

    position: int
    operation: SchemaOperation
    reason: SchemaChangeLeftOutReason


STORED_OPERATION_TEXT_FIELDS = ("operation_type", "kind", "node_type", "section", "element_name", "property_name")
STORED_OPERATION_JSON_FIELDS = ("value", "previous_value")


class SchemaChangeRecordSerializer:
    """Turn a schema change record into the properties a query writes, and the properties a query returns into a record.

    A field that is `None` is a property that is not set, so a text property can hold any text.
    `value` and `previous_value` of an operation are JSON text, so the JSON value `null` is apart
    from a value that is not set. A list field is always a property, an empty list when it holds nothing.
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
                "branch": record.branch,
                "application_type": record.application_type.value,
                "source_branch": record.source_branch,
                "branched_from": record.branched_from,
                "status": record.status.value,
                "at": record.at,
                "error": record.error,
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
            branch=reader.text("branch"),
            application_type=SchemaChangeApplicationType(reader.text("application_type")),
            source_branch=reader.optional_text("source_branch"),
            branched_from=reader.optional_text("branched_from"),
            status=SchemaChangeApplicationStatus(reader.text("status")),
            at=reader.text("at"),
            error=reader.optional_text("error"),
            created_at=reader.text("created_at"),
            created_by=reader.text("created_by"),
            updated_at=reader.text("updated_at"),
            updated_by=reader.text("updated_by"),
        )

    def step_to_properties(self, record: SchemaChangeStep) -> RecordProperties:
        return _without_unset(
            {
                "uuid": record.uuid,
                "position": record.position,
                "direction": record.direction.value,
                "status": record.status.value,
                "at": record.at,
                "summary": record.summary,
                "source_schema_change_id": record.source_schema_change_id,
                "left_out_operations": record.left_out_operations,
                "error": record.error,
                "created_at": record.created_at,
                "updated_at": record.updated_at,
            }
        )

    def step_from_properties(self, properties: Mapping[str, CypherValue]) -> SchemaChangeStep:
        """Build a step from the properties of its vertex.

        Raises:
            ValueError: When a property is missing or holds a value of another type.

        """
        reader = _PropertyReader(record=SchemaChangeStep.__name__, properties=properties)
        return SchemaChangeStep(
            uuid=reader.text("uuid"),
            position=reader.integer("position"),
            direction=SchemaChangeStepDirection(reader.text("direction")),
            status=SchemaChangeStepStatus(reader.text("status")),
            at=reader.optional_text("at"),
            summary=reader.text("summary"),
            source_schema_change_id=reader.text("source_schema_change_id"),
            left_out_operations=reader.text("left_out_operations"),
            error=reader.optional_text("error"),
            created_at=reader.text("created_at"),
            updated_at=reader.text("updated_at"),
        )

    def left_out_operations_from_text(self, text: str) -> tuple[StoredLeftOutOperation, ...]:
        """Build the operations that a step did not apply from the JSON text that the step stores.

        Each operation is read in the format of a stored operation, where `value` and `previous_value` are JSON text.

        Raises:
            ValueError: When the text is not a JSON list of entries that each hold a position, an operation and a reason.

        """
        entries: JsonValue = json.loads(text)
        if not isinstance(entries, list):
            raise ValueError("The left-out operations of a SchemaChangeStep are not a list")
        return tuple(_read_left_out_operation(entry=entry) for entry in entries)

    def left_out_operations_to_text(self, left_out: Sequence[StoredLeftOutOperation]) -> str:
        """Build the JSON text that a step stores for the operations that it did not apply, in the order given.

        Each operation is written in the format of a stored operation, where `value` and `previous_value` are JSON text.
        """
        entries: list[dict[str, int | str | RecordProperties]] = []
        for entry in left_out:
            properties = self.operation_to_properties(
                record=self.operation_to_record(
                    uuid="", position=entry.position, operation=entry.operation, created_at="", created_by=""
                )
            )
            stored_operation: RecordProperties = {
                key: properties[key]
                for key in (*STORED_OPERATION_TEXT_FIELDS, *STORED_OPERATION_JSON_FIELDS)
                if key in properties
            }
            entries.append({"position": entry.position, "operation": stored_operation, "reason": entry.reason.value})
        return json.dumps(entries)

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
                "created_at": record.created_at,
                "updated_at": record.updated_at,
            }
        )

    def migration_from_properties(self, properties: Mapping[str, CypherValue]) -> SchemaChangeMigration:
        """Build a migration record from the properties of its vertex.

        Raises:
            ValueError: When a property is missing or holds a value of another type.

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
            created_at=reader.text("created_at"),
            updated_at=reader.text("updated_at"),
        )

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

    def validation_from_properties(self, properties: Mapping[str, CypherValue]) -> SchemaChangeValidation:
        """Build a validation record from the properties of its vertex.

        Raises:
            ValueError: When a property is missing or holds a value of another type, or when the two lists of
                failing nodes do not have the same length.

        """
        reader = _PropertyReader(record=SchemaChangeValidation.__name__, properties=properties)
        failing_node_ids = reader.texts("failing_node_ids")
        failing_node_details = reader.texts("failing_node_details")
        if len(failing_node_ids) != len(failing_node_details):
            raise ValueError(
                f"The properties failing_node_ids and failing_node_details of a {SchemaChangeValidation.__name__} "
                "do not have the same length"
            )
        return SchemaChangeValidation(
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
            failing_node_ids=failing_node_ids,
            failing_node_details=failing_node_details,
            created_at=reader.text("created_at"),
        )

    def impact_to_properties(self, record: SchemaChangeImpact) -> RecordProperties:
        return _without_unset(
            {
                "uuid": record.uuid,
                "impact_type": record.impact_type.value,
                "branch": record.branch,
                "calculated_at": record.calculated_at,
                "calculated_by": record.calculated_by,
                "branch_version": record.branch_version,
                "default_branch_version": record.default_branch_version,
                "branched_from": record.branched_from,
                "resolutions_hash": record.resolutions_hash,
                "refusals": list(record.refusals),
            }
        )

    def impact_from_properties(self, properties: Mapping[str, CypherValue]) -> SchemaChangeImpact:
        """Build an impact from the properties of its vertex.

        Raises:
            ValueError: When a property is missing or holds a value of another type.

        """
        reader = _PropertyReader(record=SchemaChangeImpact.__name__, properties=properties)
        return SchemaChangeImpact(
            uuid=reader.text("uuid"),
            impact_type=SchemaChangeImpactType(reader.text("impact_type")),
            branch=reader.text("branch"),
            calculated_at=reader.text("calculated_at"),
            calculated_by=reader.text("calculated_by"),
            branch_version=reader.optional_integer("branch_version"),
            default_branch_version=reader.optional_integer("default_branch_version"),
            branched_from=reader.text("branched_from"),
            resolutions_hash=reader.text("resolutions_hash"),
            refusals=reader.texts("refusals"),
        )

    def migration_to_create_parameter(
        self, record: SchemaChangeMigration, causes: Sequence[SchemaItemCause]
    ) -> MigrationCreateParameter:
        return MigrationCreateParameter(
            properties=self.migration_to_properties(record=record),
            causes=[
                MigrationCauseProperties(operation_position=cause.operation_position, cause=cause.cause.value)
                for cause in causes
            ],
        )

    def validation_to_create_parameter(
        self, record: SchemaChangeValidation, causes: Sequence[SchemaItemCause]
    ) -> ValidationCreateParameter:
        return ValidationCreateParameter(
            properties=self.validation_to_properties(record=record),
            causes=[
                MigrationCauseProperties(operation_position=cause.operation_position, cause=cause.cause.value)
                for cause in causes
            ],
        )

    def migration_link_from_properties(
        self, link_properties: Mapping[str, CypherValue], migration_properties: Mapping[str, CypherValue]
    ) -> SchemaOperationMigrationLink:
        """Build a link from the properties of its edge and those of the migration record at its end.

        Raises:
            ValueError: When a property is missing or holds a value of another type.

        """
        reader = _PropertyReader(
            record=SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_MIGRATION.value, properties=link_properties
        )
        return SchemaOperationMigrationLink(
            cause=SchemaOperationCause(reader.text("cause")),
            migration=self.migration_from_properties(properties=migration_properties),
        )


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

    fields: dict[str, JsonValue] = {
        key: stored_operation[key] for key in STORED_OPERATION_TEXT_FIELDS if stored_operation.get(key) is not None
    }
    for key in STORED_OPERATION_JSON_FIELDS:
        json_text = stored_operation.get(key)
        if json_text is None:
            continue
        if not isinstance(json_text, str):
            raise ValueError(f"The {key} of a left-out operation of a SchemaChangeStep is not a JSON text")
        fields[key] = json.loads(json_text)
    return StoredLeftOutOperation(
        position=position,
        operation=SchemaOperation.model_validate(fields),
        reason=SchemaChangeLeftOutReason(reason),
    )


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
