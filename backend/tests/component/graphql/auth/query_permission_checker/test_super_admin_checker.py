from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.constants.database import DatabaseType
from infrahub.core.constants import GlobalPermissions, InfrahubKind, PermissionDecision
from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
from infrahub.core.ipam.utilization_reader import PrefixUtilizationReader
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.auth.query_permission_checker.interface import CheckerResolution
from infrahub.graphql.auth.query_permission_checker.super_admin_checker import SuperAdminPermissionChecker
from infrahub.graphql.initialization import GraphqlContext, GraphqlParams
from infrahub.graphql.resolvers.account_metadata import AccountMetadataResolver
from infrahub.graphql.resolvers.hierarchy import HierarchyResolver
from infrahub.graphql.resolvers.object_by_id import ObjectByIdResolver
from infrahub.graphql.resolvers.ownership import OwnershipGraphqlResolver
from infrahub.graphql.resolvers.prefix_utilization import PrefixUtilizationResolver
from infrahub.permissions import PermissionManager
from infrahub.permissions.change_check.community import ChangeCheckCommunity

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from tests.component.graphql.conftest import PermissionsHelper


class TestSuperAdminPermission:
    async def test_setup(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        register_core_models_schema: None,
        default_branch: Branch,
        first_account: CoreAccount,
        second_account: CoreAccount,
        permissions_helper: PermissionsHelper,
    ) -> None:
        permissions_helper._default_branch = default_branch

        permission = await Node.init(db=db, schema=InfrahubKind.GLOBALPERMISSION)
        await permission.new(
            db=db, action=GlobalPermissions.SUPER_ADMIN.value, decision=PermissionDecision.ALLOW_ALL.value
        )
        await permission.save(db=db)

        role = await Node.init(db=db, schema=InfrahubKind.ACCOUNTROLE)
        await role.new(db=db, name="admin", permissions=[permission])
        await role.save(db=db)

        group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
        await group.new(db=db, name="admin", roles=[role])
        await group.save(db=db)

        await group.members.add(db=db, data={"id": first_account.id})
        await group.members.save(db=db)

        permissions_helper._first = first_account
        permissions_helper._second = second_account

    @pytest.mark.parametrize(
        "user",
        [
            AccountSession(account_id="abc", auth_type=AuthType.JWT),
            AccountSession(authenticated=False, account_id="anonymous", auth_type=AuthType.NONE),
        ],
    )
    async def test_supports_super_admin_permission_accounts(
        self, user: AccountSession, db: InfrahubDatabase, permissions_helper: PermissionsHelper
    ) -> None:
        checker = SuperAdminPermissionChecker()
        with patch("infrahub.config.SETTINGS.main.allow_anonymous_access", False):
            is_supported = await checker.supports(db=db, account_session=user, branch=permissions_helper.default_branch)
            assert is_supported == user.authenticated

    async def test_account_with_permission(
        self, db: InfrahubDatabase, default_permission_backend: None, permissions_helper: PermissionsHelper
    ) -> None:
        checker = SuperAdminPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.first.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )
        permission_manager = await PermissionManager.load_for_account(
            db=db,
            branch=permissions_helper.default_branch,
            default_branch_name=permissions_helper.default_branch.name,
            account_session=session,
            change_check=ChangeCheckCommunity(),
        )

        graphql_context = MagicMock(spec=GraphqlContext)
        graphql_context.permissions = permission_manager
        query_parameters = MagicMock(spec=GraphqlParams)
        query_parameters.context = graphql_context

        resolution = await checker.check(
            db=db,
            account_session=session,
            analyzed_query=MagicMock(spec=InfrahubGraphQLQueryAnalyzer),
            query_parameters=query_parameters,
            branch=permissions_helper.default_branch,
        )
        assert resolution == CheckerResolution.TERMINATE

    async def test_account_without_permission(
        self, db: InfrahubDatabase, default_permission_backend: None, permissions_helper: PermissionsHelper
    ) -> None:
        checker = SuperAdminPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.second.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )
        permission_manager = await PermissionManager.load_for_account(
            db=db,
            branch=permissions_helper.default_branch,
            default_branch_name=permissions_helper.default_branch.name,
            account_session=session,
            change_check=ChangeCheckCommunity(),
        )

        graphql_context = GraphqlContext(
            db=MagicMock(),
            branch=MagicMock(),
            types=MagicMock(),
            single_relationship_resolver=MagicMock(),
            many_relationship_resolver=MagicMock(),
            hierarchy_resolver=HierarchyResolver(),
            account_metadata_resolver=AccountMetadataResolver(),
            object_by_id_resolver=ObjectByIdResolver(),
            prefix_utilization_resolver=PrefixUtilizationResolver(
                reader=PrefixUtilizationReader(db=db, node_manager=NodeManager)
            ),
            grouped_attribute_read_policy=GroupedAttributeReadPolicy(database_type=DatabaseType.NEO4J),
            ownership_resolver=OwnershipGraphqlResolver(),
            account_session=session,
            permissions=permission_manager,
        )
        query_parameters = GraphqlParams(schema=MagicMock(), context=graphql_context)

        resolution = await checker.check(
            db=db,
            account_session=session,
            analyzed_query=MagicMock(spec=InfrahubGraphQLQueryAnalyzer),
            query_parameters=query_parameters,
            branch=permissions_helper.default_branch,
        )
        assert resolution == CheckerResolution.NEXT_CHECKER
