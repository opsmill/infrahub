from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.account import GlobalPermission, ObjectPermission
from infrahub.core.constants import GlobalPermissions, InfrahubKind, PermissionAction, PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.protocols import CoreAccountGroup
from infrahub.permissions import PermissionManager
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from tests.helpers.ownership import add_node

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

ALLOW_ALL = PermissionDecision.ALLOW_ALL.value

EMEA_GLOBAL = GlobalPermission(action=GlobalPermissions.EDIT_DEFAULT_BRANCH.value, decision=ALLOW_ALL)
EMEA_OBJECT = ObjectPermission(namespace="Builtin", name="Tag", action=PermissionAction.VIEW.value, decision=ALLOW_ALL)
EMEA_FRA_GLOBAL = GlobalPermission(action=GlobalPermissions.MERGE_BRANCH.value, decision=ALLOW_ALL)
EMEA_FRA_OBJECT = ObjectPermission(
    namespace="Builtin", name="Tag", action=PermissionAction.DELETE.value, decision=ALLOW_ALL
)
APAC_GLOBAL = GlobalPermission(action=GlobalPermissions.MANAGE_SCHEMA.value, decision=ALLOW_ALL)
DC_GLOBAL = GlobalPermission(action=GlobalPermissions.MANAGE_REPOSITORIES.value, decision=ALLOW_ALL)
CHAIN_TOP_GLOBAL = GlobalPermission(action=GlobalPermissions.REBASE_BRANCH.value, decision=ALLOW_ALL)
CHAIN_MIDDLE_GLOBAL = GlobalPermission(action=GlobalPermissions.DELETE_BRANCH.value, decision=ALLOW_ALL)
CHAIN_LOW_GLOBAL = GlobalPermission(action=GlobalPermissions.MERGE_PROPOSED_CHANGE.value, decision=ALLOW_ALL)

ALL_PERMISSIONS: list[GlobalPermission | ObjectPermission] = [
    EMEA_GLOBAL,
    EMEA_OBJECT,
    EMEA_FRA_GLOBAL,
    EMEA_FRA_OBJECT,
    APAC_GLOBAL,
    DC_GLOBAL,
]


@dataclass
class GroupTree:
    """`dc` is above `dc-emea` and `dc-apac`, and `dc-emea-fra` is a subgroup of `dc-emea`. Each group has one role.

    `fra_member` is a member of `dc-emea-fra` only, and `emea_member` of `dc-emea` only.
    """

    branch: Branch
    dc: Node
    emea: Node
    emea_fra: Node
    apac: Node
    fra_member: AccountSession
    emea_member: AccountSession


async def _create_session(db: InfrahubDatabase, name: str) -> AccountSession:
    account = await add_node(db=db, kind=InfrahubKind.ACCOUNT, name=name, password="a-password")
    return AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id)


async def _create_group(
    db: InfrahubDatabase,
    name: str,
    permissions: list[GlobalPermission | ObjectPermission],
    parent: Node | None = None,
    member: AccountSession | None = None,
) -> Node:
    permission_nodes = []
    for permission in permissions:
        if isinstance(permission, GlobalPermission):
            node = await add_node(
                db=db, kind=InfrahubKind.GLOBALPERMISSION, action=permission.action, decision=permission.decision
            )
        else:
            node = await add_node(
                db=db,
                kind=InfrahubKind.OBJECTPERMISSION,
                namespace=permission.namespace,
                name=permission.name,
                action=permission.action,
                decision=permission.decision,
            )
        permission_nodes.append(node)
    role = await add_node(db=db, kind=InfrahubKind.ACCOUNTROLE, name=f"{name}-role", permissions=permission_nodes)
    return await add_node(
        db=db,
        kind=InfrahubKind.ACCOUNTGROUP,
        name=name,
        roles=[role],
        parent=parent,
        members=[member.account_id] if member else [],
    )


@pytest.fixture(scope="class")
async def group_tree(
    db: InfrahubDatabase,
    default_branch_scope_class: Branch,
    register_core_models_schema_scope_class: SchemaBranch,
    default_permission_backend_scope_class: None,
) -> GroupTree:
    fra_member = await _create_session(db=db, name="fra-member")
    emea_member = await _create_session(db=db, name="emea-member")
    dc = await _create_group(db=db, name="dc", permissions=[DC_GLOBAL])
    emea = await _create_group(
        db=db, name="dc-emea", permissions=[EMEA_GLOBAL, EMEA_OBJECT], parent=dc, member=emea_member
    )
    emea_fra = await _create_group(
        db=db, name="dc-emea-fra", permissions=[EMEA_FRA_GLOBAL, EMEA_FRA_OBJECT], parent=emea, member=fra_member
    )
    apac = await _create_group(db=db, name="dc-apac", permissions=[APAC_GLOBAL], parent=dc)
    return GroupTree(
        branch=default_branch_scope_class,
        dc=dc,
        emea=emea,
        emea_fra=emea_fra,
        apac=apac,
        fra_member=fra_member,
        emea_member=emea_member,
    )


async def _load(db: InfrahubDatabase, tree: GroupTree, session: AccountSession, branch: Branch) -> PermissionManager:
    return await PermissionManager.load_for_account(
        db=db,
        branch=branch,
        default_branch_name=tree.branch.name,
        account_session=session,
        change_check=ChangeCheckCommunity(),
    )


async def _granted(
    db: InfrahubDatabase, tree: GroupTree, session: AccountSession, branch: Branch | None = None
) -> list[GlobalPermission | ObjectPermission]:
    """Return the permissions of the test that a new request of the account has on the branch."""
    manager = await _load(db=db, tree=tree, session=session, branch=branch or tree.branch)
    return [permission for permission in ALL_PERMISSIONS if manager.has_permission(permission=permission)]


def _set_group_tree(monkeypatch: pytest.MonkeyPatch, value: bool) -> None:
    monkeypatch.setattr(config.SETTINGS.security, "account_group_tree", value)


class TestAccountGroupTree:
    async def test_setting_off_gives_the_roles_of_direct_groups_only(
        self, db: InfrahubDatabase, group_tree: GroupTree, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_group_tree(monkeypatch, value=False)

        assert await _granted(db, group_tree, group_tree.fra_member) == [EMEA_FRA_GLOBAL, EMEA_FRA_OBJECT]
        assert await _granted(db, group_tree, group_tree.emea_member) == [EMEA_GLOBAL, EMEA_OBJECT]
        manager = await _load(db=db, tree=group_tree, session=group_tree.fra_member, branch=group_tree.branch)
        assert manager.account_id == group_tree.fra_member.account_id
        assert await manager.get_group_ids(db=db) == {group_tree.emea_fra.id}

    async def test_groups_of_the_user_are_read_at_the_first_call_and_kept_for_the_request(
        self, db: InfrahubDatabase, group_tree: GroupTree, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_group_tree(monkeypatch, value=False)
        session = await _create_session(db=db, name="late-member")

        manager = await _load(db=db, tree=group_tree, session=session, branch=group_tree.branch)
        first_group = await add_node(
            db=db, kind=InfrahubKind.ACCOUNTGROUP, name="first-group", members=[session.account_id]
        )
        first_read = await manager.get_group_ids(db=db)
        await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="second-group", members=[session.account_id])

        assert [first_read, await manager.get_group_ids(db=db)] == [{first_group.id}, {first_group.id}]

    async def test_setting_on_gives_a_subgroup_member_the_roles_of_every_group_above(
        self, db: InfrahubDatabase, group_tree: GroupTree, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_group_tree(monkeypatch, value=True)

        assert await _granted(db, group_tree, group_tree.fra_member) == [
            EMEA_GLOBAL,
            EMEA_OBJECT,
            EMEA_FRA_GLOBAL,
            EMEA_FRA_OBJECT,
            DC_GLOBAL,
        ]
        manager = await _load(db=db, tree=group_tree, session=group_tree.fra_member, branch=group_tree.branch)
        assert await manager.get_group_ids(db=db) == {group_tree.emea_fra.id, group_tree.emea.id, group_tree.dc.id}

    async def test_setting_on_gives_a_parent_group_member_nothing_from_subgroups(
        self, db: InfrahubDatabase, group_tree: GroupTree, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_group_tree(monkeypatch, value=True)

        assert await _granted(db, group_tree, group_tree.emea_member) == [EMEA_GLOBAL, EMEA_OBJECT, DC_GLOBAL]
        manager = await _load(db=db, tree=group_tree, session=group_tree.emea_member, branch=group_tree.branch)
        assert await manager.get_group_ids(db=db) == {group_tree.emea.id, group_tree.dc.id}

    async def test_setting_on_gives_nothing_through_a_standard_group_in_the_chain(
        self, db: InfrahubDatabase, group_tree: GroupTree, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_group_tree(monkeypatch, value=True)
        session = await _create_session(db=db, name="bridged-member")
        bridge = await add_node(db=db, kind=InfrahubKind.STANDARDGROUP, name="bridge", parent=group_tree.dc)
        bridged = await add_node(
            db=db, kind=InfrahubKind.ACCOUNTGROUP, name="bridged", parent=bridge, members=[session.account_id]
        )

        assert await _granted(db, group_tree, session) == []
        manager = await _load(db=db, tree=group_tree, session=session, branch=group_tree.branch)
        assert await manager.get_group_ids(db=db) == {bridged.id}

    async def test_setting_on_stops_at_the_depth_limit_of_a_hierarchy(
        self, db: InfrahubDatabase, group_tree: GroupTree, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_group_tree(monkeypatch, value=True)
        monkeypatch.setattr(config.SETTINGS.database, "max_depth_search_hierarchy", 1)

        assert await _granted(db, group_tree, group_tree.fra_member) == [
            EMEA_GLOBAL,
            EMEA_OBJECT,
            EMEA_FRA_GLOBAL,
            EMEA_FRA_OBJECT,
        ]

    async def test_setting_on_gives_nothing_from_above_a_deleted_group(
        self, db: InfrahubDatabase, group_tree: GroupTree, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_group_tree(monkeypatch, value=True)
        session = await _create_session(db=db, name="chain-member")
        top = await _create_group(db=db, name="chain-top", permissions=[CHAIN_TOP_GLOBAL])
        middle = await _create_group(db=db, name="chain-middle", permissions=[CHAIN_MIDDLE_GLOBAL], parent=top)
        low = await _create_group(
            db=db, name="chain-low", permissions=[CHAIN_LOW_GLOBAL], parent=middle, member=session
        )
        chain = [CHAIN_TOP_GLOBAL, CHAIN_MIDDLE_GLOBAL, CHAIN_LOW_GLOBAL]
        before = await _load(db=db, tree=group_tree, session=session, branch=group_tree.branch)

        await middle.delete(db=db)

        after = await _load(db=db, tree=group_tree, session=session, branch=group_tree.branch)
        assert [permission for permission in chain if before.has_permission(permission=permission)] == chain
        assert [permission for permission in chain if after.has_permission(permission=permission)] == [CHAIN_LOW_GLOBAL]
        assert await after.get_group_ids(db=db) == {low.id}

    async def test_setting_on_reads_the_tree_of_the_branch_for_object_permissions(
        self, db: InfrahubDatabase, group_tree: GroupTree, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A parent removed on a branch gives no object permission on that branch.

        Global permissions and the groups that identify the user still come from the default branch.
        """
        _set_group_tree(monkeypatch, value=True)
        branch = await create_branch(branch_name="no-parent", db=db)
        emea_fra = await NodeManager.get_one(
            db=db, kind=CoreAccountGroup, branch=branch, id=group_tree.emea_fra.id, raise_on_error=True
        )
        await emea_fra.parent.update(db=db, data=None)
        await emea_fra.save(db=db)

        assert await _granted(db, group_tree, group_tree.fra_member, branch=branch) == [
            EMEA_GLOBAL,
            EMEA_FRA_GLOBAL,
            EMEA_FRA_OBJECT,
            DC_GLOBAL,
        ]
        assert EMEA_OBJECT in await _granted(db, group_tree, group_tree.fra_member)
        manager = await _load(db=db, tree=group_tree, session=group_tree.fra_member, branch=branch)
        assert await manager.get_group_ids(db=db) == {group_tree.emea_fra.id, group_tree.emea.id, group_tree.dc.id}

    async def test_setting_on_follows_a_subgroup_moved_to_another_parent_at_the_next_request(
        self, db: InfrahubDatabase, group_tree: GroupTree, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _set_group_tree(monkeypatch, value=True)
        assert EMEA_GLOBAL in await _granted(db, group_tree, group_tree.fra_member)

        emea_fra = await NodeManager.get_one(
            db=db, kind=CoreAccountGroup, id=group_tree.emea_fra.id, raise_on_error=True
        )
        await emea_fra.parent.update(db=db, data=group_tree.apac)
        await emea_fra.save(db=db)

        assert await _granted(db, group_tree, group_tree.fra_member) == [
            EMEA_FRA_GLOBAL,
            EMEA_FRA_OBJECT,
            APAC_GLOBAL,
            DC_GLOBAL,
        ]
