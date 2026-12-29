from infrahub.auth.session import AccountSession
from infrahub.core.account import GlobalPermission, ObjectPermission, fetch_permissions
from infrahub.core.branch import Branch
from infrahub.core.constants import GlobalPermissions, InfrahubKind, PermissionAction, PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.database import InfrahubDatabase
from infrahub.permissions import LocalPermissionBackend


async def test_load_permissions(
    db: InfrahubDatabase, default_branch: Branch, session_admin: AccountSession, session_first_account: AccountSession
) -> None:
    backend = LocalPermissionBackend()

    permissions = await backend.load_permissions(db=db, account_session=session_admin, branch=default_branch)

    assert "global_permissions" in permissions
    assert permissions["global_permissions"][0].action == GlobalPermissions.SUPER_ADMIN.value

    assert "object_permissions" in permissions
    assert str(permissions["object_permissions"][0]) == str(
        ObjectPermission(
            namespace="*", name="*", action=PermissionAction.ANY.value, decision=PermissionDecision.ALLOW_ALL.value
        )
    )

    permissions = await backend.load_permissions(db=db, account_session=session_first_account, branch=default_branch)

    assert "global_permissions" in permissions
    assert not permissions["global_permissions"]

    assert "object_permissions" in permissions
    assert not permissions["object_permissions"]


async def test_object_permissions_come_from_the_branch_of_the_request(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: None, first_account: Node
) -> None:
    view = await Node.init(db=db, schema=InfrahubKind.OBJECTPERMISSION)
    await view.new(
        db=db,
        namespace="Builtin",
        name="Tag",
        action=PermissionAction.VIEW.value,
        decision=PermissionDecision.ALLOW_ALL.value,
    )
    await view.save(db=db)
    edit_default_branch = await Node.init(db=db, schema=InfrahubKind.GLOBALPERMISSION)
    await edit_default_branch.new(
        db=db, action=GlobalPermissions.EDIT_DEFAULT_BRANCH.value, decision=PermissionDecision.ALLOW_ALL.value
    )
    await edit_default_branch.save(db=db)
    role = await Node.init(db=db, schema=InfrahubKind.ACCOUNTROLE)
    await role.new(db=db, name="readers", permissions=[view, edit_default_branch])
    await role.save(db=db)
    group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
    await group.new(db=db, name="readers", roles=[role], members=[first_account])
    await group.save(db=db)

    branch = await create_branch(db=db, branch_name="create-tags")
    view_on_branch = await NodeManager.get_one(db=db, id=view.id, branch=branch, raise_on_error=True)
    view_on_branch.action.value = PermissionAction.CREATE.value
    await view_on_branch.save(db=db)

    expected_global = [
        GlobalPermission(
            id=edit_default_branch.id,
            action=GlobalPermissions.EDIT_DEFAULT_BRANCH.value,
            decision=PermissionDecision.ALLOW_ALL.value,
        )
    ]
    for request_branch, action in ((default_branch, PermissionAction.VIEW), (branch, PermissionAction.CREATE)):
        assert await fetch_permissions(db=db, account_id=first_account.id, branch=request_branch) == {
            "global_permissions": expected_global,
            "object_permissions": [
                ObjectPermission(
                    id=view.id,
                    namespace="Builtin",
                    name="Tag",
                    action=action.value,
                    decision=PermissionDecision.ALLOW_ALL.value,
                )
            ],
        }
