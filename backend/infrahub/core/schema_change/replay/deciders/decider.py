from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub.core.schema_change.replay.side_replay import Decisions, Replay


class Decider(ABC):
    """One rule that decides which operations of a replay are left out and which schema changes are refused."""

    @abstractmethod
    def decide(self, *, replay: Replay, decided: Decisions) -> Decisions:
        """Return the decisions of this rule for the operations that `decided` does not leave out."""
