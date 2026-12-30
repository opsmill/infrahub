from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaChangeLeftOutReason
from infrahub.core.schema_change.operations import REMOVE_OPERATION_TYPES
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.deciders.decider import Decider
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.side_replay import Decisions

if TYPE_CHECKING:
    from infrahub.core.schema_change.replay.side_replay import Replay, SideOperation

ALREADY_REMOVED_REASONS = {
    ConflictSide.BRANCH: SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_BRANCH,
    ConflictSide.DEFAULT_BRANCH: SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_DEFAULT_BRANCH,
}
REMOVED_REASONS = {
    ConflictSide.BRANCH: SchemaChangeLeftOutReason.REMOVED_ON_BRANCH,
    ConflictSide.DEFAULT_BRANCH: SchemaChangeLeftOutReason.REMOVED_ON_DEFAULT_BRANCH,
}


class RemovalDecider(Decider):
    """Decides each operation on a kind or an element that the target side removed."""

    def decide(self, *, replay: Replay, decided: Decisions) -> Decisions:
        left_out: dict[tuple[int, int], SchemaChangeLeftOutReason] = {}
        refusals: dict[int, str] = {}
        for operation in replay.undecided(decided=decided):
            removed = self._removed_on_target(replay=replay, operation=operation)
            if removed is None:
                continue
            if operation.operation.operation_type in REMOVE_OPERATION_TYPES:
                left_out[operation.place] = ALREADY_REMOVED_REASONS[replay.target_side]
            elif replay.is_removed_later(
                after=operation,
                identities=[removed, SchemaElementKey(kind=removed.kind, section=None, name=None)],
            ):
                left_out[operation.place] = REMOVED_REASONS[replay.target_side]
            else:
                refusals.setdefault(operation.change_index, self._refusal(replay=replay, removed=removed))
        return Decisions(left_out=left_out, refusals=refusals)

    def _removed_on_target(self, *, replay: Replay, operation: SideOperation) -> SchemaElementKey | None:
        """Return the kind or the element that the operation acts on and the target side removed, the kind first."""
        for identity in (operation.kind, operation.element):
            if isinstance(identity, SchemaElementKey) and replay.target_lineage.current(origin=identity) is None:
                return identity
        return None

    def _refusal(self, *, replay: Replay, removed: SchemaElementKey) -> str:
        description = removed.description
        match replay.target_side:
            case ConflictSide.DEFAULT_BRANCH:
                return (
                    f"The default branch removed {description}, which the branch changed. "
                    "Remove it on the branch as well."
                )
            case ConflictSide.BRANCH:
                return (
                    f"The branch removed {description}, which the default branch changed. Remove it on the default "
                    "branch as well, or make the branch's changes again on a new branch without the removal."
                )
