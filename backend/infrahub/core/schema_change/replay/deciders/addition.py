from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.constants.schema import SCHEMA_ELEMENT_NAME_PROPERTY
from infrahub.core.schema.basenode_schema import SCHEMA_PATH_PROPERTIES
from infrahub.core.schema_change.enums import SchemaChangeLeftOutReason, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operation_builder import ORDER_WEIGHT_KEY
from infrahub.core.schema_change.operations import (
    ADD_OPERATION_TYPES,
    INSTANCE_ID_KEY,
    NUMBER_POOL_ID_KEY,
    REMOVE_OPERATION_TYPES,
    read_kind_name,
)
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.deciders.decider import Decider
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.refusals import (
    DIFFERENT_VALUES_ADVICE,
    SIDE_TEXTS,
    UNAPPLICABLE_OPERATIONS_ERRORS,
)
from infrahub.core.schema_change.replay.side_replay import AddedKey, Decisions
from infrahub.log import get_logger

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

    from infrahub.core.schema_change.applier import SchemaChangeApplier
    from infrahub.core.schema_change.operations import KindName
    from infrahub.core.schema_change.replay.refusals import ReplayRefusalWriter
    from infrahub.core.schema_change.replay.side_replay import Replay, SideOperation
    from infrahub.core.schema_change.replay.target_namer import SchemaReplayTargetNamer

log = get_logger()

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
        applier: SchemaChangeApplier,
        target_namer: SchemaReplayTargetNamer,
        refusal_writer: ReplayRefusalWriter,
    ) -> None:
        self.applier = applier
        self.target_namer = target_namer
        self.refusal_writer = refusal_writer

    def decide(self, *, replay: Replay, decided: Decisions) -> Decisions:
        left_out: dict[tuple[int, int], SchemaChangeLeftOutReason] = {}
        refusals: dict[int, str] = {}
        last_kind_names: dict[AddedKey, KindName] = {}
        last_element_names: dict[AddedKey, str] = {}
        path_element_names: dict[tuple[int, int], dict[str, str]] = {}
        for addition in replay.undecided(decided=decided):
            added = addition.subject
            if (
                addition.operation.operation_type not in ADD_OPERATION_TYPES
                or addition.place in left_out
                or not isinstance(added, AddedKey)
            ):
                continue
            first_name = self._name_on_target(replay=replay, addition=addition, renames=[])
            if first_name is None or not replay.is_named_by_target(key=first_name, change_index=addition.change_index):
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
            if renames and not replay.is_named_by_target(key=last_name, change_index=renames[-1].change_index):
                holder = self._holder_at_addition(replay=replay, addition=addition, name=last_name)
                if holder is not None:
                    refusals.setdefault(
                        addition.change_index,
                        self._reused_name_refusal(replay=replay, added=first_name, holder=holder, reused=last_name),
                    )
                    continue
                for operation in renames:
                    left_out[operation.place] = SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION
                if last_kind_name is not None:
                    last_kind_names[added] = last_kind_name
                elif last_name.name is not None:
                    last_element_names[added] = last_name.name
                    for place, names in self._path_element_names(
                        replay=replay, addition=addition, renames=renames
                    ).items():
                        path_element_names.setdefault(place, {}).update(names)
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
            path_element_names=path_element_names,
        )

    def _path_element_names(
        self, *, replay: Replay, addition: SideOperation, renames: Sequence[SideOperation]
    ) -> dict[tuple[int, int], dict[str, str]]:
        """Return, for each path property that the side set on the kind of an added element before its last rename, the name to replace.

        The renames are left out, so no step rewrites the paths that name the element by a name before its last one.
        """
        last_name = renames[-1].operation.value
        if not isinstance(last_name, str):
            return {}
        names: dict[tuple[int, int], dict[str, str]] = {}
        for operation in replay.operations:
            if not (
                addition.place < operation.place < renames[-1].place
                and operation.kind == addition.kind
                and operation.operation.operation_type == SchemaOperationType.NODE_PROPERTY
                and operation.operation.property_name in SCHEMA_PATH_PROPERTIES
            ):
                continue
            name_then = addition.operation.element_name
            for rename in renames:
                if rename.place < operation.place and isinstance(rename.operation.value, str):
                    name_then = rename.operation.value
            if name_then is not None and name_then != last_name:
                names[operation.place] = {name_then: last_name}
        return names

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

    def _holder_at_addition(
        self, *, replay: Replay, addition: SideOperation, name: SchemaElementKey
    ) -> SchemaElementKey | None:
        """Return the kind or the element that the target side holds under a name at the step that adds another one under it.

        The source side renames or removes it only after that step, so the target side still holds it there.

        Args:
            name: The last name of the added kind or element, in the names of the target side.

        Returns:
            The kind or the element as the schema that both sides started from names it, or `None` when the source
            side renamed or removed it before the addition, or when the target side holds nothing under that name.

        """
        if not replay.target_schema.has_node_or_generic(name=name.kind, section=name.section, field_name=name.name):
            return None
        holder = replay.target_lineage.origin(current=name)
        if holder is None or any(
            operation.place < addition.place
            and operation.subject == holder
            and (operation.operation.is_rename or operation.operation.operation_type in REMOVE_OPERATION_TYPES)
            for operation in replay.operations
        ):
            return None
        return holder

    def _reused_name_refusal(
        self, *, replay: Replay, added: SchemaElementKey, holder: SchemaElementKey, reused: SchemaElementKey
    ) -> str:
        """Return the refusal of an addition whose last name another kind or element of its side still held when it was added.

        Args:
            added: The added kind or element under its first name, in the names of the target side.
            holder: The kind or the element that held the name, as the schema that both sides started from names it;
                an element is described in the kind of the target side.
            reused: The last name of the added kind or element, in the names of the target side.

        """
        added_name = self._own_name(key=added)
        reused_name = self._own_name(key=reused)
        held = holder.description
        if holder.section is not None:
            held = SchemaElementKey(kind=reused.kind, section=holder.section, name=holder.name).description
        if self._own_name(key=holder) != reused_name:
            held = f"{held}, which {SIDE_TEXTS[replay.target_side]} renamed to '{reused_name}'"
        made = (
            f"{SIDE_TEXTS[replay.source_side].capitalize()} added {added.description} while it still had {held}, "
            f"then renamed '{added_name}' to '{reused_name}'."
        )
        match replay.target_side:
            case ConflictSide.DEFAULT_BRANCH:
                return (
                    f"{made} Make the branch's changes again on a new branch, and rename or remove "
                    f"'{self._own_name(key=holder)}' before adding '{added_name}'."
                )
            case ConflictSide.BRANCH:
                return f"{made} Remove '{added_name}' on the branch, or rename it on the branch."

    def _own_name(self, *, key: SchemaElementKey) -> str:
        return key.kind if key.name is None else key.name

    def _kind_addition_refusal(
        self,
        *,
        replay: Replay,
        compared: Sequence[SideOperation],
        target: SchemaElementKey,
        last_kind_names: Mapping[AddedKey, KindName],
    ) -> str | None:
        """Return why an addition cannot stand for the kind that the target side added, if it cannot.

        The addition and the later operations on it are applied in place of the kind of the target side, then both
        definitions are compared as the database stores them. The attributes and relationships of a kind are compared
        by name, and the values of one only when the source side defined it on the kind: the others come from its
        generics and from processing, and their values depend on which loads added the kind and its generics.

        Args:
            compared: The addition, then the later operations of the same side on what it adds, without its renames.
            target: The kind of the target side, in the names of the target side.

        """
        operations = [
            self.target_namer.on_target_names(
                replay=replay,
                operation=operation,
                last_kind_names=last_kind_names,
                last_element_names={},
                path_element_names={},
            )
            for operation in compared
        ]
        schema = replay.target_schema.duplicate()
        schema.delete(name=target.kind)
        application = self.applier.start(target_schema=schema)
        try:
            for position, operation in enumerate(operations):
                self.applier.apply_operation(application=application, position=position, operation=operation)
            added = application.schema.get_node_or_generic_schema(name=target.kind)
            defined_names = {
                SchemaOperationSection.ATTRIBUTES: frozenset(added.attribute_names),
                SchemaOperationSection.RELATIONSHIPS: frozenset(added.relationship_names),
            }
            applied = self.applier.finish(application=application, default_branch_schema=schema)
        except UNAPPLICABLE_OPERATIONS_ERRORS as exc:
            # The definition of the target side is processed in this schema, so one that cannot be processed differs from it.
            log.debug(
                "A kind that both sides added cannot be processed in the schema of the target side", error=str(exc)
            )
            return f"Both branches added {target.description} with different values. {DIFFERENT_VALUES_ADVICE}"
        differing_properties = self._differing_properties(
            definition=replay.target_schema.get_node_or_generic_definition(name=target.kind),
            other=applied.schema.get_node_or_generic_definition(name=target.kind),
            defined_names=defined_names,
        )
        if not differing_properties:
            return None
        return (
            f"Both branches added {target.description} with different values of: {', '.join(differing_properties)}. "
            f"{DIFFERENT_VALUES_ADVICE}"
        )

    def _differing_properties(
        self,
        *,
        definition: dict[str, JsonValue],
        other: dict[str, JsonValue],
        defined_names: Mapping[SchemaOperationSection, frozenset[str]],
    ) -> list[str]:
        """Return the properties whose values differ between two definitions of a kind.

        Args:
            defined_names: The names of the attributes and of the relationships whose values are compared. For any
                other one, the definitions differ only when one of them does not hold it.

        """
        comparable = self._comparable_definition(definition=definition, defined_names=defined_names)
        other_comparable = self._comparable_definition(definition=other, defined_names=defined_names)
        return sorted(
            name for name in {*comparable, *other_comparable} if comparable.get(name) != other_comparable.get(name)
        )

    def _comparable_definition(
        self, *, definition: dict[str, JsonValue], defined_names: Mapping[SchemaOperationSection, frozenset[str]]
    ) -> dict[str, JsonValue]:
        """Return a definition without the values that only one side sets, with its attributes and relationships by name.

        The database returns the attributes and the relationships of a kind in no fixed order.
        """
        comparable = {
            name: self._without_values_of_one_side(value=value)
            for name, value in definition.items()
            if name not in DEFINITION_KEYS_OF_ONE_SIDE
        }
        for section, names in defined_names.items():
            elements = comparable[section.value]
            if not isinstance(elements, list):
                continue
            comparable[section.value] = {
                name: element if name in names else None
                for element in elements
                if isinstance(element, dict) and isinstance(name := element[SCHEMA_ELEMENT_NAME_PROPERTY], str)
            }
        return comparable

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
