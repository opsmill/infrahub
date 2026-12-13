from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.account import ObjectPermission
from infrahub.core.constants import PermissionAction, PermissionDecision
from infrahub.exceptions import InitializationError, PermissionDeniedError
from infrahub.log import get_logger

if TYPE_CHECKING:
    from infrahub.graphql.initialization import GraphqlContext

ARTIFACT_RETRY_DENIED = (
    "You need permission to view the proposed change, artifact validator and artifact checks to retry."
)


class ArtifactRetryPermissionGuard:
    """Protect the check results used by task actions and both failed-only retry mutations."""

    def __init__(self, context: GraphqlContext) -> None:
        self.context = context

    def can_view(self) -> bool:
        # All three kinds are branch-agnostic and the retry planner reads them on the default branch.
        try:
            permissions = self.context.active_permissions
        except InitializationError:
            get_logger().warning("No permission manager loaded for artifact retry")
            return False
        return permissions.has_permissions(
            permissions=[
                ObjectPermission(
                    namespace="Core",
                    name=name,
                    action=PermissionAction.VIEW.value,
                    decision=PermissionDecision.ALLOW_DEFAULT.value,
                )
                for name in ("ProposedChange", "ArtifactValidator", "ArtifactCheck")
            ]
        )

    def require_view(self) -> None:
        """Check access before looking up any proposed change or check.

        Raises:
            PermissionDeniedError: If the account cannot view all three kinds.

        """
        if not self.can_view():
            raise PermissionDeniedError(message=ARTIFACT_RETRY_DENIED)
