from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from unittest.mock import patch
from uuid import uuid4

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.account import ObjectPermission
from infrahub.core.constants import GlobalPermissions, InfrahubKind, PermissionAction, PermissionDecision
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.exceptions import PermissionDeniedError
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.auth.query_permission_checker.interface import CheckerResolution
from infrahub.graphql.auth.query_permission_checker.object_permission_checker import (
    AccountManagerPermissionChecker,
    ObjectPermissionChecker,
    PermissionManagerPermissionChecker,
    RepositoryManagerPermissionChecker,
)
from infrahub.graphql.initialization import prepare_graphql_params

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from tests.component.graphql.conftest import PermissionsHelper


QUERY_TAGS = """
query {
  BuiltinTag {
    edges {
      node {
        display_label
      }
    }
  }
}
"""

QUERY_REPOS = """
query {
  CoreRepository {
    edges {
      node {
        display_label
      }
    }
  }
}
"""

QUERY_REPOS_HFID = """
query {
  CoreRepository {
    edges {
      node {
        hfid
      }
    }
  }
}
"""

QUERY_GRAPHQL = """
query {
  CoreGraphQLQuery {
    edges {
      node {
        display_label
      }
    }
  }
}
"""

QUERY_GRAPHQL_AND_REPO = """
query {
  CoreGraphQLQuery {
    edges {
      node {
        display_label
        repository {
          node {
            display_label
          }
        }
      }
    }
  }
}
"""

MUTATION_ACCOUNT = """
mutation {
  CoreAccountCreate(data: {
    name: {value: "test"}
    password: {value: "test"}
  }) {
    ok
  }
}
"""

MUTATION_ACCOUNT_GROUP = """
mutation {
  CoreAccountGroupCreate(data: {
    name: {value: "test"}
  }) {
    ok
  }
}
"""

MUTATION_ACCOUNT_ROLE = """
mutation {
  CoreAccountRoleCreate(data: {
    name: {value: "test"}
    permissions: []
  }) {
    ok
  }
}
"""

QUERY_ACCOUNT_PROFILE = """
query {
  AccountProfile {
    name {
      value
    }
  }
}
"""

MUTATION_GLOBAL_PERMISSION = """
mutation {
  CoreGlobalPermissionCreate(data: {
    name: {value: "Merge branch"}
    action: {value: "merge_branch"}
  }) {
    ok
    object {
      identifier {
        value
      }
    }
  }
}
"""

MUTATION_OBJECT_PERMISSION = """
mutation {
  CoreObjectPermissionCreate(data: {
    branch: {value: "*"}
    namespace: {value: "*"}
    name: {value: "*"}
  }) {
    ok
    object {
      identifier {
        value
      }
    }
  }
}
"""

QUERY_ACCOUNT_PERMISSIONS = """
query {
  InfrahubPermissions {
    global_permissions {
      edges {
        node {
          identifier
        }
      }
    }
    object_permissions {
      edges {
        node {
          identifier
        }
      }
    }
  }
}
"""

QUERY_CORE_NODE = """
query {
  CoreNode {
    edges {
      node {
        id
        ... on CoreRepository {
          name {
            value
          }
        }
      }
    }
  }
}
"""


MUTATION_REPOSITORY = """
mutation {
  CoreRepositoryCreate(data: {
    name: {value: "Test"}
    location: {value: "/var/random"}
  }) {
    ok
  }
}
"""

MUTATION_READONLY_REPOSITORY = """
mutation {
  CoreReadOnlyRepositoryCreate(data: {
    name: {value: "Test"}
    location: {value: "/var/random"}
  }) {
    ok
  }
}
"""

MUTATION_GENERIC_REPOSITORY = """
mutation {
  CoreGenericRepositoryUpdate(data: {
    name: {value: "Test"}
    location: {value: "/var/random"}
  }) {
    ok
  }
}
"""


# The repository is read only through a named fragment spread inside another fragment.
QUERY_GRAPHQL_AND_REPO_IN_A_SPREAD_IN_AN_INLINE_FRAGMENT = """
fragment QueryRepository on CoreGraphQLQuery { repository { node { display_label } } }

query {
  CoreGraphQLQuery {
    edges {
      node {
        display_label
        ... on CoreGraphQLQuery { ...QueryRepository }
      }
    }
  }
}
"""

QUERY_GRAPHQL_AND_REPO_IN_A_SPREAD_IN_A_NAMED_FRAGMENT = """
fragment QueryRepository on CoreGraphQLQuery { repository { node { display_label } } }
fragment QueryFields on CoreGraphQLQuery { display_label ...QueryRepository }

query {
  CoreGraphQLQuery {
    edges {
      node { ...QueryFields }
    }
  }
}
"""


@dataclass(frozen=True)
class QueryCase:
    name: str
    query: str


REPO_READ_THROUGH_A_SPREAD_INSIDE_A_FRAGMENT = [
    QueryCase(name="spread_in_an_inline_fragment", query=QUERY_GRAPHQL_AND_REPO_IN_A_SPREAD_IN_AN_INLINE_FRAGMENT),
    QueryCase(name="spread_in_a_named_fragment", query=QUERY_GRAPHQL_AND_REPO_IN_A_SPREAD_IN_A_NAMED_FRAGMENT),
]


# A repository create hidden behind a top-level fragment, the shape the vulnerability used to hide a
# mutation from the permission checker.
MUTATION_REPOSITORY_IN_AN_INLINE_FRAGMENT = """
mutation {
  ... on Mutation {
    CoreRepositoryCreate(data: {name: {value: "Test"}, location: {value: "/var/random"}}) {
      ok
    }
  }
}
"""

MUTATION_REPOSITORY_IN_AN_INLINE_FRAGMENT_WITHOUT_TYPE_CONDITION = """
mutation {
  ... {
    CoreRepositoryCreate(data: {name: {value: "Test"}, location: {value: "/var/random"}}) {
      ok
    }
  }
}
"""

MUTATION_REPOSITORY_IN_A_FRAGMENT_SPREAD = """
fragment HiddenCreate on Mutation {
  CoreRepositoryCreate(data: {name: {value: "Test"}, location: {value: "/var/random"}}) {
    ok
  }
}

mutation {
  ...HiddenCreate
}
"""

REPO_CREATE_HIDDEN_IN_A_FRAGMENT = [
    QueryCase(name="inline_fragment", query=MUTATION_REPOSITORY_IN_AN_INLINE_FRAGMENT),
    QueryCase(
        name="inline_fragment_without_type_condition",
        query=MUTATION_REPOSITORY_IN_AN_INLINE_FRAGMENT_WITHOUT_TYPE_CONDITION,
    ),
    QueryCase(name="fragment_spread", query=MUTATION_REPOSITORY_IN_A_FRAGMENT_SPREAD),
]


class TestObjectPermissions:
    async def test_setup(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        register_core_models_schema: None,
        default_branch: Branch,
        permissions_helper: PermissionsHelper,
        first_account: CoreAccount,
    ) -> None:
        permissions_helper._default_branch = default_branch

        permissions = []
        for object_permission in [
            ObjectPermission(
                namespace="Builtin",
                name="*",
                action=PermissionAction.ANY.value,
                decision=PermissionDecision.ALLOW_DEFAULT.value,
            ),
            ObjectPermission(
                namespace="Core",
                name="GraphQLQuery",
                action=PermissionAction.VIEW.value,
                decision=PermissionDecision.ALLOW_DEFAULT.value,
            ),
        ]:
            obj = await Node.init(db=db, schema=InfrahubKind.OBJECTPERMISSION)
            await obj.new(
                db=db,
                namespace=object_permission.namespace,
                name=object_permission.name,
                action=object_permission.action,
                decision=object_permission.decision,
            )
            await obj.save(db=db)
            permissions.append(obj)

        role = await Node.init(db=db, schema=InfrahubKind.ACCOUNTROLE)
        await role.new(db=db, name="admin", permissions=permissions)
        await role.save(db=db)

        group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
        await group.new(db=db, name="admin", roles=[role])
        await group.save(db=db)

        await group.members.add(db=db, data={"id": first_account.id})
        await group.members.save(db=db)

        permissions_helper._first = first_account

    async def test_first_account_tags(
        self, db: InfrahubDatabase, default_permission_backend: None, permissions_helper: PermissionsHelper
    ) -> None:
        checker = ObjectPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.first.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=QUERY_TAGS,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        await checker.check(
            db=db,
            account_session=session,
            analyzed_query=analyzed_query,
            branch=permissions_helper.default_branch,
            query_parameters=gql_params,
        )

    async def test_first_account_repos(self, db: InfrahubDatabase, permissions_helper: PermissionsHelper) -> None:
        checker = ObjectPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.first.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=QUERY_REPOS,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        with pytest.raises(PermissionDeniedError, match=r":Repository:view:"):
            await checker.check(
                db=db,
                account_session=session,
                analyzed_query=analyzed_query,
                branch=permissions_helper.default_branch,
                query_parameters=gql_params,
            )

    async def test_first_account_repos_hfid_only(
        self, db: InfrahubDatabase, permissions_helper: PermissionsHelper
    ) -> None:
        """Reading only the hfid of a kind needs the same view permission as any other read.

        The hfid is built from the object's own data, so handing it out without a view
        permission leaks the attributes that permission protects.
        """
        checker = ObjectPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.first.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=QUERY_REPOS_HFID,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        with pytest.raises(PermissionDeniedError, match=r":Repository:view:"):
            await checker.check(
                db=db,
                account_session=session,
                analyzed_query=analyzed_query,
                branch=permissions_helper.default_branch,
                query_parameters=gql_params,
            )

    async def test_first_account_graphql(
        self, db: InfrahubDatabase, default_permission_backend: None, permissions_helper: PermissionsHelper
    ) -> None:
        """The user should have permissions to list GraphQLQueries."""
        checker = ObjectPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.first.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=QUERY_GRAPHQL,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        await checker.check(
            db=db,
            account_session=session,
            analyzed_query=analyzed_query,
            branch=permissions_helper.default_branch,
            query_parameters=gql_params,
        )

    async def test_first_account_graphql_and_repos(
        self, db: InfrahubDatabase, permissions_helper: PermissionsHelper
    ) -> None:
        """The user should have permissions to list GraphQLQueries but not repositories linked to them."""
        checker = ObjectPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.first.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=QUERY_GRAPHQL_AND_REPO,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        with pytest.raises(PermissionDeniedError, match=r"Repository:view:"):
            await checker.check(
                db=db,
                account_session=session,
                analyzed_query=analyzed_query,
                branch=permissions_helper.default_branch,
                query_parameters=gql_params,
            )

    @pytest.mark.parametrize("case", REPO_READ_THROUGH_A_SPREAD_INSIDE_A_FRAGMENT, ids=lambda case: case.name)
    async def test_first_account_repos_read_through_a_spread_inside_a_fragment(
        self, db: InfrahubDatabase, permissions_helper: PermissionsHelper, case: QueryCase
    ) -> None:
        """A kind read only through a fragment spread inside another fragment needs its view permission."""
        checker = ObjectPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.first.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=case.query,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        with pytest.raises(PermissionDeniedError) as exc_info:
            await checker.check(
                db=db,
                account_session=session,
                analyzed_query=analyzed_query,
                branch=permissions_helper.default_branch,
                query_parameters=gql_params,
            )
        assert str(exc_info.value) == (
            "You do not have one of the following permissions: "
            "object:Core:GraphQLQuery:view:allow_default | object:Core:GenericRepository:view:allow_default | "
            "object:Core:ReadOnlyRepository:view:allow_default | object:Core:Repository:view:allow_default"
        )

    @pytest.mark.parametrize("case", REPO_CREATE_HIDDEN_IN_A_FRAGMENT, ids=lambda case: case.name)
    async def test_first_account_mutation_hidden_in_a_fragment_needs_permission(
        self, db: InfrahubDatabase, permissions_helper: PermissionsHelper, case: QueryCase
    ) -> None:
        """An authenticated account cannot escape the create permission by wrapping a mutation in a top-level fragment."""
        checker = ObjectPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.first.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=case.query,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        with pytest.raises(PermissionDeniedError) as exc_info:
            await checker.check(
                db=db,
                account_session=session,
                analyzed_query=analyzed_query,
                branch=permissions_helper.default_branch,
                query_parameters=gql_params,
            )
        assert str(exc_info.value) == (
            "You do not have one of the following permissions: object:Core:Repository:create:allow_default"
        )


class TestAccountManagerPermissions:
    async def test_setup(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        register_core_models_schema: None,
        default_branch: Branch,
        permissions_helper: PermissionsHelper,
        first_account: CoreAccount,
        second_account: CoreAccount,
    ) -> None:
        permissions_helper._default_branch = default_branch

        permission = await Node.init(db=db, schema=InfrahubKind.GLOBALPERMISSION)
        await permission.new(
            db=db, action=GlobalPermissions.MANAGE_ACCOUNTS.value, decision=PermissionDecision.ALLOW_ALL.value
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
    async def test_supports_manage_accounts_permission_accounts(
        self, user: AccountSession, db: InfrahubDatabase, permissions_helper: PermissionsHelper
    ) -> None:
        checker = AccountManagerPermissionChecker()
        with patch("infrahub.config.SETTINGS.main.allow_anonymous_access", False):
            is_supported = await checker.supports(db=db, account_session=user, branch=permissions_helper.default_branch)
            assert is_supported == user.authenticated

    @pytest.mark.parametrize("operation", [MUTATION_ACCOUNT, MUTATION_ACCOUNT_GROUP, MUTATION_ACCOUNT_ROLE])
    async def test_account_with_permission(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        permissions_helper: PermissionsHelper,
        operation: str,
    ) -> None:
        checker = AccountManagerPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.first.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=operation,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        resolution = await checker.check(
            db=db,
            account_session=session,
            analyzed_query=analyzed_query,
            query_parameters=gql_params,
            branch=permissions_helper.default_branch,
        )
        assert resolution == CheckerResolution.NEXT_CHECKER

    @pytest.mark.parametrize(
        ("operation", "must_raise"),
        [
            (MUTATION_ACCOUNT, True),
            (MUTATION_ACCOUNT_GROUP, True),
            (MUTATION_ACCOUNT_ROLE, True),
            (QUERY_TAGS, False),
            (QUERY_ACCOUNT_PROFILE, False),
        ],
    )
    async def test_account_without_permission(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        permissions_helper: PermissionsHelper,
        operation: str,
        must_raise: bool,
    ) -> None:
        checker = AccountManagerPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.second.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=operation,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        if not must_raise:
            resolution = await checker.check(
                db=db,
                account_session=session,
                analyzed_query=analyzed_query,
                query_parameters=gql_params,
                branch=permissions_helper.default_branch,
            )
            assert resolution == CheckerResolution.NEXT_CHECKER
        else:
            with pytest.raises(
                PermissionDeniedError, match=r"You are not allowed to manage user accounts, groups or roles"
            ):
                await checker.check(
                    db=db,
                    account_session=session,
                    analyzed_query=analyzed_query,
                    query_parameters=gql_params,
                    branch=permissions_helper.default_branch,
                )


class TestPermissionManagerPermissions:
    async def test_setup(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        register_core_models_schema: None,
        default_branch: Branch,
        permissions_helper: PermissionsHelper,
        first_account: CoreAccount,
        second_account: CoreAccount,
    ) -> None:
        permissions_helper._default_branch = default_branch

        permission = await Node.init(db=db, schema=InfrahubKind.GLOBALPERMISSION)
        await permission.new(
            db=db, action=GlobalPermissions.MANAGE_PERMISSIONS.value, decision=PermissionDecision.ALLOW_ALL.value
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
    async def test_supports_manage_accounts_permission_accounts(
        self, user: AccountSession, db: InfrahubDatabase, permissions_helper: PermissionsHelper
    ) -> None:
        checker = PermissionManagerPermissionChecker()
        with patch("infrahub.config.SETTINGS.main.allow_anonymous_access", False):
            is_supported = await checker.supports(db=db, account_session=user, branch=permissions_helper.default_branch)
            assert is_supported == user.authenticated

    @pytest.mark.parametrize(
        "operation",
        [
            MUTATION_GLOBAL_PERMISSION,
            MUTATION_OBJECT_PERMISSION,
            MUTATION_ACCOUNT_ROLE,
            QUERY_ACCOUNT_PERMISSIONS,
            QUERY_CORE_NODE,
        ],
    )
    async def test_account_with_permission(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        permissions_helper: PermissionsHelper,
        operation: str,
    ) -> None:
        checker = PermissionManagerPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.first.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=operation,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        resolution = await checker.check(
            db=db,
            account_session=session,
            analyzed_query=analyzed_query,
            query_parameters=gql_params,
            branch=permissions_helper.default_branch,
        )
        assert resolution == CheckerResolution.NEXT_CHECKER

    @pytest.mark.parametrize(
        ("kind", "relationship"),
        [
            (InfrahubKind.ACCOUNTROLE, "permissions"),
            (InfrahubKind.BASEPERMISSION, "roles"),
            (InfrahubKind.GLOBALPERMISSION, "roles"),
            (InfrahubKind.OBJECTPERMISSION, "roles"),
        ],
    )
    async def test_corenode_query_account_with_permission(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        permissions_helper: PermissionsHelper,
        kind: str,
        relationship: str,
    ) -> None:
        query = """
        query {
          CoreNode {
            edges {
              node {
                id
                ... on %s {
                  %s {
                    edges {
                      node {
                        identifier
                      }
                    }
                  }
                }
              }
            }
          }
        }
        """ % (kind, relationship)
        checker = PermissionManagerPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.first.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=query,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        resolution = await checker.check(
            db=db,
            account_session=session,
            analyzed_query=analyzed_query,
            query_parameters=gql_params,
            branch=permissions_helper.default_branch,
        )
        assert resolution == CheckerResolution.NEXT_CHECKER

    @pytest.mark.parametrize(
        ("operation", "must_raise"),
        [
            (MUTATION_GLOBAL_PERMISSION, True),
            (MUTATION_OBJECT_PERMISSION, True),
            (MUTATION_ACCOUNT_ROLE, True),
            (QUERY_TAGS, False),
            (QUERY_ACCOUNT_PERMISSIONS, False),
            (QUERY_CORE_NODE, False),
        ],
    )
    async def test_account_without_permission(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        permissions_helper: PermissionsHelper,
        operation: str,
        must_raise: bool,
    ) -> None:
        checker = PermissionManagerPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.second.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=operation,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        if not must_raise:
            resolution = await checker.check(
                db=db,
                account_session=session,
                analyzed_query=analyzed_query,
                query_parameters=gql_params,
                branch=permissions_helper.default_branch,
            )
            assert resolution == CheckerResolution.NEXT_CHECKER
        else:
            with pytest.raises(PermissionDeniedError, match=r"You are not allowed to manage permissions"):
                await checker.check(
                    db=db,
                    account_session=session,
                    analyzed_query=analyzed_query,
                    query_parameters=gql_params,
                    branch=permissions_helper.default_branch,
                )

    @pytest.mark.parametrize(
        ("kind", "relationship"),
        [
            (InfrahubKind.ACCOUNTROLE, "permissions"),
            (InfrahubKind.BASEPERMISSION, "roles"),
            (InfrahubKind.GLOBALPERMISSION, "roles"),
            (InfrahubKind.OBJECTPERMISSION, "roles"),
        ],
    )
    async def test_corenode_query_account_without_permission(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        permissions_helper: PermissionsHelper,
        kind: str,
        relationship: str,
    ) -> None:
        query = """
        query {
          CoreNode {
            edges {
              node {
                id
                ... on %s {
                  %s {
                    edges {
                      node {
                        identifier
                      }
                    }
                  }
                }
              }
            }
          }
        }
        """ % (kind, relationship)
        checker = PermissionManagerPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.second.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=query,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        with pytest.raises(PermissionDeniedError, match=r"You are not allowed to manage permissions"):
            await checker.check(
                db=db,
                account_session=session,
                analyzed_query=analyzed_query,
                query_parameters=gql_params,
                branch=permissions_helper.default_branch,
            )


class TestRepositoryManagerPermissions:
    async def test_setup(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        register_core_models_schema: None,
        default_branch: Branch,
        permissions_helper: PermissionsHelper,
        first_account: CoreAccount,
        second_account: CoreAccount,
    ) -> None:
        permissions_helper._default_branch = default_branch

        permission = await Node.init(db=db, schema=InfrahubKind.GLOBALPERMISSION)
        await permission.new(
            db=db, action=GlobalPermissions.MANAGE_REPOSITORIES.value, decision=PermissionDecision.ALLOW_ALL.value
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
    async def test_supports_manage_repositories_permission_accounts(
        self, user: AccountSession, db: InfrahubDatabase, permissions_helper: PermissionsHelper
    ) -> None:
        checker = AccountManagerPermissionChecker()
        with patch("infrahub.config.SETTINGS.main.allow_anonymous_access", False):
            is_supported = await checker.supports(db=db, account_session=user, branch=permissions_helper.default_branch)
            assert is_supported == user.authenticated

    @pytest.mark.parametrize(
        "operation", [MUTATION_REPOSITORY, MUTATION_READONLY_REPOSITORY, MUTATION_GENERIC_REPOSITORY]
    )
    async def test_account_with_permission(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        permissions_helper: PermissionsHelper,
        operation: str,
    ) -> None:
        checker = RepositoryManagerPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.first.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=operation,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        resolution = await checker.check(
            db=db,
            account_session=session,
            analyzed_query=analyzed_query,
            query_parameters=gql_params,
            branch=permissions_helper.default_branch,
        )
        assert resolution == CheckerResolution.NEXT_CHECKER

    @pytest.mark.parametrize(
        ("operation", "must_raise"),
        [
            (MUTATION_REPOSITORY, True),
            (MUTATION_READONLY_REPOSITORY, True),
            (MUTATION_GENERIC_REPOSITORY, True),
            (QUERY_TAGS, False),
        ],
    )
    async def test_account_without_permission(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        permissions_helper: PermissionsHelper,
        operation: str,
        must_raise: bool,
    ) -> None:
        checker = RepositoryManagerPermissionChecker()
        session = AccountSession(
            authenticated=True, account_id=permissions_helper.second.id, session_id=str(uuid4()), auth_type=AuthType.JWT
        )

        gql_params = await prepare_graphql_params(
            db=db, include_mutation=True, branch=permissions_helper.default_branch, account_session=session
        )
        schema_branch = registry.schema.get_schema_branch(name=permissions_helper.default_branch.name)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=operation,
            schema=gql_params.schema,
            branch=permissions_helper.default_branch,
            schema_branch=schema_branch,
        )

        if not must_raise:
            resolution = await checker.check(
                db=db,
                account_session=session,
                analyzed_query=analyzed_query,
                query_parameters=gql_params,
                branch=permissions_helper.default_branch,
            )
            assert resolution == CheckerResolution.NEXT_CHECKER
        else:
            with pytest.raises(PermissionDeniedError, match=r"You are not allowed to manage repositories"):
                await checker.check(
                    db=db,
                    account_session=session,
                    analyzed_query=analyzed_query,
                    query_parameters=gql_params,
                    branch=permissions_helper.default_branch,
                )
