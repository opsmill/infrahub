from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY
from infrahub.core.schema_change.enums import SchemaOperationType
from infrahub.core.schema_change.replay.deciders.decider import Decider
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.refusals import SIDE_TEXTS, WITHOUT_THE_RENAME_ADVICE
from infrahub.core.schema_change.replay.side_replay import Decisions

if TYPE_CHECKING:
    from infrahub.core.schema_change.replay.side_replay import Replay


class RenamedKindFieldDecider(Decider):
    """Refuses the rename of a field of a kind that the target side renamed, or of a generic that such a kind inherits.

    The merge applies the kind migration and the rename of an attribute to different vertices of each node, so a read
    of such a node can return the value from before the branch. A renamed relationship keeps its identifier and moves
    no data, and it is refused by the same rule as an attribute.
    """

    def decide(self, *, replay: Replay, decided: Decisions) -> Decisions:
        renamed_on_target = replay.target_lineage.renamed()
        refusals: dict[int, str] = {}
        for operation in replay.undecided(decided=decided):
            new_name = operation.operation.value
            if (
                operation.operation.operation_type != SchemaOperationType.ELEMENT_PROPERTY
                or operation.operation.property_name != SCHEMA_ELEMENT_NAME_PROPERTY
                or operation.operation.section is None
                or not isinstance(new_name, str)
                or not isinstance(operation.kind, SchemaElementKey)
            ):
                continue
            field = SchemaElementKey(
                kind=operation.operation.kind,
                section=operation.operation.section,
                name=operation.operation.element_name,
            )
            renaming = f"{SIDE_TEXTS[replay.source_side].capitalize()} renamed {field.description} to '{new_name}'"
            target_text = SIDE_TEXTS[replay.target_side]
            if operation.kind in renamed_on_target:
                refusals.setdefault(
                    operation.change_index,
                    f"{renaming}, and {target_text} renamed {operation.kind.description} to "
                    f"'{renamed_on_target[operation.kind].kind}'. {WITHOUT_THE_RENAME_ADVICE}",
                )
                continue
            inheriting = replay.renamed_kind_inheriting(generic=operation.kind)
            if inheriting is not None:
                origin, renamed = inheriting
                refusals.setdefault(
                    operation.change_index,
                    f"{renaming}, and {target_text} renamed {origin.description}, which inherits from "
                    f"'{operation.kind.kind}', to '{renamed.kind}'. {WITHOUT_THE_RENAME_ADVICE}",
                )
        return Decisions(refusals=refusals)
