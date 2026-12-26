from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaOperationSection
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.exceptions import (
    Error,
    SchemaNotFoundError,
    SchemaOperationTargetExistsError,
    SchemaOperationTargetNotFoundError,
    ValidationError,
)

if TYPE_CHECKING:
    from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
    from infrahub.core.schema_change.replay.side_replay import Replay

SIDE_TEXTS = {ConflictSide.BRANCH: "the branch", ConflictSide.DEFAULT_BRANCH: "the default branch"}

WITHOUT_THE_RENAME_ADVICE = "Make the branch's changes again on a new branch without the rename."
AFTER_THE_RENAME_ADVICE = "Make the branch's changes again on a new branch created after the rename."
CURRENT_SCHEMA_ADVICE = (
    "Make the branch's changes again on a new branch, which starts with the current schema of the default branch."
)
"""What the user does about a schema change that the schema of the other side cannot take, whatever the reason is."""

RENAMED_KIND_ADVICE = {
    ConflictSide.BRANCH: WITHOUT_THE_RENAME_ADVICE,
    ConflictSide.DEFAULT_BRANCH: AFTER_THE_RENAME_ADVICE,
}
"""What the user does when one side renamed a kind and the change of the other side cannot follow it, by the side that renamed it."""

DIFFERENT_VALUES_ADVICE = "Set the same values on the branch, or rename the kind on the branch."

UNAPPLICABLE_OPERATIONS_ERRORS = (
    ValueError,
    ValidationError,
    SchemaNotFoundError,
    SchemaOperationTargetNotFoundError,
    SchemaOperationTargetExistsError,
)
"""What applying operations and processing the schema they build raise for operations that the schema cannot take."""


def describe_changed_nodes(*, total: int, node_ids: tuple[str, ...] | None, qualifier: str = "") -> str:
    """Describe the total and include the listed node IDs only when supplied."""
    nodes = "1 node" if total == 1 else f"{total} nodes"
    if qualifier:
        nodes = f"{nodes} {qualifier}"
    if node_ids is None:
        return nodes
    first = f"the first {len(node_ids)}: " if len(node_ids) < total else ""
    return f"{nodes} ({first}{', '.join(node_ids)})"


class ReplayRefusalWriter:
    """Writes the refusals of a replay that more than one rule gives."""

    def one_name(self, *, replay: Replay, renamed: SchemaElementKey | None, element: SchemaElementKey) -> str:
        """Return the refusal of two attributes or two relationships that a merge would leave under one name on a kind.

        Args:
            renamed: The element that the source side renamed to that name, as the schema that both sides started
                from names it; `None` when the source side added its element.
            element: The element of the target side, in the names of the target side.

        """
        renamed_by = {replay.source_side: renamed, replay.target_side: replay.target_lineage.origin(current=element)}
        if renamed_by[ConflictSide.BRANCH] is None and renamed_by[ConflictSide.DEFAULT_BRANCH] is None:
            return self._element_on_both_sides(element=element)
        made = {side: self._naming_text(renamed=origin, element=element) for side, origin in renamed_by.items()}
        advice = WITHOUT_THE_RENAME_ADVICE
        if renamed_by[ConflictSide.BRANCH] is None:
            advice = f"Remove '{element.name}' on the branch, or rename it on the branch."
        return (
            f"The branch {made[ConflictSide.BRANCH]}, and the default branch {made[ConflictSide.DEFAULT_BRANCH]}. "
            f"{advice}"
        )

    def unapplicable_operations(self, *, error: Exception) -> str:
        """Return the refusal of operations that the schema cannot take, from the error that applying them raised."""
        message = error.message if isinstance(error, Error) else str(error)
        return f"{message.removesuffix('.')}. {CURRENT_SCHEMA_ADVICE}"

    def _naming_text(self, *, renamed: SchemaElementKey | None, element: SchemaElementKey) -> str:
        if renamed is None:
            return f"added {element.description}"
        return f"renamed {renamed.description} to '{element.name}'"

    def _element_on_both_sides(self, *, element: SchemaElementKey) -> str:
        """Return the refusal of an attribute or a relationship that each side added under this name.

        Each side wrote its own attribute on every node of the kind, and a merge would leave such a node with both. Adding
        a relationship writes no data, and it is refused by the same rule as an attribute.
        """
        ways_out = "Remove it on the branch, or rename it on the branch."
        if element.section == SchemaOperationSection.RELATIONSHIPS:
            # A renamed relationship keeps its identifier, which a kind cannot hold twice for one direction.
            ways_out = "Remove it on the branch."
        return f"Both branches added {element.description}. {ways_out}"
