"""Resolvers of the fields of a schema change, an operation, an application, a step and a validation that read through the request loaders."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import PermissionAction
from infrahub.core.constants.schema import DISPLAY_LABEL_ATTRIBUTE_NAME
from infrahub.core.manager import NodeManager
from infrahub.core.path import SchemaPath
from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_FAILING_NODES_DEFAULT_LIMIT,
    SCHEMA_CHANGE_FAILING_NODES_MAX_LIMIT,
    SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_OPERATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_STEPS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_STEPS_MAX_LIMIT,
    SCHEMA_CHANGE_VALIDATIONS_DEFAULT_LIMIT,
    SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT,
)
from infrahub.core.schema_change.history_reader import SchemaOperationKey, StoredSchemaOperation
from infrahub.core.schema_change.operations import build_schema_change_name
from infrahub.core.schema_change.record_serializer import SchemaChangeRecordSerializer
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import InitializationError, PermissionDeniedError, SchemaNotFoundError, ValidationError
from infrahub.graphql.loaders.schema_change import FailingNodeScope
from infrahub.log import get_logger
from infrahub.permissions.types import define_object_permission_from_branch

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime

    from graphql import GraphQLResolveInfo
    from pydantic import JsonValue

    from infrahub.core.query.node import NodeStoredLabels
    from infrahub.core.schema_change.history_reader import SchemaChangeHistoryEntry
    from infrahub.core.schema_change.models import (
        SchemaChange,
        SchemaChangeApplication,
        SchemaChangeMigration,
        SchemaChangeStep,
        SchemaChangeValidationSummary,
    )
    from infrahub.database import InfrahubDatabase
    from infrahub.graphql.initialization import GraphqlContext
    from infrahub.graphql.loaders.schema_change import LoadedFailingNodes, SchemaChangeLoaders
    from infrahub.permissions.manager import PermissionManager

log = get_logger()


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

    @property
    def failing_node_scope(self) -> FailingNodeScope:
        """Where the failing nodes of the validations of the application are read and checked.

        The validations read the branch of the application, which holds the data of the default branch too, so the
        viewer needs the permission on both; they are one branch for a merge.
        """
        return FailingNodeScope(
            branch=self.branch,
            permission_branches=tuple(dict.fromkeys([registry.default_branch, self.branch])),
        )


def build_schema_change_application_node(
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
    stored_left_out_operations: str
    """The JSON text that the step stores, which the resolver of the left-out operations reads."""

    error: str | None
    application: SchemaChangeApplicationNodeValue
    loaders: SchemaChangeLoaders

    @property
    def failing_node_scope(self) -> FailingNodeScope:
        """Where the failing nodes of the validations of the step are read and checked.

        The validations read the branch of the application, which holds the data of the default branch too, so the
        viewer needs the permission on both; they are one branch for a merge.
        """
        return self.application.failing_node_scope


def _step_to_graphql(
    step: SchemaChangeStep, application: SchemaChangeApplicationNodeValue
) -> SchemaChangeStepNodeValue:
    return SchemaChangeStepNodeValue(
        id=step.uuid,
        position=step.position,
        direction=step.direction.value,
        status=step.status.value,
        at=_to_datetime(step.at),
        summary=step.summary,
        stored_left_out_operations=step.left_out_operations,
        error=step.error,
        application=application,
        loaders=application.loaders,
    )


@dataclass(frozen=True)
class SchemaChangeValidationNodeValue:
    """A validation record as its GraphQL node reads it, with the scope of its failing nodes and the loaders of its request."""

    id: str
    position: int
    constraint_name: str
    path: str
    path_type: str
    schema_kind: str
    field_name: str | None
    property_name: str | None
    result: str
    error: str | None
    failing_node_scope: FailingNodeScope
    loaders: SchemaChangeLoaders


def _validation_to_graphql(
    validation: SchemaChangeValidationSummary, failing_node_scope: FailingNodeScope, loaders: SchemaChangeLoaders
) -> SchemaChangeValidationNodeValue:
    path = SchemaPath(
        path_type=validation.path_type,
        schema_kind=validation.schema_kind,
        field_name=validation.field_name,
        property_name=validation.property_name,
    )
    return SchemaChangeValidationNodeValue(
        id=validation.uuid,
        position=validation.position,
        constraint_name=validation.constraint_name,
        path=path.get_path(),
        path_type=validation.path_type.value,
        schema_kind=validation.schema_kind,
        field_name=validation.field_name,
        property_name=validation.property_name,
        result=validation.result.value,
        error=validation.error,
        failing_node_scope=failing_node_scope,
        loaders=loaders,
    )


@dataclass(frozen=True)
class ViewableFailingNode:
    kind: str
    display_label: str | None


@dataclass(frozen=True)
class ViewableFailingNodes:
    """What a viewer may read of a set of failing nodes; a node that neither field holds no longer exists."""

    nodes: Mapping[str, ViewableFailingNode]
    """The current kind and display label of each node on a kind that the viewer can view, by the ID of the node."""

    hidden_ids: frozenset[str]
    """The nodes on a kind that the viewer cannot view."""


class FailingNodeViewFilter:
    """Reads the current kind and display label of failing nodes, and keeps the nodes whose kind the viewer can view.

    The reads run in a read-only session that the filter opens, because the fields of one request resolve
    concurrently.
    """

    def __init__(
        self, db: InfrahubDatabase, node_manager: type[NodeManager], permission_manager: PermissionManager
    ) -> None:
        self.db = db
        self.node_manager = node_manager
        self.permission_manager = permission_manager

    async def filter(
        self, *, node_ids: Sequence[str], branch: str, permission_branches: Sequence[str]
    ) -> ViewableFailingNodes:
        """Return what the viewer may read of the nodes.

        A node is read on `branch` first, then on each of `permission_branches` until a branch holds it, so a node
        is only read on a branch where the permission is checked. Its kind is the one it has on the branch that
        holds it. The viewer can view a kind with the view permission on it on every branch of
        `permission_branches`.

        Args:
            branch: The branch whose data the validation of the nodes read.
            permission_branches: The branches on which the viewer needs the view permission; `branch` is one of
                them.

        """
        found = await self._read_stored_labels(
            node_ids=node_ids, branches=list(dict.fromkeys([branch, *permission_branches]))
        )
        viewable_kinds: dict[tuple[str, str], bool] = {}
        nodes: dict[str, ViewableFailingNode] = {}
        hidden_ids: set[str] = set()
        for node_id, (stored, read_branch) in found.items():
            kind_on_branch = (stored.kind, read_branch)
            if kind_on_branch not in viewable_kinds:
                viewable_kinds[kind_on_branch] = self._can_view(
                    kind=stored.kind, schema_branch=read_branch, permission_branches=permission_branches
                )
            if viewable_kinds[kind_on_branch]:
                nodes[node_id] = ViewableFailingNode(kind=stored.kind, display_label=stored.display_label)
            else:
                hidden_ids.add(node_id)
        return ViewableFailingNodes(nodes=nodes, hidden_ids=frozenset(hidden_ids))

    async def _read_stored_labels(
        self, node_ids: Sequence[str], branches: Sequence[str]
    ) -> dict[str, tuple[NodeStoredLabels, str]]:
        """Return the stored labels of each node that a branch holds, with the first branch that holds it."""
        found: dict[str, tuple[NodeStoredLabels, str]] = {}
        remaining = list(dict.fromkeys(node_ids))
        if not remaining:
            return found
        async with self.db.start_session(read_only=True) as db:
            for read_branch in branches:
                if not remaining:
                    break
                stored_labels = await self.node_manager.get_stored_labels(
                    db=db, ids=remaining, branch=read_branch, label_names=[DISPLAY_LABEL_ATTRIBUTE_NAME]
                )
                found.update({node_id: (stored, read_branch) for node_id, stored in stored_labels.items()})
                remaining = [node_id for node_id in remaining if node_id not in stored_labels]
        return found

    def _can_view(self, kind: str, schema_branch: str, permission_branches: Sequence[str]) -> bool:
        try:
            schema = self.db.schema.get(name=kind, branch=schema_branch, duplicate=False)
        except SchemaNotFoundError:
            # No permission can be checked on a kind that the schema does not hold, so its nodes stay hidden.
            return False
        return self.permission_manager.has_permissions(
            permissions=[
                define_object_permission_from_branch(
                    schema=schema, action=PermissionAction.VIEW, branch_name=permission_branch
                )
                for permission_branch in permission_branches
            ]
        )


def _request_permissions(graphql_context: GraphqlContext) -> PermissionManager:
    try:
        return graphql_context.active_permissions
    except InitializationError as exc:
        # A request that carries no loaded permissions holds no grant, which is a denial.
        log.warning("No permission manager was loaded for the request, refusing the read of failing nodes")
        raise PermissionDeniedError from exc


def _failing_nodes_to_graphql(loaded: LoadedFailingNodes, page: PageArguments) -> dict[str, Any]:
    stored = loaded.stored
    readable = [
        (node_id, detail)
        for node_id, detail in zip(stored.node_ids, stored.details, strict=True)
        if node_id not in loaded.viewable.hidden_ids
    ]
    edges: list[dict[str, Any]] = []
    for node_id, detail in readable[page.offset : page.offset + page.limit]:
        node = loaded.viewable.nodes.get(node_id)
        edges.append(
            {
                "node": {
                    "id": node_id,
                    "kind": node.kind if node is not None else None,
                    "display_label": node.display_label if node is not None else None,
                    "detail": detail if node is not None and detail else None,
                }
            }
        )
    return {
        "total": stored.total,
        "count": len(readable),
        "hidden_count": len(stored.node_ids) - len(readable),
        "edges": edges,
    }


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


async def schema_change_steps_resolver(
    parent: SchemaChangeNodeValue,
    info: GraphQLResolveInfo,  # noqa: ARG001
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve one page of the steps of a schema change, each with its application.

    Raises:
        ValidationError: When the limit or the offset is out of range.

    """
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_STEPS_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_STEPS_MAX_LIMIT,
    )
    step_page = await parent.loaders.schema_change_steps(limit=page.limit, offset=page.offset).load(parent.id)
    return {
        "count": step_page.count,
        "edges": [
            {
                "node": _step_to_graphql(
                    step=entry.step,
                    application=build_schema_change_application_node(
                        application=entry.application, loaders=parent.loaders
                    ),
                )
            }
            for entry in step_page.steps
        ],
    }


async def schema_change_application_steps_resolver(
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
        "edges": [{"node": _step_to_graphql(step=step, application=parent)} for step in step_page.steps],
    }


async def schema_change_final_validations_resolver(
    parent: SchemaChangeApplicationNodeValue,
    info: GraphQLResolveInfo,  # noqa: ARG001
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve one page of the validation records that hang from an application directly.

    Raises:
        ValidationError: When the limit or the offset is out of range.

    """
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_VALIDATIONS_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT,
    )
    validation_page = await parent.loaders.final_validations(limit=page.limit, offset=page.offset).load(parent.id)
    return {
        "count": validation_page.count,
        "edges": [
            {
                "node": _validation_to_graphql(
                    validation=validation, failing_node_scope=parent.failing_node_scope, loaders=parent.loaders
                )
            }
            for validation in validation_page.validations
        ],
    }


async def schema_change_step_validations_resolver(
    parent: SchemaChangeStepNodeValue,
    info: GraphQLResolveInfo,  # noqa: ARG001
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve one page of the validation records of a step.

    Raises:
        ValidationError: When the limit or the offset is out of range.

    """
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_VALIDATIONS_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT,
    )
    validation_page = await parent.loaders.validations(limit=page.limit, offset=page.offset).load(parent.id)
    return {
        "count": validation_page.count,
        "edges": [
            {
                "node": _validation_to_graphql(
                    validation=validation, failing_node_scope=parent.failing_node_scope, loaders=parent.loaders
                )
            }
            for validation in validation_page.validations
        ],
    }


async def schema_change_validation_failing_nodes_resolver(
    parent: SchemaChangeValidationNodeValue,
    info: GraphQLResolveInfo,
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve one page of the failing nodes of a validation that the viewer can view, with the totals.

    A node on a kind that the viewer cannot view is counted and not returned. A node that no longer exists is
    returned with its ID alone.

    Raises:
        ValidationError: When the limit or the offset is out of range.
        PermissionDeniedError: When the request holds no loaded permission.

    """
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_FAILING_NODES_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_FAILING_NODES_MAX_LIMIT,
    )
    graphql_context: GraphqlContext = info.context
    view_filter = FailingNodeViewFilter(
        db=graphql_context.db,
        node_manager=NodeManager,
        permission_manager=_request_permissions(graphql_context=graphql_context),
    )
    loaded = await parent.loaders.failing_nodes(scope=parent.failing_node_scope, view_filter=view_filter).load(
        parent.id
    )
    return _failing_nodes_to_graphql(loaded=loaded, page=page)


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
