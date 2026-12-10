from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from infrahub.core.schema_change.operations import REMOVE_OPERATION_TYPES
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.enums import SchemaChangeLeftOutReason, SchemaChangeStepDirection
    from infrahub.core.schema_change.operations import KindName, SchemaOperation
    from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide, SchemaConflictResolutions
    from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineage
    from infrahub.core.schema_change.replay.name_mover import OwnSideNames
    from infrahub.core.schema_change.replay.planner import StoredSchemaChange


@dataclass(frozen=True)
class AddedKey:
    """A kind or an element that a side added, named by the place of its addition in the schema changes of the side."""

    change_index: int
    position: int


type Identity = SchemaElementKey | AddedKey
"""A kind or an element of the schema that both sides started from, by its names there, or one that a side added."""


@dataclass(frozen=True)
class SideOperation:
    """A stored operation of a side, with the kind and the element that it acts on."""

    change_index: int
    position: int
    operation: SchemaOperation
    kind: Identity | None
    """`None` when the side holds no such kind at that moment."""

    element: Identity | None
    """`None` for an operation on a kind, and when the side holds no such element at that moment."""

    @property
    def place(self) -> tuple[int, int]:
        """Orders the operations of a side as the side made them."""
        return (self.change_index, self.position)

    @property
    def subject(self) -> Identity | None:
        """The element that the operation acts on, or its kind for an operation on a kind."""
        return self.kind if self.operation.section is None else self.element


@dataclass(frozen=True)
class Decisions:
    """What the deciders decided for the operations and the schema changes of one direction."""

    left_out: dict[tuple[int, int], SchemaChangeLeftOutReason] = field(default_factory=dict)
    """The reason of each operation that its step does not apply, by the place of the operation."""

    refusals: dict[int, str] = field(default_factory=dict)
    """The refusal of each schema change that cannot be applied, by its index."""

    last_kind_names: dict[AddedKey, KindName] = field(default_factory=dict)
    last_element_names: dict[AddedKey, str] = field(default_factory=dict)
    """The name under which an added kind or element is applied, when the side renamed it afterwards."""

    path_element_names: dict[tuple[int, int], dict[str, str]] = field(default_factory=dict)
    """The element names to replace in the paths of an operation, by the place of the operation.

    Each name is one that an added element had when the operation was made, and it is replaced by the name under which
    the element is applied.
    """

    def followed_by(self, later: Decisions) -> Decisions:
        """Return both sets of decisions, keeping these where both decide the same operation or schema change."""
        return Decisions(
            left_out={**later.left_out, **self.left_out},
            refusals={**later.refusals, **self.refusals},
            last_kind_names={**later.last_kind_names, **self.last_kind_names},
            last_element_names={**later.last_element_names, **self.last_element_names},
            path_element_names={
                place: {**later.path_element_names.get(place, {}), **self.path_element_names.get(place, {})}
                for place in later.path_element_names.keys() | self.path_element_names.keys()
            },
        )


@dataclass(frozen=True)
class Replay:
    """The schema changes of one side to apply to the schema of the other side, with what both sides renamed."""

    direction: SchemaChangeStepDirection
    source_side: ConflictSide
    target_side: ConflictSide
    base_schema: SchemaBranch
    target_schema: SchemaBranch
    changes: tuple[StoredSchemaChange, ...]
    own_names: tuple[OwnSideNames, ...]
    """The names of the source side around each schema change of `changes`."""

    source_lineage: SchemaNameLineage
    target_lineage: SchemaNameLineage
    operations: tuple[SideOperation, ...]
    resolutions: SchemaConflictResolutions

    def undecided(self, *, decided: Decisions) -> list[SideOperation]:
        """Return the operations that no decision leaves out, in the order of the side."""
        return [operation for operation in self.operations if operation.place not in decided.left_out]

    def is_removed_later(self, *, after: SideOperation, identities: Sequence[Identity | None]) -> bool:
        """Return whether a later operation of the same side removes one of these kinds and elements."""
        return any(
            operation.place > after.place
            and operation.operation.operation_type in REMOVE_OPERATION_TYPES
            and operation.subject is not None
            and operation.subject in identities
            for operation in self.operations
        )

    def is_named_by_target(self, *, key: SchemaElementKey, change_index: int) -> bool:
        """Return whether the target side holds this kind or element under a name that it gave after the schema that both sides started from.

        The target side gave the name when it added the kind or the element, or renamed an element to that name. A
        renamed element counts while the source side still holds it after its schema change at `change_index`.
        """
        if not self.target_schema.has_node_or_generic(name=key.kind, section=key.section, field_name=key.name):
            return False
        origin = self.target_lineage.origin(current=key)
        if origin is None:
            return True
        if key.name is None or origin.name == key.name:
            return False
        return self.own_names[change_index].after.current(origin=origin) is not None

    def renamed_kind_inheriting(self, *, generic: SchemaElementKey) -> tuple[SchemaElementKey, SchemaElementKey] | None:
        """Return the first kind, by its first name, that the target side renamed and that inherits from this generic there.

        Returns:
            The kind as the schema that both sides started from names it, then as the target side names it.

        """
        generic_on_target = self.target_lineage.current(origin=generic)
        if generic_on_target is None:
            return None
        inheriting = self.target_schema.get_kinds_inheriting(name=generic_on_target.kind)
        for origin, renamed in sorted(self.target_lineage.renamed().items(), key=lambda item: item[0].kind):
            if origin.section is None and renamed.kind in inheriting:
                return origin, renamed
        return None
