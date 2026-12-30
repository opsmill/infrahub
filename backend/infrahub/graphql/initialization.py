from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from starlette.background import BackgroundTasks

from infrahub.context import InfrahubContext
from infrahub.core import registry
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
from infrahub.core.ipam.utilization_reader import PrefixUtilizationReader
from infrahub.core.manager import NodeManager
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import InitializationError
from infrahub.graphql.registry import registry as graphql_registry
from infrahub.graphql.resolvers.account_metadata import AccountMetadataResolver
from infrahub.graphql.resolvers.hierarchy import HierarchyResolver
from infrahub.graphql.resolvers.many_relationship import ManyRelationshipResolver
from infrahub.graphql.resolvers.object_by_id import ObjectByIdResolver
from infrahub.graphql.resolvers.ownership import OwnershipGraphqlResolver
from infrahub.graphql.resolvers.prefix_utilization import PrefixUtilizationResolver
from infrahub.graphql.resolvers.single_relationship import SingleRelationshipResolver
from infrahub.permissions import PermissionManager
from infrahub.workers.dependencies import get_change_check

if TYPE_CHECKING:
    from graphql import GraphQLSchema
    from starlette.requests import HTTPConnection

    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext
    from infrahub.services import InfrahubServices


@dataclass
class GraphqlParams:
    schema: GraphQLSchema
    context: GraphqlContext


@dataclass
class GraphqlContext:
    db: InfrahubDatabase
    branch: Branch
    types: dict
    single_relationship_resolver: SingleRelationshipResolver
    many_relationship_resolver: ManyRelationshipResolver
    hierarchy_resolver: HierarchyResolver
    account_metadata_resolver: AccountMetadataResolver
    object_by_id_resolver: ObjectByIdResolver
    prefix_utilization_resolver: PrefixUtilizationResolver
    grouped_attribute_read_policy: GroupedAttributeReadPolicy
    ownership_resolver: OwnershipGraphqlResolver
    service: InfrahubServices | None = None
    at: Timestamp | None = None
    related_node_ids: set | None = None
    account_session: AccountSession | None = None
    permissions: PermissionManager | None = None
    background: BackgroundTasks | None = None
    request: HTTPConnection | None = None

    @property
    def active_account_session(self) -> AccountSession:
        """Return an account session or raise an error.

        Eventualy this property should be removed, that can be done after self.account_session is no longer optional

        Raises:
            InitializationError: When the GraphQL context does not contain an account session.

        """
        if self.account_session:
            return self.account_session
        raise InitializationError("GraphQLContext doesn't contain an account_session")

    @property
    def active_permissions(self) -> PermissionManager:
        """Return a permission manager or raise an error.

        This property should be removed, once self.account_session is no longer optional which will imply self.permissions will no longer be optional
        as well.

        Raises:
            InitializationError: When the GraphQL context does not contain permissions.

        """
        if self.permissions:
            return self.permissions
        raise InitializationError("GraphQLContext doesn't contain permissions")

    @property
    def active_service(self) -> InfrahubServices:
        if self.service:
            return self.service
        raise InitializationError("GraphQLContext doesn't contain a service")

    def get_context(self) -> InfrahubContext:
        return InfrahubContext.init(branch=self.branch, account=self.active_account_session)

    def to_event_context(self) -> EventContext:
        return self.get_context().to_event_context()

    @property
    def assigned_user_id(self) -> str:
        """Return the user ID to be used for assignments in this context."""
        if self.account_session and self.account_session.account_id:
            return self.account_session.account_id
        return SYSTEM_USER_ID


async def prepare_graphql_params(
    db: InfrahubDatabase,
    branch: Branch | str,
    at: Timestamp | str | None = None,
    account_session: AccountSession | None = None,
    request: HTTPConnection | None = None,
    service: InfrahubServices | None = None,
    include_query: bool = True,
    include_mutation: bool = True,
    include_subscription: bool = True,
    include_types: bool = True,
) -> GraphqlParams:
    branch = registry.get_branch_from_registry(branch=branch)
    schema_branch = registry.schema.get_schema_branch(name=branch.name)
    gqlm = graphql_registry.get_manager_for_branch(branch=branch, schema_branch=schema_branch)
    gql_schema = gqlm.get_graphql_schema(
        include_query=include_query,
        include_mutation=include_mutation,
        include_subscription=include_subscription,
        include_types=include_types,
    )

    if request and not service:
        service = request.app.state.service

    permissions: PermissionManager | None = None
    if account_session:
        async with db.start_session(read_only=True) as database:
            permissions = await PermissionManager.load_for_account(
                db=database,
                branch=branch,
                default_branch_name=registry.default_branch,
                account_session=account_session,
                change_check=get_change_check(),
            )

    grouped_attribute_read_policy = GroupedAttributeReadPolicy(database_type=db.db_type)
    return GraphqlParams(
        schema=gql_schema,
        context=GraphqlContext(
            db=db,
            branch=branch,
            single_relationship_resolver=SingleRelationshipResolver(
                grouped_attribute_read_policy=grouped_attribute_read_policy
            ),
            many_relationship_resolver=ManyRelationshipResolver(
                grouped_attribute_read_policy=grouped_attribute_read_policy
            ),
            hierarchy_resolver=HierarchyResolver(),
            account_metadata_resolver=AccountMetadataResolver(),
            object_by_id_resolver=ObjectByIdResolver(),
            prefix_utilization_resolver=PrefixUtilizationResolver(
                reader=PrefixUtilizationReader(db=db, node_manager=NodeManager)
            ),
            grouped_attribute_read_policy=grouped_attribute_read_policy,
            ownership_resolver=OwnershipGraphqlResolver(),
            at=Timestamp(at),
            types=gqlm.get_graphql_types(),
            related_node_ids=set(),
            background=BackgroundTasks(),
            request=request,
            service=service,
            account_session=account_session,
            permissions=permissions,
        ),
    )
