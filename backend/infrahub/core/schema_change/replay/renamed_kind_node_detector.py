from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.schema.derived_kinds import get_object_template_kind, get_profile_kind
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.refusals import AFTER_THE_RENAME_ADVICE, WITHOUT_THE_RENAME_ADVICE
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.kind_node_change_repository import KindNodeChanges
    from infrahub.core.schema_change.protocols import RenamedKindNodeChangeReader
    from infrahub.core.schema_change.replay.kind_renames import PlannedKindRenames
    from infrahub.core.schema_change.replay.planner import SchemaReplayPlan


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
    message: str


class RenamedKindNodeChangeDetector:
    """Finds the nodes that a merge would change wrongly, because one side renamed their kind and the other changed them.

    The merge moves a node of a renamed kind to a new vertex of the node, and the changes that the other side made to
    the node's old vertex stay there. A new value of an attribute changes only the attribute, which both vertices
    share, so it is not counted, nor is an attribute that the default branch removed, because only a schema change
    removes one and the merge replays it on the new vertex. When the default branch renamed the kind, only an attribute
    that the branch added is counted, because the merge carries the branch's other changes of the node to its new
    vertex.
    """

    def __init__(self, node_change_reader: RenamedKindNodeChangeReader, kind_renames: PlannedKindRenames) -> None:
        self.node_change_reader = node_change_reader
        self.kind_renames = kind_renames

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

        Those are the kind, the kinds that inherit from it, and its profile and template kinds, as the schema of the
        default branch at `branched_from` names them.
        """
        node_kinds: dict[str, list[str]] = {}
        for kind in renames:
            kinds = [kind]
            if ancestor_schema is not None:
                kinds.extend(ancestor_schema.get_kinds_inheriting(name=kind))
                kinds.extend(
                    derived
                    for derived in (get_profile_kind(node_kind=kind), get_object_template_kind(node_kind=kind))
                    if ancestor_schema.has(name=derived)
                )
            node_kinds[kind] = kinds
        return node_kinds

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
                self._refusal(
                    kind=kind,
                    new_name=new_name,
                    node_ids=tuple(node_ids[:SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES]),
                    total=sum(change.total for change in changes_of_kind),
                    renamed_by=renamed_by,
                )
            )
        return refusals

    def _refusal(
        self, *, kind: str, new_name: str, node_ids: tuple[str, ...], total: int, renamed_by: ConflictSide
    ) -> RenamedKindNodeRefusal:
        nodes = f"{total} node" if total == 1 else f"{total} nodes"
        first = f"the first {len(node_ids)}: " if len(node_ids) < total else ""
        nodes = f"{nodes} of that kind ({first}{', '.join(node_ids)})"
        match renamed_by:
            case ConflictSide.DEFAULT_BRANCH:
                message = (
                    f"The default branch renamed the kind '{kind}' to '{new_name}', and the branch added an attribute "
                    f"to {nodes}. {AFTER_THE_RENAME_ADVICE}"
                )
            case ConflictSide.BRANCH:
                message = (
                    f"The branch renamed the kind '{kind}' to '{new_name}', and the default branch deleted, added an "
                    f"attribute to or changed the peers of {nodes}. {WITHOUT_THE_RENAME_ADVICE}"
                )
        return RenamedKindNodeRefusal(
            kind=kind,
            new_name=new_name,
            renamed_by=renamed_by,
            node_ids=node_ids,
            nodes_total=total,
            message=message,
        )
