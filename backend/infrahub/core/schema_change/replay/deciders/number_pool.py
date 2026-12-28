from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.constants import NUMBER_POOL_ATTRIBUTE_KIND
from infrahub.core.schema_change.applier import ATTRIBUTE_KIND_KEY
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.replay.deciders.decider import Decider
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.refusals import RENAMED_KIND_ADVICE, SIDE_TEXTS
from infrahub.core.schema_change.replay.side_replay import Decisions

if TYPE_CHECKING:
    from infrahub.core.schema_change.replay.side_replay import Replay


class NumberPoolDecider(Decider):
    """Refuses a NumberPool attribute added to a kind that the target side renamed, or to a generic that such a kind inherits.

    The migration of such an attribute reads the nodes of the kind through the schema that the branch it runs on holds
    in memory, which does not hold the name that the other side gave the kind.
    """

    def decide(self, *, replay: Replay, decided: Decisions) -> Decisions:
        renamed_on_target = replay.target_lineage.renamed()
        refusals: dict[int, str] = {}
        for operation in replay.undecided(decided=decided):
            definition = operation.operation.value
            if (
                operation.operation.operation_type != SchemaOperationType.ELEMENT_ADD
                or operation.operation.section != SchemaOperationSection.ATTRIBUTES
                or not isinstance(definition, dict)
                or definition.get(ATTRIBUTE_KIND_KEY) != NUMBER_POOL_ATTRIBUTE_KIND
                or not isinstance(operation.kind, SchemaElementKey)
            ):
                continue
            source_text = SIDE_TEXTS[replay.source_side].capitalize()
            attribute_name = operation.operation.element_name
            if operation.kind in renamed_on_target:
                refusals.setdefault(
                    operation.change_index,
                    f"{source_text} added the NumberPool attribute '{attribute_name}' to "
                    f"{operation.kind.description}, which {SIDE_TEXTS[replay.target_side]} renamed to "
                    f"'{renamed_on_target[operation.kind].kind}'. {RENAMED_KIND_ADVICE[replay.target_side]}",
                )
                continue
            inheriting = replay.renamed_kind_inheriting(generic=operation.kind)
            if inheriting is not None:
                origin, renamed = inheriting
                refusals.setdefault(
                    operation.change_index,
                    f"{source_text} added the NumberPool attribute '{attribute_name}' to the generic "
                    f"'{operation.kind.kind}', and {SIDE_TEXTS[replay.target_side]} renamed {origin.description}, "
                    f"which inherits from it, to '{renamed.kind}'. {RENAMED_KIND_ADVICE[replay.target_side]}",
                )
        return Decisions(refusals=refusals)
