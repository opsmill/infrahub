from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.account import ObjectPermission
from infrahub.core.constants import InfrahubKind, PermissionAction
from infrahub.core.node import Node
from tests.helpers.permissions import define_permissions

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.account import GlobalPermission
    from infrahub.core.branch import Branch
    from infrahub.core.constants import PermissionDecision
    from infrahub.database import InfrahubDatabase


async def create_viewer(
    db: InfrahubDatabase,
    name: str,
    viewable: Sequence[tuple[str, str, PermissionDecision]],
    *,
    global_permissions: list[GlobalPermission] | None = None,
) -> AccountSession:
    """Create an account that holds the view permission on each namespace and name given, with its decision."""
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name=name, account_type="User", password=f"{name}-password")
    await account.save(db=db)
    await define_permissions(
        account=account,
        db=db,
        global_permissions=global_permissions,
        object_permissions=[
            ObjectPermission(
                namespace=namespace, name=kind_name, action=PermissionAction.VIEW.value, decision=decision.value
            )
            for namespace, kind_name, decision in viewable
        ],
        role_name=f"{name}-role",
        group_name=f"{name}-group",
    )
    return AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id)


async def create_named_node(db: InfrahubDatabase, branch: Branch, kind: str, name: str) -> Node:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, name=name)
    await node.save(db=db)
    return node
