"""Resolvers of the fields of a schema change, an operation, an impact, an application, a step, a migration and a validation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub import lock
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
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationType,
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
)
from infrahub.core.schema_change.factory import (
    build_before_merge_data_change_reader,
    build_before_merge_out_of_date_reader,
    build_merge_application_repository,
    build_schema_change_version_resolver,
    build_staged_impact_data_change_reader,
    build_stored_branch_reader,
)
from infrahub.core.schema_change.failing_node_filter import FailingNodeKey, FailingNodeScope, FailingNodeViewFilter
from infrahub.core.schema_change.history_reader import PageSelection, SchemaOperationKey, StoredSchemaOperation
from infrahub.core.schema_change.operations import build_schema_change_name
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import InitializationError, PermissionDeniedError, ServiceUnavailableError, ValidationError
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.log import get_logger
from infrahub.tasks.registry import WorkerBranchRegistryReloader

if TYPE_CHECKING:
    from datetime import datetime

    from aiodataloader import DataLoader
    from graphql import GraphQLResolveInfo
    from pydantic import JsonValue

    from infrahub.core.models import SchemaItemCause
    from infrahub.core.schema_change.failing_node_filter import FailingNodesOfViewer
    from infrahub.core.schema_change.history_reader import SchemaChangeHistoryEntry, SchemaChangeValidationPage
    from infrahub.core.schema_change.merge_application_repository import MergeApplicationRepository
    from infrahub.core.schema_change.models import (
        CausedValidation,
        SchemaChange,
        SchemaChangeApplication,
        SchemaChangeImpact,
        SchemaChangeMigration,
        SchemaChangeStep,
        StoredLeftOutOperation,
    )
    from infrahub.graphql.initialization import GraphqlContext
    from infrahub.graphql.loaders.schema_change import SchemaChangeLoaders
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
    default_branch: str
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


def build_schema_change_node(
    entry: SchemaChangeHistoryEntry, loaders: SchemaChangeLoaders, default_branch: str
) -> SchemaChangeNodeValue:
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
        default_branch=default_branch,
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


@dataclass(frozen=True)
class SchemaChangeKindCountNodeValue:
    """The number of nodes of one kind that a planned migration would change, as its GraphQL node reads it."""

    kind: str
    node_count: int
    deleted_count: int


@dataclass(frozen=True)
class SchemaChangeCauseNodeValue:
    """One operation that caused a migration or a validation, as its GraphQL node reads it."""

    position: int
    cause: str


@dataclass(frozen=True)
class SchemaChangeInvalidOperationNodeValue:
    """One operation of a staged schema change that no longer fits its branch, as its GraphQL node reads it."""

    position: int
    reason: str
    current_value: JsonValue


@dataclass(frozen=True)
class SchemaChangeMigrationNodeValue:
    """A migration record as its GraphQL node reads it."""

    id: str
    position: int
    migration_name: str
    path: str
    path_type: str
    schema_kind: str
    field_name: str | None
    property_name: str | None
    status: str
    errors: list[str]
    updated_at: datetime | None
    kind_counts: list[SchemaChangeKindCountNodeValue] | None
    kind_counts_unknown_reason: str | None
    causes: list[SchemaChangeCauseNodeValue]


def _migration_to_graphql(
    migration: SchemaChangeMigration, causes: tuple[SchemaItemCause, ...]
) -> SchemaChangeMigrationNodeValue:
    path = SchemaPath(
        path_type=migration.path_type,
        schema_kind=migration.schema_kind,
        field_name=migration.field_name,
        property_name=migration.property_name,
    )
    return SchemaChangeMigrationNodeValue(
        id=migration.uuid,
        position=migration.position,
        migration_name=migration.migration_name,
        path=path.get_path(),
        path_type=migration.path_type.value,
        schema_kind=migration.schema_kind,
        field_name=migration.field_name,
        property_name=migration.property_name,
        status=migration.status.value,
        errors=list(migration.errors),
        updated_at=_to_datetime(migration.updated_at),
        kind_counts=None
        if migration.kind_counts_unknown_reason is not None
        else [
            SchemaChangeKindCountNodeValue(
                kind=entry.kind, node_count=entry.node_count, deleted_count=entry.deleted_count
            )
            for entry in migration.kind_counts
        ],
        kind_counts_unknown_reason=(
            migration.kind_counts_unknown_reason.value if migration.kind_counts_unknown_reason is not None else None
        ),
        causes=_causes_to_graphql(causes=causes),
    )


def _causes_to_graphql(causes: tuple[SchemaItemCause, ...]) -> list[SchemaChangeCauseNodeValue]:
    return [SchemaChangeCauseNodeValue(position=cause.operation_position, cause=cause.cause.value) for cause in causes]


@dataclass(frozen=True)
class SchemaChangeApplicationNodeValue:
    """An application as its GraphQL node reads it, with the loaders of its request."""

    id: str
    type: str
    status: str
    target_branch: str
    source_branch: str | None
    branched_from: datetime | None
    at: datetime | None
    error: str | None
    created_at: datetime | None
    updated_at: datetime | None
    default_branch: str
    loaders: SchemaChangeLoaders

    @property
    def failing_node_scope(self) -> FailingNodeScope:
        """Where the failing nodes of the validations of the application are read and checked.

        The validations read the target branch of the application, which holds the data of the default branch too, so
        the viewer needs the permission on both; they are one branch for a merge. The rollback of a merge deletes
        from the default branch the nodes that the merged branch created, so for a merge a node that the default branch
        does not hold is read on the merged branch, where the viewer then needs the permission too.
        """
        return FailingNodeScope(
            branch=self.target_branch,
            permission_branches=tuple(dict.fromkeys([self.default_branch, self.target_branch])),
            fallback_branches=(self.source_branch,) if self.source_branch is not None else (),
        )


def build_schema_change_application_node(
    application: SchemaChangeApplication, loaders: SchemaChangeLoaders, default_branch: str
) -> SchemaChangeApplicationNodeValue:
    return SchemaChangeApplicationNodeValue(
        id=application.uuid,
        type=application.application_type.value,
        status=application.status.value,
        target_branch=application.target_branch,
        source_branch=application.source_branch,
        branched_from=_to_datetime(application.branched_from),
        at=_to_datetime(application.at),
        error=application.error,
        created_at=_to_datetime(application.created_at),
        updated_at=_to_datetime(application.updated_at),
        default_branch=default_branch,
        loaders=loaders,
    )


async def get_latest_application_node(
    *, repository: MergeApplicationRepository, branch: str, loaders: SchemaChangeLoaders, default_branch: str
) -> SchemaChangeApplicationNodeValue | None:
    """Return the latest application of a branch that the repository holds, if there is one.

    Args:
        repository: The repository of the type of application to read: the merges or the rebases.

    """
    application = await repository.get_latest_merge_summary(branch=branch)
    if application is None:
        return None
    return build_schema_change_application_node(application=application, loaders=loaders, default_branch=default_branch)


@dataclass(frozen=True)
class SchemaChangeImpactNodeValue:
    """An impact as its GraphQL node reads it, with the loaders of its request."""

    impact: SchemaChangeImpact
    loaders: SchemaChangeLoaders
    default_branch: str

    @property
    def id(self) -> str:
        return self.impact.uuid

    @property
    def refusals(self) -> list[str]:
        return list(self.impact.refusals)

    @property
    def impact_type(self) -> str:
        return self.impact.impact_type.value

    @property
    def status(self) -> str:
        return self.impact.status.value

    @property
    def stage(self) -> str | None:
        return self.impact.stage

    @property
    def calculated_at(self) -> datetime:
        return Timestamp(self.impact.calculated_at).to_datetime()

    @property
    def calculated_by(self) -> str:
        return self.impact.calculated_by

    @property
    def task_id(self) -> str | None:
        return self.impact.task_id

    @property
    def error(self) -> str | None:
        return self.impact.error

    @property
    def invalid_operations(self) -> list[SchemaChangeInvalidOperationNodeValue]:
        return [
            SchemaChangeInvalidOperationNodeValue(
                position=problem.position, reason=problem.reason.value, current_value=problem.current_value
            )
            for problem in self.impact.invalid_operations
        ]

    @property
    def schema_error(self) -> str | None:
        return self.impact.schema_error

    @property
    def branch(self) -> str:
        return self.impact.branch

    @property
    def failing_node_scope(self) -> FailingNodeScope:
        """A merge validates both branches and can name nodes added to the default branch after the fork."""
        if self.impact.impact_type == SchemaChangeImpactType.BEFORE_MERGE:
            return FailingNodeScope(
                branch=self.branch,
                permission_branches=(self.default_branch, self.branch),
            )
        return FailingNodeScope(branch=self.branch, permission_branches=(self.branch,))


def build_schema_change_impact_node(
    *, impact: SchemaChangeImpact, loaders: SchemaChangeLoaders, default_branch: str
) -> SchemaChangeImpactNodeValue:
    return SchemaChangeImpactNodeValue(impact=impact, loaders=loaders, default_branch=default_branch)


@dataclass(frozen=True)
class SchemaChangeStepNodeValue:
    """A step as its GraphQL node reads it, with the loaders of its request."""

    id: str
    position: int
    direction: str
    status: str
    at: datetime | None
    summary: str
    left_out_operations: tuple[StoredLeftOutOperation, ...]
    error: str | None
    target_version: int | None
    application: SchemaChangeApplicationNodeValue | None
    """Not set for a step of an impact."""

    failing_node_scope: FailingNodeScope
    """Where the failing nodes of the validations of the step are read and checked: as for its application or its impact."""

    loaders: SchemaChangeLoaders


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
        left_out_operations=step.left_out_operations,
        error=step.error,
        target_version=step.target_version,
        application=application,
        failing_node_scope=application.failing_node_scope,
        loaders=application.loaders,
    )


def _impact_step_to_graphql(step: SchemaChangeStep, impact: SchemaChangeImpactNodeValue) -> SchemaChangeStepNodeValue:
    return SchemaChangeStepNodeValue(
        id=step.uuid,
        position=step.position,
        direction=step.direction.value,
        status=step.status.value,
        at=_to_datetime(step.at),
        summary=step.summary,
        left_out_operations=step.left_out_operations,
        error=step.error,
        target_version=step.target_version,
        application=None,
        failing_node_scope=impact.failing_node_scope,
        loaders=impact.loaders,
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
    causes: list[SchemaChangeCauseNodeValue]
    failing_node_scope: FailingNodeScope
    loaders: SchemaChangeLoaders


def _validation_to_graphql(
    caused: CausedValidation, failing_node_scope: FailingNodeScope, loaders: SchemaChangeLoaders
) -> SchemaChangeValidationNodeValue:
    validation = caused.validation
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
        causes=_causes_to_graphql(causes=caused.causes),
        failing_node_scope=failing_node_scope,
        loaders=loaders,
    )


def _request_permissions(graphql_context: GraphqlContext) -> PermissionManager:
    try:
        return graphql_context.active_permissions
    except InitializationError as exc:
        # A request that carries no loaded permissions holds no grant, which is a denial.
        log.warning("No permission manager was loaded for the request, refusing the read of failing nodes")
        raise PermissionDeniedError from exc


def _failing_nodes_to_graphql(of_viewer: FailingNodesOfViewer, page: PageArguments) -> dict[str, Any]:
    return {
        "total": of_viewer.total,
        "count": len(of_viewer.nodes),
        "hidden_count": of_viewer.hidden_count,
        "edges": [
            {
                "node": {
                    "id": node.id,
                    "kind": node.kind,
                    "display_label": node.display_label,
                    "detail": node.detail,
                }
            }
            for node in of_viewer.nodes[page.offset : page.offset + page.limit]
        ],
    }


def _step_schema_change_to_graphql(schema_change: SchemaChange) -> dict[str, Any]:
    return {
        "id": schema_change.uuid,
        "name": _schema_change_name(schema_change=schema_change),
        "version": schema_change.version,
        "branch": schema_change.branch,
        "status": schema_change.status.value,
    }


def _page_selection(info: GraphQLResolveInfo) -> PageSelection:
    fields = extract_graphql_fields(info)
    if "edges" not in fields:
        return PageSelection.COUNT
    if "causes" in fields["edges"].get("node", {}):
        return PageSelection.RECORDS_WITH_CAUSES
    return PageSelection.RECORDS


async def schema_change_operations_resolver(
    parent: SchemaChangeNodeValue,
    info: GraphQLResolveInfo,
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
    operation_page = await parent.loaders.operations(
        selection=_page_selection(info), limit=page.limit, offset=page.offset
    ).load(parent.id)
    return {
        "count": operation_page.count,
        "edges": [
            {"node": _operation_to_graphql(stored=stored, schema_change_id=parent.id, loaders=parent.loaders)}
            for stored in operation_page.operations
        ],
    }


async def schema_change_steps_resolver(
    parent: SchemaChangeNodeValue,
    info: GraphQLResolveInfo,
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
    step_page = await parent.loaders.schema_change_steps(
        selection=_page_selection(info), limit=page.limit, offset=page.offset
    ).load(parent.id)
    return {
        "count": step_page.count,
        "edges": [
            {
                "node": _step_to_graphql(
                    step=entry.step,
                    application=build_schema_change_application_node(
                        application=entry.application, loaders=parent.loaders, default_branch=parent.default_branch
                    ),
                )
            }
            for entry in step_page.steps
        ],
    }


async def schema_change_impact_resolver(
    parent: SchemaChangeNodeValue,
    info: GraphQLResolveInfo,  # noqa: ARG001
) -> SchemaChangeImpactNodeValue | None:
    """Resolve the impact of a schema change, or nothing when it has none."""
    if parent.status != SchemaChangeStatus.STAGED.value:
        return None
    impact = await parent.loaders.impacts().load(parent.id)
    if impact is None:
        return None
    return build_schema_change_impact_node(impact=impact, loaders=parent.loaders, default_branch=parent.default_branch)


async def schema_change_expected_version_resolver(
    parent: SchemaChangeNodeValue,
    info: GraphQLResolveInfo,
) -> int | None:
    """Resolve the version that an apply of a staged schema change would assign now, or nothing when it is not staged.

    The branch is read from the database, because a rebase on another worker changes the `branched_from` that the
    version of a branch with no applied schema change depends on.

    Raises:
        BranchNotFoundError: When the database does not hold the branch of the schema change.

    """
    if parent.status != SchemaChangeStatus.STAGED.value:
        return None
    graphql_context: GraphqlContext = info.context
    async with graphql_context.db.start_session(read_only=True) as db:
        branch = await build_stored_branch_reader(db=db).get_branch(name=parent.branch)
        version_resolver = build_schema_change_version_resolver(db=db, default_branch_name=parent.default_branch)
        next_version = await version_resolver.resolve_next(branch=branch)
    return next_version.version


async def schema_change_impact_merge_application_resolver(
    parent: SchemaChangeImpactNodeValue,
    info: GraphQLResolveInfo,
) -> SchemaChangeApplicationNodeValue | None:
    """Resolve the latest merge of the branch only for a pre-merge result."""
    if parent.impact.impact_type != SchemaChangeImpactType.BEFORE_MERGE:
        return None
    graphql_context: GraphqlContext = info.context
    async with graphql_context.db.start_session(read_only=True) as db:
        return await get_latest_application_node(
            repository=build_merge_application_repository(db=db),
            branch=parent.branch,
            loaders=parent.loaders,
            default_branch=parent.default_branch,
        )


async def schema_change_impact_out_of_date_resolver(
    parent: SchemaChangeImpactNodeValue,
    info: GraphQLResolveInfo,
) -> bool | None:
    """Resolve whether the inputs of a completed schema calculation changed."""
    if parent.impact.status != SchemaChangeImpactStatus.DONE:
        return None
    graphql_context: GraphqlContext = info.context
    async with graphql_context.db.start_session(read_only=True) as db:
        if parent.impact.impact_type == SchemaChangeImpactType.BEFORE_MERGE:
            reader = build_before_merge_out_of_date_reader(db=db, default_branch_name=parent.default_branch)
            return await reader.read(impact=parent.impact)
        branch = await build_stored_branch_reader(db=db).get_branch(name=parent.branch)
    return parent.impact.is_out_of_date(
        schema_hash=branch.active_schema_hash.main, branched_from=branch.get_branched_from()
    )


async def schema_change_impact_data_changed_resolver(
    parent: SchemaChangeImpactNodeValue,
    info: GraphQLResolveInfo,
) -> bool | None:
    """Resolve whether data that a completed calculation read changed after the calculation.

    A staged impact reads the nodes of the kinds that its records name, on its branch and on the global branch. A
    before-merge result reads the branch-aware data of its branch and of the default branch. An impact whose
    calculation waits, runs or failed returns `None`.
    """
    if parent.impact.status != SchemaChangeImpactStatus.DONE:
        return None
    since = Timestamp(parent.impact.calculated_at)
    graphql_context: GraphqlContext = info.context
    async with graphql_context.db.start_session(read_only=True) as db:
        if parent.impact.impact_type == SchemaChangeImpactType.BEFORE_MERGE:
            reader = build_before_merge_data_change_reader(db=db, default_branch_name=parent.default_branch)
            return await reader.read(branch=parent.branch, since=since)
        data_change_reader = build_staged_impact_data_change_reader(
            db=db,
            schema_manager=registry.schema,
            lock_registry=lock.registry,
            registry_reloader=WorkerBranchRegistryReloader(db=db),
        )
        return await data_change_reader.read(impact_id=parent.id, branch=parent.branch, since=since)


async def _load_required[K, T](*, loader: DataLoader[K, T | None], key: K) -> T:
    value = await loader.load(key)
    # A new calculation or merge can delete the parent before its children are read.
    if value is None:
        raise ServiceUnavailableError("The schema change result is no longer available. Retry the query.")
    return value


async def schema_change_impact_steps_resolver(
    parent: SchemaChangeImpactNodeValue,
    info: GraphQLResolveInfo,
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve one page of the steps of an impact.

    Raises:
        ValidationError: When the limit or the offset is out of range.

    """
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_STEPS_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_STEPS_MAX_LIMIT,
    )
    step_page = await _load_required(
        loader=parent.loaders.impact_steps(selection=_page_selection(info), limit=page.limit, offset=page.offset),
        key=parent.id,
    )
    return {
        "count": step_page.count,
        "edges": [{"node": _impact_step_to_graphql(step=step, impact=parent)} for step in step_page.steps],
    }


async def schema_change_application_steps_resolver(
    parent: SchemaChangeApplicationNodeValue,
    info: GraphQLResolveInfo,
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
    step_page = await _load_required(
        loader=parent.loaders.steps(selection=_page_selection(info), limit=page.limit, offset=page.offset),
        key=parent.id,
    )
    return {
        "count": step_page.count,
        "edges": [{"node": _step_to_graphql(step=step, application=parent)} for step in step_page.steps],
    }


def _validation_page_to_graphql(
    *, page: SchemaChangeValidationPage, scope: FailingNodeScope, loaders: SchemaChangeLoaders
) -> dict[str, Any]:
    return {
        "count": page.count,
        "edges": [
            {"node": _validation_to_graphql(caused=caused, failing_node_scope=scope, loaders=loaders)}
            for caused in page.validations
        ],
    }


async def schema_change_impact_data_validations_resolver(
    parent: SchemaChangeImpactNodeValue,
    info: GraphQLResolveInfo,
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve the data validations of a pre-merge result in position order."""
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_VALIDATIONS_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT,
    )
    if parent.impact.impact_type != SchemaChangeImpactType.BEFORE_MERGE:
        return {"count": 0, "edges": []}
    validation_page = await _load_required(
        loader=parent.loaders.data_validations(selection=_page_selection(info), limit=page.limit, offset=page.offset),
        key=parent.id,
    )
    return _validation_page_to_graphql(page=validation_page, scope=parent.failing_node_scope, loaders=parent.loaders)


async def schema_change_final_validations_resolver(
    parent: SchemaChangeApplicationNodeValue,
    info: GraphQLResolveInfo,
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
    validation_page = await _load_required(
        loader=parent.loaders.final_validations(selection=_page_selection(info), limit=page.limit, offset=page.offset),
        key=parent.id,
    )
    return _validation_page_to_graphql(page=validation_page, scope=parent.failing_node_scope, loaders=parent.loaders)


async def schema_change_step_validations_resolver(
    parent: SchemaChangeStepNodeValue,
    info: GraphQLResolveInfo,
    limit: int | None = None,
    offset: int | None = None,
    constraint_name: str | None = None,
) -> dict[str, Any]:
    """Resolve one page of the validation records of a step, of one constraint when its name is given.

    Raises:
        ValidationError: When the limit or the offset is out of range.

    """
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_VALIDATIONS_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT,
    )
    validation_page = await _load_required(
        loader=parent.loaders.validations(
            selection=_page_selection(info), limit=page.limit, offset=page.offset, constraint_name=constraint_name
        ),
        key=parent.id,
    )
    return _validation_page_to_graphql(page=validation_page, scope=parent.failing_node_scope, loaders=parent.loaders)


async def schema_change_validation_failing_nodes_resolver(
    parent: SchemaChangeValidationNodeValue,
    info: GraphQLResolveInfo,
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve one page of the failing nodes of a validation that the viewer can view, with the totals.

    A node on a kind that the viewer cannot view, or that no branch of the scope holds, is counted and not returned.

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
    if not extract_graphql_fields(info).keys() & {"count", "hidden_count", "edges"}:
        total = await _load_required(loader=parent.loaders.failing_node_totals, key=parent.id)
        return {"total": total}

    graphql_context: GraphqlContext = info.context
    view_filter = FailingNodeViewFilter(
        db=graphql_context.db,
        node_manager=NodeManager,
        permission_manager=_request_permissions(graphql_context=graphql_context),
    )
    of_viewer = await _load_required(
        loader=parent.loaders.failing_nodes(view_filter=view_filter),
        key=FailingNodeKey(validation_id=parent.id, scope=parent.failing_node_scope),
    )
    return _failing_nodes_to_graphql(of_viewer=of_viewer, page=page)


async def schema_change_step_target_version_resolver(
    parent: SchemaChangeStepNodeValue,
    info: GraphQLResolveInfo,  # noqa: ARG001
) -> int | None:
    """Return the version predicted before a merge or assigned to the copy on the default branch."""
    if parent.application is None:
        return parent.target_version
    if (
        parent.application.type != SchemaChangeApplicationType.MERGE.value
        or parent.direction != SchemaChangeStepDirection.BRANCH_ON_DEFAULT.value
        or parent.status != SchemaChangeStepStatus.APPLIED.value
    ):
        return None
    # An applied step remains linked to its source until the merge writes the copies.
    change = await parent.loaders.step_schema_changes().load(parent.id)
    if change is None or change.branch != parent.application.target_branch:
        return None
    return change.version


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
    """Resolve the operations that a step did not apply, each with its reason."""
    return [
        {
            "reason": left_out.reason.value,
            "operation": _operation_to_graphql(
                stored=StoredSchemaOperation(position=left_out.position, operation=left_out.operation),
                schema_change_id=None,
                loaders=parent.loaders,
            ),
        }
        for left_out in parent.left_out_operations
    ]


async def schema_change_migrations_resolver(
    parent: SchemaChangeStepNodeValue,
    info: GraphQLResolveInfo,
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
    migration_page = await _load_required(
        loader=parent.loaders.migrations(selection=_page_selection(info), limit=page.limit, offset=page.offset),
        key=parent.id,
    )
    return {
        "count": migration_page.count,
        "edges": [
            {"node": _migration_to_graphql(migration=caused.migration, causes=caused.causes)}
            for caused in migration_page.migrations
        ],
    }


async def schema_change_operation_migrations_resolver(
    parent: SchemaChangeOperationNodeValue,
    info: GraphQLResolveInfo,
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    """Resolve one page of the migration records that an operation of a schema change caused, with the cause of each.

    The page holds the records of the applications of the schema change, then the planned records of its impact. An
    operation that a step left out has an empty page.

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
    link_page = await parent.loaders.operation_migrations(
        selection=_page_selection(info), limit=page.limit, offset=page.offset
    ).load(SchemaOperationKey(schema_change_id=parent.schema_change_id, position=parent.position))
    return {
        "count": link_page.count,
        "edges": [
            {"cause": link.cause.value, "node": _migration_to_graphql(migration=link.migration, causes=link.causes)}
            for link in link_page.links
        ],
    }
