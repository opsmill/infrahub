from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.auth.session import AccountSession, AnonymousSession
from infrahub.auth.types import AuthType
from infrahub.core.account import GlobalPermission, ObjectPermission
from infrahub.core.branch import Branch
from infrahub.core.constants import GlobalPermissions, PermissionDecision
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import PermissionDeniedError
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.permissions.constants import PermissionDecisionFlag
from infrahub.permissions.manager import PermissionManager
from infrahub.permissions.resolver import PermissionResolver
from infrahub.permissions.types import AssignedPermissions

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.permissions.change_check.interface import ChangeCheck


class UnusableDatabase(InfrahubDatabase):
    """A database that fails on any use, so that a test proves that the code under test reads nothing."""

    def __init__(self) -> None:
        pass

    def __getattribute__(self, name: str) -> Any:
        raise AssertionError(f"The permission manager used the database: {name}")


async def test_session_that_is_not_authenticated_has_no_group_and_reads_nothing() -> None:
    manager = PermissionManager(
        account_session=AnonymousSession(),
        resolver=PermissionResolver(
            permissions={"global_permissions": [], "object_permissions": []}, default_branch_name="main"
        ),
        loaded_permissions={"global_permissions": [], "object_permissions": []},
        branch=Branch(name="main"),
        change_check=ChangeCheckCommunity(),
    )

    assert await manager.get_group_ids(db=UnusableDatabase()) == frozenset()


ALLOW_ALL = PermissionDecision.ALLOW_ALL.value
ALLOW_DEFAULT = PermissionDecision.ALLOW_DEFAULT.value
ALLOW_OTHER = PermissionDecision.ALLOW_OTHER.value
DENY = PermissionDecision.DENY.value
BRANCH = Branch(name="branch-1")


@dataclass
class SuppliedDecisionChangeCheck(ChangeCheckCommunity):
    """Give one decision for every kind and action, and record what the permission manager asked."""

    decision: PermissionDecisionFlag
    asked: list[tuple[str, str, str]] = field(default_factory=list)

    def decision_before_check(
        self, branch: Branch, permissions: PermissionManager, namespace: str, name: str, action: str
    ) -> PermissionDecisionFlag:
        self.asked.append((namespace, name, action))
        return self.decision


def _manager(
    object_permissions: Sequence[ObjectPermission] = (),
    global_permissions: Sequence[GlobalPermission] = (),
    change_check: ChangeCheck | None = None,
) -> PermissionManager:
    permissions = AssignedPermissions(
        global_permissions=list(global_permissions), object_permissions=list(object_permissions)
    )
    return PermissionManager(
        account_session=AccountSession(authenticated=True, auth_type=AuthType.API, account_id="account-1"),
        resolver=PermissionResolver(permissions=permissions, default_branch_name="main"),
        loaded_permissions=permissions,
        branch=BRANCH,
        change_check=change_check or ChangeCheckCommunity(),
    )


def _tag(action: str, decision: int) -> ObjectPermission:
    return ObjectPermission(namespace="Builtin", name="Tag", action=action, decision=decision)


def _refusal(
    manager: PermissionManager,
    permissions: Sequence[GlobalPermission | ObjectPermission],
    change_check_gets_every_write: bool,
) -> str:
    """Return the message of the refusal, and an empty string when the permissions are granted."""
    try:
        manager.raise_for_permissions(
            permissions=permissions, change_check_gets_every_write=change_check_gets_every_write
        )
    except PermissionDeniedError as exc:
        return exc.message
    return ""


def test_permissions_of_a_checked_write_give_the_result_of_permissions_without_a_change_check() -> None:
    """Compare the two checks for every pair of stored permissions and every required permission of the lists."""
    stored = [
        ObjectPermission(namespace=namespace, name=name, action=action, decision=decision)
        for namespace, name in (("*", "*"), ("Builtin", "*"), ("Builtin", "Tag"))
        for action in ("any", "view", "create", "update", "delete")
        for decision in (DENY, ALLOW_DEFAULT, ALLOW_OTHER, ALLOW_ALL)
    ]
    required: list[list[GlobalPermission | ObjectPermission]] = [
        [_tag(action=action, decision=decision)]
        for action in ("view", "create", "update", "delete")
        for decision in (ALLOW_DEFAULT, ALLOW_OTHER)
    ]
    required += [
        [_tag(action="view", decision=ALLOW_DEFAULT), _tag(action="update", decision=ALLOW_DEFAULT)],
        [GlobalPermission(action="manage_accounts", decision=ALLOW_ALL), _tag(action="update", decision=ALLOW_OTHER)],
    ]
    compared = refused = 0

    for object_permissions in ([], *([one] for one in stored), *combinations(stored, 2)):
        manager = _manager(object_permissions=object_permissions)
        for permissions in required:
            expected = _refusal(manager=manager, change_check_gets_every_write=False, permissions=permissions)
            assert _refusal(manager=manager, change_check_gets_every_write=True, permissions=permissions) == (
                expected
            ), (object_permissions, permissions)
            compared += 1
            refused += bool(expected)

    assert compared == (1 + 60 + 1770) * 10
    assert 0 < refused < compared


def test_permissions_of_a_checked_write_ask_the_change_check_for_create_update_and_delete_only() -> None:
    change_check = SuppliedDecisionChangeCheck(decision=PermissionDecisionFlag.ALLOW_ALL)
    manager = _manager(object_permissions=[_tag(action="view", decision=ALLOW_ALL)], change_check=change_check)

    manager.raise_for_permissions(
        change_check_gets_every_write=True,
        permissions=[_tag(action=action, decision=ALLOW_OTHER) for action in ("view", "create", "update", "delete")],
    )

    assert change_check.asked == [
        ("Builtin", "Tag", "create"),
        ("Builtin", "Tag", "update"),
        ("Builtin", "Tag", "delete"),
    ]


def test_permissions_of_a_checked_write_decide_any_and_hand_over_with_the_permissions_of_the_request() -> None:
    change_check = SuppliedDecisionChangeCheck(decision=PermissionDecisionFlag.ALLOW_ALL)
    manager = _manager(change_check=change_check)

    refusals = [
        _refusal(
            manager=manager,
            change_check_gets_every_write=True,
            permissions=[_tag(action=action, decision=ALLOW_OTHER)],
        )
        for action in ("any", "hand_over")
    ]

    assert refusals == [
        "You do not have one of the following permissions: object:Builtin:Tag:any:allow_other",
        "You do not have one of the following permissions: object:Builtin:Tag:hand_over:allow_other",
    ]
    assert change_check.asked == []


def test_permissions_of_a_checked_write_use_the_decision_that_the_change_check_supplies() -> None:
    """The account has no permission to update tags. The change check supplies the decision for other branches."""
    change_check = SuppliedDecisionChangeCheck(decision=PermissionDecisionFlag.ALLOW_OTHER)
    manager = _manager(change_check=change_check)
    on_other_branches = [_tag(action="update", decision=ALLOW_OTHER)]
    on_default_branch = [_tag(action="update", decision=ALLOW_DEFAULT)]

    assert not _refusal(manager=manager, change_check_gets_every_write=True, permissions=on_other_branches)
    assert _refusal(manager=manager, change_check_gets_every_write=True, permissions=on_default_branch) == (
        "You do not have one of the following permissions: object:Builtin:Tag:update:allow_default"
    )
    assert _refusal(manager=manager, change_check_gets_every_write=False, permissions=on_other_branches) == (
        "You do not have one of the following permissions: object:Builtin:Tag:update:allow_other"
    )


def test_change_check_can_refuse_what_the_permissions_grant() -> None:
    change_check = SuppliedDecisionChangeCheck(decision=PermissionDecisionFlag.DENY)
    manager = _manager(object_permissions=[_tag(action="update", decision=ALLOW_ALL)], change_check=change_check)

    with pytest.raises(PermissionDeniedError, match="object:Builtin:Tag:update:allow_default"):
        manager.raise_for_permissions(
            change_check_gets_every_write=True, permissions=[_tag(action="update", decision=ALLOW_DEFAULT)]
        )


def test_change_check_supplies_no_decision_for_view_or_for_a_global_permission() -> None:
    change_check = SuppliedDecisionChangeCheck(decision=PermissionDecisionFlag.ALLOW_ALL)
    manager = _manager(change_check=change_check)

    with pytest.raises(PermissionDeniedError, match="object:Builtin:Tag:view:allow_default"):
        manager.raise_for_permissions(
            change_check_gets_every_write=True, permissions=[_tag(action="view", decision=ALLOW_DEFAULT)]
        )
    with pytest.raises(PermissionDeniedError, match="global:manage_accounts:allow_all"):
        manager.raise_for_permissions(
            change_check_gets_every_write=True,
            permissions=[GlobalPermission(action="manage_accounts", decision=ALLOW_ALL)],
        )
    assert change_check.asked == []


def test_super_admin_passes_without_a_question_to_the_change_check() -> None:
    change_check = SuppliedDecisionChangeCheck(decision=PermissionDecisionFlag.DENY)
    manager = _manager(
        global_permissions=[GlobalPermission(action=GlobalPermissions.SUPER_ADMIN.value, decision=ALLOW_ALL)],
        change_check=change_check,
    )

    manager.raise_for_permissions(
        change_check_gets_every_write=True, permissions=[_tag(action="update", decision=ALLOW_DEFAULT)]
    )

    assert change_check.asked == []


def test_permissions_of_a_checked_write_keep_a_message_that_the_caller_gives() -> None:
    manager = _manager()

    with pytest.raises(PermissionDeniedError, match=r"^Not for this account$"):
        manager.raise_for_permissions(
            change_check_gets_every_write=True,
            permissions=[_tag(action="update", decision=ALLOW_DEFAULT)],
            message="Not for this account",
        )


def test_change_check_gets_the_branch_of_the_request() -> None:
    branches: list[Branch] = []

    class BranchRecordingChangeCheck(ChangeCheckCommunity):
        def decision_before_check(
            self, branch: Branch, permissions: PermissionManager, namespace: str, name: str, action: str
        ) -> PermissionDecisionFlag:
            branches.append(branch)
            return PermissionDecisionFlag.ALLOW_ALL

    manager = _manager(change_check=BranchRecordingChangeCheck())

    manager.raise_for_permission(
        permission=_tag(action="update", decision=ALLOW_OTHER), change_check_gets_every_write=True
    )

    assert branches == [BRANCH]


def test_permissions_of_a_write_that_the_change_check_does_not_get_ask_it_nothing() -> None:
    change_check = SuppliedDecisionChangeCheck(decision=PermissionDecisionFlag.ALLOW_ALL)
    manager = _manager(change_check=change_check)

    with pytest.raises(PermissionDeniedError, match=r"^You do not have the following permission: "):
        manager.raise_for_permission(permission=_tag(action="update", decision=ALLOW_OTHER))

    assert change_check.asked == []
