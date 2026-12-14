from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, Self

from infrahub.core.constants import (
    GLOBAL_BRANCH_NAME,
    BranchSupportType,
    DiffAction,
    PathResourceType,
    RelationshipCardinality,
    RelationshipDirection,
    RelationshipStatus,
)
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.timestamp import Timestamp

from ..exceptions import InvalidCypherPathError

if TYPE_CHECKING:
    from neo4j.graph import Node as Neo4jNode
    from neo4j.graph import Path as Neo4jPath
    from neo4j.graph import Relationship as Neo4jRelationship
    from whenever import TimeDelta


@dataclass
class TimeRange:
    from_time: Timestamp
    to_time: Timestamp


class TrackingId:
    prefix = ""
    delimiter = "."

    def __init__(self, name: str) -> None:
        self.name = name

    def serialize(self) -> str:
        return f"{self.prefix}{self.delimiter}{self.name}"

    @classmethod
    def deserialize(cls, id_string: str) -> Self:
        if not id_string.startswith(cls.prefix):
            raise ValueError(
                f"Cannot deserialize TrackingId with incorrect prefix '{id_string}', expected prefix '{cls.prefix}{cls.delimiter}'"
            )
        return cls(id_string.split(cls.delimiter)[1])

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, type(self)):
            return False
        return self.name == other.name

    def __hash__(self) -> int:
        return hash(self.serialize())

    def __str__(self) -> str:
        return self.serialize()

    def __repr__(self) -> str:
        return f"{self.__class__.__name__} ({self.serialize()})"


class BranchTrackingId(TrackingId):
    prefix = "branch"


class NameTrackingId(TrackingId):
    prefix = "name"


class FrozenTrackingId(TrackingId):
    prefix = "frozen"


def deserialize_tracking_id(tracking_id_str: str) -> TrackingId:
    for tracking_id_class in (BranchTrackingId, NameTrackingId, FrozenTrackingId):
        try:
            return tracking_id_class.deserialize(id_string=tracking_id_str)
        except ValueError:
            ...
    raise ValueError(f"{tracking_id_str} is not a valid TrackingId")


@dataclass
class NodeIdentifier:
    """Uniquely identifying nodes that have had their kind or inheritance updated requires all of these fields."""

    uuid: str
    kind: str
    db_id: str

    def __hash__(self) -> int:
        return hash(f"{self.uuid}:{self.kind}:{self.db_id}")

    def __str__(self) -> str:
        return f"{self.kind} '{self.uuid}' ({self.db_id})"


@dataclass
class NodeDiffFieldSummary:
    """Which fields changed for a kind, and which nodes changed each one.

    The per-field maps keep the correlation between a changed field and the nodes that changed it,
    so a consumer can scope work to the nodes touching a specific field rather than every changed
    node of the kind. ``attribute_names``/``relationship_names``/``node_uuids`` are derived views.
    """

    kind: str
    attribute_node_uuids: dict[str, set[str]] = field(default_factory=dict)
    relationship_node_uuids: dict[str, set[str]] = field(default_factory=dict)

    def add_attribute_node_uuid(self, name: str, node_uuid: str) -> None:
        """Record that `node_uuid` is a node of this kind whose attribute `name` changed."""
        self.attribute_node_uuids.setdefault(name, set()).add(node_uuid)

    def add_relationship_node_uuid(self, name: str, node_uuid: str) -> None:
        """Record that `node_uuid` is a node of this kind whose relationship `name` changed."""
        self.relationship_node_uuids.setdefault(name, set()).add(node_uuid)

    def merge(self, other: NodeDiffFieldSummary) -> None:
        """Fold another summary of the same kind into this one.

        Raises:
            ValueError: If the other summary is for a different kind.

        """
        if other.kind != self.kind:
            raise ValueError(f"Cannot merge summary for kind {other.kind} into summary for kind {self.kind}")
        for name, node_uuids in other.attribute_node_uuids.items():
            self.attribute_node_uuids.setdefault(name, set()).update(node_uuids)
        for name, node_uuids in other.relationship_node_uuids.items():
            self.relationship_node_uuids.setdefault(name, set()).update(node_uuids)

    @property
    def attribute_names(self) -> set[str]:
        return set(self.attribute_node_uuids)

    @property
    def relationship_names(self) -> set[str]:
        return set(self.relationship_node_uuids)

    @property
    def node_uuids(self) -> set[str]:
        uuids: set[str] = set()
        for field_uuids in self.attribute_node_uuids.values():
            uuids |= field_uuids
        for field_uuids in self.relationship_node_uuids.values():
            uuids |= field_uuids
        return uuids


@dataclass
class BaseSummary:
    num_added: int = field(default=0, kw_only=True)
    num_updated: int = field(default=0, kw_only=True)
    num_removed: int = field(default=0, kw_only=True)
    num_conflicts: int = field(default=0, kw_only=True)
    contains_conflict: bool = field(default=False, kw_only=True)

    def reset_summaries(self) -> None:
        self.num_added = 0
        self.num_updated = 0
        self.num_removed = 0
        self.num_conflicts = 0
        self.contains_conflict = False


class ConflictSelection(Enum):
    BASE_BRANCH = "base"
    DIFF_BRANCH = "diff"


class ConflictLevel(Enum):
    """The element of a diff a conflict is attached to."""

    NODE = "node"
    ATTRIBUTE_PROPERTY = "attribute_property"
    RELATIONSHIP_ELEMENT = "relationship_element"
    RELATIONSHIP_PROPERTY = "relationship_property"


CONFLICT_PATH_SEPARATOR = "/"
CONFLICT_PATH_NODE_ID_INDEX = 1
CONFLICT_PATH_FIELD_INDEX = 2


@dataclass(frozen=True)
class DataConflictPath:
    """The node, and the attribute or relationship of the node, that a conflict path `data/<node>/<field>/...` names."""

    node_id: str
    field_name: str | None
    """`None` for a conflict on the node itself."""

    @classmethod
    def parse(cls, path: str) -> DataConflictPath | None:
        """Return the node and the field that `path` names, or `None` when the path is not the path of a node."""
        parts = path.split(CONFLICT_PATH_SEPARATOR)
        if len(parts) <= CONFLICT_PATH_NODE_ID_INDEX or parts[0] != PathResourceType.DATA.value:
            return None
        return cls(
            node_id=parts[CONFLICT_PATH_NODE_ID_INDEX],
            field_name=parts[CONFLICT_PATH_FIELD_INDEX] if len(parts) > CONFLICT_PATH_FIELD_INDEX else None,
        )


@dataclass
class EnrichedDiffConflict:
    uuid: str
    base_branch_action: DiffAction
    base_branch_value: str | None
    diff_branch_action: DiffAction
    diff_branch_value: str | None
    base_branch_label: str | None = field(default=None, kw_only=True)
    diff_branch_label: str | None = field(default=None, kw_only=True)
    base_branch_changed_at: Timestamp | None = field(default=None, kw_only=True)
    diff_branch_changed_at: Timestamp | None = field(default=None, kw_only=True)
    selected_branch: ConflictSelection | None = field(default=None)
    resolvable: bool = field(default=True)


@dataclass
class EnrichedDiffProperty:
    property_type: DatabaseEdgeType
    changed_at: Timestamp
    previous_value: str | None
    new_value: str | None
    action: DiffAction
    previous_label: str | None = field(default=None, kw_only=True)
    new_label: str | None = field(default=None, kw_only=True)
    path_identifier: str = field(default="", kw_only=True)
    conflict: EnrichedDiffConflict | None = field(default=None)

    def __hash__(self) -> int:
        return hash(self.property_type)

    @classmethod
    def from_calculated_property(cls, calculated_property: DiffProperty) -> EnrichedDiffProperty:
        return EnrichedDiffProperty(
            property_type=calculated_property.property_type,
            changed_at=calculated_property.changed_at,
            previous_value=str(calculated_property.previous_value)
            if calculated_property.previous_value is not None
            else None,
            new_value=str(calculated_property.new_value) if calculated_property.new_value is not None else None,
            action=calculated_property.action,
        )


@dataclass
class EnrichedDiffAttribute(BaseSummary):
    name: str
    path_identifier: str = field(default="", kw_only=True)
    changed_at: Timestamp
    action: DiffAction
    properties: set[EnrichedDiffProperty] = field(default_factory=set)

    def __hash__(self) -> int:
        return hash(self.name)

    @property
    def num_properties(self) -> int:
        return len(self.properties)

    def get_all_conflicts(self) -> dict[str, EnrichedDiffConflict]:
        return {prop.path_identifier: prop.conflict for prop in self.properties if prop.conflict}

    def clear_conflicts(self) -> None:
        for prop in self.properties:
            prop.conflict = None

    def get_property(self, property_type: DatabaseEdgeType) -> EnrichedDiffProperty:
        for prop in self.properties:
            if prop.property_type is property_type:
                return prop
        raise ValueError(f"No {property_type.value} property found")

    @classmethod
    def from_calculated_attribute(cls, calculated_attribute: DiffAttribute) -> EnrichedDiffAttribute:
        return EnrichedDiffAttribute(
            name=calculated_attribute.name,
            changed_at=calculated_attribute.changed_at,
            action=calculated_attribute.action,
            properties={
                EnrichedDiffProperty.from_calculated_property(calculated_property=prop)
                for prop in calculated_attribute.properties
            },
        )


@dataclass
class EnrichedDiffSingleRelationship(BaseSummary):
    changed_at: Timestamp
    action: DiffAction
    peer_id: str
    peer_label: str | None = field(default=None, kw_only=True)
    path_identifier: str = field(default="", kw_only=True)
    conflict: EnrichedDiffConflict | None = field(default=None)
    properties: set[EnrichedDiffProperty] = field(default_factory=set)

    def __hash__(self) -> int:
        return hash(self.peer_id)

    @property
    def num_properties(self) -> int:
        return len(self.properties)

    def get_all_conflicts(self) -> dict[str, EnrichedDiffConflict]:
        all_conflicts: dict[str, EnrichedDiffConflict] = {}
        if self.conflict:
            all_conflicts[self.path_identifier] = self.conflict
        all_conflicts.update({prop.path_identifier: prop.conflict for prop in self.properties if prop.conflict})
        return all_conflicts

    def clear_conflicts(self) -> None:
        self.conflict = None
        for prop in self.properties:
            prop.conflict = None

    def get_property(self, property_type: DatabaseEdgeType) -> EnrichedDiffProperty:
        for prop in self.properties:
            if prop.property_type == property_type:
                return prop
        raise ValueError(f"Relationship element diff does not have property of type {property_type}")

    @classmethod
    def from_calculated_element(cls, calculated_element: DiffSingleRelationship) -> EnrichedDiffSingleRelationship:
        return EnrichedDiffSingleRelationship(
            changed_at=calculated_element.changed_at,
            action=calculated_element.action,
            peer_id=calculated_element.peer_id,
            properties={
                EnrichedDiffProperty.from_calculated_property(calculated_property=prop)
                for prop in calculated_element.properties
            },
        )


@dataclass
class EnrichedDiffRelationship(BaseSummary):
    name: str
    identifier: str
    label: str
    cardinality: RelationshipCardinality
    path_identifier: str = field(default="", kw_only=True)
    changed_at: Timestamp | None = field(default=None, kw_only=True)
    action: DiffAction
    relationships: set[EnrichedDiffSingleRelationship] = field(default_factory=set)
    nodes: set[EnrichedDiffNode] = field(default_factory=set)

    def __hash__(self) -> int:
        return hash(self.name)

    def __deepcopy__(self, memo: dict[int, Any]) -> EnrichedDiffRelationship:
        """Custom deepcopy to handle circular references with EnrichedDiffNode.

        The default deepcopy can fail because it may call __hash__ on a partially
        constructed instance (before 'name' is set) when handling circular references
        through the nodes -> relationships cycle.

        This implementation ensures 'name' is set and the instance is registered
        in memo before deepcopying other attributes that may have circular references.
        """
        new_obj = object.__new__(EnrichedDiffRelationship)
        # Set the hashable attribute first (required for __hash__)
        new_obj.name = self.name
        # Register in memo BEFORE copying other attributes to handle circular refs
        memo[id(self)] = new_obj
        # Deepcopy all other attributes
        for key, value in self.__dict__.items():
            if key != "name":
                setattr(new_obj, key, deepcopy(value, memo))
        return new_obj

    @property
    def num_properties(self) -> int:
        return sum(r.num_properties for r in self.relationships)

    def get_all_conflicts(self) -> dict[str, EnrichedDiffConflict]:
        all_conflicts: dict[str, EnrichedDiffConflict] = {}
        for element in self.relationships:
            all_conflicts.update(element.get_all_conflicts())
        return all_conflicts

    def clear_conflicts(self) -> None:
        for element in self.relationships:
            element.clear_conflicts()

    def get_element(self, peer_id: str) -> EnrichedDiffSingleRelationship:
        for element in self.relationships:
            if element.peer_id == peer_id:
                return element
        raise ValueError(f"No relationship for {peer_id} found")

    @property
    def include_in_response(self) -> bool:
        if self.action == DiffAction.UNCHANGED and not self.relationships:
            return False
        return True

    @classmethod
    def from_calculated_relationship(cls, calculated_relationship: DiffRelationship) -> EnrichedDiffRelationship:
        return EnrichedDiffRelationship(
            name=calculated_relationship.name,
            identifier=calculated_relationship.identifier,
            label="",
            cardinality=calculated_relationship.cardinality,
            changed_at=calculated_relationship.changed_at,
            action=calculated_relationship.action,
            relationships={
                EnrichedDiffSingleRelationship.from_calculated_element(calculated_element=element)
                for element in calculated_relationship.relationships
            },
            nodes=set(),
        )


@dataclass
class EnrichedDiffNode(BaseSummary):
    identifier: NodeIdentifier
    label: str
    path_identifier: str = field(default="", kw_only=True)
    changed_at: Timestamp | None = field(default=None, kw_only=True)
    action: DiffAction
    is_node_kind_migration: bool = field(default=False)
    conflict: EnrichedDiffConflict | None = field(default=None)
    attributes: set[EnrichedDiffAttribute] = field(default_factory=set)
    relationships: set[EnrichedDiffRelationship] = field(default_factory=set)

    def __hash__(self) -> int:
        return hash(self.identifier)

    def __deepcopy__(self, memo: dict[int, Any]) -> EnrichedDiffNode:
        """Custom deepcopy to handle circular references with EnrichedDiffRelationship.

        The default deepcopy can fail because it may call __hash__ on a partially
        constructed instance (before 'identifier' is set) when handling circular references
        through the relationships -> nodes cycle.

        This implementation ensures 'identifier' is set and the instance is registered
        in memo before deepcopying other attributes that may have circular references.
        """
        new_obj = object.__new__(EnrichedDiffNode)
        # Set the hashable attribute first (required for __hash__)
        new_obj.identifier = deepcopy(self.identifier, memo)
        # Register in memo BEFORE copying other attributes to handle circular refs
        memo[id(self)] = new_obj
        # Deepcopy all other attributes
        for key, value in self.__dict__.items():
            if key != "identifier":
                setattr(new_obj, key, deepcopy(value, memo))
        return new_obj

    @property
    def uuid(self) -> str:
        return self.identifier.uuid

    @property
    def kind(self) -> str:
        return self.identifier.kind

    @property
    def is_schema_node(self) -> bool:
        return self.identifier.kind.startswith("Schema")

    @property
    def num_properties(self) -> int:
        return sum(a.num_properties for a in self.attributes) + sum(r.num_properties for r in self.relationships)

    def get_all_conflicts(self) -> dict[str, EnrichedDiffConflict]:
        all_conflicts: dict[str, EnrichedDiffConflict] = {}
        if self.conflict:
            all_conflicts[self.path_identifier] = self.conflict
        for attribute in self.attributes:
            all_conflicts.update(attribute.get_all_conflicts())
        for relationship in self.relationships:
            all_conflicts.update(relationship.get_all_conflicts())
        return all_conflicts

    def clear_conflicts(self) -> None:
        for attr in self.attributes:
            attr.clear_conflicts()
        for rel in self.relationships:
            rel.clear_conflicts()
        self.conflict = None

    def get_all_child_nodes(self) -> set[EnrichedDiffNode]:
        all_children = set()
        for r in self.relationships:
            for n in r.nodes:
                all_children.add(n)
                all_children |= n.get_all_child_nodes()
        return all_children

    def get_attribute(self, name: str) -> EnrichedDiffAttribute:
        for attr in self.attributes:
            if attr.name == name:
                return attr
        raise ValueError(f"No attribute {name} found")

    def get_relationship(self, name: str) -> EnrichedDiffRelationship:
        for rel in self.relationships:
            if rel.name == name:
                return rel
        raise ValueError(f"No relationship {name} found")

    def has_relationship(self, name: str) -> bool:
        try:
            self.get_relationship(name=name)
            return True
        except ValueError:
            return False

    @classmethod
    def from_calculated_node(cls, calculated_node: DiffNode) -> EnrichedDiffNode:
        return EnrichedDiffNode(
            identifier=calculated_node.identifier,
            label="",
            changed_at=calculated_node.changed_at,
            action=calculated_node.action,
            is_node_kind_migration=calculated_node.is_node_kind_migration,
            attributes={
                EnrichedDiffAttribute.from_calculated_attribute(calculated_attribute=attr)
                for attr in calculated_node.attributes
            },
            relationships={
                EnrichedDiffRelationship.from_calculated_relationship(calculated_relationship=rel)
                for rel in calculated_node.relationships
            },
        )


@dataclass
class EnrichedDiffRootMetadata(BaseSummary):
    base_branch_name: str
    diff_branch_name: str
    from_time: Timestamp
    to_time: Timestamp
    uuid: str
    tracking_id: TrackingId
    partner_uuid: str | None = field(default=None)
    exists_on_database: bool = field(default=False)
    proposed_change_id: str | None = field(default=None)
    is_frozen: bool = field(default=False, kw_only=True)

    def __hash__(self) -> int:
        return hash(self.uuid)

    @property
    def time_range(self) -> TimeDelta:
        return self.to_time.get_obj() - self.from_time.get_obj()

    def update_metadata(
        self,
        from_time: Timestamp | None = None,
        to_time: Timestamp | None = None,
        tracking_id: TrackingId | None = None,
    ) -> bool:
        is_changed = False
        if from_time and self.from_time != from_time:
            self.from_time = from_time
            is_changed = True
        if to_time and self.to_time != to_time:
            self.to_time = to_time
            is_changed = True
        if self.tracking_id != tracking_id and tracking_id is not None:
            self.tracking_id = tracking_id
            is_changed = True
        return is_changed


@dataclass
class EnrichedDiffRoot(EnrichedDiffRootMetadata):
    nodes: set[EnrichedDiffNode] = field(default_factory=set)

    def __hash__(self) -> int:
        return hash(self.uuid)

    @property
    def time_range(self) -> TimeDelta:
        return self.to_time.get_obj() - self.from_time.get_obj()

    def get_nodes_without_parents(self) -> set[EnrichedDiffNode]:
        nodes_with_parent_uuids = set()
        for n in self.nodes:
            for r in n.relationships:
                nodes_with_parent_uuids |= {child_n.uuid for child_n in r.nodes}
        return {node for node in self.nodes if node.uuid not in nodes_with_parent_uuids}

    def get_node(self, node_identifier: NodeIdentifier) -> EnrichedDiffNode:
        for n in self.nodes:
            if n.identifier == node_identifier:
                return n
        raise ValueError(f"No node {node_identifier} in diff root")

    def has_node(self, node_identifier: NodeIdentifier) -> bool:
        try:
            self.get_node(node_identifier=node_identifier)
            return True
        except ValueError:
            return False

    def get_node_map(self, node_uuids: set[str] | None = None) -> dict[NodeIdentifier, EnrichedDiffNode]:
        node_map = {}
        for node in self.nodes:
            if node_uuids is None or node.identifier.uuid in node_uuids:
                node_map[node.identifier] = node
        return node_map

    def get_all_conflicts(self) -> dict[str, EnrichedDiffConflict]:
        all_conflicts: dict[str, EnrichedDiffConflict] = {}
        for node in self.nodes:
            all_conflicts.update(node.get_all_conflicts())
        return all_conflicts

    @classmethod
    def from_root_metadata(cls, empty_root: EnrichedDiffRootMetadata) -> EnrichedDiffRoot:
        return EnrichedDiffRoot(**asdict(empty_root))

    @classmethod
    def from_calculated_diff(
        cls,
        calculated_diff: DiffRoot,
        base_branch_name: str,
        partner_uuid: str,
        tracking_id: TrackingId,
    ) -> EnrichedDiffRoot:
        return EnrichedDiffRoot(
            base_branch_name=base_branch_name,
            diff_branch_name=calculated_diff.branch,
            from_time=calculated_diff.from_time,
            to_time=calculated_diff.to_time,
            uuid=calculated_diff.uuid,
            partner_uuid=partner_uuid,
            tracking_id=tracking_id,
            nodes={EnrichedDiffNode.from_calculated_node(calculated_node=n) for n in calculated_diff.nodes},
        )


@dataclass
class EnrichedDiffsMetadata:
    base_branch_name: str
    diff_branch_name: str
    base_branch_diff: EnrichedDiffRootMetadata
    diff_branch_diff: EnrichedDiffRootMetadata

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"branch_uuid={self.diff_branch_diff.uuid},"
            f"base_uuid={self.base_branch_diff.uuid},"
            f"branch_name={self.diff_branch_name},"
            f"base_name={self.base_branch_name},"
            f"from_time={self.diff_branch_diff.from_time},"
            f"to_time={self.diff_branch_diff.to_time})"
        )

    def update_metadata(
        self,
        from_time: Timestamp | None = None,
        to_time: Timestamp | None = None,
        tracking_id: TrackingId | None = None,
    ) -> bool:
        is_changed = self.base_branch_diff.update_metadata(
            from_time=from_time, to_time=to_time, tracking_id=tracking_id
        )
        is_changed |= self.diff_branch_diff.update_metadata(
            from_time=from_time, to_time=to_time, tracking_id=tracking_id
        )
        return is_changed


@dataclass
class EnrichedDiffs(EnrichedDiffsMetadata):
    base_branch_diff: EnrichedDiffRoot
    diff_branch_diff: EnrichedDiffRoot

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"branch_uuid={self.diff_branch_diff.uuid},"
            f"base_uuid={self.base_branch_diff.uuid},"
            f"branch_name={self.diff_branch_name},"
            f"base_name={self.base_branch_name},"
            f"from_time={self.diff_branch_diff.from_time},"
            f"to_time={self.diff_branch_diff.to_time},"
            f"num_base_nodes={len(self.base_branch_diff.nodes)},"
            f"num_branch_nodes={len(self.diff_branch_diff.nodes)}"
        )

    @classmethod
    def from_calculated_diffs(cls, calculated_diffs: CalculatedDiffs, tracking_id: TrackingId) -> EnrichedDiffs:
        """Build the enriched pair from a calculated pair.

        A branch diffed against itself is calculated as one root that stands for both sides, so it becomes one
        enriched root that stands for both sides as well.
        """
        diff_branch_diff = EnrichedDiffRoot.from_calculated_diff(
            calculated_diff=calculated_diffs.diff_branch_diff,
            base_branch_name=calculated_diffs.base_branch_name,
            partner_uuid=calculated_diffs.base_branch_diff.uuid,
            tracking_id=tracking_id,
        )
        base_branch_diff = diff_branch_diff
        if calculated_diffs.base_branch_diff is not calculated_diffs.diff_branch_diff:
            base_branch_diff = EnrichedDiffRoot.from_calculated_diff(
                calculated_diff=calculated_diffs.base_branch_diff,
                base_branch_name=calculated_diffs.base_branch_name,
                partner_uuid=calculated_diffs.diff_branch_diff.uuid,
                tracking_id=tracking_id,
            )
        return EnrichedDiffs(
            base_branch_name=calculated_diffs.base_branch_name,
            diff_branch_name=calculated_diffs.diff_branch_name,
            base_branch_diff=base_branch_diff,
            diff_branch_diff=diff_branch_diff,
        )

    @property
    def roots(self) -> tuple[EnrichedDiffRoot, ...]:
        """The distinct roots of the pair, one when both sides are the same root."""
        if self.base_branch_diff is self.diff_branch_diff:
            return (self.diff_branch_diff,)
        return (self.base_branch_diff, self.diff_branch_diff)

    @property
    def is_empty(self) -> bool:
        return len(self.base_branch_diff.nodes) == 0 and len(self.diff_branch_diff.nodes) == 0

    @property
    def base_node_uuids(self) -> set[str]:
        return {n.uuid for n in self.base_branch_diff.nodes}

    @property
    def branch_node_uuids(self) -> set[str]:
        return {n.uuid for n in self.diff_branch_diff.nodes}

    @property
    def base_node_identifiers(self) -> set[NodeIdentifier]:
        return {n.identifier for n in self.base_branch_diff.nodes}

    @property
    def branch_node_identifiers(self) -> set[NodeIdentifier]:
        return {n.identifier for n in self.diff_branch_diff.nodes}


@dataclass
class CalculatedDiffs:
    base_branch_name: str
    diff_branch_name: str
    base_branch_diff: DiffRoot
    diff_branch_diff: DiffRoot


@dataclass
class DiffProperty:
    property_type: DatabaseEdgeType
    changed_at: Timestamp
    previous_value: Any
    new_value: Any
    action: DiffAction


@dataclass
class DiffAttribute:
    uuid: str
    name: str
    changed_at: Timestamp
    action: DiffAction
    properties: list[DiffProperty] = field(default_factory=list)


@dataclass
class DiffSingleRelationship:
    changed_at: Timestamp
    action: DiffAction
    peer_id: str
    properties: list[DiffProperty] = field(default_factory=list)


@dataclass
class DiffRelationship:
    name: str
    identifier: str
    cardinality: RelationshipCardinality
    changed_at: Timestamp
    action: DiffAction
    relationships: list[DiffSingleRelationship] = field(default_factory=list)


@dataclass
class DiffNode:
    identifier: NodeIdentifier
    changed_at: Timestamp
    action: DiffAction
    is_node_kind_migration: bool = field(default=False)
    attributes: list[DiffAttribute] = field(default_factory=list)
    relationships: list[DiffRelationship] = field(default_factory=list)

    @property
    def uuid(self) -> str:
        return self.identifier.uuid

    @property
    def kind(self) -> str:
        return self.identifier.kind


@dataclass
class DiffRoot:
    from_time: Timestamp
    to_time: Timestamp
    uuid: str
    branch: str
    nodes: list[DiffNode] = field(default_factory=list)


@dataclass
class DatabasePath:
    root_node: Neo4jNode
    path_to_node: Neo4jRelationship
    node_node: Neo4jNode
    path_to_attribute: Neo4jRelationship
    attribute_node: Neo4jNode
    path_to_property: Neo4jRelationship
    property_node: Neo4jNode

    def __str__(self) -> str:
        node_branch = self.path_to_node.get("branch")
        node_status = self.path_to_node.get("status")
        attribute_branch = self.path_to_attribute.get("branch")
        attribute_status = self.path_to_attribute.get("status")
        property_branch = self.path_to_property.get("branch")
        property_status = self.path_to_property.get("status")
        property_value = self.property_value if self.property_value is not None else self.peer_id
        return (
            f"branch={self.deepest_branch} (:Root)-[{node_branch=},{node_status=}]-({self.node_kind}"
            f" '{self.node_id}')-[{attribute_branch=},{attribute_status=}]-({self.attribute_name})-"
            f"[{property_branch=},{property_status=}]-({self.property_type=},{property_value=})"
        )

    @classmethod
    def from_cypher_path(cls, cypher_path: Neo4jPath) -> DatabasePath:
        try:
            return cls(
                root_node=cypher_path.nodes[0],
                path_to_node=cypher_path.relationships[0],
                node_node=cypher_path.nodes[1],
                path_to_attribute=cypher_path.relationships[1],
                attribute_node=cypher_path.nodes[2],
                path_to_property=cypher_path.relationships[2],
                property_node=cypher_path.nodes[3],
            )
        except KeyError as exc:
            raise InvalidCypherPathError(cypher_path=cypher_path) from exc

    @property
    def branches(self) -> set[str]:
        return {
            str(database_edge.get("branch"))
            for database_edge in (self.path_to_node, self.path_to_attribute, self.path_to_property)
        }

    @property
    def deepest_branch(self) -> str:
        # only use the global branch if every branch in the path is global
        edges = (self.path_to_node, self.path_to_attribute, self.path_to_property)
        non_global_edges = [edge for edge in edges if str(edge.get("branch")) != GLOBAL_BRANCH_NAME]
        candidate_edges = non_global_edges or list(edges)
        deepest_edge = max(candidate_edges, key=lambda edge: int(edge.get("branch_level")))
        return str(deepest_edge.get("branch"))

    @property
    def root_id(self) -> str:
        return str(self.root_node.get("uuid"))

    @property
    def node_id(self) -> str:
        return str(self.node_node.get("uuid"))

    @property
    def node_db_id(self) -> str:
        return self.node_node.element_id

    @property
    def node_labels(self) -> frozenset[str]:
        return self.node_node.labels

    @property
    def node_kind(self) -> str:
        return str(self.node_node.get("kind"))

    @property
    def node_changed_at(self) -> Timestamp:
        return Timestamp(self.path_to_node.get("from"))

    @property
    def node_status(self) -> RelationshipStatus:
        return RelationshipStatus(self.path_to_node.get("status"))

    @property
    def node_branch_support(self) -> BranchSupportType:
        return BranchSupportType(self.node_node.get("branch_support"))

    @property
    def attribute_name(self) -> str:
        return str(self.attribute_node.get("name"))

    @property
    def attribute_id(self) -> str:
        return str(self.attribute_node.get("uuid"))

    @property
    def attribute_changed_at(self) -> Timestamp:
        return Timestamp(self.path_to_attribute.get("from"))

    @property
    def attribute_status(self) -> RelationshipStatus:
        return RelationshipStatus(self.path_to_attribute.get("status"))

    @property
    def relationship_id(self) -> str:
        return self.attribute_name

    @property
    def property_type(self) -> DatabaseEdgeType:
        return DatabaseEdgeType(self.path_to_property.type)

    @property
    def property_id(self) -> str:
        return self.property_node.element_id

    @property
    def property_from_time(self) -> Timestamp:
        return Timestamp(self.path_to_property.get("from"))

    @property
    def property_to_time(self) -> Timestamp | None:
        raw_to = self.path_to_property.get("to")
        if not raw_to:
            return None
        return Timestamp(str(raw_to))

    @property
    def property_status(self) -> RelationshipStatus:
        return RelationshipStatus(self.path_to_property.get("status"))

    @property
    def property_value(self) -> Any:
        return self.property_node.get("value")

    @property
    def property_is_peer(self) -> bool:
        return "Node" in self.property_node.labels

    @property
    def peer_id(self) -> str | None:
        if not self.property_is_peer:
            return None
        return str(self.property_node.get("uuid"))

    @property
    def peer_kind(self) -> str | None:
        if not self.property_is_peer:
            return None
        return str(self.property_node.get("kind"))

    @property
    def possible_relationship_directions(self) -> list[RelationshipDirection]:
        path_to_node = "Node" in self.property_node.labels
        attr_start_node = self.path_to_attribute.start_node
        attr_end_node = self.path_to_attribute.end_node
        prop_start_node = self.path_to_property.start_node
        prop_end_node = self.path_to_property.end_node
        if path_to_node and (
            attr_start_node
            and attr_start_node.element_id == self.node_node.element_id
            and prop_start_node
            and prop_start_node.element_id == self.attribute_node.element_id
        ):
            return [RelationshipDirection.OUTBOUND]
        if path_to_node and (
            attr_end_node
            and attr_end_node.element_id == self.node_node.element_id
            and prop_end_node
            and prop_end_node.element_id == self.attribute_node.element_id
        ):
            return [RelationshipDirection.INBOUND]
        # if we only have one Node->Relationship path, we cannot fully determine the relationship direction
        if attr_start_node and attr_start_node.element_id == self.node_node.element_id:
            return [RelationshipDirection.OUTBOUND, RelationshipDirection.BIDIR]
        if attr_end_node and attr_end_node.element_id == self.node_node.element_id:
            return [RelationshipDirection.INBOUND, RelationshipDirection.BIDIR]
        return [RelationshipDirection.BIDIR, RelationshipDirection.INBOUND, RelationshipDirection.OUTBOUND]


@dataclass
class EnrichedNodeCreateRequest:
    node: EnrichedDiffNode
    root_uuid: str
