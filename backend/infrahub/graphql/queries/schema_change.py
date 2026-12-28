from __future__ import annotations

from typing import TYPE_CHECKING, Any

from graphene import Field, Int, List, NonNull, String

from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_HISTORY_DEFAULT_LIMIT,
    SCHEMA_CHANGE_HISTORY_MAX_LIMIT,
)
from infrahub.core.schema_change.enums import SchemaChangeStatus
from infrahub.core.schema_change.factory import (
    build_before_merge_result_reader,
    build_merge_application_repository,
    build_rebase_application_repository,
    build_schema_change_history_reader,
)
from infrahub.exceptions import AuthorizationError
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.loaders.schema_change import SchemaChangeLoaders
from infrahub.graphql.resolvers.schema_change import (
    build_schema_change_impact_node,
    build_schema_change_node,
    get_latest_application_node,
    validate_page_arguments,
)
from infrahub.graphql.types.schema_change import (
    InfrahubSchemaChangeApplication,
    InfrahubSchemaChangeImpact,
    InfrahubSchemaChanges,
)
from infrahub.graphql.types.schema_change import SchemaChangeStatus as SchemaChangeStatusType

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo

    from infrahub.graphql.initialization import GraphqlContext
    from infrahub.graphql.resolvers.schema_change import SchemaChangeApplicationNodeValue, SchemaChangeImpactNodeValue


async def infrahub_schema_change_resolver(
    root: dict,  # noqa: ARG001
    info: GraphQLResolveInfo,
    limit: int | None = None,
    offset: int | None = None,
    status: list[str] | None = None,
    ids: list[str] | None = None,
) -> dict[str, Any]:
    """Resolve one page of the schema changes of the branch of the request.

    Raises:
        AuthorizationError: When the request has no authenticated account.
        ValidationError: When the limit or the offset is out of range.

    """
    graphql_context: GraphqlContext = info.context
    if graphql_context.account_session is None or not graphql_context.account_session.authenticated:
        raise AuthorizationError("Authentication is required to perform this operation")
    page = validate_page_arguments(
        limit=limit,
        offset=offset,
        default_limit=SCHEMA_CHANGE_HISTORY_DEFAULT_LIMIT,
        max_limit=SCHEMA_CHANGE_HISTORY_MAX_LIMIT,
    )
    statuses = [SchemaChangeStatus(value) for value in status] if status is not None else None
    branch_name = graphql_context.branch.name
    fields = extract_graphql_fields(info)

    result: dict[str, Any] = {}
    async with graphql_context.db.start_session(read_only=True) as db:
        reader = build_schema_change_history_reader(db=db)
        if "edges" in fields:
            entries = await reader.list_schema_change_entries(
                branch=branch_name, limit=page.limit, offset=page.offset, statuses=statuses, ids=ids
            )
            loaders = SchemaChangeLoaders(db=db)
            result["edges"] = [
                {"node": build_schema_change_node(entry=entry, loaders=loaders, default_branch=registry.default_branch)}
                for entry in entries
            ]
        if "count" in fields:
            result["count"] = await reader.count_schema_changes(branch=branch_name, statuses=statuses, ids=ids)

    return result


InfrahubSchemaChange = Field(
    InfrahubSchemaChanges,
    limit=Int(
        description=(
            f"Number of schema changes to return. Default {SCHEMA_CHANGE_HISTORY_DEFAULT_LIMIT}, "
            f"maximum {SCHEMA_CHANGE_HISTORY_MAX_LIMIT}, minimum 1."
        )
    ),
    offset=Int(description="Number of schema changes to skip. Minimum 0."),
    status=List(
        NonNull(SchemaChangeStatusType),
        description=(
            "Return only the schema changes with one of these statuses. An empty list returns no schema change."
        ),
    ),
    ids=List(
        NonNull(String),
        description=(
            "Return only the schema changes with one of these IDs. An ID of a schema change of another branch returns "
            "nothing. An empty list returns no schema change."
        ),
    ),
    description=(
        "Retrieve the schema changes of the branch of the request, the most recently applied first; a schema change "
        "that is not applied is placed at the time it was created."
    ),
    resolver=infrahub_schema_change_resolver,
    required=True,
)


async def infrahub_schema_change_merge_application_resolver(
    root: dict,  # noqa: ARG001
    info: GraphQLResolveInfo,
    source_branch: str,
) -> SchemaChangeApplicationNodeValue | None:
    """Resolve the application of the latest merge of a branch, whatever its status and the branch of the request.

    While a branch with this name exists, a merge from before the branch was created is not returned: it is the
    merge of an earlier branch with the same name.

    Raises:
        AuthorizationError: When the request has no authenticated account.

    """
    graphql_context: GraphqlContext = info.context
    if graphql_context.account_session is None or not graphql_context.account_session.authenticated:
        raise AuthorizationError("Authentication is required to perform this operation")

    async with graphql_context.db.start_session(read_only=True) as db:
        return await get_latest_application_node(
            repository=build_merge_application_repository(db=db),
            branch=source_branch,
            loaders=SchemaChangeLoaders(db=db),
            default_branch=registry.default_branch,
        )


InfrahubSchemaChangeMergeApplication = Field(
    InfrahubSchemaChangeApplication,
    source_branch=String(required=True, description="Name of the branch that was merged."),
    description=(
        "Retrieve the latest merge application of a branch: running, refused, failed, rolled back or applied. The "
        "result does not depend on the branch of the request. The applied application of a merged branch is "
        "returned after the branch is deleted. While a branch with this name exists, an application of an earlier "
        "branch with the same name is not returned. Null when no application is stored. Requires an authenticated "
        "account."
    ),
    resolver=infrahub_schema_change_merge_application_resolver,
    required=False,
)


async def infrahub_schema_change_rebase_application_resolver(
    root: dict,  # noqa: ARG001
    info: GraphQLResolveInfo,
    branch: str,
) -> SchemaChangeApplicationNodeValue | None:
    """Resolve the application of the latest rebase of a branch, whatever its status and the branch of the request.

    Raises:
        AuthorizationError: When the request has no authenticated account.

    """
    graphql_context: GraphqlContext = info.context
    if graphql_context.account_session is None or not graphql_context.account_session.authenticated:
        raise AuthorizationError("Authentication is required to perform this operation")

    async with graphql_context.db.start_session(read_only=True) as db:
        return await get_latest_application_node(
            repository=build_rebase_application_repository(db=db),
            branch=branch,
            loaders=SchemaChangeLoaders(db=db),
            default_branch=registry.default_branch,
        )


InfrahubSchemaChangeRebaseApplication = Field(
    InfrahubSchemaChangeApplication,
    branch=String(required=True, description="Name of the branch that was rebased."),
    description=(
        "Retrieve the latest rebase application of a branch: running, refused, failed, rolled back or applied. The "
        "result does not depend on the branch of the request. A branch holds at most one rebase application: each "
        "rebase removes the application of the earlier rebase when it starts. Null when the branch holds none, which "
        "is the case after an accepted rebase with no schema change to apply, after a rebase whose validations could "
        "not run, and after the branch is deleted. Requires an authenticated account."
    ),
    resolver=infrahub_schema_change_rebase_application_resolver,
    required=False,
)


async def infrahub_schema_change_before_merge_result_resolver(
    root: dict,  # noqa: ARG001
    info: GraphQLResolveInfo,
) -> SchemaChangeImpactNodeValue | None:
    """Resolve the current result without persisting a change when its worker stopped or never started.

    Raises:
        AuthorizationError: When the request has no authenticated account.

    """
    graphql_context: GraphqlContext = info.context
    if graphql_context.account_session is None or not graphql_context.account_session.authenticated:
        raise AuthorizationError("Authentication is required to perform this operation")

    if graphql_context.branch.is_default:
        return None

    async with graphql_context.db.start_session(read_only=True) as db:
        record = await build_before_merge_result_reader(db=db).read(branch=graphql_context.branch.name)
        if record is None:
            return None
        return build_schema_change_impact_node(
            impact=record, loaders=SchemaChangeLoaders(db=db), default_branch=registry.default_branch
        )


InfrahubSchemaChangeBeforeMergeResult = Field(
    InfrahubSchemaChangeImpact,
    description=(
        "Retrieve the stored before-merge result of the branch of the request. Null for the default branch or when "
        "none is stored. Requires an authenticated account. Even when the result is not refused, it does not cover "
        "data conflicts, which the Data check of the proposed change lists. No validator of a proposed change holds "
        "the outcome of the schema checks. If the previous result was complete when you requested the pipeline, "
        "wait for a different result ID. The pipeline can reuse a running calculation."
    ),
    resolver=infrahub_schema_change_before_merge_result_resolver,
    required=False,
)
