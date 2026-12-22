from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.constants import GlobalPermissions
from infrahub.permissions import define_global_permission_from_branch

if TYPE_CHECKING:
    from ..initialization import GraphqlContext


def raise_for_schema_permission(graphql_context: GraphqlContext) -> None:
    """Raise when the account may not change the schema of the branch of the request.

    The GraphQL permission checker already requires `edit_default_branch` for a mutation on the default branch.

    Raises:
        PermissionDeniedError: When the account lacks `manage_schema` on the branch.

    """
    graphql_context.active_permissions.raise_for_permission(
        permission=define_global_permission_from_branch(
            permission=GlobalPermissions.MANAGE_SCHEMA, branch_name=graphql_context.branch.name
        )
    )
