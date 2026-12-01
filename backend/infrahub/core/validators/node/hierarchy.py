from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import RESERVED_ATTR_REL_HIERARCHICAL_NAMES, HashableModelState, HierarchySide, PathType
from infrahub.core.path import DataPath, GroupedDataPaths
from infrahub.core.schema import GenericSchema, NodeSchema

from ..enum import ConstraintIdentifier
from ..interface import ConstraintCheckerInterface
from ..renamed_kinds import get_kinds_with_previous_names
from ..shared import SchemaValidatorQuery

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

    from ..model import SchemaConstraintValidatorRequest


class NodeHierarchyUpdateValidatorQuery(SchemaValidatorQuery):
    """Find the nodes of a kind whose active parent, or children, would break the candidate hierarchy.

    One run checks one direction: an edge is reported when it belongs to a hierarchy outside the allowed hierarchy
    kinds, or when the peer has none of the allowed peer kinds.
    """

    name = "node_constraints_hierarchy_validator"

    def __init__(
        self,
        allowed_peer_kinds: list[str],
        allowed_hierarchy_kinds: list[str],
        side: HierarchySide,
        **kwargs: Any,
    ) -> None:
        self.allowed_peer_kinds = allowed_peer_kinds
        self.allowed_hierarchy_kinds = allowed_hierarchy_kinds
        self.side = side
        super().__init__(**kwargs)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        if self.side is HierarchySide.CHILDREN:
            to_children, to_parent = "<", ""
        else:
            to_children, to_parent = "", ">"
        if not self.allowed_hierarchy_kinds:
            raise RuntimeError(f"No hierarchy kind to check for '{self.node_schema.kind}'")

        branch_filter, branch_params = self.branch.get_query_filter_path(at=self.at.to_string(), is_isolated=False)
        self.params.update(branch_params)

        self.params["hierarchy_kinds"] = self.allowed_hierarchy_kinds
        self.params["peer_kinds"] = self.allowed_peer_kinds

        # ruff: noqa: E501
        query = """
        MATCH (n:%(node_kind)s)
        CALL (n) {
            MATCH path = (root:Root)<-[rroot:IS_PART_OF]-(n)
            WHERE all(r in relationships(path) WHERE %(branch_filter)s)
            RETURN path as full_path, n as active_node
            ORDER BY rroot.branch_level DESC, rroot.from DESC
            LIMIT 1
        }
        WITH full_path, active_node
        WITH full_path, active_node
        WHERE all(r in relationships(full_path) WHERE r.status = "active")
        CALL (active_node) {
            MATCH path = (active_node)%(to_children)s-[hrel1:IS_RELATED]-%(to_parent)s(:Relationship {name: "parent__child"})%(to_children)s-[hrel2:IS_RELATED]-%(to_parent)s(peer:Node)
            WHERE all(
                r in relationships(path)
                WHERE (%(branch_filter)s)
            )
            RETURN
                path as hierarchy_path,
                active_node as start_node,
                peer as peer_node,
                hrel1.branch_level + hrel2.branch_level AS branch_level_sum,
                [hrel1.from, hrel2.from] as from_times,
                // used as tiebreaker for updated relationships that were deleted and added at the same microsecond
                reduce(active_count = 0, r in relationships(path) | active_count + (CASE r.status WHEN "active" THEN 1 ELSE 0 END)) AS active_relationship_count,
                (CASE WHEN hrel1.branch_level > hrel2.branch_level THEN hrel1.branch ELSE hrel2.branch END) as deepest_branch_name
        }
        WITH
            collect([branch_level_sum, from_times, active_relationship_count, hierarchy_path, deepest_branch_name]) as enriched_paths,
            start_node,
            peer_node
        CALL (enriched_paths, peer_node) {
            UNWIND enriched_paths as path_to_check
            RETURN path_to_check[3] as current_path, path_to_check[4] as branch_name, peer_node as current_peer
            ORDER BY
                path_to_check[0] DESC,
                path_to_check[1][1] DESC,
                path_to_check[1][0] DESC,
                path_to_check[2] DESC
            LIMIT 1
        }
        WITH
            start_node,
            current_peer,
            branch_name,
            current_path
        WITH start_node, current_peer, branch_name, current_path
        WHERE all(r in relationships(current_path) WHERE r.status = "active")
        AND (
            any(r in relationships(current_path) WHERE NOT r.hierarchy IN $hierarchy_kinds)
            OR NOT any(label IN labels(current_peer) WHERE label IN $peer_kinds)
        )
        """ % {
            "branch_filter": branch_filter,
            "to_children": to_children,
            "to_parent": to_parent,
            "node_kind": self.node_schema.kind,
        }

        self.add_to_query(query)
        self.return_labels = ["start_node.uuid", "branch_name", "current_peer.uuid"]

    async def get_paths(self) -> GroupedDataPaths:
        grouped_data_paths = GroupedDataPaths()
        for result in self.results:
            grouped_data_paths.add_data_path(
                DataPath(
                    branch=str(result.get("branch_name")),
                    path_type=PathType.NODE,
                    node_id=str(result.get("start_node.uuid")),
                    field_name=self.side.value,
                    peer_id=str(result.get("current_peer.uuid")),
                    kind=self.node_schema.kind,
                )
            )

        return grouped_data_paths


PARENT_CONSTRAINT_NAMES = (
    ConstraintIdentifier.NODE_PARENT_UPDATE.value,
    ConstraintIdentifier.NODE_HIERARCHY_UPDATE.value,
)
CHILDREN_CONSTRAINT_NAMES = (
    ConstraintIdentifier.NODE_CHILDREN_UPDATE.value,
    ConstraintIdentifier.NODE_HIERARCHY_UPDATE.value,
)


@dataclass(frozen=True)
class HierarchyDirection:
    side: HierarchySide
    peer_kind: str


def get_directions_to_check(node_schema: NodeSchema, constraint_name: str) -> list[HierarchyDirection]:
    """Return the sides of a kind whose stored edges a hierarchy constraint has to check against the candidate."""
    # An empty parent or children on a kind outside a hierarchy restricts nothing.
    if not node_schema.hierarchy:
        return []
    directions: list[HierarchyDirection] = []
    if node_schema.parent is not None and constraint_name in PARENT_CONSTRAINT_NAMES:
        directions.append(HierarchyDirection(side=HierarchySide.PARENT, peer_kind=node_schema.parent))
    if node_schema.children is not None and constraint_name in CHILDREN_CONSTRAINT_NAMES:
        directions.append(HierarchyDirection(side=HierarchySide.CHILDREN, peer_kind=node_schema.children))
    return directions


def get_kinds_left_in_hierarchy(
    current: GenericSchema, candidate: GenericSchema, schema_branch: SchemaBranch
) -> list[str]:
    """Return the kinds that still use the hierarchy of a generic that stops being hierarchical, which they cannot leave."""
    if not current.hierarchical or candidate.hierarchical:
        return []
    return sorted(
        node_kind
        for node_kind in candidate.used_by
        if isinstance(node := schema_branch.get(name=node_kind, duplicate=False), NodeSchema)
        and node.hierarchy == candidate.kind
        and node.state != HashableModelState.ABSENT
    )


@dataclass(frozen=True)
class HierarchyFieldConflict:
    field_name: str
    value: str | list[str]


def get_hierarchy_field_conflicts(current: NodeSchema | None, candidate: NodeSchema) -> list[HierarchyFieldConflict]:
    """Return the fields of an existing kind that clash with the fields a hierarchy it joins defines for itself.

    The current schema is read because the candidate already carries the hierarchy's own fields.
    """
    if current is None or current.hierarchy or not candidate.hierarchy:
        return []
    return _get_own_hierarchy_relationship_conflicts(schema=current) + _get_reserved_name_conflicts(schema=candidate)


def get_generic_hierarchy_conflicts(
    current: GenericSchema, candidate: GenericSchema, schema_branch: SchemaBranch
) -> list[HierarchyFieldConflict]:
    """Return what prevents an existing generic from becoming hierarchical, or from no longer being hierarchical.

    The current schema is read for the parent and children relationships because the candidate already carries the
    hierarchy's own.
    """
    if not current.hierarchical and candidate.hierarchical:
        return _get_own_hierarchy_relationship_conflicts(schema=current) + _get_reserved_name_conflicts(
            schema=candidate
        )
    kinds_in_hierarchy = get_kinds_left_in_hierarchy(current=current, candidate=candidate, schema_branch=schema_branch)
    if kinds_in_hierarchy:
        return [HierarchyFieldConflict(field_name="hierarchical", value=kinds_in_hierarchy)]
    return []


def _get_own_hierarchy_relationship_conflicts(schema: NodeSchema | GenericSchema) -> list[HierarchyFieldConflict]:
    return [
        HierarchyFieldConflict(field_name=relationship.name, value=relationship.peer)
        for relationship in schema.relationships
        if relationship.name in HierarchySide and not relationship.inherited
    ]


def _get_reserved_name_conflicts(schema: NodeSchema | GenericSchema) -> list[HierarchyFieldConflict]:
    conflicts = [
        HierarchyFieldConflict(field_name=attribute.name, value=attribute.kind)
        for attribute in schema.attributes
        if attribute.name in RESERVED_ATTR_REL_HIERARCHICAL_NAMES and not attribute.inherited
    ]
    conflicts += [
        HierarchyFieldConflict(field_name=relationship.name, value=relationship.peer)
        for relationship in schema.relationships
        if relationship.name in RESERVED_ATTR_REL_HIERARCHICAL_NAMES and not relationship.inherited
    ]
    return conflicts


class NodeHierarchyChecker(ConstraintCheckerInterface):
    query_classes = [NodeHierarchyUpdateValidatorQuery]
    # Writing a parent or child already checks its kind, so only a change to the hierarchy can be refused.
    triggered_by_data_change = False

    def __init__(self, db: InfrahubDatabase, branch: Branch | None = None) -> None:
        self.db = db
        self.branch = branch

    @property
    def name(self) -> str:
        return ConstraintIdentifier.NODE_HIERARCHY_UPDATE.value

    def supports(self, request: SchemaConstraintValidatorRequest) -> bool:
<<<<<<< HEAD
        return request.constraint_name in {"node.parent.update", "node.children.update"}
=======
        return request.constraint_name in (
            ConstraintIdentifier.NODE_PARENT_UPDATE.value,
            ConstraintIdentifier.NODE_CHILDREN_UPDATE.value,
            ConstraintIdentifier.NODE_HIERARCHY_UPDATE.value,
            ConstraintIdentifier.NODE_HIERARCHICAL_UPDATE.value,
        )
>>>>>>> origin/stable

    async def check(self, request: SchemaConstraintValidatorRequest) -> list[GroupedDataPaths]:
        if isinstance(request.node_schema, NodeSchema):
            return await self._check_node(request=request, node_schema=request.node_schema)
        return self._check_generic(request=request, generic=request.node_schema)

    async def _check_node(
        self, request: SchemaConstraintValidatorRequest, node_schema: NodeSchema
    ) -> list[GroupedDataPaths]:
        grouped_data_paths_list = self._check_kind_joining_hierarchy(request=request, node_schema=node_schema)
        directions = get_directions_to_check(node_schema=node_schema, constraint_name=request.constraint_name)
        if not directions:
            return grouped_data_paths_list
        allowed_hierarchy_kinds = self._get_allowed_hierarchy_kinds(node_schema=node_schema, request=request)

        for direction in directions:
            grouped_data_paths_list.extend(
                await self._check_direction(
                    request=request,
                    node_schema=node_schema,
                    direction=direction,
                    allowed_hierarchy_kinds=allowed_hierarchy_kinds,
                )
            )
        return grouped_data_paths_list

    def _check_generic(
        self, request: SchemaConstraintValidatorRequest, generic: GenericSchema
    ) -> list[GroupedDataPaths]:
        current = self.db.schema.get_generic_schema(name=generic.kind, branch=request.branch, duplicate=False)
        conflicts = get_generic_hierarchy_conflicts(
            current=current, candidate=generic, schema_branch=request.schema_branch
        )
        if not conflicts:
            return []
        grouped_data_paths = GroupedDataPaths()
        for conflict in conflicts:
            grouped_data_paths.add_data_path(
                DataPath(
                    branch=str(request.branch.name),
                    path_type=PathType.NODE,
                    node_id=str(generic.id),
                    kind="SchemaGeneric",
                    field_name=conflict.field_name,
                    value=conflict.value,
                )
            )
        return [grouped_data_paths]

    def _check_kind_joining_hierarchy(
        self, request: SchemaConstraintValidatorRequest, node_schema: NodeSchema
    ) -> list[GroupedDataPaths]:
        if request.constraint_name != ConstraintIdentifier.NODE_HIERARCHY_UPDATE.value:
            return []
        current = None
        if self.db.schema.has(name=node_schema.kind, branch=request.branch):
            current = self.db.schema.get_node_schema(name=node_schema.kind, branch=request.branch, duplicate=False)

        grouped_data_paths = GroupedDataPaths()
        for conflict in get_hierarchy_field_conflicts(current=current, candidate=node_schema):
            grouped_data_paths.add_data_path(
                DataPath(
                    branch=str(request.branch.name),
                    path_type=PathType.NODE,
                    node_id=str(node_schema.id),
                    kind="SchemaNode",
                    field_name=conflict.field_name,
                    value=conflict.value,
                )
            )
        if not grouped_data_paths.get_all_data_paths():
            return []
        return [grouped_data_paths]

    def _get_allowed_hierarchy_kinds(
        self, node_schema: NodeSchema, request: SchemaConstraintValidatorRequest
    ) -> list[str]:
        if not node_schema.hierarchy:
            raise RuntimeError(f"No 'hierarchy' defined for {node_schema.kind}")
        return get_kinds_with_previous_names(db=self.db, request=request, kinds=[node_schema.hierarchy])

    def _get_allowed_peer_kinds(self, request: SchemaConstraintValidatorRequest, peer_kind: str) -> list[str]:
        # An empty peer kind allows no peer, so every stored edge on that side is reported.
        if not peer_kind:
            return []
        return get_kinds_with_previous_names(db=self.db, request=request, kinds=[peer_kind])

    async def _check_direction(
        self,
        request: SchemaConstraintValidatorRequest,
        node_schema: NodeSchema,
        direction: HierarchyDirection,
        allowed_hierarchy_kinds: list[str],
    ) -> list[GroupedDataPaths]:
        grouped_data_paths_list: list[GroupedDataPaths] = []
        for query_class in self.query_classes:
            # TODO add exception handling
            query = await query_class.init(
                db=self.db,
                branch=self.branch,
                node_schema=node_schema,
                schema_path=request.schema_path,
                allowed_peer_kinds=self._get_allowed_peer_kinds(request=request, peer_kind=direction.peer_kind),
                allowed_hierarchy_kinds=allowed_hierarchy_kinds,
                side=direction.side,
            )
            await query.execute(db=self.db)
            grouped_data_paths_list.append(await query.get_paths())
        return grouped_data_paths_list
