from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.account import GlobalPermission, ObjectPermission
from infrahub.core.branch import Branch
from infrahub.core.constants import PermissionAction, PermissionDecision
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import EnterpriseRequiredError
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.permissions.change_check.models import ChangeSet, ItemChange, LinkChange, LinkEnd, OwnerChange
from infrahub.permissions.constants import PermissionDecisionFlag
from infrahub.permissions.manager import PermissionManager
from infrahub.permissions.resolver import PermissionResolver
from infrahub.permissions.types import AssignedPermissions

ALLOW_ALL = PermissionDecision.ALLOW_ALL.value
DENY = PermissionDecision.DENY.value


class UnusableDatabase(InfrahubDatabase):
    """A database that fails on any use, so that a test proves that the code under test reads nothing."""

    def __init__(self) -> None:
        pass

    def __getattribute__(self, name: str) -> Any:
        raise AssertionError(f"The change check used the database: {name}")


def _object_permission(
    action: str = "update", applies_to: str = "all_objects", decision: int = ALLOW_ALL
) -> ObjectPermission:
    return ObjectPermission(namespace="Infra", name="Device", action=action, decision=decision, applies_to=applies_to)


async def test_check_refuses_nothing_and_reads_nothing() -> None:
    change_set = ChangeSet(
        items=(
            ItemChange(node_id="device-1", kind="InfraDevice", action=PermissionAction.DELETE),
            ItemChange(node_id="device-2", kind="InfraDevice", action=PermissionAction.UPDATE, field="name"),
        ),
        links=(
            LinkChange(
                identifier="device__tags",
                source=LinkEnd(node_id="device-2", kind="InfraDevice", field="tags"),
                peer=LinkEnd(node_id="tag-1", kind="BuiltinTag", field="devices"),
            ),
        ),
        owner_changes=(OwnerChange(node_id="device-2", kind="InfraDevice"),),
        cascade_node_ids=("interface-1",),
    )
    permissions = PermissionManager(
        account_session=AccountSession(authenticated=True, auth_type=AuthType.API, account_id="account-1"),
        resolver=PermissionResolver(
            permissions=AssignedPermissions(global_permissions=[], object_permissions=[]), default_branch_name="main"
        ),
        loaded_permissions=AssignedPermissions(global_permissions=[], object_permissions=[]),
        branch=Branch(name="main"),
        change_check=ChangeCheckCommunity(),
    )

    refusals = await ChangeCheckCommunity().check(
        db=UnusableDatabase(), branch=Branch(name="main"), permissions=permissions, change_set=change_set
    )

    assert refusals == []


@dataclass
class AcceptedCase:
    name: str
    permission: GlobalPermission | ObjectPermission


@pytest.mark.parametrize(
    "case",
    [
        AcceptedCase(name="object_permission_on_all_objects", permission=_object_permission()),
        AcceptedCase(name="object_permission_with_the_any_action", permission=_object_permission(action="any")),
        AcceptedCase(name="global_permission", permission=GlobalPermission(action="manage_schema", decision=ALLOW_ALL)),
    ],
    ids=lambda case: case.name,
)
def test_validate_permission_accepts_a_permission_without_an_enterprise_value(case: AcceptedCase) -> None:
    ChangeCheckCommunity().validate_permission(permission=case.permission)


@dataclass
class RefusedCase:
    name: str
    permission: GlobalPermission | ObjectPermission
    message: str


@pytest.mark.parametrize(
    "case",
    [
        RefusedCase(
            name="applies_to_owned_objects",
            permission=_object_permission(applies_to="owned_objects"),
            message="The value 'owned_objects' of applies_to needs Infrahub Enterprise",
        ),
        RefusedCase(
            name="applies_to_objects_without_owners",
            permission=_object_permission(applies_to="objects_without_owners"),
            message="The value 'objects_without_owners' of applies_to needs Infrahub Enterprise",
        ),
        RefusedCase(
            name="action_for_changing_owners",
            permission=_object_permission(action="hand_over"),
            message="The action 'hand_over' needs Infrahub Enterprise",
        ),
        RefusedCase(
            name="action_for_changing_owners_that_denies",
            permission=_object_permission(action="hand_over", decision=DENY),
            message="The action 'hand_over' needs Infrahub Enterprise",
        ),
        RefusedCase(
            name="global_permission_to_manage_ownership",
            permission=GlobalPermission(action="manage_ownership", decision=ALLOW_ALL),
            message="The global permission 'manage_ownership' needs Infrahub Enterprise",
        ),
        RefusedCase(
            name="global_permission_to_manage_ownership_that_denies",
            permission=GlobalPermission(action="manage_ownership", decision=DENY),
            message="The global permission 'manage_ownership' needs Infrahub Enterprise",
        ),
    ],
    ids=lambda case: case.name,
)
def test_validate_permission_refuses_an_enterprise_value(case: RefusedCase) -> None:
    with pytest.raises(EnterpriseRequiredError, match=f"^{re.escape(case.message)}$") as raised:
        ChangeCheckCommunity().validate_permission(permission=case.permission)

    assert raised.value.feature == "ownership_permissions"


def test_counted_permissions_drops_each_allow_with_an_enterprise_value() -> None:
    manage_schema = GlobalPermission(action="manage_schema", decision=ALLOW_ALL)
    update_all = _object_permission()
    permissions = AssignedPermissions(
        global_permissions=[GlobalPermission(action="manage_ownership", decision=ALLOW_ALL), manage_schema],
        object_permissions=[
            _object_permission(applies_to="owned_objects"),
            update_all,
            _object_permission(action="hand_over"),
        ],
    )

    counted = ChangeCheckCommunity().counted_permissions(permissions=permissions)

    assert counted == AssignedPermissions(global_permissions=[manage_schema], object_permissions=[update_all])


def test_counted_permissions_keeps_each_deny_with_an_enterprise_value() -> None:
    permissions = AssignedPermissions(
        global_permissions=[GlobalPermission(action="manage_ownership", decision=DENY)],
        object_permissions=[
            _object_permission(applies_to="owned_objects", decision=DENY),
            _object_permission(applies_to="objects_without_owners", decision=DENY),
            _object_permission(action="hand_over", decision=DENY),
        ],
    )

    counted = ChangeCheckCommunity().counted_permissions(permissions=permissions)

    assert counted == permissions


@dataclass
class StoredValueCase:
    name: str
    decision: int
    can_update_every_kind: bool
    expected: PermissionDecisionFlag


@pytest.mark.parametrize(
    "case",
    [
        StoredValueCase(
            name="deny_refuses_every_node_of_its_kind",
            decision=DENY,
            can_update_every_kind=True,
            expected=PermissionDecisionFlag.DENY,
        ),
        StoredValueCase(
            name="allow_takes_no_right",
            decision=ALLOW_ALL,
            can_update_every_kind=True,
            expected=PermissionDecisionFlag.ALLOW_ALL,
        ),
        StoredValueCase(
            name="allow_gives_no_right",
            decision=ALLOW_ALL,
            can_update_every_kind=False,
            expected=PermissionDecisionFlag.DENY,
        ),
    ],
    ids=lambda case: case.name,
)
def test_stored_enterprise_value_never_gives_a_right(case: StoredValueCase) -> None:
    """The account has one permission on devices that applies to owned objects, and can update every kind or none."""
    every_kind = [ObjectPermission(namespace="*", name="*", action="update", decision=ALLOW_ALL)]
    permissions = AssignedPermissions(
        global_permissions=[],
        object_permissions=[
            *(every_kind if case.can_update_every_kind else []),
            _object_permission(applies_to="owned_objects", decision=case.decision),
        ],
    )

    resolver = PermissionResolver(
        permissions=ChangeCheckCommunity().counted_permissions(permissions=permissions), default_branch_name="main"
    )

    assert resolver.report_object_permission(namespace="Infra", name="Device", action="update") == case.expected


@pytest.mark.parametrize("action", ["create", "update", "delete"])
def test_decision_before_check_is_the_decision_of_the_permissions_of_the_request(action: str) -> None:
    """A permission on one branch type for the action scores higher than the `any` permission on all branches."""
    assigned = AssignedPermissions(
        global_permissions=[],
        object_permissions=[
            ObjectPermission(namespace="*", name="*", action="any", decision=ALLOW_ALL),
            _object_permission(action=action, decision=PermissionDecision.ALLOW_DEFAULT.value),
        ],
    )
    permissions = PermissionManager(
        account_session=AccountSession(authenticated=True, auth_type=AuthType.API, account_id="account-1"),
        resolver=PermissionResolver(permissions=assigned, default_branch_name="main"),
        loaded_permissions=assigned,
        branch=Branch(name="main"),
        change_check=ChangeCheckCommunity(),
    )

    decision = ChangeCheckCommunity().decision_before_check(
        branch=Branch(name="main"), permissions=permissions, namespace="Infra", name="Device", action=action
    )
    other_kind = ChangeCheckCommunity().decision_before_check(
        branch=Branch(name="main"), permissions=permissions, namespace="Infra", name="Site", action=action
    )

    assert decision == permissions.report_object_permission(namespace="Infra", name="Device", action=action)
    assert decision == PermissionDecisionFlag.ALLOW_DEFAULT
    assert other_kind == PermissionDecisionFlag.ALLOW_ALL
