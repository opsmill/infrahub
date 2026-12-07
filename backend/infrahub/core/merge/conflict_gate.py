from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from infrahub.core.branch import Branch


class DataConflictGate(Protocol):
    """Refuses the merge of a branch for the conflicts of its diff that the entry point of the merge does not accept."""

    async def check(self, *, source_branch: Branch) -> None:
        """Raise the refusal of the merge when the diff of the branch holds a conflict that refuses it."""
        ...
