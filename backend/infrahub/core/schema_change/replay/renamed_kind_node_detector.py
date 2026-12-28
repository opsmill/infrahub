from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.constants import RelationshipStatus
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.graph.schema import GraphNodeRelationships
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.refusals import (
    AFTER_THE_RENAME_ADVICE,
    WITHOUT_THE_RENAME_ADVICE,
    describe_changed_nodes,
)
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.kind_node_change_repository import KindNodeChanges
    from infrahub.core.schema_change.protocols import RenamedKindNodeChangeReader
    from infrahub.core.schema_change.replay.kind_renames import PlannedKindRenames
    from infrahub.core.schema_change.replay.planner import SchemaReplayPlan


type NodeEdgeStatuses = Mapping[DatabaseEdgeType, Sequence[RelationshipStatus]]
"""The edges of a node vertex that count as a change of the node, by their type and their status."""


@dataclass(frozen=True)
class UncarriedNodeChanges:
    """The changes of a branch to a node that an operation does not carry to the new vertex that a rename of its kind creates."""

    edge_statuses: NodeEdgeStatuses
    """The edges that these changes write on the node's old vertex."""

    description: str
    """What a refusal says that the branch did, with `{nodes}` in place of the nodes."""


ADDED_ATTRIBUTE_CHANGES = UncarriedNodeChanges(
    edge_statuses={DatabaseEdgeType.HAS_ATTRIBUTE: (RelationshipStatus.ACTIVE,)},
    description="added an attribute to {nodes}",
)
"""For an operation that applies every other change of the branch to the new vertex."""

EVERY_NODE_CHANGE = UncarriedNodeChanges(
    edge_statuses={DatabaseEdgeType(name): tuple(RelationshipStatus) for name in GraphNodeRelationships.model_fields},
    description=(
        "changed {nodes}: it deleted them, added or removed an attribute, changed their peers, owners or sources, or "
        "changed the nodes that have them as an owner or a source"
    ),
)
"""For an operation that leaves every edge of the branch on the vertex on which the branch wrote it."""


@dataclass(frozen=True)
class RenamedKindNodeRefusal:
    """Why a merge or a rebase is refused for the nodes of a kind that one side renamed while the other side changed them."""

    kind: str
    """The name of the kind when the branch was created."""

    new_name: str
    renamed_by: ConflictSide
    node_ids: tuple[str, ...]
    """The first nodes, in the order of their IDs; the message lists the same ones."""

    nodes_total: int
    branch_change: str = ADDED_ATTRIBUTE_CHANGES.description
    """What the branch did to the nodes of a kind that the default branch renamed, with `{nodes}` in place of the nodes."""

    @property
    def message(self) -> str:
        return self._message(node_ids=self.node_ids)

    @property
    def count_message(self) -> str:
        """Return the refusal without node IDs for readers who might not have access to the nodes."""
        return self._message(node_ids=None)

    def _message(self, *, node_ids: tuple[str, ...] | None) -> str:
        nodes = describe_changed_nodes(total=self.nodes_total, node_ids=node_ids, qualifier="of that kind")
        match self.renamed_by:
            case ConflictSide.DEFAULT_BRANCH:
                return (
                    f"The default branch renamed the kind '{self.kind}' to '{self.new_name}', and the branch "
                    f"{self.branch_change.format(nodes=nodes)}. {AFTER_THE_RENAME_ADVICE}"
                )
            case ConflictSide.BRANCH:
                return (
                    f"The branch renamed the kind '{self.kind}' to '{self.new_name}', and the default branch deleted, "
                    f"added an attribute to or changed the peers of {nodes}. {WITHOUT_THE_RENAME_ADVICE}"
                )


class RenamedKindNodeChangeDetector:
    """Finds the nodes that a merge or a rebase would change wrongly, because one side renamed their kind and the other changed them.

    The operation moves a node of a renamed kind to a new vertex of the node, and the changes that the other side made to
    the node's old vertex stay there. A new value of an attribute changes only the attribute, which both vertices
    share, so it is not counted, nor is an attribute that the default branch removed, because only a schema change
    removes one and the operation replays it on the new vertex.
    """

    def __init__(
        self,
        node_change_reader: RenamedKindNodeChangeReader,
        kind_renames: PlannedKindRenames,
        branch_changes: UncarriedNodeChanges,
    ) -> None:
        """Build the detector.

        Args:
            branch_changes: The changes of the branch that refuse the operation when the default branch renamed the kind.

        """
        self.node_change_reader = node_change_reader
        self.kind_renames = kind_renames
        self.branch_changes = branch_changes

    async def detect(
        self, *, plan: SchemaReplayPlan, ancestor_schema: SchemaBranch | None, branch: Branch
    ) -> list[RenamedKindNodeRefusal]:
        """Return one refusal for each renamed kind whose nodes the other side changed.

        The kinds that the default branch renamed come first, then those that the branch renamed, each in the order of
        their names. The nodes are not read when no side renamed a kind.
        """
        renamed_on_default_branch = self.kind_renames.renamed_by_default_branch(plan=plan)
        renamed_on_branch = self.kind_renames.renamed_by_branch(plan=plan)
        branched_from = Timestamp(branch.get_branched_from())
        refusals: list[RenamedKindNodeRefusal] = []
        if renamed_on_default_branch:
            node_kinds = self._node_kinds(renames=renamed_on_default_branch, ancestor_schema=ancestor_schema)
            changes = await self.node_change_reader.get_nodes_changed_on_branch(
                kinds=sorted({kind for kinds in node_kinds.values() for kind in kinds}),
                branch=branch.name,
                branched_from=branched_from,
                edge_statuses=self.branch_changes.edge_statuses,
                max_listed=SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES,
            )
            refusals.extend(
                self._refusals(
                    renames=renamed_on_default_branch,
                    node_kinds=node_kinds,
                    changes=changes,
                    renamed_by=ConflictSide.DEFAULT_BRANCH,
                )
            )
        if renamed_on_branch:
            node_kinds = self._node_kinds(renames=renamed_on_branch, ancestor_schema=ancestor_schema)
            changes = await self.node_change_reader.get_nodes_changed_on_default_branch(
                kinds=sorted({kind for kinds in node_kinds.values() for kind in kinds}),
                branched_from=branched_from,
                max_listed=SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES,
            )
            refusals.extend(
                self._refusals(
                    renames=renamed_on_branch, node_kinds=node_kinds, changes=changes, renamed_by=ConflictSide.BRANCH
                )
            )
        return refusals

    def _node_kinds(self, *, renames: dict[str, str], ancestor_schema: SchemaBranch | None) -> dict[str, list[str]]:
        """Return, for each renamed kind, the kinds of the nodes that the migration of its rename moves.

        Those are the kind, the kinds that inherit from it, and the profile and template kinds of each of them, as the
        schema of the default branch at `branched_from` names them.
        """
        if ancestor_schema is None:
            return {kind: [kind] for kind in renames}
        return {
            kind: sorted(
                {kind}
                | {
                    dependent
                    for dependent in ancestor_schema.get_dependent_kinds(name=kind)
                    if ancestor_schema.has(name=dependent)
                }
            )
            for kind in renames
        }

    def _refusals(
        self,
        *,
        renames: dict[str, str],
        node_kinds: dict[str, list[str]],
        changes: Sequence[KindNodeChanges],
        renamed_by: ConflictSide,
    ) -> list[RenamedKindNodeRefusal]:
        changes_by_kind = {change.kind: change for change in changes}
        refusals: list[RenamedKindNodeRefusal] = []
        for kind, new_name in renames.items():
            changes_of_kind = [
                changes_by_kind[node_kind] for node_kind in node_kinds[kind] if node_kind in changes_by_kind
            ]
            if not changes_of_kind:
                continue
            node_ids = sorted(node_id for change in changes_of_kind for node_id in change.node_ids)
            refusals.append(
                RenamedKindNodeRefusal(
                    kind=kind,
                    new_name=new_name,
                    node_ids=tuple(node_ids[:SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES]),
                    nodes_total=sum(change.total for change in changes_of_kind),
                    renamed_by=renamed_by,
                    branch_change=self.branch_changes.description,
                )
            )
        return refusals
