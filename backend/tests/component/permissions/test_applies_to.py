from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.account import ObjectPermission, fetch_permissions, fetch_role_permissions
from infrahub.core.constants import InfrahubKind, PermissionAction, PermissionAppliesTo, PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.permissions import CoreGlobalPermission as GlobalPermissionNode
from infrahub.core.node.permissions import CoreObjectPermission as ObjectPermissionNode
from infrahub.core.protocols import BuiltinTag, CoreObjectPermission, InternalAccountToken
from infrahub.core.registry import registry
from infrahub.database import InfrahubDatabase  # noqa: TC001  the dependency override needs the type at runtime
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.permissions.manager import PermissionManager
from infrahub.permissions.types import AssignedPermissions
from infrahub.workers.dependencies import build_change_check, build_database
from tests.helpers.dependency_override import override_dependency
from tests.helpers.graphql import graphql
from tests.helpers.lock_registry import lock_registry_restored
from tests.helpers.ownership import add_node
from tests.helpers.permissions import define_permissions

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

    from fast_depends import Provider
    from graphql import ExecutionResult

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.permissions.change_check.interface import ChangeCheck
    from infrahub.permissions.change_check.models import ItemPermissions

BRANCH_NAME = "tag-changes"
ALLOW_ALL = PermissionDecision.ALLOW_ALL.value

CREATE_OBJECT_PERMISSION = """
mutation ($action: String!, $applies_to: String!) {
    CoreObjectPermissionCreate(data: {
        namespace: { value: "Builtin" }, name: { value: "Tag" }, action: { value: $action },
        decision: { value: 6 }, applies_to: { value: $applies_to }
    }) { ok }
}
"""
UPDATE_OBJECT_PERMISSION = """
mutation ($id: String!, $applies_to: String!) {
    CoreObjectPermissionUpdate(data: { id: $id, applies_to: { value: $applies_to } }) { ok }
}
"""
CREATE_GLOBAL_PERMISSION = """
mutation ($action: String!) {
    CoreGlobalPermissionCreate(data: { action: { value: $action }, decision: { value: 6 } }) { ok }
}
"""
UPDATE_OBJECT_PERMISSION_DESCRIPTION = """
mutation ($id: String!, $description: String!) {
    CoreObjectPermissionUpdate(data: { id: $id, description: { value: $description } }) { ok }
}
"""
UPDATE_TAG = """
mutation ($id: String!, $description: String!) {
    BuiltinTagUpdate(data: { id: $id, description: { value: $description } }) { ok }
}
"""
TAG_PERMISSIONS = """
query {
    BuiltinTag {
        permissions { edges { node { kind update delete } } }
        edges {
            node { id }
            node_metadata {
                permissions {
                    update
                    delete
                    hand_over
                    fields { field update }
                    named: fields(fields: ["description", "unknown"]) { field update }
                }
            }
        }
    }
}
"""
TAG_METADATA = """
query {
    BuiltinTag {
        edges { node { id } node_metadata { created_at ownership { state } sources { id } } }
    }
}
"""
TAG_PERMISSIONS_ONLY = """
query {
    BuiltinTag { edges { node { id } node_metadata { permissions { update } } } }
}
"""
TAG_PERMISSIONS_OF_TWO_SELECTIONS = """
query {
    node_only: BuiltinTag { edges { node_metadata { permissions { update } } } }
    name_only: BuiltinTag { edges { node_metadata { permissions { fields(fields: ["name"]) { field update } } } } }
}
"""
PERMISSIONS_OF_SEVERAL_KINDS = """
query ($ids: [ID]) {
    CoreNode(ids: $ids) {
        edges { node { id } node_metadata { permissions { fields(fields: ["account_type", "name"]) { field update } } } }
    }
}
"""
NAMED_FIELDS_FRAGMENT = """
fragment NamedFields on InfrahubNodePermissions { fields(fields: $names) { field update } }
"""
TAG_FIELDS = ("name", "description", "profiles", "member_of_groups", "subscriber_of_groups")
"""The attributes and the relationships of a tag, in the order of its schema."""

# A permission stored by a release before the attribute existed has no `applies_to`.
REMOVE_APPLIES_TO = """
MATCH (:CoreObjectPermission)-[:HAS_ATTRIBUTE]->(applies_to:Attribute {name: "applies_to"})
DETACH DELETE applies_to
"""


@dataclass
class CountingChangeCheck(ChangeCheckCommunity):
    report_calls: list[Mapping[str, str]] = field(default_factory=list)
    """The nodes of each report call."""

    asked_fields: list[Sequence[str] | None] = field(default_factory=list)
    """The fields that each report call asks for."""

    async def report(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        permissions: PermissionManager,
        nodes: Mapping[str, str],
        fields: Sequence[str] | None = None,
    ) -> list[ItemPermissions]:
        self.report_calls.append(nodes)
        self.asked_fields.append(fields)
        return await super().report(db=db, branch=branch, permissions=permissions, nodes=nodes, fields=fields)


@pytest.fixture
def counting_change_check(dependency_provider: Provider) -> Generator[CountingChangeCheck]:
    change_check = CountingChangeCheck()
    with override_dependency(build_change_check, lambda: change_check, dependency_provider=dependency_provider):
        yield change_check


@pytest.fixture
def permission_node_classes(default_branch: Branch) -> Generator[None]:
    """Give the permission kinds their node classes, as the start of the server does."""
    kinds = {InfrahubKind.GLOBALPERMISSION: GlobalPermissionNode, InfrahubKind.OBJECTPERMISSION: ObjectPermissionNode}
    previous = {kind: registry.node.get(kind) for kind in kinds}
    registry.node.update(kinds)
    yield
    for kind, node_class in previous.items():
        if node_class is None:
            registry.node.pop(kind, None)
        else:
            registry.node[kind] = node_class


@pytest.fixture
def client(dependency_provider: Provider, redis: dict[int, int] | None) -> Generator[TestClient]:
    from infrahub.server import app  # noqa: PLC0415

    async def _db(singleton: bool = True) -> InfrahubDatabase:
        return await build_database(singleton=False)

    with lock_registry_restored(), override_dependency(build_database, _db, dependency_provider=dependency_provider):
        yield TestClient(app)


async def _run(db: InfrahubDatabase, branch: Branch, source: str, **variables: Any) -> ExecutionResult:
    gql_params = await prepare_graphql_params(db=db, branch=branch)
    return await graphql(
        schema=gql_params.schema, source=source, context_value=gql_params.context, variable_values=variables
    )


async def _run_as(
    db: InfrahubDatabase, branch: Branch, source: str, account: Node, variables: dict[str, Any] | None = None
) -> ExecutionResult:
    gql_params = await prepare_graphql_params(
        db=db,
        branch=branch,
        account_session=AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id),
    )
    return await graphql(
        schema=gql_params.schema, source=source, context_value=gql_params.context, variable_values=variables
    )


async def _create_tag(db: InfrahubDatabase, name: str) -> Node:
    tag = await Node.init(db=db, schema=InfrahubKind.TAG)
    await tag.new(db=db, name=name)
    await tag.save(db=db)
    return tag


async def _create_tag_updater(db: InfrahubDatabase) -> Node:
    """Create an account whose only permission is the update of tags on every branch."""
    account = await add_node(db=db, kind=InfrahubKind.ACCOUNT, name="tag-editor", password="a-password")
    await define_permissions(
        account=account,
        db=db,
        object_permissions=[
            ObjectPermission(namespace="Builtin", name="Tag", action=PermissionAction.UPDATE.value, decision=ALLOW_ALL)
        ],
    )
    return account


async def _create_tag_editor(db: InfrahubDatabase, name: str, applies_to: PermissionAppliesTo) -> dict[str, str]:
    """Create an account whose only permission is the update of tags, on the nodes that `applies_to` names."""
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name=name, password=f"{name}-password")
    await account.save(db=db)
    token = await Node.init(db=db, schema=InternalAccountToken)
    await token.new(db=db, token=f"{name}-token", account=account)
    await token.save(db=db)
    await define_permissions(
        account=account,
        db=db,
        object_permissions=[
            ObjectPermission(
                namespace="Builtin",
                name="Tag",
                action=PermissionAction.UPDATE.value,
                decision=ALLOW_ALL,
                applies_to=applies_to.value,
            )
        ],
        role_name=f"{name}-role",
        group_name=f"{name}-group",
    )
    return {"X-INFRAHUB-KEY": f"{name}-token"}


async def _tag_description(db: InfrahubDatabase, branch: Branch, tag: Node) -> str | None:
    stored = await NodeManager.get_one(db=db, kind=BuiltinTag, id=tag.id, branch=branch, raise_on_error=True)
    return stored.description.value


@pytest.mark.usefixtures("community_change_check")
async def test_community_refuses_to_save_a_permission_with_an_enterprise_value(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    permission_node_classes: None,
) -> None:
    existing = await Node.init(db=db, schema=InfrahubKind.OBJECTPERMISSION)
    await existing.new(db=db, namespace="Builtin", name="Tag", action=PermissionAction.VIEW.value, decision=ALLOW_ALL)
    await existing.save(db=db)

    results = [
        await _run(db, default_branch, CREATE_OBJECT_PERMISSION, action="update", applies_to="owned_objects"),
        await _run(db, default_branch, CREATE_OBJECT_PERMISSION, action="hand_over", applies_to="all_objects"),
        await _run(db, default_branch, CREATE_GLOBAL_PERMISSION, action="manage_ownership"),
        await _run(db, default_branch, UPDATE_OBJECT_PERMISSION, id=existing.id, applies_to="objects_without_owners"),
    ]
    accepted = await _run(db, default_branch, CREATE_OBJECT_PERMISSION, action="update", applies_to="all_objects")

    assert [[error.message for error in result.errors or []] for result in results] == [
        ["The value 'owned_objects' of applies_to needs Infrahub Enterprise"],
        ["The action 'hand_over' needs Infrahub Enterprise"],
        ["The global permission 'manage_ownership' needs Infrahub Enterprise"],
        ["The value 'objects_without_owners' of applies_to needs Infrahub Enterprise"],
    ]
    assert accepted.errors is None
    object_permissions = await NodeManager.query(db=db, schema=CoreObjectPermission, branch=default_branch)
    assert sorted(
        (permission.action.value.value, permission.applies_to.value.value) for permission in object_permissions
    ) == [("update", "all_objects"), ("view", "all_objects")]
    assert await NodeManager.count(db=db, schema=InfrahubKind.GLOBALPERMISSION, branch=default_branch) == 0


@pytest.mark.usefixtures("community_change_check")
async def test_save_check_reads_the_values_that_the_node_holds(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    permission_node_classes: None,
) -> None:
    """A schema from before `applies_to` reads all nodes, and the update of another field checks the stored values."""
    # A plain node skips the check, as a permission stored by Infrahub Enterprise does.
    stored = await Node.init(db=db, schema=InfrahubKind.OBJECTPERMISSION)
    await stored.new(
        db=db,
        namespace="Builtin",
        name="Tag",
        action=PermissionAction.UPDATE.value,
        decision=ALLOW_ALL,
        applies_to=PermissionAppliesTo.OWNED_OBJECTS.value,
    )
    await stored.save(db=db)
    old_schema = registry.schema.get_node_schema(
        name=InfrahubKind.OBJECTPERMISSION, branch=default_branch, duplicate=True
    )
    old_schema.attributes = [attribute for attribute in old_schema.attributes if attribute.name != "applies_to"]
    old_schema.human_friendly_id = ["namespace__value", "name__value", "action__value", "decision__value"]
    old_schema.uniqueness_constraints = [old_schema.human_friendly_id]
    old_schema.display_label = "object:{{ namespace__value }}:{{ name__value }}"

    refused = await _run(db, default_branch, UPDATE_OBJECT_PERMISSION_DESCRIPTION, id=stored.id, description="new")
    accepted = await _run(db, default_branch, CREATE_GLOBAL_PERMISSION, action="edit_default_branch")
    old_schema_permission = await ObjectPermissionNode.init(db=db, schema=old_schema, branch=default_branch)
    await old_schema_permission.new(
        db=db, namespace="Builtin", name="Device", action=PermissionAction.VIEW.value, decision=ALLOW_ALL
    )
    await old_schema_permission.save(db=db)

    assert [error.message for error in refused.errors or []] == [
        "The value 'owned_objects' of applies_to needs Infrahub Enterprise"
    ]
    assert accepted.errors is None
    reloaded = await NodeManager.get_one(
        db=db, kind=CoreObjectPermission, id=stored.id, branch=default_branch, raise_on_error=True
    )
    assert reloaded.description.value is None
    global_permissions = await NodeManager.query(db=db, schema=InfrahubKind.GLOBALPERMISSION, branch=default_branch)
    assert [permission.get_attribute("action").value for permission in global_permissions] == ["edit_default_branch"]
    object_permissions = await NodeManager.query(db=db, schema=CoreObjectPermission, branch=default_branch)
    assert sorted(permission.name.value for permission in object_permissions) == ["Device", "Tag"]


@pytest.mark.usefixtures("community_change_check")
async def test_stored_enterprise_value_gives_no_right(
    db: InfrahubDatabase,
    client: TestClient,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
) -> None:
    """Two accounts have the update of tags as their only permission. One permission applies to owned nodes."""
    all_objects_headers = await _create_tag_editor(
        db=db, name="all-objects", applies_to=PermissionAppliesTo.ALL_OBJECTS
    )
    owned_objects_headers = await _create_tag_editor(
        db=db, name="owned-objects", applies_to=PermissionAppliesTo.OWNED_OBJECTS
    )
    tag = await Node.init(db=db, schema=InfrahubKind.TAG)
    await tag.new(db=db, name="blue")
    await tag.save(db=db)
    branch = await create_branch(db=db, branch_name=BRANCH_NAME)

    # Must execute in a with block to execute the startup/shutdown events
    with client:
        refused = client.post(
            f"/graphql/{BRANCH_NAME}",
            json={"query": UPDATE_TAG, "variables": {"id": tag.id, "description": "from owned objects"}},
            headers=owned_objects_headers,
        )
        description_after_refusal = await _tag_description(db=db, branch=branch, tag=tag)
        allowed = client.post(
            f"/graphql/{BRANCH_NAME}",
            json={"query": UPDATE_TAG, "variables": {"id": tag.id, "description": "from all objects"}},
            headers=all_objects_headers,
        )

    assert [error["message"] for error in refused.json()["errors"]] == [
        "You do not have one of the following permissions: object:Builtin:Tag:update:allow_other"
    ]
    assert description_after_refusal is None
    assert "errors" not in allowed.json()
    assert await _tag_description(db=db, branch=branch, tag=tag) == "from all objects"


async def test_permission_stored_without_applies_to_applies_to_all_nodes(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    default_permission_backend: None,
) -> None:
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="tag-editor", password="a-password")
    await account.save(db=db)
    update_tags = ObjectPermission(
        namespace="Builtin", name="Tag", action=PermissionAction.UPDATE.value, decision=ALLOW_ALL
    )
    await define_permissions(account=account, db=db, object_permissions=[update_tags])
    await db.execute_query(query=REMOVE_APPLIES_TO)

    permissions = await PermissionManager.load_for_account(
        db=db,
        branch=default_branch,
        default_branch_name=registry.default_branch,
        account_session=AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id),
        change_check=ChangeCheckCommunity(),
    )

    assert [
        (permission.name, permission.applies_to)
        for permission in permissions.resolver.permissions["object_permissions"]
    ] == [("Tag", "all_objects")]
    assert permissions.has_permission(permission=update_tags)


async def test_permission_that_does_not_count_stays_in_the_loaded_permissions(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    default_permission_backend: None,
) -> None:
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="owned-tag-editor", password="a-password")
    await account.save(db=db)
    await define_permissions(
        account=account,
        db=db,
        object_permissions=[
            ObjectPermission(
                namespace="Builtin",
                name="Tag",
                action=PermissionAction.UPDATE.value,
                decision=ALLOW_ALL,
                applies_to=PermissionAppliesTo.OWNED_OBJECTS.value,
            ),
            ObjectPermission(namespace="Builtin", name="Tag", action=PermissionAction.VIEW.value, decision=ALLOW_ALL),
        ],
    )

    permissions = await PermissionManager.load_for_account(
        db=db,
        branch=default_branch,
        default_branch_name=registry.default_branch,
        account_session=AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id),
        change_check=ChangeCheckCommunity(),
    )

    assert sorted(
        (permission.action, permission.applies_to)
        for permission in permissions.loaded_permissions["object_permissions"]
    ) == [("update", "owned_objects"), ("view", "all_objects")]
    assert [
        (permission.action, permission.applies_to)
        for permission in permissions.resolver.permissions["object_permissions"]
    ] == [("view", "all_objects")]


class EmptyingChangeCheck(ChangeCheckCommunity):
    """Count no permission, by emptying the lists that it receives."""

    def counted_permissions(self, permissions: AssignedPermissions) -> AssignedPermissions:
        permissions["global_permissions"].clear()
        permissions["object_permissions"].clear()
        return permissions


async def _load_owned_tag_deny(db: InfrahubDatabase, branch: Branch, change_check: ChangeCheck) -> PermissionManager:
    """Load the permissions of an account that may not update the tags it owns, through the change check."""
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="owned-tag-denied", password="a-password")
    await account.save(db=db)
    await define_permissions(
        account=account,
        db=db,
        object_permissions=[
            ObjectPermission(
                namespace="Builtin",
                name="Tag",
                action=PermissionAction.UPDATE.value,
                decision=PermissionDecision.DENY.value,
                applies_to=PermissionAppliesTo.OWNED_OBJECTS.value,
            )
        ],
    )
    return await PermissionManager.load_for_account(
        db=db,
        branch=branch,
        default_branch_name=registry.default_branch,
        account_session=AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id),
        change_check=change_check,
    )


async def test_change_check_that_changes_its_lists_keeps_the_loaded_permissions(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    default_permission_backend: None,
) -> None:
    permissions = await _load_owned_tag_deny(db=db, branch=default_branch, change_check=EmptyingChangeCheck())

    assert [
        (permission.action, permission.decision, permission.applies_to)
        for permission in permissions.loaded_permissions["object_permissions"]
    ] == [("update", PermissionDecision.DENY.value, "owned_objects")]
    assert permissions.resolver.permissions == AssignedPermissions(global_permissions=[], object_permissions=[])


async def test_each_branch_reads_its_own_value_of_applies_to(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
) -> None:
    """The branch sets owned nodes, then the default branch sets the nodes without owners.

    The permissions of an account and of the anonymous role read the value with the same rules.
    """
    permission = await add_node(
        db=db,
        kind=InfrahubKind.OBJECTPERMISSION,
        namespace="Builtin",
        name="Tag",
        action=PermissionAction.UPDATE.value,
        decision=ALLOW_ALL,
    )
    role = await add_node(db=db, kind=InfrahubKind.ACCOUNTROLE, name="tag-editor", permissions=[permission])
    account = await add_node(db=db, kind=InfrahubKind.ACCOUNT, name="tag-editor", password="a-password")
    await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="tag-editors", roles=[role], members=[account])
    branch = await create_branch(db=db, branch_name=BRANCH_NAME)
    for changed_branch, applies_to in (
        (branch, PermissionAppliesTo.OWNED_OBJECTS),
        (default_branch, PermissionAppliesTo.OBJECTS_WITHOUT_OWNERS),
    ):
        stored = await NodeManager.get_one(
            db=db, kind=CoreObjectPermission, id=permission.id, branch=changed_branch, raise_on_error=True
        )
        stored.applies_to.value = applies_to.value
        await stored.save(db=db)

    read: dict[str, list[list[str]]] = {}
    for read_branch in (default_branch, branch):
        account_permissions = await fetch_permissions(account_id=account.id, db=db, branch=read_branch)
        role_permissions = await fetch_role_permissions(role_id=role.id, db=db, branch=read_branch)
        read[read_branch.name] = [
            [loaded.applies_to for loaded in permissions["object_permissions"]]
            for permissions in (account_permissions, role_permissions)
        ]

    assert read == {
        default_branch.name: [["objects_without_owners"], ["objects_without_owners"]],
        BRANCH_NAME: [["owned_objects"], ["owned_objects"]],
    }


async def test_each_node_reports_the_decision_for_its_kind_with_one_report_for_the_page(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    default_permission_backend: None,
    counting_change_check: CountingChangeCheck,
) -> None:
    """The account can update tags on the other branches only, so the default branch reports `ALLOW_OTHER`."""
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="tag-editor", password="a-password")
    await account.save(db=db)
    await define_permissions(
        account=account,
        db=db,
        object_permissions=[
            ObjectPermission(
                namespace="Builtin",
                name="Tag",
                action=PermissionAction.UPDATE.value,
                decision=PermissionDecision.ALLOW_OTHER.value,
            )
        ],
    )
    tags = [await _create_tag(db=db, name="blue"), await _create_tag(db=db, name="red")]

    result = await _run_as(db=db, branch=default_branch, source=TAG_PERMISSIONS, account=account)

    assert result.errors is None
    assert result.data
    assert result.data["BuiltinTag"]["permissions"]["edges"] == [
        {"node": {"kind": "BuiltinTag", "update": "ALLOW_OTHER", "delete": "DENY"}}
    ]
    reports = {edge["node"]["id"]: edge["node_metadata"]["permissions"] for edge in result.data["BuiltinTag"]["edges"]}
    every_field = [
        {"field": name, "update": "ALLOW_OTHER"}
        for name in ["name", "description", "profiles", "member_of_groups", "subscriber_of_groups"]
    ]
    assert reports == {
        tag.id: {
            "update": "ALLOW_OTHER",
            "delete": "DENY",
            "hand_over": "ALLOW_OTHER",
            "fields": every_field,
            "named": [{"field": "description", "update": "ALLOW_OTHER"}],
        }
        for tag in tags
    }
    assert counting_change_check.report_calls == [{tag.id: InfrahubKind.TAG for tag in tags}]


async def test_each_node_reports_the_decision_on_the_branch_of_the_request(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    default_permission_backend: None,
    counting_change_check: CountingChangeCheck,
) -> None:
    """The account can update tags on the other branches only."""
    account = await add_node(db=db, kind=InfrahubKind.ACCOUNT, name="tag-editor", password="a-password")
    await define_permissions(
        account=account,
        db=db,
        object_permissions=[
            ObjectPermission(
                namespace="Builtin",
                name="Tag",
                action=PermissionAction.UPDATE.value,
                decision=PermissionDecision.ALLOW_OTHER.value,
            )
        ],
    )
    tag = await _create_tag(db=db, name="blue")
    branch = await create_branch(db=db, branch_name=BRANCH_NAME)

    on_default = await _run_as(db=db, branch=default_branch, source=TAG_PERMISSIONS_ONLY, account=account)
    on_branch = await _run_as(db=db, branch=branch, source=TAG_PERMISSIONS_ONLY, account=account)

    assert [on_default.errors, on_branch.errors] == [None, None]
    assert on_default.data
    assert on_branch.data
    assert [result["BuiltinTag"]["edges"] for result in (on_default.data, on_branch.data)] == [
        [{"node": {"id": tag.id}, "node_metadata": {"permissions": {"update": "ALLOW_OTHER"}}}],
        [{"node": {"id": tag.id}, "node_metadata": {"permissions": {"update": "ALLOW"}}}],
    ]
    assert counting_change_check.report_calls == [{tag.id: InfrahubKind.TAG}, {tag.id: InfrahubKind.TAG}]


@dataclass
class AskedFieldsTestCase:
    name: str
    selection: str
    """The selection under `permissions` of each tag."""

    asked_fields: list[list[str] | None]
    """The fields that each report call gets."""

    permissions: dict[str, Any]
    """The permissions that the query returns for the tag."""

    variables: dict[str, Any] = field(default_factory=dict)


def _allowed(*names: str) -> list[dict[str, str]]:
    return [{"field": name, "update": "ALLOW"} for name in names]


ASKED_FIELDS_TEST_CASES: list[AskedFieldsTestCase] = [
    AskedFieldsTestCase(
        name="no_fields_selection", selection="update", asked_fields=[[]], permissions={"update": "ALLOW"}
    ),
    AskedFieldsTestCase(
        name="one_name",
        selection='update fields(fields: ["name"]) { field update }',
        asked_fields=[["name"]],
        permissions={"update": "ALLOW", "fields": _allowed("name")},
    ),
    AskedFieldsTestCase(
        name="names_in_another_order_than_the_schema_with_an_unknown_and_a_repeated_name",
        selection='fields(fields: ["description", "unknown", "name", "name"]) { field update }',
        asked_fields=[["description", "unknown", "name"]],
        permissions={"fields": _allowed("name", "description")},
    ),
    AskedFieldsTestCase(
        name="names_of_two_aliases",
        selection='a: fields(fields: ["name"]) { field update } b: fields(fields: ["description"]) { field update }',
        asked_fields=[["name", "description"]],
        permissions={"a": _allowed("name"), "b": _allowed("description")},
    ),
    AskedFieldsTestCase(
        name="empty_list",
        selection="fields(fields: []) { field update }",
        asked_fields=[[]],
        permissions={"fields": []},
    ),
    AskedFieldsTestCase(
        name="null_asks_for_all_fields",
        selection="fields(fields: null) { field update }",
        asked_fields=[None],
        permissions={"fields": _allowed(*TAG_FIELDS)},
    ),
    AskedFieldsTestCase(
        name="no_argument_asks_for_all_fields",
        selection="fields { field update }",
        asked_fields=[None],
        permissions={"fields": _allowed(*TAG_FIELDS)},
    ),
    AskedFieldsTestCase(
        name="names_from_a_variable_in_a_fragment",
        selection="...NamedFields",
        asked_fields=[["name"]],
        permissions={"fields": _allowed("name")},
        variables={"names": ["name"]},
    ),
    AskedFieldsTestCase(
        name="skipped_selection",
        selection="update fields @skip(if: true) { field update }",
        asked_fields=[[]],
        permissions={"update": "ALLOW"},
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in ASKED_FIELDS_TEST_CASES])
async def test_report_gets_the_fields_that_the_query_asks_for(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    default_permission_backend: None,
    counting_change_check: CountingChangeCheck,
    test_case: AskedFieldsTestCase,
) -> None:
    account = await _create_tag_updater(db=db)
    tag = await _create_tag(db=db, name="blue")
    source = "query { BuiltinTag { edges { node_metadata { permissions { %s } } } } }" % test_case.selection
    if test_case.variables:
        source = source.replace("query", "query ($names: [String!])", 1) + NAMED_FIELDS_FRAGMENT

    result = await _run_as(db=db, branch=default_branch, source=source, account=account, variables=test_case.variables)

    assert result.errors is None
    assert result.data
    assert result.data["BuiltinTag"]["edges"] == [{"node_metadata": {"permissions": test_case.permissions}}]
    assert counting_change_check.asked_fields == test_case.asked_fields
    assert counting_change_check.report_calls == [{tag.id: InfrahubKind.TAG}]


async def test_page_with_several_kinds_reports_the_asked_fields_that_each_kind_has(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    default_permission_backend: None,
    counting_change_check: CountingChangeCheck,
) -> None:
    """Both kinds have `name`, and only the account has `account_type`."""
    account = await _create_tag_updater(db=db)
    tag = await _create_tag(db=db, name="blue")

    result = await _run_as(
        db=db,
        branch=default_branch,
        source=PERMISSIONS_OF_SEVERAL_KINDS,
        account=account,
        variables={"ids": [tag.id, account.id]},
    )

    assert result.errors is None
    assert result.data
    fields_by_node = {
        edge["node"]["id"]: edge["node_metadata"]["permissions"]["fields"] for edge in result.data["CoreNode"]["edges"]
    }
    assert fields_by_node == {
        tag.id: _allowed("name"),
        account.id: [{"field": "name", "update": "DENY"}, {"field": "account_type", "update": "DENY"}],
    }
    assert counting_change_check.report_calls == [{tag.id: InfrahubKind.TAG, account.id: InfrahubKind.ACCOUNT}]


async def test_selections_with_other_fields_in_one_request_get_their_own_report(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    default_permission_backend: None,
    counting_change_check: CountingChangeCheck,
) -> None:
    account = await _create_tag_updater(db=db)
    await _create_tag(db=db, name="blue")

    result = await _run_as(db=db, branch=default_branch, source=TAG_PERMISSIONS_OF_TWO_SELECTIONS, account=account)

    assert result.errors is None
    assert result.data == {
        "node_only": {"edges": [{"node_metadata": {"permissions": {"update": "ALLOW"}}}]},
        "name_only": {"edges": [{"node_metadata": {"permissions": {"fields": _allowed("name")}}}]},
    }
    assert sorted(counting_change_check.asked_fields, key=str) == [["name"], []]


async def test_query_without_permissions_makes_no_report(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    default_permission_backend: None,
    counting_change_check: CountingChangeCheck,
) -> None:
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="tag-reader", password="a-password")
    await account.save(db=db)
    await define_permissions(
        account=account,
        db=db,
        object_permissions=[
            ObjectPermission(namespace="Builtin", name="Tag", action=PermissionAction.VIEW.value, decision=ALLOW_ALL)
        ],
    )
    tag = await _create_tag(db=db, name="blue")

    result = await _run_as(db=db, branch=default_branch, source=TAG_METADATA, account=account)

    assert result.errors is None
    assert result.data
    assert [edge["node"]["id"] for edge in result.data["BuiltinTag"]["edges"]] == [tag.id]
    assert counting_change_check.report_calls == []


async def test_request_without_account_session_gets_no_permissions(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    counting_change_check: CountingChangeCheck,
) -> None:
    tag = await _create_tag(db=db, name="blue")

    result = await _run(db=db, branch=default_branch, source=TAG_PERMISSIONS_ONLY)

    assert result.errors is None
    assert result.data
    assert result.data["BuiltinTag"]["edges"] == [{"node": {"id": tag.id}, "node_metadata": {"permissions": None}}]
    assert counting_change_check.report_calls == []
