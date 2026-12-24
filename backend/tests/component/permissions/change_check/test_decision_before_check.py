"""The decision that the change check supplies for a kind, before a mutation writes and calls the check."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.account import ObjectPermission
from infrahub.core.constants import InfrahubKind, PermissionAction, PermissionDecision
from infrahub.exceptions import PermissionDeniedError
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.auth.query_permission_checker.interface import CheckerResolution
from infrahub.graphql.auth.query_permission_checker.object_permission_checker import ObjectPermissionChecker
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.registry import registry as graphql_registry
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.permissions.constants import PermissionDecisionFlag
from infrahub.workers.dependencies import build_change_check
from tests.helpers.dependency_override import override_dependency
from tests.helpers.ownership import add_node
from tests.helpers.permissions import define_permissions

if TYPE_CHECKING:
    from collections.abc import Generator

    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.permissions.manager import PermissionManager

UPDATE_TAG = """
mutation ($id: String!) {
    BuiltinTagUpdate(data: { id: $id, description: { value: "changed" } }) { ok }
}
"""
READ_TAGS = """
query {
    BuiltinTag { edges { node { name { value } } } }
}
"""
UPDATE_QUERY = """
mutation ($id: String!) {
    CoreGraphQLQueryUpdate(data: { id: $id, description: { value: "changed" } }) { ok }
}
"""
UPDATE_TAG_AND_QUERY = """
mutation ($id: String!) {
    BuiltinTagUpdate(data: { id: $id, description: { value: "changed" } }) { ok }
    CoreGraphQLQueryUpdate(data: { id: $id, description: { value: "changed" } }) { ok }
}
"""
UPSERT_TAG = """
mutation {
    BuiltinTagUpsert(data: { name: { value: "upserted" } }) { ok }
}
"""
DELETE_TAG = """
mutation ($id: String!) {
    BuiltinTagDelete(data: { id: $id }) { ok }
}
"""
READ_TAGS_AND_UPDATE_TAG = """
query ReadTags {
    BuiltinTag { edges { node { name { value } } } }
}
mutation UpdateTag($id: String!) {
    BuiltinTagUpdate(data: { id: $id, description: { value: "changed" } }) { ok }
}
"""
UPDATE_ACCOUNT_GROUP_AND_READ_ITS_ROLES = """
mutation ($id: String!) {
    CoreAccountGroupUpdate(data: { id: $id, description: { value: "changed" } }) {
        object { roles { edges { node { name { value } } } } }
    }
}
"""
MISSING_TAG_UPDATE = "You do not have one of the following permissions: object:Builtin:Tag:update:allow_default"


@dataclass
class AllowingChangeCheck(ChangeCheckCommunity):
    """Supply the decision "allow on all branches" for every kind and action, and record each question."""

    asked: list[tuple[str, str, str]] = field(default_factory=list)

    def decision_before_check(
        self, branch: Branch, permissions: PermissionManager, namespace: str, name: str, action: str
    ) -> PermissionDecisionFlag:
        self.asked.append((namespace, name, action))
        return PermissionDecisionFlag.ALLOW_ALL


@pytest.fixture
def supplying_change_check(dependency_provider: Provider) -> Generator[AllowingChangeCheck]:
    change_check = AllowingChangeCheck()
    with override_dependency(build_change_check, lambda: change_check, dependency_provider=dependency_provider):
        yield change_check


@pytest.fixture
async def account(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    default_permission_backend: None,
    request: pytest.FixtureRequest,
) -> Node:
    """An account that has the permissions that the test gives, and no other. The default is no permission."""
    permissions: list[ObjectPermission] = getattr(request, "param", [])
    account = await add_node(db=db, kind=InfrahubKind.ACCOUNT, name="tag-reader", password="a-password")
    await define_permissions(account=account, db=db, object_permissions=permissions)
    return account


VIEW_ALL = [
    ObjectPermission(
        namespace="*", name="*", action=PermissionAction.VIEW.value, decision=PermissionDecision.ALLOW_ALL.value
    )
]


async def _check_before_query(db: InfrahubDatabase, branch: Branch, account: Node, source: str) -> CheckerResolution:
    session = AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id)
    gql_params = await prepare_graphql_params(db=db, branch=branch, account_session=session)
    analyzed_query = InfrahubGraphQLQueryAnalyzer(
        query=source,
        schema=gql_params.schema,
        schema_branch=db.schema.get_schema_branch(name=branch.name),
        query_variables={"id": "a-tag"},
        branch=branch,
    )
    return await ObjectPermissionChecker().check(
        db=db, account_session=session, analyzed_query=analyzed_query, query_parameters=gql_params, branch=branch
    )


@pytest.mark.parametrize("account", [VIEW_ALL], indirect=True)
async def test_check_before_the_query_refuses_an_update_without_the_permission(
    db: InfrahubDatabase, default_branch: Branch, account: Node
) -> None:
    with pytest.raises(PermissionDeniedError) as refusal:
        await _check_before_query(db=db, branch=default_branch, account=account, source=UPDATE_TAG)

    assert refusal.value.message == MISSING_TAG_UPDATE


@pytest.mark.parametrize("account", [VIEW_ALL], indirect=True)
async def test_check_before_the_query_uses_the_decision_that_the_change_check_supplies(
    db: InfrahubDatabase, default_branch: Branch, account: Node, supplying_change_check: AllowingChangeCheck
) -> None:
    resolution = await _check_before_query(db=db, branch=default_branch, account=account, source=UPDATE_TAG)

    assert resolution == CheckerResolution.TERMINATE
    assert supplying_change_check.asked == [("Builtin", "Tag", "update")]


@pytest.mark.parametrize("account", [VIEW_ALL], indirect=True)
async def test_check_before_the_query_asks_nothing_for_a_mutation_that_the_change_check_does_not_get_whole(
    db: InfrahubDatabase, default_branch: Branch, account: Node, supplying_change_check: AllowingChangeCheck
) -> None:
    with pytest.raises(PermissionDeniedError) as refusal:
        await _check_before_query(db=db, branch=default_branch, account=account, source=UPDATE_QUERY)

    assert refusal.value.message == (
        "You do not have one of the following permissions: object:Core:GraphQLQuery:update:allow_default"
    )
    assert supplying_change_check.asked == []


@pytest.mark.parametrize("account", [VIEW_ALL], indirect=True)
async def test_check_before_the_query_asks_nothing_when_one_mutation_does_not_give_every_write(
    db: InfrahubDatabase, default_branch: Branch, account: Node, supplying_change_check: AllowingChangeCheck
) -> None:
    with pytest.raises(PermissionDeniedError) as refusal:
        await _check_before_query(db=db, branch=default_branch, account=account, source=UPDATE_TAG_AND_QUERY)

    assert refusal.value.message == (
        "You do not have one of the following permissions: object:Builtin:Tag:update:allow_default"
        " | object:Core:GraphQLQuery:update:allow_default"
    )
    assert supplying_change_check.asked == []


@dataclass
class MutationAnswerCase:
    name: str
    mutation_name: str
    expected: bool


MUTATION_ANSWER_CASES = [
    MutationAnswerCase(name="mutation-of-a-kind", mutation_name="BuiltinTagUpdate", expected=True),
    MutationAnswerCase(name="ip-address", mutation_name="IpamIPAddressCreate", expected=True),
    MutationAnswerCase(name="ip-prefix", mutation_name="IpamIPPrefixDelete", expected=True),
    MutationAnswerCase(name="own-mutation-class", mutation_name="CoreGraphQLQueryUpdate", expected=False),
    MutationAnswerCase(name="subclass-with-its-own-code", mutation_name="CoreNumberPoolUpdate", expected=False),
    MutationAnswerCase(name="not-the-mutation-of-a-kind", mutation_name="RelationshipAdd", expected=False),
    MutationAnswerCase(name="object-type", mutation_name="BuiltinTag", expected=False),
    MutationAnswerCase(name="unknown", mutation_name="NoSuchMutation", expected=False),
]


@pytest.mark.parametrize("case", MUTATION_ANSWER_CASES, ids=[case.name for case in MUTATION_ANSWER_CASES])
async def test_graphql_schema_tells_which_mutation_gives_every_write_to_the_change_check(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    case: MutationAnswerCase,
) -> None:
    manager = graphql_registry.get_manager_for_branch(
        branch=default_branch, schema_branch=db.schema.get_schema_branch(name=default_branch.name)
    )
    manager.get_graphql_schema()

    assert manager.change_check_gets_every_write(mutation_name=case.mutation_name) is case.expected


@dataclass
class QueryQuestionsCase:
    name: str
    source: str
    expected_questions: list[tuple[str, str, str]]


QUERY_QUESTIONS_CASES = [
    QueryQuestionsCase(
        name="upsert",
        source=UPSERT_TAG,
        expected_questions=[("Builtin", "Tag", "create"), ("Builtin", "Tag", "update")],
    ),
    QueryQuestionsCase(name="delete", source=DELETE_TAG, expected_questions=[("Builtin", "Tag", "delete")]),
    QueryQuestionsCase(
        name="read-next-to-a-mutation",
        source=READ_TAGS_AND_UPDATE_TAG,
        expected_questions=[("Builtin", "Tag", "update")],
    ),
    QueryQuestionsCase(
        name="kind-of-a-peer",
        source=UPDATE_ACCOUNT_GROUP_AND_READ_ITS_ROLES,
        expected_questions=[("Core", "AccountGroup", "update"), ("Core", "AccountRole", "update")],
    ),
]


@pytest.mark.parametrize("case", QUERY_QUESTIONS_CASES, ids=[case.name for case in QUERY_QUESTIONS_CASES])
@pytest.mark.parametrize("account", [VIEW_ALL], indirect=True)
async def test_check_before_the_query_asks_the_change_check_for_each_action_of_the_query(
    db: InfrahubDatabase,
    default_branch: Branch,
    account: Node,
    supplying_change_check: AllowingChangeCheck,
    case: QueryQuestionsCase,
) -> None:
    resolution = await _check_before_query(db=db, branch=default_branch, account=account, source=case.source)

    assert resolution == CheckerResolution.TERMINATE
    assert sorted(supplying_change_check.asked) == case.expected_questions


async def test_change_check_supplies_no_decision_for_a_read(
    db: InfrahubDatabase, default_branch: Branch, account: Node, supplying_change_check: AllowingChangeCheck
) -> None:
    with pytest.raises(PermissionDeniedError) as refusal:
        await _check_before_query(db=db, branch=default_branch, account=account, source=READ_TAGS)

    assert refusal.value.message == (
        "You do not have one of the following permissions: object:Builtin:Tag:view:allow_default"
    )
    assert supplying_change_check.asked == []
