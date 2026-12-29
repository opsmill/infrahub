"""The decision that the change check supplies for a kind, before a mutation writes and calls the check."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.account import GlobalPermission, ObjectPermission
from infrahub.core.constants import GlobalPermissions, InfrahubKind, PermissionAction, PermissionDecision
from infrahub.core.manager import NodeManager
from infrahub.core.schema import SchemaRoot
from infrahub.exceptions import PermissionDeniedError
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.auth.query_permission_checker.interface import CheckerResolution
from infrahub.graphql.auth.query_permission_checker.object_permission_checker import ObjectPermissionChecker
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.registry import registry as graphql_registry
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.permissions.constants import PermissionDecisionFlag
from infrahub.services import InfrahubServices
from infrahub.workers.dependencies import build_change_check
from tests.adapters.event import MemoryInfrahubEvent
from tests.component.graphql.resource_manager.number_pools.helpers import range_details
from tests.helpers.dependency_override import override_dependency
from tests.helpers.graphql import graphql
from tests.helpers.number_pool import add_pool_range, create_range_only_pool
from tests.helpers.ownership import add_node
from tests.helpers.permissions import define_permissions
from tests.helpers.schema import CASCADE_SCHEMA, TICKET, load_schema

if TYPE_CHECKING:
    from collections.abc import Generator

    from fast_depends import Provider
    from graphql import ExecutionResult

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
ADD_GROUP_MEMBER = """
mutation ($group: String!, $tag: String!) {
    RelationshipAdd(data: { id: $group, name: "members", nodes: [{ id: $tag }] }) { ok }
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
REMOVE_GROUP_MEMBER = """
mutation ($group: String!, $tag: String!) {
    RelationshipRemove(data: { id: $group, name: "members", nodes: [{ id: $tag }] }) { ok }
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


async def _run_as(
    db: InfrahubDatabase,
    branch: Branch,
    account: Node,
    source: str,
    variables: dict[str, Any],
    service: InfrahubServices | None = None,
) -> ExecutionResult:
    gql_params = await prepare_graphql_params(
        db=db,
        branch=branch,
        account_session=AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id),
        service=service,
    )
    return await graphql(
        schema=gql_params.schema, source=source, context_value=gql_params.context, variable_values=variables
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
    # The update of a generic kind runs none of the code of the classes of the kinds below it.
    MutationAnswerCase(name="update-of-the-profile-generic", mutation_name="CoreProfileUpdate", expected=True),
    MutationAnswerCase(name="update-of-a-profile", mutation_name="ProfileBuiltinTagUpdate", expected=False),
    MutationAnswerCase(name="update-of-the-webhook-generic", mutation_name="CoreWebhookUpdate", expected=True),
    MutationAnswerCase(name="update-of-a-webhook", mutation_name="CoreStandardWebhookUpdate", expected=False),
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


def _missing_permissions(result: ExecutionResult) -> set[str]:
    """Return the permissions that the single refusal of the result names, in any order."""
    (error,) = result.errors or []
    prefix, _, permissions = error.message.partition(": ")
    assert prefix == "You do not have one of the following permissions"
    return set(permissions.split(" | "))


@pytest.mark.parametrize("account", [VIEW_ALL], indirect=True)
async def test_relationship_add_refuses_an_account_without_the_update_permission(
    db: InfrahubDatabase, default_branch: Branch, account: Node
) -> None:
    tag = await add_node(db=db, kind=InfrahubKind.TAG, name="blue")
    group = await add_node(db=db, kind=InfrahubKind.STANDARDGROUP, name="tags")

    result = await _run_as(
        db=db,
        branch=default_branch,
        account=account,
        source=ADD_GROUP_MEMBER,
        variables={"group": group.id, "tag": tag.id},
    )

    assert _missing_permissions(result=result) == {
        "object:Builtin:Tag:update:allow_default",
        "object:Core:StandardGroup:update:allow_default",
    }
    reloaded = await NodeManager.get_one(db=db, id=group.id, branch=default_branch, raise_on_error=True)
    assert await reloaded.members.get_peers(db=db) == {}


@pytest.mark.parametrize("account", [VIEW_ALL], indirect=True)
async def test_relationship_add_uses_the_decision_that_the_change_check_supplies(
    db: InfrahubDatabase, default_branch: Branch, account: Node, supplying_change_check: AllowingChangeCheck
) -> None:
    tag = await add_node(db=db, kind=InfrahubKind.TAG, name="blue")
    group = await add_node(db=db, kind=InfrahubKind.STANDARDGROUP, name="tags")

    result = await _run_as(
        db=db,
        branch=default_branch,
        account=account,
        source=ADD_GROUP_MEMBER,
        variables={"group": group.id, "tag": tag.id},
    )

    assert result.errors is None
    assert sorted(supplying_change_check.asked) == [("Builtin", "Tag", "update"), ("Core", "StandardGroup", "update")]
    reloaded = await NodeManager.get_one(db=db, id=group.id, branch=default_branch, raise_on_error=True)
    assert list(await reloaded.members.get_peers(db=db)) == [tag.id]


@pytest.mark.parametrize("account", [VIEW_ALL], indirect=True)
async def test_relationship_remove_refuses_an_account_without_the_update_permission(
    db: InfrahubDatabase, default_branch: Branch, account: Node
) -> None:
    tag = await add_node(db=db, kind=InfrahubKind.TAG, name="blue")
    group = await add_node(db=db, kind=InfrahubKind.STANDARDGROUP, name="tags", members=[tag])

    result = await _run_as(
        db=db,
        branch=default_branch,
        account=account,
        source=REMOVE_GROUP_MEMBER,
        variables={"group": group.id, "tag": tag.id},
    )

    assert _missing_permissions(result=result) == {
        "object:Builtin:Tag:update:allow_default",
        "object:Core:StandardGroup:update:allow_default",
    }
    reloaded = await NodeManager.get_one(db=db, id=group.id, branch=default_branch, raise_on_error=True)
    assert list(await reloaded.members.get_peers(db=db)) == [tag.id]


@pytest.mark.parametrize("account", [VIEW_ALL], indirect=True)
async def test_relationship_remove_uses_the_decision_that_the_change_check_supplies(
    db: InfrahubDatabase, default_branch: Branch, account: Node, supplying_change_check: AllowingChangeCheck
) -> None:
    tag = await add_node(db=db, kind=InfrahubKind.TAG, name="blue")
    group = await add_node(db=db, kind=InfrahubKind.STANDARDGROUP, name="tags", members=[tag])

    result = await _run_as(
        db=db,
        branch=default_branch,
        account=account,
        source=REMOVE_GROUP_MEMBER,
        variables={"group": group.id, "tag": tag.id},
    )

    assert result.errors is None
    assert sorted(supplying_change_check.asked) == [("Builtin", "Tag", "update"), ("Core", "StandardGroup", "update")]
    reloaded = await NodeManager.get_one(db=db, id=group.id, branch=default_branch, raise_on_error=True)
    assert await reloaded.members.get_peers(db=db) == {}


UPDATE_COMPUTED_ATTRIBUTE = """
mutation ($id: String!) {
    InfrahubUpdateComputedAttribute(data: { id: $id, kind: "TestingCascadeNode", attribute: "code", value: "set" }) {
        ok
    }
}
"""
UPDATE_DISPLAY_LABEL = """
mutation ($id: String!) {
    InfrahubUpdateDisplayLabel(data: { id: $id, kind: "TestingCascadeNode", value: "set" }) { ok }
}
"""
UPDATE_HFID = """
mutation ($id: String!) {
    InfrahubUpdateHFID(data: { id: $id, kind: "TestingCascadeNode", value: ["set"] }) { ok }
}
"""
UPDATE_POOL_RANGES = """
mutation ($id: String!) {
    CoreNumberPoolUpdate(data: { id: $id, ranges: { peers: [{ start: 1, end: 10 }, { start: 20, end: 30 }] } }) {
        ok
    }
}
"""
REWEIGHT_POOL_RANGE = """
mutation ($id: String!) {
    CoreNumberPoolUpdate(data: { id: $id, ranges: { peers: [{ start: 1, end: 10, allocation_weight: 5 }] } }) { ok }
}
"""
REPLACE_POOL_RANGE = """
mutation ($id: String!) {
    CoreNumberPoolUpdate(data: { id: $id, ranges: { peers: [{ start: 20, end: 30 }] } }) { ok }
}
"""
POOL_WRITER = [
    *VIEW_ALL,
    ObjectPermission(
        namespace="Core",
        name="NumberPool",
        action=PermissionAction.ANY.value,
        decision=PermissionDecision.ALLOW_ALL.value,
    ),
]


@pytest.fixture
async def cascade_node(db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch) -> Node:
    await load_schema(db=db, schema=CASCADE_SCHEMA)
    default_branch.update_schema_hash()
    return await add_node(db=db, kind="TestingCascadeNode", name="computed")


@pytest.fixture
async def ticket_pool(db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch) -> Node:
    await load_schema(db=db, schema=SchemaRoot(nodes=[TICKET]))
    default_branch.update_schema_hash()
    pool = await create_range_only_pool(db=db)
    await add_pool_range(db=db, pool=pool, start=1, end=10)
    return pool


async def _computed_code(db: InfrahubDatabase, branch: Branch, node: Node) -> str | None:
    reloaded = await NodeManager.get_one(db=db, id=node.id, branch=branch, raise_on_error=True)
    return reloaded.get_attribute("code").value


@pytest.mark.parametrize("account", [VIEW_ALL], indirect=True)
async def test_update_of_a_computed_attribute_refuses_an_account_without_the_update_permission(
    db: InfrahubDatabase, default_branch: Branch, cascade_node: Node, account: Node
) -> None:
    code_before = await _computed_code(db=db, branch=default_branch, node=cascade_node)

    result = await _run_as(
        db=db,
        branch=default_branch,
        account=account,
        source=UPDATE_COMPUTED_ATTRIBUTE,
        variables={"id": cascade_node.id},
    )

    assert [error.message for error in result.errors or []] == [
        "You do not have the following permission: object:Testing:CascadeNode:update:allow_default"
    ]
    assert await _computed_code(db=db, branch=default_branch, node=cascade_node) == code_before


@pytest.mark.parametrize("account", [VIEW_ALL], indirect=True)
async def test_update_of_a_computed_attribute_uses_the_decision_that_the_change_check_supplies(
    db: InfrahubDatabase,
    default_branch: Branch,
    cascade_node: Node,
    account: Node,
    supplying_change_check: AllowingChangeCheck,
) -> None:
    result = await _run_as(
        db=db,
        branch=default_branch,
        account=account,
        source=UPDATE_COMPUTED_ATTRIBUTE,
        variables={"id": cascade_node.id},
        service=await InfrahubServices.new(event=MemoryInfrahubEvent()),
    )

    assert result.errors is None
    assert supplying_change_check.asked == [("Testing", "CascadeNode", "update")]
    assert await _computed_code(db=db, branch=default_branch, node=cascade_node) == "set"


@pytest.mark.parametrize(
    "source",
    [pytest.param(UPDATE_DISPLAY_LABEL, id="display_label"), pytest.param(UPDATE_HFID, id="human_friendly_id")],
)
@pytest.mark.parametrize("account", [VIEW_ALL], indirect=True)
async def test_update_of_a_display_label_or_a_human_friendly_id_uses_the_decision_that_the_change_check_supplies(
    db: InfrahubDatabase,
    default_branch: Branch,
    cascade_node: Node,
    account: Node,
    supplying_change_check: AllowingChangeCheck,
    source: str,
) -> None:
    """The change check supplies the decision for the kind only. The global permission is still needed."""

    async def _update() -> list[str]:
        result = await _run_as(
            db=db,
            branch=default_branch,
            account=account,
            source=source,
            variables={"id": cascade_node.id},
            service=await InfrahubServices.new(event=MemoryInfrahubEvent()),
        )
        return [error.message for error in result.errors or []]

    [refusal] = await _update()
    assert "update_object_hfid_display_label" in refusal

    await define_permissions(
        account=account,
        db=db,
        global_permissions=[
            GlobalPermission(
                action=GlobalPermissions.UPDATE_OBJECT_HFID_DISPLAY_LABEL.value,
                decision=PermissionDecision.ALLOW_ALL.value,
            )
        ],
        role_name="label-editor",
        group_name="label-editors",
    )

    assert await _update() == []
    assert supplying_change_check.asked == [("Testing", "CascadeNode", "update")]


@dataclass
class RangeWriteCase:
    name: str
    source: str
    expected_questions: list[tuple[str, str, str]]
    expected_bounds: list[tuple[int | None, int | None]]


RANGE_WRITE_CASES = [
    RangeWriteCase(
        name="create",
        source=UPDATE_POOL_RANGES,
        expected_questions=[("Core", "NumberPoolRange", "create")],
        expected_bounds=[(1, 10), (20, 30)],
    ),
    RangeWriteCase(
        name="update",
        source=REWEIGHT_POOL_RANGE,
        expected_questions=[("Core", "NumberPoolRange", "update")],
        expected_bounds=[(1, 10)],
    ),
    RangeWriteCase(
        name="delete-and-create",
        source=REPLACE_POOL_RANGE,
        expected_questions=[("Core", "NumberPoolRange", "create"), ("Core", "NumberPoolRange", "delete")],
        expected_bounds=[(20, 30)],
    ),
]


@pytest.mark.parametrize("case", RANGE_WRITE_CASES, ids=[case.name for case in RANGE_WRITE_CASES])
@pytest.mark.parametrize("account", [POOL_WRITER], indirect=True)
async def test_range_writes_of_a_pool_use_the_decision_that_the_change_check_supplies(
    db: InfrahubDatabase,
    default_branch: Branch,
    ticket_pool: Node,
    account: Node,
    supplying_change_check: AllowingChangeCheck,
    case: RangeWriteCase,
) -> None:
    await define_permissions(
        account=account,
        db=db,
        global_permissions=[
            GlobalPermission(
                action=GlobalPermissions.EDIT_DEFAULT_BRANCH.value, decision=PermissionDecision.ALLOW_ALL.value
            )
        ],
        role_name="branch-editor",
        group_name="branch-editors",
    )

    result = await _run_as(
        db=db, branch=default_branch, account=account, source=case.source, variables={"id": ticket_pool.id}
    )

    assert result.errors is None
    assert sorted(supplying_change_check.asked) == case.expected_questions
    assert [(start, end) for _, start, end, _ in await range_details(db=db, pool_id=ticket_pool.id)] == (
        case.expected_bounds
    )
