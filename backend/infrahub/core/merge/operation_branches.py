from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub.core.branch import Branch


@dataclass(frozen=True)
class OperationBranches:
    """The two branches of a merge or a rebase, by the direction of the operation and by their role.

    Raises:
        ValueError: When not exactly one of the two branches is the default branch.

    """

    source: Branch
    """The branch whose changes the operation brings in."""

    target: Branch
    """The branch that the operation writes."""

    def __post_init__(self) -> None:
        if self.source.is_default == self.target.is_default:
            raise ValueError(
                f"Exactly one of the branches '{self.source.name}' and '{self.target.name}' must be the default branch"
            )

    @property
    def user_branch(self) -> Branch:
        """The branch of the user, which has a `branched_from` and a diff."""
        return self.target if self.source.is_default else self.source

    @property
    def default_branch(self) -> Branch:
        return self.source if self.source.is_default else self.target
