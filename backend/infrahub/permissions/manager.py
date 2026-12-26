from __future__ import annotations

from typing import TYPE_CHECKING, Self

from infrahub import config
from infrahub.core.account import GlobalPermission, fetch_group_ids
from infrahub.exceptions import PermissionDeniedError
from infrahub.permissions.constants import (
    CHANGE_CHECK_ACTIONS,
    GLOBAL_PERMISSION_DENIAL_MESSAGE,
    PermissionDecisionFlag,
)
from infrahub.permissions.loader import PermissionLoader
from infrahub.permissions.resolver import PermissionResolver
from infrahub.permissions.types import AssignedPermissions

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.auth.session import AccountSession
    from infrahub.core.account import ObjectPermission
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.permissions.change_check.interface import ChangeCheck

__all__ = ["PermissionManager"]


class PermissionManager:
    """Hold the permissions of one request, and who the user is: the account and the groups that give it roles.

    `account_id` stays the account that the permissions were loaded for, also when the session changes account later.
    """

    def __init__(
        self,
        account_session: AccountSession,
        resolver: PermissionResolver,
        loaded_permissions: AssignedPermissions,
        branch: Branch,
        change_check: ChangeCheck,
    ) -> None:
        """Take the permissions that count in the resolver, and all the permissions of the account as loaded.

        A change check can read a loaded permission that does not count, which the resolver does not hold. The branch
        is the branch of the request.
        """
        self.account_session = account_session
        self.resolver = resolver
        self.loaded_permissions = loaded_permissions
        self.branch = branch
        self.change_check = change_check
        self.account_id = account_session.account_id
        self._group_ids: frozenset[str] | None = None

    @classmethod
    async def load_for_account(
        cls,
        db: InfrahubDatabase,
        branch: Branch,
        default_branch_name: str,
        account_session: AccountSession,
        change_check: ChangeCheck,
    ) -> Self:
        """Load the permissions of the account that count in the edition of the change check."""
        loaded = await PermissionLoader(account_session=account_session).load(db=db, branch=branch)
        # The change check gets its own lists, so that `loaded_permissions` keeps every permission that was loaded.
        permissions = change_check.counted_permissions(
            permissions=AssignedPermissions(
                global_permissions=list(loaded["global_permissions"]),
                object_permissions=list(loaded["object_permissions"]),
            )
        )
        resolver = PermissionResolver(permissions=permissions, default_branch_name=default_branch_name)
        return cls(
            account_session=account_session,
            resolver=resolver,
            loaded_permissions=loaded,
            branch=branch,
            change_check=change_check,
        )

    async def get_group_ids(self, db: InfrahubDatabase) -> frozenset[str]:
        """Return the IDs of the groups that give their roles to the account, read at the first call only.

        The groups come from the default branch, so that a membership added on another branch does not change who
        the user is. With the account group tree setting on, the groups above them count too. A session that is not
        authenticated has no group.
        """
        if self._group_ids is None:
            group_ids = (
                await fetch_group_ids(
                    db=db, account_ids=[self.account_id], group_tree=config.SETTINGS.security.account_group_tree
                )
                if self.account_session.authenticated
                else {}
            )
            self._group_ids = group_ids.get(self.account_id, frozenset())
        return self._group_ids

    def is_super_admin(self) -> bool:
        return self.resolver.is_super_admin()

    def report_object_permission(self, namespace: str, name: str, action: str) -> PermissionDecisionFlag:
        """Given a set of permissions, return the permission decision for a given kind and action."""
        return self.resolver.report_object_permission(namespace=namespace, name=name, action=action)

    def resolve_object_permission(self, permission_to_check: ObjectPermission) -> bool:
        """Compute the permissions and check if the one provided is granted."""
        return self.resolver.resolve_object_permission(permission_to_check=permission_to_check)

    def resolve_global_permission(self, permission_to_check: GlobalPermission) -> bool:
        """Tell if a global permission is granted."""
        return self.resolver.resolve_global_permission(action=permission_to_check.action)

    def has_permission(self, permission: GlobalPermission | ObjectPermission) -> bool:
        """Tell if a permission is granted given the permissions loaded in memory."""
        return self.resolver.has_permission(permission=permission)

    def has_permissions(self, permissions: Sequence[GlobalPermission | ObjectPermission]) -> bool:
        """Same as `has_permission` but for multiple permissions, return `True` only if all permissions are granted."""
        return self.resolver.has_permissions(permissions=permissions)

    def raise_for_permission(
        self,
        permission: GlobalPermission | ObjectPermission,
        message: str = "",
        change_check_gets_every_write: bool = False,
    ) -> None:
        """Same as `has_permission` but raise a `PermissionDeniedError` if the permission is not granted.

        Args:
            permission: The permission to check.
            message: The message of the refusal, instead of the message that names the permission.
            change_check_gets_every_write: True when the caller then gives the change check every change that its
                input asks for, so the change check supplies the decision for an object permission to create, update
                or delete.

        Raises:
            PermissionDeniedError: When the requested permission is not granted.

        """
        if self.is_super_admin() or self._is_granted(
            permission=permission, change_check_gets_every_write=change_check_gets_every_write
        ):
            return

        if not message:
            if isinstance(permission, GlobalPermission) and permission.action in GLOBAL_PERMISSION_DENIAL_MESSAGE:
                message = GLOBAL_PERMISSION_DENIAL_MESSAGE[permission.action]
            else:
                message = _missing_permission_message(permission=permission)

        raise PermissionDeniedError(message=message)

    def raise_for_permissions(
        self,
        permissions: Sequence[GlobalPermission | ObjectPermission],
        message: str = "",
        change_check_gets_every_write: bool = False,
    ) -> None:
        """Same as `has_permissions` but raise a `PermissionDeniedError` if any of the permissions is not granted.

        Args:
            permissions: The permissions to check.
            message: The message of the refusal, instead of the message that names the permissions.
            change_check_gets_every_write: True when the caller then gives the change check every change that its
                input asks for, so the change check supplies the decision for an object permission to create, update
                or delete.

        Raises:
            PermissionDeniedError: When at least one of the requested permissions is not granted.

        """
        if self.is_super_admin() or all(
            self._is_granted(permission=permission, change_check_gets_every_write=change_check_gets_every_write)
            for permission in permissions
        ):
            return

        raise PermissionDeniedError(message=message or _missing_permissions_message(permissions=permissions))

    def _is_granted(self, permission: GlobalPermission | ObjectPermission, change_check_gets_every_write: bool) -> bool:
        if (
            not change_check_gets_every_write
            or isinstance(permission, GlobalPermission)
            or permission.action not in CHANGE_CHECK_ACTIONS
        ):
            return self.has_permission(permission=permission)
        required_decision = PermissionDecisionFlag(value=permission.decision)
        decision = self.change_check.decision_before_check(
            branch=self.branch,
            permissions=self,
            namespace=permission.namespace,
            name=permission.name,
            action=permission.action,
        )
        return decision & required_decision == required_decision


def _missing_permission_message(permission: GlobalPermission | ObjectPermission) -> str:
    return f"You do not have the following permission: {permission!s}"


def _missing_permissions_message(permissions: Sequence[GlobalPermission | ObjectPermission]) -> str:
    return f"You do not have one of the following permissions: {' | '.join([str(p) for p in permissions])}"
