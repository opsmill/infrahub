from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.account import ObjectPermission
from infrahub.core.constants import InfrahubKind, PermissionAction, PermissionDecision
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.permissions.change_check.models import ItemPermissions
from infrahub.permissions.constants import BranchRelativePermissionDecision
from infrahub.permissions.manager import PermissionManager
from tests.constants import TestKind
from tests.helpers.permissions import define_permissions
from tests.helpers.schema import DEVICE_SCHEMA, load_schema

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

ALLOW = BranchRelativePermissionDecision.ALLOW
DENY = BranchRelativePermissionDecision.DENY


async def test_report_gives_the_decision_for_the_kind_of_each_node(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    default_permission_backend: None,
) -> None:
    """The account can update devices only. An account is a kind that needs a global permission to change."""
    await load_schema(db=db, schema=DEVICE_SCHEMA, branch_name=default_branch.name)
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="device-editor", password="a-password")
    await account.save(db=db)
    await define_permissions(
        account=account,
        db=db,
        object_permissions=[
            ObjectPermission(
                namespace="Testing",
                name="Device",
                action=PermissionAction.UPDATE.value,
                decision=PermissionDecision.ALLOW_ALL.value,
            )
        ],
    )
    permissions = await PermissionManager.load_for_account(
        db=db,
        branch=default_branch,
        default_branch_name=registry.default_branch,
        account_session=AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id),
        change_check=ChangeCheckCommunity(),
    )
    change_check = ChangeCheckCommunity()
    nodes = {"device-1": TestKind.DEVICE, "device-2": TestKind.DEVICE, "account-1": InfrahubKind.ACCOUNT}

    reports = await change_check.report(
        db=db, branch=default_branch, permissions=permissions, nodes=nodes, fields=["name", "interfaces"]
    )
    every_field = await change_check.report(
        db=db, branch=default_branch, permissions=permissions, nodes={"device-1": TestKind.DEVICE}
    )

    device_fields = {"name": ALLOW, "interfaces": ALLOW}
    assert reports == [
        ItemPermissions(node_id="device-1", update=ALLOW, delete=DENY, hand_over=ALLOW, fields=device_fields),
        ItemPermissions(node_id="device-2", update=ALLOW, delete=DENY, hand_over=ALLOW, fields=device_fields),
        ItemPermissions(
            node_id="account-1", update=DENY, delete=DENY, hand_over=DENY, fields={"name": DENY, "interfaces": DENY}
        ),
    ]
    assert every_field == [
        ItemPermissions(
            node_id="device-1",
            update=ALLOW,
            delete=DENY,
            hand_over=ALLOW,
            fields=dict.fromkeys(
                [
                    "airflow",
                    "height",
                    "interfaces",
                    "manufacturer",
                    "member_of_groups",
                    "name",
                    "object_template",
                    "part_number",
                    "profiles",
                    "subscriber_of_groups",
                    "weight",
                ],
                ALLOW,
            ),
        )
    ]
