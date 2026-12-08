from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY
from infrahub.core.schema_change.enums import SchemaOperationType
from infrahub.core.schema_change.replay.deciders.decider import Decider
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.side_replay import AddedKey, Decisions

if TYPE_CHECKING:
    from infrahub.core.schema_change.replay.refusals import ReplayRefusalWriter
    from infrahub.core.schema_change.replay.schema_reader import ReplaySchemaReader
    from infrahub.core.schema_change.replay.side_replay import Replay, SideOperation


class TakenNameDecider(Decider):
    """Refuses each rename of an attribute or a relationship to a name that the target side gave another element of the kind."""

    def __init__(self, schema_reader: ReplaySchemaReader, refusal_writer: ReplayRefusalWriter) -> None:
        self.schema_reader = schema_reader
        self.refusal_writer = refusal_writer

    def decide(self, *, replay: Replay, decided: Decisions) -> Decisions:
        refusals: dict[int, str] = {}
        for operation in replay.undecided(decided=decided):
            taken = self._taken_name(replay=replay, operation=operation)
            if taken is None:
                continue
            renamed = operation.element
            if isinstance(renamed, AddedKey):
                renamed = None
            refusals.setdefault(
                operation.change_index, self.refusal_writer.one_name(replay=replay, renamed=renamed, element=taken)
            )
        return Decisions(refusals=refusals)

    def _taken_name(self, *, replay: Replay, operation: SideOperation) -> SchemaElementKey | None:
        """Return the element of the target side whose name a rename gives to another element, in the names of the target side.

        Returns:
            `None` for any other operation, and for a rename that the target side made too.

        """
        new_name = operation.operation.value
        if (
            operation.operation.operation_type != SchemaOperationType.ELEMENT_PROPERTY
            or operation.operation.property_name != SCHEMA_ELEMENT_NAME_PROPERTY
            or operation.operation.section is None
            or not isinstance(new_name, str)
            or not isinstance(operation.kind, SchemaElementKey)
        ):
            return None
        kind_on_target = replay.target_lineage.current(origin=operation.kind)
        if kind_on_target is None:
            return None
        taken = SchemaElementKey(kind=kind_on_target.kind, section=operation.operation.section, name=new_name)
        if not self.schema_reader.is_named_by_target(replay=replay, key=taken, change_index=operation.change_index):
            return None
        if replay.target_lineage.origin(current=taken) == operation.element:
            return None
        return taken
