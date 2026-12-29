from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from infrahub.core.schema.derived_kinds import get_kind_with_derived_kinds
from infrahub.core.schema_change.enums import SchemaOperationSection

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineageBuilder
    from infrahub.core.schema_change.replay.planner import PlannedStep


def get_attribute_renames(
    *, steps: Sequence[PlannedStep], lineage_builder: SchemaNameLineageBuilder
) -> dict[str, dict[str, str]]:
    """Return the name after the steps of each attribute that they rename, by its kind and its name before them.

    A renamed attribute is also listed for each kind that inherits it before the steps, and for the kinds of their
    profiles and object templates.

    Args:
        steps: The accepted steps of one direction, in their order.

    """
    lineage = lineage_builder.build(
        schema_changes=[replace(step.schema_change, operations=step.operations) for step in steps]
    )
    renames: dict[str, dict[str, str]] = {}
    for before, after in lineage.renamed().items():
        if before.section is not SchemaOperationSection.ATTRIBUTES or before.name is None or after.name is None:
            continue
        for kind in _kinds_holding(schema=steps[0].origin_schema, kind=before.kind):
            renames.setdefault(kind, {})[before.name] = after.name
    return renames


def _kinds_holding(*, schema: SchemaBranch | None, kind: str) -> set[str]:
    """Return the kind, the kinds that inherit its attributes, and the kinds of their profiles and object templates."""
    if schema is None:
        return {kind}
    return {
        name
        for node_kind in (kind, *schema.get_kinds_inheriting(name=kind))
        for name in get_kind_with_derived_kinds(node_kind=node_kind)
        if schema.has(name=name)
    }
