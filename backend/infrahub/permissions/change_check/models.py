from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from collections.abc import Mapping

    from infrahub.core.constants import PermissionAction
    from infrahub.core.ownership.models import ResolvedOwnership
    from infrahub.permissions.constants import BranchRelativePermissionDecision

type LinkSide = Literal["source", "peer"]


@dataclass(frozen=True)
class ItemChange:
    """One node, or one attribute or relationship of a node, that the user creates, updates or deletes."""

    node_id: str
    kind: str
    action: PermissionAction
    field: str | None = None
    """None for the whole node."""


@dataclass(frozen=True)
class LinkEnd:
    node_id: str
    kind: str
    field: str | None = None
    """None when the kind of the node declares no relationship for the link."""


@dataclass(frozen=True)
class LinkChange:
    """One link that the user adds or removes.

    A delete removes the links of the nodes that it deletes. Its change set holds only the links of a deleted profile
    to the nodes that use it and that the delete keeps, and only for a change check that needs them. Such a link is
    still stored when the check runs, because a delete is checked before it is written.
    """

    identifier: str
    source: LinkEnd
    """The end that the mutation names. For a link that a delete removes, the node that the delete removes."""

    peer: LinkEnd


@dataclass(frozen=True)
class OwnerChange:
    """The user changes the owners of a node, or of the attribute or relationship that `field` names.

    A change of the stored state alone counts, also when the owner IDs stay the same: for example, the user sets the
    owners that a copy from an object template gave.
    """

    node_id: str
    kind: str
    field: str | None = None
    """None for the node. On a profile or an object template, the owners that it gives to its nodes are under
    `node_metadata__target_owners`, and the owners that it gives to a field of its nodes under
    `<field>__target_owners`."""

    previous_ownership: ResolvedOwnership | None = None
    """The owners that applied to the item before the write, because the check reads the owners after it.

    Its state is what the item stored, and its owner IDs and origin are the owners that applied. On a profile or an
    object template, a list that it gives holds what the profile or the template stored. None for an item of a node
    that the mutation creates, and for a change check that does not need the previous owners.

    A mutation that also moves the node or changes its profiles is not covered: the value still comes from the parent
    and the profiles that the node had before the mutation.
    """


@dataclass(frozen=True)
class MoveChange:
    """The node gets another parent to inherit owners from."""

    node_id: str
    kind: str
    old_parent_id: str | None
    new_parent_id: str | None


@dataclass(frozen=True)
class ChangeSet:
    """What one mutation changes: only what the user sent, and only what the write changed."""

    items: tuple[ItemChange, ...] = ()
    links: tuple[LinkChange, ...] = ()
    owner_changes: tuple[OwnerChange, ...] = ()
    moves: tuple[MoveChange, ...] = ()
    created_node_ids: tuple[str, ...] = ()
    cascade_node_ids: tuple[str, ...] = ()
    """The nodes that a delete removes besides the nodes that the user named."""

    @property
    def is_empty(self) -> bool:
        return self == ChangeSet()


@dataclass(frozen=True)
class Refusal:
    """One item of a change set that the change check refuses, with the reason."""

    node_id: str
    kind: str
    action: PermissionAction
    message: str
    node_label: str | None = None
    field: str | None = None
    """None when the whole node is refused."""

    side: LinkSide | None = None
    """The end of a link that is refused, when the item is one end of a link."""

    data: Mapping[str, Any] | None = None
    """Details that the response gives next to the reason."""


@dataclass(frozen=True)
class ItemPermissions:
    """What an account can do to one node and to its attributes and relationships."""

    node_id: str
    update: BranchRelativePermissionDecision
    delete: BranchRelativePermissionDecision
    hand_over: BranchRelativePermissionDecision
    """The decision for a change of the owners of the node."""

    fields: Mapping[str, BranchRelativePermissionDecision]
    """The decision for an update of each attribute and relationship, by name."""
