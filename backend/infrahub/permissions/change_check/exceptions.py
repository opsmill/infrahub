from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.exceptions import PermissionDeniedError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .models import Refusal


class ChangeRefusedError(PermissionDeniedError):
    """Carries the refusals of the change check, so that the HTTP layer can give one error for each refused item."""

    def __init__(self, refusals: Sequence[Refusal]) -> None:
        self.refusals = list(refusals)
        super().__init__(", ".join(refusal.message for refusal in self.refusals))


class RefusedItemError(PermissionDeniedError):
    """One refused item of a change, with the action and the kind that the error payload gives."""

    def __init__(self, refusal: Refusal) -> None:
        self.refusal = refusal
        self.action = refusal.action.value
        self.resource_kind = refusal.kind
        super().__init__(refusal.message)
