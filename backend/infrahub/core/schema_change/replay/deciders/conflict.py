from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import SCHEMA_PROPERTY_PATH_SEPARATOR
from infrahub.core.schema_change.enums import SchemaChangeLeftOutReason
from infrahub.core.schema_change.operations import PROPERTY_OPERATION_TYPES
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.deciders.decider import Decider
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.side_replay import Decisions

if TYPE_CHECKING:
    from infrahub.core.schema_change.replay.conflict_resolutions import SchemaPropertyResolution
    from infrahub.core.schema_change.replay.side_replay import Replay, SideOperation

CONFLICT_RESOLVED_REASONS = {
    ConflictSide.BRANCH: SchemaChangeLeftOutReason.CONFLICT_RESOLVED_FOR_BRANCH,
    ConflictSide.DEFAULT_BRANCH: SchemaChangeLeftOutReason.CONFLICT_RESOLVED_FOR_DEFAULT_BRANCH,
}

MERGE_UNRESOLVED_CONFLICT_ADVICE = (
    "Select the branch to keep for this conflict in a proposed change, and merge the proposed change."
)
"""What the user does about a conflict on a schema property that has no selection, for a merge."""


class ConflictDecider(Decider):
    """Decides each operation on a property that both sides changed, from the side that the conflict selects."""

    def __init__(self, *, unresolved_conflict_advice: str) -> None:
        """Build the decider.

        Args:
            unresolved_conflict_advice: What the user does about a conflict with no selection, which ends its refusal.

        """
        self.unresolved_conflict_advice = unresolved_conflict_advice

    def decide(self, *, replay: Replay, decided: Decisions) -> Decisions:
        left_out: dict[tuple[int, int], SchemaChangeLeftOutReason] = {}
        refusals: dict[int, str] = {}
        for operation in replay.undecided(decided=decided):
            resolution = self._resolution_of(replay=replay, operation=operation)
            if resolution is None:
                continue
            if resolution.selected is None:
                refusals.setdefault(
                    operation.change_index,
                    f"The conflict on the property '{resolution.property_name}' of "
                    f"{resolution.element.description} is not resolved. {self.unresolved_conflict_advice}",
                )
            elif resolution.selected == replay.target_side:
                left_out[operation.place] = CONFLICT_RESOLVED_REASONS[replay.target_side]
        return Decisions(left_out=left_out, refusals=refusals)

    def _resolution_of(self, *, replay: Replay, operation: SideOperation) -> SchemaPropertyResolution | None:
        """Return the conflict on the property that the operation sets, or on a property that holds it."""
        property_name = operation.operation.property_name
        if (
            operation.operation.operation_type not in PROPERTY_OPERATION_TYPES
            or property_name is None
            or not isinstance(operation.subject, SchemaElementKey)
        ):
            return None
        for resolution in replay.resolutions.resolutions:
            if resolution.element != operation.subject or resolution.property_name is None:
                continue
            if property_name == resolution.property_name or property_name.startswith(
                f"{resolution.property_name}{SCHEMA_PROPERTY_PATH_SEPARATOR}"
            ):
                return resolution
        return None
