"""Resolvers of the fields of a schema change, an operation, an application and a step that read through the request loaders."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_APPLICATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_APPLICATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_OPERATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_STEPS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_STEPS_MAX_LIMIT,
)
from infrahub.core.schema_change.history_reader import SchemaOperationKey, StoredSchemaOperation
from infrahub.core.schema_change.operations import build_schema_change_name
from infrahub.core.schema_change.record_serializer import SchemaChangeRecordSerializer
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import ValidationError

if TYPE_CHECKING:
    from datetime import datetime

    from graphql import GraphQLResolveInfo
    from pydantic import JsonValue

    from infrahub.core.schema_change.history_reader import SchemaChangeHistoryEntry
    from infrahub.core.schema_change.models import (
        SchemaChange,
        SchemaChangeApplication,
        SchemaChangeMigration,
        SchemaChangeStep,
    )
    from infrahub.graphql.loaders.schema_change import SchemaChangeLoaders


@dataclass(frozen=True)
class PageArguments:
    limit: int
    offset: int


def validate_page_arguments(
    *, limit: int | None, offset: int | None, default_limit: int, max_limit: int
) -> PageArguments:
    """Return the page that the arguments ask for, with the default limit when none is given.

    Raises:
        ValidationError: When the limit is below 1 or above `max_limit`, or the offset is below 0.

    """
    page_limit = default_limit if limit is None else limit
    page_offset = 0 if offset is None else offset
    if page_limit < 1:
        raise ValidationError("limit must be >= 1")
    if page_limit > max_limit:
        raise ValidationError(f"limit must be <= {max_limit}")
    if page_offset < 0:
        raise ValidationError("offset must be >= 0")
    return PageArguments(limit=page_limit, offset=page_offset)


@dataclass(frozen=True)
class SchemaChangeNodeValue:
    """A schema change as its GraphQL node reads it, with the loaders of its request."""

    id: str
    name: str
    summary: str
    version: int | None
    status: str
    source: str
    branch: str
    created_at: datetime | None
    updated_at: datetime | None
    applied_at: datetime | None
    parent: dict[str, Any] | None
    loaders: SchemaChangeLoaders


def _to_datetime(value: str | None) -> datetime | None:
    return Timestamp(value).to_datetime() if value is not None else None


def _schema_change_name(schema_change: SchemaChange) -> str:
    return build_schema_change_name(version=schema_change.version, summary=schema_change.summary)


def _parent_to_graphql(parent: SchemaChange) -> dict[str, Any]:
    return {
        "id": parent.uuid,
        "name": _schema_change_name(schema_change=parent),
        "version": parent.version,
        "branch": parent.branch,
    }


def build_schema_change_node(entry: SchemaChangeHistoryEntry, loaders: SchemaChangeLoaders) -> SchemaChangeNodeValue:
    schema_change = entry.schema_change
    return SchemaChangeNodeValue(
        id=schema_change.uuid,
        name=_schema_change_name(schema_change=schema_change),
        summary=schema_change.summary,
        version=schema_change.version,
        status=schema_change.status.value,
        source=schema_change.source.value,
        branch=schema_change.branch,
        created_at=_to_datetime(schema_change.created_at),
        updated_at=_to_datetime(schema_change.updated_at),
        applied_at=_to_datetime(schema_change.applied_at),
        parent=_parent_to_graphql(parent=entry.parent) if entry.parent is not None else None,
        loaders=loaders,
    )


@dataclass(frozen=True)
class SchemaChangeOperationNodeValue:
    """An operation as its GraphQL node reads it, with the ID of its schema change and the loaders of its request."""

    schema_change_id: str | None
    """Not set for an operation that a step left out, which is read from the step and caused no migration."""

    position: int
    operation_type: str
    kind: str
    node_type: str | None
    section: str | None
    element_name: str | None
    property_name: str | None
    value: JsonValue
    previous_value: JsonValue
    loaders: SchemaChangeLoaders


def _operation_to_graphql(
    stored: StoredSchemaOperation, schema_change_id: str | None, loaders: SchemaChangeLoaders
) -> SchemaChangeOperationNodeValue:
    operation = stored.operation
    return SchemaChangeOperationNodeValue(
        schema_change_id=schema_change_id,
        position=stored.position,
        operation_type=operation.operation_type.value,
        kind=operation.kind,
        node_type=operation.node_type.value if operation.node_type is not None else None,
        section=operation.section.value if operation.section is not None else None,
        element_name=operation.element_name,
        property_name=operation.property_name,
        value=operation.value,
        previous_value=operation.previous_value,
        loaders=loaders,
    )


def _migration_to_graphql(migration: SchemaChangeMigration) -> dict[str, Any]:
    path = SchemaPath(
        path_type=migration.path_type,
        schema_kind=migration.schema_kind,
        field_name=migration.field_name,
        property_name=migration.property_name,
    )
    return {
        "id": migration.uuid,
        "position": migration.position,
        "migration_name": migration.migration_name,
        "path": path.get_path(),
        "path_type": migration.path_type.value,
        "schema_kind": migration.schema_kind,
        "field_name": migration.field_name,
        "property_name": migration.property_name,
        "status": migration.status.value,
        "errors": list(migration.errors),
        "updated_at": _to_datetime(migration.updated_at),
    }


@dataclass(frozen=True)
class SchemaChangeApplicationNodeValue:
    """An application as its GraphQL node reads it, with the loaders of its request."""

    id: str
    type: str
    status: str
    branch: str
    source_branch: str | None
    branched_from: datetime | None
    at: datetime | None
    error: str | None
    created_at: datetime | None
    updated_at: datetime | None
    loaders: SchemaChangeLoaders


def _application_to_graphql(
    application: SchemaChangeApplication, loaders: SchemaChangeLoaders
) -> SchemaChangeApplicationNodeValue:
    return SchemaChangeApplicationNodeValue(
        id=application.uuid,
        type=application.application_type.value,
        status=application.status.value,
        branch=application.branch,
        source_branch=application.source_branch,
        branched_from=_to_datetime(application.branched_from),
        at=_to_datetime(application.at),
        error=application.error,
        created_at=_to_datetime(application.created_at),
        updated_at=_to_datetime(application.updated_at),
        loaders=loaders,
    )


@dataclass(frozen=True)
class SchemaChangeStepNodeValue:
    """A step as its GraphQL node reads it, with the loaders of its request."""

    id: str
    position: int
    direction: str
    status: str
    at: datetime | None
    summary: str
    source_schema_change_id: str
    stored_left_out_operations: str
    """The JSON text that the step stores, which the resolver of the left-out operations reads."""

    error: str | None
    loaders: SchemaChangeLoaders


def _step_to_graphql(step: SchemaChangeStep, loaders: SchemaChangeLoaders) -> SchemaChangeStepNodeValue:
    return SchemaChangeStepNodeValue(
        id=step.uuid,
        position=step.position,
        direction=step.direction.value,
        status=step.status.value,
        at=_to_datetime(step.at),
        summary=step.summary,
        source_schema_change_id=step.source_schema_change_id,
        stored_left_out_operations=step.left_out_operations,
        error=step.error,
        loaders=loaders,
    )


def _step_schema_change_to_graphql(schema_change: SchemaChange) -> dict[str, Any]:
    return {
        "id": schema_change.uuid,
        "name": _schema_change_name(schema_change=schema_change),
        "version": schema_change.version,
        "branch": schema_change.branch,
        "status": schema_change.status.value,
    }


async def schema_change_operations_resolver(
    parent: SchemaChangeNodeValue,
    info: GraphQLResolveInfo,  # noqa: ARG001
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve one page of the operations of a schema change.

    Raises:
        ValidationError: When the limit or the offset is out of range.

    """
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_OPERATIONS_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT,
    )
    operation_page = await parent.loaders.operations(limit=page.limit, offset=page.offset).load(parent.id)
    return {
        "count": operation_page.count,
        "edges": [
            {"node": _operation_to_graphql(stored=stored, schema_change_id=parent.id, loaders=parent.loaders)}
            for stored in operation_page.operations
        ],
    }


async def schema_change_applications_resolver(
    parent: SchemaChangeNodeValue,
    info: GraphQLResolveInfo,  # noqa: ARG001
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve one page of the applications of a schema change.

    Raises:
        ValidationError: When the limit or the offset is out of range.

    """
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_APPLICATIONS_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_APPLICATIONS_MAX_LIMIT,
    )
    application_page = await parent.loaders.applications(limit=page.limit, offset=page.offset).load(parent.id)
    return {
        "count": application_page.count,
        "edges": [
            {"node": _application_to_graphql(application=application, loaders=parent.loaders)}
            for application in application_page.applications
        ],
    }


async def schema_change_steps_resolver(
    parent: SchemaChangeApplicationNodeValue,
    info: GraphQLResolveInfo,  # noqa: ARG001
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve one page of the steps of an application.

    Raises:
        ValidationError: When the limit or the offset is out of range.

    """
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_STEPS_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_STEPS_MAX_LIMIT,
    )
    step_page = await parent.loaders.steps(limit=page.limit, offset=page.offset).load(parent.id)
    return {
        "count": step_page.count,
        "edges": [{"node": _step_to_graphql(step=step, loaders=parent.loaders)} for step in step_page.steps],
    }


async def schema_change_step_schema_change_resolver(
    parent: SchemaChangeStepNodeValue,
    info: GraphQLResolveInfo,  # noqa: ARG001
) -> dict[str, Any] | None:
    """Resolve the schema change that a step is linked to, or nothing when it is linked to none."""
    schema_change = await parent.loaders.step_schema_changes().load(parent.id)
    if schema_change is None:
        return None
    return _step_schema_change_to_graphql(schema_change=schema_change)


def schema_change_step_left_out_operations_resolver(
    parent: SchemaChangeStepNodeValue,
    info: GraphQLResolveInfo,  # noqa: ARG001
) -> list[dict[str, Any]]:
    """Resolve the operations that a step did not apply, each with its reason.

    Raises:
        ValueError: When the left-out operations that the step stores cannot be read.

    """
    left_out_operations = SchemaChangeRecordSerializer().left_out_operations_from_text(
        text=parent.stored_left_out_operations
    )
    return [
        {
            "reason": left_out.reason.value,
            "operation": _operation_to_graphql(
                stored=StoredSchemaOperation(position=left_out.position, operation=left_out.operation),
                schema_change_id=None,
                loaders=parent.loaders,
            ),
        }
        for left_out in left_out_operations
    ]


async def schema_change_migrations_resolver(
    parent: SchemaChangeStepNodeValue,
    info: GraphQLResolveInfo,  # noqa: ARG001
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve one page of the migration records of a step.

    Raises:
        ValidationError: When the limit or the offset is out of range.

    """
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT,
    )
    migration_page = await parent.loaders.migrations(limit=page.limit, offset=page.offset).load(parent.id)
    return {
        "count": migration_page.count,
        "edges": [{"node": _migration_to_graphql(migration=migration)} for migration in migration_page.migrations],
    }


async def schema_change_operation_migrations_resolver(
    parent: SchemaChangeOperationNodeValue,
    info: GraphQLResolveInfo,  # noqa: ARG001
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve one page of the migration records that an operation of a schema change caused, with the cause of each.

    An operation that a step left out has an empty page.

    Raises:
        ValidationError: When the limit or the offset is out of range.

    """
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT,
    )
    if parent.schema_change_id is None:
        return {"count": 0, "edges": []}
    link_page = await parent.loaders.operation_migrations(limit=page.limit, offset=page.offset).load(
        SchemaOperationKey(schema_change_id=parent.schema_change_id, position=parent.position)
    )
    return {
        "count": link_page.count,
        "edges": [
            {"cause": link.cause.value, "node": _migration_to_graphql(migration=link.migration)}
            for link in link_page.links
        ],
    }
