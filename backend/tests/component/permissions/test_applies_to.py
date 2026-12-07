from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.account import ObjectPermission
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
from infrahub.permissions.manager import PermissionManager
from infrahub.workers.dependencies import build_database
from tests.helpers.dependency_override import override_dependency
from tests.helpers.graphql import graphql
from tests.helpers.permissions import define_permissions

if TYPE_CHECKING:
    from collections.abc import Generator

    from fast_depends import Provider
    from graphql import ExecutionResult

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch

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
mutation {
    CoreGlobalPermissionCreate(data: { action: { value: "manage_ownership" }, decision: { value: 6 } }) { ok }
}
"""
UPDATE_TAG = """
mutation ($id: String!, $description: String!) {
    BuiltinTagUpdate(data: { id: $id, description: { value: $description } }) { ok }
}
"""
# A permission stored by a release before the attribute existed has no `applies_to`.
REMOVE_APPLIES_TO = """
MATCH (:CoreObjectPermission)-[:HAS_ATTRIBUTE]->(applies_to:Attribute {name: "applies_to"})
DETACH DELETE applies_to
"""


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

    with override_dependency(build_database, _db, dependency_provider=dependency_provider):
        yield TestClient(app)


async def _run(db: InfrahubDatabase, branch: Branch, source: str, **variables: Any) -> ExecutionResult:
    gql_params = await prepare_graphql_params(db=db, branch=branch)
    return await graphql(
        schema=gql_params.schema, source=source, context_value=gql_params.context, variable_values=variables
    )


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
        await _run(db, default_branch, CREATE_GLOBAL_PERMISSION),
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
    )

    assert [
        (permission.name, permission.applies_to)
        for permission in permissions.resolver.permissions["object_permissions"]
    ] == [("Tag", "all_objects")]
    assert permissions.has_permission(permission=update_tags)
