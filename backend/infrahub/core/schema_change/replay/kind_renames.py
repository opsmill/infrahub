from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey, SchemaNameLineageBuilder
    from infrahub.core.schema_change.replay.planner import PlannedStep, SchemaReplayPlan


class PlannedKindRenames:
    """Reads the kinds that each side of a merge plan renamed."""

    def __init__(self, lineage_builder: SchemaNameLineageBuilder) -> None:
        self.lineage_builder = lineage_builder

    def renamed_by_default_branch(self, *, plan: SchemaReplayPlan) -> dict[str, str]:
        """Return the name after the merge of each kind that the default branch renamed, by its name on the branch."""
        return self._kind_renames(steps=plan.default_on_branch, as_applied=True)

    def renamed_by_branch(self, *, plan: SchemaReplayPlan) -> dict[str, str]:
        """Return the last name of each kind that the branch renamed, by its name when the branch was created."""
        return self._kind_renames(steps=plan.branch_on_default, as_applied=False)

    def _kind_renames(self, *, steps: Sequence[PlannedStep], as_applied: bool) -> dict[str, str]:
        """Return the last name of each kind that the schema changes of these steps renamed, by its name before them, in the order of these names.

        Args:
            steps: The steps of one direction, in their order.
            as_applied: Whether a kind has the name of the schema that the steps are applied to, or the name that the
                side of the schema changes gave it before them.

        """
        schema_changes = [
            replace(step.schema_change, operations=step.operations) if as_applied else step.schema_change
            for step in steps
        ]
        renamed: dict[SchemaElementKey, SchemaElementKey] = self.lineage_builder.build(
            schema_changes=schema_changes
        ).renamed()
        return {
            kind.kind: new.kind
            for kind, new in sorted(renamed.items(), key=lambda item: item[0].kind)
            if kind.section is None
        }
