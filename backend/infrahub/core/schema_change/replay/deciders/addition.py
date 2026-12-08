from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.enums import SchemaChangeLeftOutReason, SchemaOperationType
from infrahub.core.schema_change.operations import (
    ADD_OPERATION_TYPES,
    INSTANCE_ID_KEY,
    NUMBER_POOL_ID_KEY,
    read_kind_name,
)
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.deciders.decider import Decider
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.refusals import UNAPPLICABLE_OPERATIONS_ERRORS
from infrahub.core.schema_change.replay.side_replay import AddedKey, Decisions

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

    from infrahub.core.schema_change.candidate import SchemaCandidateBuilder
    from infrahub.core.schema_change.operations import KindName
    from infrahub.core.schema_change.replay.refusals import ReplayRefusalWriter
    from infrahub.core.schema_change.replay.schema_reader import ReplaySchemaReader
    from infrahub.core.schema_change.replay.side_replay import Replay, SideOperation
    from infrahub.core.schema_change.replay.target_namer import SchemaReplayTargetNamer

ORDER_WEIGHT_KEY = "order_weight"

DEFINITION_KEYS_OF_ONE_SIDE = frozenset({INSTANCE_ID_KEY, ORDER_WEIGHT_KEY, NUMBER_POOL_ID_KEY})
"""The values of a definition that a side sets without a stored operation, so two sides never hold the same ones."""

ALREADY_EXISTS_REASONS = {
    ConflictSide.BRANCH: SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_BRANCH,
    ConflictSide.DEFAULT_BRANCH: SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH,
}
ADDED_AND_REMOVED_REASONS = {
    ConflictSide.BRANCH: SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH,
    ConflictSide.DEFAULT_BRANCH: SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_DEFAULT_BRANCH,
}


class AdditionDecider(Decider):
    """Decides each addition of a kind or an element under a name that the target side gave, with the later operations on it.

    The target side gave the name by an addition or, for an attribute or a relationship, by a rename. An attribute or
    a relationship that both sides then hold under one name is refused whatever its two definitions, and a kind is
    compared with the kind of the target side.
    """

    def __init__(
        self,
        candidate_builder: SchemaCandidateBuilder,
        target_namer: SchemaReplayTargetNamer,
        schema_reader: ReplaySchemaReader,
        refusal_writer: ReplayRefusalWriter,
    ) -> None:
        self.candidate_builder = candidate_builder
        self.target_namer = target_namer
        self.schema_reader = schema_reader
        self.refusal_writer = refusal_writer

    def decide(self, *, replay: Replay, decided: Decisions) -> Decisions:
        left_out: dict[tuple[int, int], SchemaChangeLeftOutReason] = {}
        refusals: dict[int, str] = {}
        last_kind_names: dict[AddedKey, KindName] = {}
        last_element_names: dict[AddedKey, str] = {}
        for addition in replay.undecided(decided=decided):
            added = addition.subject
            if (
                addition.operation.operation_type not in ADD_OPERATION_TYPES
                or addition.place in left_out
                or not isinstance(added, AddedKey)
            ):
                continue
            first_name = self._name_on_target(replay=replay, addition=addition, renames=[])
            if first_name is None or not self.schema_reader.is_named_by_target(
                replay=replay, key=first_name, change_index=addition.change_index
            ):
                continue
            later = [
                operation
                for operation in replay.operations
                if operation.place > addition.place and added in {operation.kind, operation.element}
            ]
            group = [addition, *later]
            if replay.is_removed_later(after=addition, identities=[added, addition.kind]):
                for operation in group:
                    left_out[operation.place] = ADDED_AND_REMOVED_REASONS[replay.source_side]
                continue
            renames = [operation for operation in later if operation.subject == added and operation.operation.is_rename]
            last_name = self._name_on_target(replay=replay, addition=addition, renames=renames)
            if last_name is None:
                continue
            last_kind_name = self._last_kind_name(renames=renames)
            if renames and not self.schema_reader.is_named_by_target(
                replay=replay, key=last_name, change_index=renames[-1].change_index
            ):
                for operation in renames:
                    left_out[operation.place] = SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION
                if last_kind_name is not None:
                    last_kind_names[added] = last_kind_name
                elif last_name.name is not None:
                    last_element_names[added] = last_name.name
                continue
            if last_name.section is not None:
                refusals.setdefault(
                    addition.change_index, self.refusal_writer.one_name(replay=replay, renamed=None, element=last_name)
                )
                continue
            refusal = self._kind_addition_refusal(
                replay=replay,
                compared=[operation for operation in group if operation not in renames],
                target=last_name,
                last_kind_names={} if last_kind_name is None else {added: last_kind_name},
            )
            last_change_index = max(operation.change_index for operation in group)
            for operation in group:
                if refusal is None or operation.change_index < last_change_index:
                    left_out[operation.place] = ALREADY_EXISTS_REASONS[replay.target_side]
            if refusal is not None:
                refusals.setdefault(last_change_index, refusal)
        return Decisions(
            left_out=left_out,
            refusals=refusals,
            last_kind_names=last_kind_names,
            last_element_names=last_element_names,
        )

    def _last_kind_name(self, *, renames: Sequence[SideOperation]) -> KindName | None:
        kind_renames = [
            operation for operation in renames if operation.operation.operation_type == SchemaOperationType.NODE_RENAME
        ]
        return read_kind_name(value=kind_renames[-1].operation.value) if kind_renames else None

    def _name_on_target(
        self, *, replay: Replay, addition: SideOperation, renames: Sequence[SideOperation]
    ) -> SchemaElementKey | None:
        """Return the names, on the target side, of an added kind or element after these renames of it.

        Returns:
            `None` for an element of a kind that the source side added or the target side removed.

        """
        operation = addition.operation
        if operation.operation_type == SchemaOperationType.NODE_ADD:
            last_kind_name = self._last_kind_name(renames=renames)
            return SchemaElementKey(
                kind=operation.kind if last_kind_name is None else last_kind_name.kind, section=None, name=None
            )
        if not isinstance(addition.kind, SchemaElementKey):
            return None
        kind_on_target = replay.target_lineage.current(origin=addition.kind)
        if kind_on_target is None:
            return None
        last_name = renames[-1].operation.value if renames else operation.element_name
        if not isinstance(last_name, str):
            return None
        return SchemaElementKey(kind=kind_on_target.kind, section=operation.section, name=last_name)

    def _kind_addition_refusal(
        self,
        *,
        replay: Replay,
        compared: Sequence[SideOperation],
        target: SchemaElementKey,
        last_kind_names: Mapping[AddedKey, KindName],
    ) -> str | None:
        """Return why an addition cannot stand for the kind that the target side added, if it cannot.

        The addition and the later operations on it are applied in place of the kind of the target side, so both
        definitions are processed alike before they are compared.

        Args:
            compared: The addition, then the later operations of the same side on what it adds, without its renames.
            target: The kind of the target side, in the names of the target side.

        """
        operations = [
            self.target_namer.on_target_names(
                replay=replay, operation=operation, last_kind_names=last_kind_names, last_element_names={}
            )
            for operation in compared
        ]
        schema = replay.target_schema.duplicate()
        schema.delete(name=target.kind)
        try:
            candidate = self.candidate_builder.from_operations(
                branch_schema=schema, operations=operations, default_branch_schema=schema
            )
        except UNAPPLICABLE_OPERATIONS_ERRORS as exc:
            return self.refusal_writer.unapplicable_operations(error=exc)
        differing_properties = self._differing_properties(
            definition=self.schema_reader.definition(schema=replay.target_schema, key=target),
            other=self.schema_reader.definition(schema=candidate.schema, key=target),
        )
        if not differing_properties:
            return None
        return (
            f"Both branches added {target.description} with different values of: {', '.join(differing_properties)}. "
            "Set the same values on the branch, or rename the kind on the branch."
        )

    def _differing_properties(self, *, definition: dict[str, JsonValue], other: dict[str, JsonValue]) -> list[str]:
        """Return the properties whose values differ between two definitions, without the values that only one side sets."""
        comparable = self._without_values_of_one_side(value=definition)
        other_comparable = self._without_values_of_one_side(value=other)
        if not isinstance(comparable, dict) or not isinstance(other_comparable, dict):
            return []
        return sorted(
            name for name in {*comparable, *other_comparable} if comparable.get(name) != other_comparable.get(name)
        )

    def _without_values_of_one_side(self, *, value: JsonValue) -> JsonValue:
        if isinstance(value, dict):
            return {
                name: self._without_values_of_one_side(value=item)
                for name, item in value.items()
                if name not in DEFINITION_KEYS_OF_ONE_SIDE
            }
        if isinstance(value, list):
            return [self._without_values_of_one_side(value=item) for item in value]
        return value
