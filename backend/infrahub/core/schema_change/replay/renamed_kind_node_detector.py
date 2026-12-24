from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.refusals import (
    AFTER_THE_RENAME_ADVICE,
    WITHOUT_THE_RENAME_ADVICE,
    describe_changed_nodes,
)
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.kind_node_change_repository import KindNodeChanges
    from infrahub.core.schema_change.protocols import RenamedKindNodeChangeReader
    from infrahub.core.schema_change.replay.kind_renames import PlannedKindRenames
    from infrahub.core.schema_change.replay.planner import SchemaReplayPlan


class BranchNodeChange(Enum):
    """A change that a branch made to a node, which can count for a kind that the default branch renamed."""

    ADDED_ATTRIBUTE = "added_attribute"


BRANCH_NODE_CHANGE_WORDS = {BranchNodeChange.ADDED_ATTRIBUTE: "added an attribute to"}
"""What a refusal says that the branch did to the nodes, for each change that can count."""


@dataclass(frozen=True)
class RenamedKindNodeRefusal:
    """Why a merge is refused for the nodes of a kind that one side renamed while the other side changed them."""

    kind: str
    """The name of the kind when the branch was created."""

    new_name: str
    renamed_by: ConflictSide
    node_ids: tuple[str, ...]
    """The first nodes, in the order of their IDs; the message lists the same ones."""

    nodes_total: int
    branch_changes: frozenset[BranchNodeChange] = frozenset({BranchNodeChange.ADDED_ATTRIBUTE})
    """The changes of the branch that count for a kind that the default branch renamed."""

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
                changes = " or ".join(
                    words for change, words in BRANCH_NODE_CHANGE_WORDS.items() if change in self.branch_changes
                )
                return (
                    f"The default branch renamed the kind '{self.kind}' to '{self.new_name}', and the branch {changes} "
                    f"{nodes}. {AFTER_THE_RENAME_ADVICE}"
                )
            case ConflictSide.BRANCH:
                return (
                    f"The branch renamed the kind '{self.kind}' to '{self.new_name}', and the default branch deleted, "
                    f"added an attribute to or changed the peers of {nodes}. {WITHOUT_THE_RENAME_ADVICE}"
                )


class RenamedKindNodeChangeDetector:
    """Finds the nodes that a merge would change wrongly, because one side renamed their kind and the other changed them.

    The merge moves a node of a renamed kind to a new vertex of the node, and the changes that the other side made to
    the node's old vertex stay there. A new value of an attribute changes only the attribute, which both vertices
    share, so it is not counted, nor is an attribute that the default branch removed, because only a schema change
    removes one and the merge replays it on the new vertex. When the default branch renamed the kind, only the changes of
    the branch given to the constructor are counted, because the operation carries its other changes to the new vertex.
    """

    def __init__(
        self,
        node_change_reader: RenamedKindNodeChangeReader,
        kind_renames: PlannedKindRenames,
        branch_changes: frozenset[BranchNodeChange],
    ) -> None:
        """Build the detector.

        Args:
            branch_changes: The changes of the branch that count for a kind that the default branch renamed.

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
        if renamed_on_default_branch and BranchNodeChange.ADDED_ATTRIBUTE in self.branch_changes:
            node_kinds = self._node_kinds(renames=renamed_on_default_branch, ancestor_schema=ancestor_schema)
            changes = await self.node_change_reader.get_nodes_given_an_attribute_on_branch(
                kinds=sorted({kind for kinds in node_kinds.values() for kind in kinds}),
                branch=branch.name,
                branched_from=branched_from,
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
                    branch_changes=self.branch_changes,
                )
            )
        return refusals
