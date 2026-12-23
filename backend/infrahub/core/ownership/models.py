from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING

from infrahub.core.constants import BranchSupportType
from infrahub.core.constants.database import DatabaseEdgeType

if TYPE_CHECKING:
    from collections.abc import Mapping

    from infrahub.core.schema import MainSchemaTypes


class OwnerState(StrEnum):
    INHERIT = "inherit"
    OWNERS = "owners"
    NO_OWNER = "no_owner"


class OwnerOrigin(StrEnum):
    SELF = "self"
    PROFILE = "profile"
    TEMPLATE = "template"
    PARENT = "parent"
    OBJECT = "object"


class HolderVertex(StrEnum):
    """The vertex that holds a list of owners or a list of sources."""

    NODE = "node"
    ATTRIBUTE = "attribute"
    FIELD_SET = "field_set"
    """A `LineageSet` vertex for one relationship of the node."""

    TARGET_SET = "target_set"
    """A `LineageSet` vertex for the owners and the sources that a profile or an object template gives to its nodes."""


class HolderList(StrEnum):
    """The list that a holder keeps: its owners or its sources."""

    OWNERS = "owners"
    SOURCES = "sources"


@dataclass(frozen=True)
class HolderKey:
    vertex: HolderVertex
    holds: HolderList = HolderList.OWNERS
    attribute: str | None = None
    identifier: str | None = None
    direction: str | None = None

    @classmethod
    def for_field(cls, schema: MainSchemaTypes, field_name: str, given: bool = False) -> HolderKey | None:
        """Return the holder of the owners of one field of the nodes of a kind, and None when the kind has no such field.

        Args:
            schema: The schema of the kind that has the field.
            field_name: The name of an attribute or of a relationship.
            given: True for the owners that a profile or an object template gives to the field.

        """
        if field_name in schema.attribute_names:
            return cls(vertex=HolderVertex.TARGET_SET if given else HolderVertex.ATTRIBUTE, attribute=field_name)
        relationship = schema.get_relationship_or_none(name=field_name)
        if relationship is None:
            return None
        return cls(
            vertex=HolderVertex.TARGET_SET if given else HolderVertex.FIELD_SET,
            identifier=relationship.get_identifier(),
            direction=relationship.direction.value,
        )

    def field_name(self, schema: MainSchemaTypes) -> str | None:
        """Return the name of the field of a kind that the holder keeps the list of, and None when the kind has none."""
        if self.attribute is not None:
            return self.attribute if self.attribute in schema.attribute_names else None
        return next(
            (
                relationship.name
                for relationship in schema.relationships
                if relationship.identifier == self.identifier and relationship.direction.value == self.direction
            ),
            None,
        )

    def given(self) -> HolderKey:
        """Return the holder of the list that a profile or an object template gives to this holder of its nodes."""
        return HolderKey(
            vertex=HolderVertex.TARGET_SET,
            holds=self.holds,
            attribute=self.attribute,
            identifier=self.identifier,
            direction=self.direction,
        )

    def receiving(self) -> HolderKey:
        """Return the holder of a node that gets the list that this holder of a profile or an object template gives."""
        if self.attribute is not None:
            return HolderKey(vertex=HolderVertex.ATTRIBUTE, holds=self.holds, attribute=self.attribute)
        if self.identifier is not None:
            return HolderKey(
                vertex=HolderVertex.FIELD_SET, holds=self.holds, identifier=self.identifier, direction=self.direction
            )
        return HolderKey(vertex=HolderVertex.NODE, holds=self.holds)

    def sources(self) -> HolderKey:
        """Return the holder of the sources on the same vertex."""
        return replace(self, holds=HolderList.SOURCES)

    @property
    def is_attribute(self) -> bool:
        """Tell if the holder is the vertex of an attribute, for its owners or for its sources."""
        return self.vertex == HolderVertex.ATTRIBUTE

    def is_branch_agnostic(self, schema: MainSchemaTypes) -> bool:
        """Tell if the holder writes on the global branch, on a node of the kind of the schema.

        The holder of an attribute follows the branch support of the attribute, and any other holder follows the
        branch support of the node.
        """
        if self.is_attribute:
            return schema.get_attribute(name=str(self.attribute)).branch == BranchSupportType.AGNOSTIC
        return schema.branch == BranchSupportType.AGNOSTIC

    @property
    def edge_type(self) -> DatabaseEdgeType:
        """Return the type of the edges that hold the list, which the diff also shows the list under."""
        return DatabaseEdgeType.HAS_SOURCE if self.holds == HolderList.SOURCES else DatabaseEdgeType.HAS_OWNER


NODE_HOLDER = HolderKey(vertex=HolderVertex.NODE)
NODE_TARGET_HOLDER = HolderKey(vertex=HolderVertex.TARGET_SET)
"""The owners that a profile or an object template gives to its nodes."""

NODE_TARGET_SOURCES_HOLDER = HolderKey(vertex=HolderVertex.TARGET_SET, holds=HolderList.SOURCES)
"""The sources that a profile or an object template gives to its nodes."""

NODE_SOURCES_HOLDER = HolderKey(vertex=HolderVertex.NODE, holds=HolderList.SOURCES)
"""The sources of a node. Its state holds the source IDs in `owner_ids`, and None when the node has no source."""


@dataclass(frozen=True)
class StoredOwnerState:
    owner_ids: tuple[str, ...] | None
    """None is inherit, an empty tuple is "no owner"."""

    template_id: str | None = None
    """The object template that the owners are a copy from."""

    @property
    def own_owner_ids(self) -> tuple[str, ...] | None:
        """The owners set on the holder itself, and None for inherit or for a copy from an object template."""
        return None if self.template_id is not None else self.owner_ids

    @property
    def template_copy(self) -> tuple[str, tuple[str, ...]] | None:
        """The object template and the owners that it copied, and None when the owners are not a copy."""
        if self.template_id is None or self.owner_ids is None:
            return None
        return self.template_id, self.owner_ids

    @property
    def state(self) -> OwnerState:
        if self.own_owner_ids is None:
            return OwnerState.INHERIT
        return OwnerState.OWNERS if self.own_owner_ids else OwnerState.NO_OWNER


INHERIT = StoredOwnerState(owner_ids=None)


@dataclass(frozen=True)
class Owner:
    id: str
    liveness: bool | None = None
    """True when the owner is an active node at the read time, and None when the read did not ask for it."""

    @property
    def is_live(self) -> bool:
        """Tell if the owner is an active node at the read time.

        Raises:
            ValueError: When the read did not ask for the liveness of the owners.

        """
        if self.liveness is None:
            raise ValueError(f"The liveness of the owner {self.id} was not read")
        return self.liveness


@dataclass(frozen=True)
class StoredNodeOwnership:
    """The owner states that the graph stores for one node, with the links that the owner inheritance follows."""

    node_id: str
    kind: str
    holders: Mapping[HolderKey, StoredOwnerState] = field(default_factory=dict)
    """Only the holders that do not inherit, and the holder of the sources when the node has sources."""

    owners: Mapping[str, Owner] = field(default_factory=dict)
    """Each owner in `holders`, by ID. The sources are not included."""

    parent_id: str | None = None
    profiles: tuple[tuple[str, int | None], ...] = ()
    """The ID and the priority of each profile of the node."""

    def get(self, key: HolderKey) -> StoredOwnerState:
        return self.holders.get(key, INHERIT)

    def resolve_owners(self, owner_ids: tuple[str, ...]) -> tuple[Owner, ...]:
        """Return the owners with these IDs, in the same order.

        Raises:
            KeyError: When the node does not store one of the owners.

        """
        return tuple(self.owners[owner_id] for owner_id in owner_ids)


@dataclass(frozen=True)
class ResolvedOwnership:
    state: OwnerState
    """What a user set on the item itself, whatever the origin of the owners that apply."""

    owners: tuple[Owner, ...]
    """The owners that apply, live or deleted."""

    origin: OwnerOrigin | None
    """None when no stored state applies."""

    origin_node_id: str | None
    """The profile, the template, the parent or the node that holds the owners."""

    @property
    def owner_ids(self) -> tuple[str, ...]:
        """The owners that apply, live or deleted."""
        return tuple(owner.id for owner in self.owners)

    @property
    def live_owner_ids(self) -> tuple[str, ...]:
        """The owners of `owner_ids` that are active nodes at the read time, in the same order.

        Raises:
            ValueError: When there is an owner and the read did not ask for the liveness of the owners.

        """
        return tuple(owner.id for owner in self.owners if owner.is_live)


@dataclass(frozen=True)
class OwnerReference:
    id: str
    kind: str | None
    display_label: str | None
    hfid: tuple[str, ...] | None
    is_deleted: bool
