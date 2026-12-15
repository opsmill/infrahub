from __future__ import annotations

from typing import TYPE_CHECKING, Any

from graphene import Field, Int, List, NonNull, String

from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_HISTORY_DEFAULT_LIMIT, SCHEMA_CHANGE_HISTORY_MAX_LIMIT
from infrahub.core.schema_change.enums import SchemaChangeStatus
from infrahub.core.schema_change.factory import build_merge_application_repository, build_schema_change_history_reader
from infrahub.exceptions import AuthorizationError
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.loaders.schema_change import SchemaChangeLoaders
from infrahub.graphql.resolvers.schema_change import (
    build_schema_change_application_node,
    build_schema_change_impact_node,
    build_schema_change_node,
    validate_page_arguments,
)
from infrahub.graphql.static_before_merge.loaders import StaticSchemaChangeLoaders
from infrahub.graphql.static_before_merge.scenarios import select_before_merge_scenario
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
            history_page = await reader.list_schema_changes(
                branch=branch_name, limit=page.limit, offset=page.offset, statuses=statuses, ids=ids
            )
            loaders = SchemaChangeLoaders(open_session=graphql_context.db.start_session)
            result["edges"] = [
                {"node": build_schema_change_node(entry=entry, loaders=loaders, default_branch=registry.default_branch)}
                for entry in history_page.entries
            ]
            result["count"] = history_page.count
        elif "count" in fields:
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
    description="Retrieve the schema changes of the branch of the request, the most recently created first.",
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
        merge = await build_merge_application_repository(db=db).get_latest_merge_application(
            source_branch=source_branch
        )
    if merge is None:
        return None
    return build_schema_change_application_node(
        application=merge.application,
        loaders=SchemaChangeLoaders(open_session=graphql_context.db.start_session),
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


async def infrahub_schema_change_before_merge_result_resolver(
    root: dict,  # noqa: ARG001
    info: GraphQLResolveInfo,
) -> SchemaChangeImpactNodeValue | None:
    """Resolve the example before-merge result that the name of the branch of the request picks.

    Raises:
        AuthorizationError: When the request has no authenticated account.

    """
    graphql_context: GraphqlContext = info.context
    if graphql_context.account_session is None or not graphql_context.account_session.authenticated:
        raise AuthorizationError("Authentication is required to perform this operation")

    scenario = select_before_merge_scenario(
        branch_name=graphql_context.branch.name, default_branch=registry.default_branch
    )
    if scenario is None:
        return None
    loaders = StaticSchemaChangeLoaders(records=scenario.records)
    merge_application = (
        build_schema_change_application_node(
            application=scenario.merge_application, loaders=loaders, default_branch=registry.default_branch
        )
        if scenario.merge_application is not None
        else None
    )
    return build_schema_change_impact_node(
        impact=scenario.impact,
        loaders=loaders,
        merge_application=merge_application,
        fixed_out_of_date=None if scenario.calculation_running else scenario.out_of_date,
    )


InfrahubSchemaChangeBeforeMergeResult = Field(
    InfrahubSchemaChangeImpact,
    description=(
        "Retrieve the stored before-merge result of the branch of the request. Null when none is stored. Requires an "
        "authenticated account. This build returns example results, picked by a keyword in the branch name."
    ),
    resolver=infrahub_schema_change_before_merge_result_resolver,
    required=False,
)
