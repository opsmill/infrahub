from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.constants import PermissionAction
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.permissions.change_check.models import ChangeSet, ItemChange, Refusal
from infrahub.permissions.manager import PermissionManager
from infrahub.permissions.resolver import PermissionResolver
from infrahub.permissions.types import AssignedPermissions
from infrahub.workers.dependencies import get_change_check

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

    from .conftest import RecordingChangeCheck


async def test_recording_change_check_is_the_change_check_of_the_process(
    db: InfrahubDatabase, default_branch: Branch, recording_change_check: RecordingChangeCheck
) -> None:
    recording_change_check.refused_fields = {"name"}
    recording_change_check.refused_node_actions = {PermissionAction.DELETE}
    change_set = ChangeSet(
        items=(
            ItemChange(node_id="device-1", kind="TestDevice", action=PermissionAction.UPDATE, field="name"),
            ItemChange(node_id="device-1", kind="TestDevice", action=PermissionAction.UPDATE, field="description"),
            ItemChange(node_id="device-2", kind="TestDevice", action=PermissionAction.DELETE),
        )
    )
    permissions = PermissionManager(
        account_session=AccountSession(authenticated=True, auth_type=AuthType.API, account_id="account-1"),
        resolver=PermissionResolver(
            permissions=AssignedPermissions(global_permissions=[], object_permissions=[]), default_branch_name="main"
        ),
        loaded_permissions=AssignedPermissions(global_permissions=[], object_permissions=[]),
        branch=default_branch,
        change_check=ChangeCheckCommunity(),
    )

    refusals = await get_change_check().check(
        db=db, branch=default_branch, permissions=permissions, change_set=change_set
    )

    assert refusals == [
        Refusal(
            node_id="device-1",
            kind="TestDevice",
            node_label="label of device-1",
            field="name",
            action=PermissionAction.UPDATE,
            message="Only the owners can update the field name of TestDevice",
            data={"required_owner": "network-na"},
        ),
        Refusal(
            node_id="device-2",
            kind="TestDevice",
            node_label="label of device-2",
            action=PermissionAction.DELETE,
            message="Only the owners can delete a node of TestDevice",
            data={"required_owner": "network-na"},
        ),
    ]
    assert recording_change_check.change_sets == [change_set]
