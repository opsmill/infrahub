from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.account import GlobalPermission, ObjectPermission
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.permissions.constants import PermissionDecisionFlag
    from infrahub.permissions.manager import PermissionManager
    from infrahub.permissions.types import AssignedPermissions

    from .models import ChangeSet, ItemPermissions, Refusal


class ChangeCheck(ABC):
    """Decide what an account can change, beyond the permissions on a kind.

    A process builds one change check. An implementation must not change data.
    """

    @property
    @abstractmethod
    def needs_previous_ownership(self) -> bool:
        """Tell if `check` reads the owners that applied to an item before the write, in `OwnerChange`.

        The update of a node reads them before it writes, only for a change check that needs them. No lock covers the
        read, so two concurrent updates of the owners of one node can both give the owners from before the first one.
        """

    @abstractmethod
    async def check(
        self, db: InfrahubDatabase, branch: Branch, permissions: PermissionManager, change_set: ChangeSet
    ) -> list[Refusal]:
        """Return one refusal for each item of the change that the account cannot make, and none for an allowed change.

        The call comes in the transaction of the mutation. A create, an update and a relationship change are
        written before the call, so the owners that apply after the change can be read. A delete is not written yet.

        Args:
            db: The transaction of the mutation.
            branch: The branch of the mutation.
            permissions: The permissions of the request, which hold the account session.
            change_set: What the mutation changes.

        """

    @abstractmethod
    async def report(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        permissions: PermissionManager,
        nodes: Mapping[str, str],
        fields: Sequence[str] | None = None,
    ) -> list[ItemPermissions]:
        """Return what the account can do to each node, with the decisions that `check` applies.

        Args:
            db: The database handle of the request.
            branch: The branch of the request.
            permissions: The permissions of the request, which hold the account session.
            nodes: The kind of each node, by node ID.
            fields: The attributes and relationships to report, for the nodes of every kind. None reports every one of
                the kind, and an empty list reports none. A name comes from the request as it is, so a kind can lack
                it: it must not raise an error, and an entry for it is ignored.

        Returns:
            One report for each node. Its `fields` has an entry for each name of `fields` that the kind of the node has,
            and can leave out only the names that the kind lacks.

        """

    @abstractmethod
    def validate_permission(self, permission: GlobalPermission | ObjectPermission) -> None:
        """Refuse a permission that a user saves with a value that this edition does not support.

        Raises:
            EnterpriseRequiredError: When the permission holds a value that needs Infrahub Enterprise.

        """

    @abstractmethod
    def counted_permissions(self, permissions: AssignedPermissions) -> AssignedPermissions:
        """Return the permissions of an account that count in this edition.

        A permission that the edition does not support must never give a right: drop it when it allows, and keep or
        widen it when it denies. A permission cannot change, so a wider deny is a new permission.
        """

    @abstractmethod
    def decision_before_check(
        self, branch: Branch, permissions: PermissionManager, namespace: str, name: str, action: str
    ) -> PermissionDecisionFlag:
        """Return the decision for a kind and an action that a mutation needs before it writes and runs the check.

        The mutation does not know the nodes that it changes yet, so the decision is for the kind. The caller then
        gives `check` every change that its input asks for, so an implementation can return a wider decision than the
        permissions of the request give when `check` decides for each node. `check` does not get the values and the
        nodes that the write derives from these changes.

        Args:
            branch: The branch of the mutation.
            permissions: The permissions of the request.
            namespace: The namespace of the kind.
            name: The name of the kind.
            action: The action that the mutation needs on the kind: create, update or delete.

        """
