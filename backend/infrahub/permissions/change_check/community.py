from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.account import GlobalPermission
from infrahub.core.constants import GlobalPermissions, PermissionAction, PermissionAppliesTo, PermissionDecision
from infrahub.exceptions import EnterpriseRequiredError
from infrahub.permissions.types import AssignedPermissions

from .interface import ChangeCheck
from .models import ItemPermissions

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.account import ObjectPermission
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.permissions.constants import BranchRelativePermissionDecision, PermissionDecisionFlag
    from infrahub.permissions.manager import PermissionManager

    from .models import ChangeSet, Refusal

OWNERSHIP_PERMISSIONS_FEATURE = "ownership_permissions"


class ChangeCheckCommunity(ChangeCheck):
    """Allow every change that the permissions on the kind allow. Owners restrict nothing."""

    @property
    def needs_previous_ownership(self) -> bool:
        return False

    async def check(
        self,
        db: InfrahubDatabase,  # noqa: ARG002
        branch: Branch,  # noqa: ARG002
        permissions: PermissionManager,  # noqa: ARG002
        change_set: ChangeSet,  # noqa: ARG002
    ) -> list[Refusal]:
        """Refuse nothing, and read nothing from the database."""
        return []

    async def report(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        permissions: PermissionManager,
        nodes: Mapping[str, str],
        fields: Sequence[str] | None = None,
    ) -> list[ItemPermissions]:
        """Return the decision for the kind of each node. A change of owners is an update, as for any other value."""
        decisions: dict[str, tuple[BranchRelativePermissionDecision, BranchRelativePermissionDecision, list[str]]] = {}
        for kind in set(nodes.values()):
            schema = db.schema.get(name=kind, branch=branch, duplicate=False)
            decisions[kind] = (
                permissions.resolver.get_branch_decision(
                    branch=branch, node_schema=schema, action=PermissionAction.UPDATE.value
                ),
                permissions.resolver.get_branch_decision(
                    branch=branch, node_schema=schema, action=PermissionAction.DELETE.value
                ),
                list(fields) if fields is not None else [*schema.attribute_names, *schema.relationship_names],
            )
        reports: list[ItemPermissions] = []
        for node_id, kind in nodes.items():
            update, delete, field_names = decisions[kind]
            reports.append(
                ItemPermissions(
                    node_id=node_id,
                    update=update,
                    delete=delete,
                    hand_over=update,
                    fields=dict.fromkeys(field_names, update),
                )
            )
        return reports

    def validate_permission(self, permission: GlobalPermission | ObjectPermission) -> None:
        """Refuse a permission with a value that only Infrahub Enterprise applies.

        Raises:
            EnterpriseRequiredError: When the permission applies to other nodes than all nodes, has the action for
                changing owners, or is the global permission to manage ownership, with any decision.

        """
        if value := _enterprise_value(permission=permission):
            raise EnterpriseRequiredError(
                feature=OWNERSHIP_PERMISSIONS_FEATURE, message=f"{value} needs Infrahub Enterprise"
            )

    def counted_permissions(self, permissions: AssignedPermissions) -> AssignedPermissions:
        """Return the permissions without each one that allows with a value that only Infrahub Enterprise applies.

        A permission that denies with such a value stays, and denies for every node of its kind and action, so that
        a stored Enterprise value never gives a right.
        """
        return AssignedPermissions(
            global_permissions=[
                permission for permission in permissions["global_permissions"] if _counts(permission=permission)
            ],
            object_permissions=[
                permission for permission in permissions["object_permissions"] if _counts(permission=permission)
            ],
        )

    def decision_before_check(
        self,
        branch: Branch,  # noqa: ARG002
        permissions: PermissionManager,
        namespace: str,
        name: str,
        action: str,
    ) -> PermissionDecisionFlag:
        """Return the decision that the permissions of the request give for the kind and the action."""
        return permissions.report_object_permission(namespace=namespace, name=name, action=action)


def _counts(permission: GlobalPermission | ObjectPermission) -> bool:
    return permission.decision == PermissionDecision.DENY.value or not _enterprise_value(permission=permission)


def _enterprise_value(permission: GlobalPermission | ObjectPermission) -> str | None:
    """Name the value of the permission that only Infrahub Enterprise applies. None when the permission has none."""
    if isinstance(permission, GlobalPermission):
        if permission.action == GlobalPermissions.MANAGE_OWNERSHIP.value:
            return f"The global permission '{permission.action}'"
        return None
    if permission.applies_to != PermissionAppliesTo.ALL_OBJECTS.value:
        return f"The value '{permission.applies_to}' of applies_to"
    if permission.action == PermissionAction.HAND_OVER.value:
        return f"The action '{permission.action}'"
    return None
