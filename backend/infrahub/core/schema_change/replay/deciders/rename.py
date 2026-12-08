from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaChangeLeftOutReason
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.deciders.decider import Decider
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.refusals import WITHOUT_THE_RENAME_ADVICE
from infrahub.core.schema_change.replay.side_replay import Decisions

if TYPE_CHECKING:
    from infrahub.core.schema_change.replay.side_replay import Replay, SideOperation

ALREADY_RENAMED_REASONS = {
    ConflictSide.BRANCH: SchemaChangeLeftOutReason.ALREADY_RENAMED_ON_BRANCH,
    ConflictSide.DEFAULT_BRANCH: SchemaChangeLeftOutReason.ALREADY_RENAMED_ON_DEFAULT_BRANCH,
}


class RenameDecider(Decider):
    """Decides the renames of each kind and each element that both sides renamed."""

    def decide(self, *, replay: Replay, decided: Decisions) -> Decisions:
        renamed_on_target = replay.target_lineage.renamed()
        renames: dict[SchemaElementKey, list[SideOperation]] = {}
        for operation in replay.undecided(decided=decided):
            subject = operation.subject
            if isinstance(subject, SchemaElementKey) and subject in renamed_on_target and operation.operation.is_rename:
                renames.setdefault(subject, []).append(operation)

        left_out: dict[tuple[int, int], SchemaChangeLeftOutReason] = {}
        refusals: dict[int, str] = {}
        for subject, operations in renames.items():
            source_now = replay.source_lineage.current(origin=subject)
            if source_now is None:
                continue
            names = {
                replay.source_side: self._own_name(key=source_now),
                replay.target_side: self._own_name(key=renamed_on_target[subject]),
            }
            if names[replay.source_side] != names[replay.target_side]:
                refusals.setdefault(
                    operations[0].change_index,
                    f"Both branches renamed {subject.description}: the branch to "
                    f"'{names[ConflictSide.BRANCH]}', the default branch to '{names[ConflictSide.DEFAULT_BRANCH]}'. "
                    f"{WITHOUT_THE_RENAME_ADVICE}",
                )
            elif subject.section is None:
                for operation in operations:
                    left_out[operation.place] = ALREADY_RENAMED_REASONS[replay.target_side]
            else:
                # The diff holds no conflict for a name that both sides gave, and each side wrote its own attribute on every node.
                refusals.setdefault(
                    operations[0].change_index,
                    f"Both branches renamed {subject.description} to '{names[replay.source_side]}'. "
                    f"{WITHOUT_THE_RENAME_ADVICE}",
                )
        return Decisions(left_out=left_out, refusals=refusals)

    def _own_name(self, *, key: SchemaElementKey) -> str:
        return key.kind if key.name is None else key.name
