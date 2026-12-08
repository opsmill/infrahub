from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.refusals import AFTER_THE_RENAME_ADVICE, WITHOUT_THE_RENAME_ADVICE
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.kind_node_change_repository import KindNodeChanges
    from infrahub.core.schema_change.protocols import RenamedKindNodeChangeReader
    from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey, SchemaNameLineageBuilder
    from infrahub.core.schema_change.replay.planner import PlannedStep, SchemaReplayPlan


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

    def __init__(
        self, node_change_reader: RenamedKindNodeChangeReader, lineage_builder: SchemaNameLineageBuilder
    ) -> None:
        self.node_change_reader = node_change_reader
        self.lineage_builder = lineage_builder

    async def detect(self, *, plan: SchemaReplayPlan, branch: Branch) -> list[RenamedKindNodeRefusal]:
        """Return one refusal for each renamed kind whose nodes the other side changed.

        The kinds that the default branch renamed come first, then those that the branch renamed, each in the order of
        their names. The nodes are not read when no side renamed a kind.
        """
        renamed_on_default_branch = self._kind_renames(steps=plan.default_on_branch, as_applied=True)
        renamed_on_branch = self._kind_renames(steps=plan.branch_on_default, as_applied=False)
        branched_from = Timestamp(branch.get_branched_from())
        refusals: list[RenamedKindNodeRefusal] = []
        if renamed_on_default_branch:
            changes = await self.node_change_reader.get_nodes_given_an_attribute_on_branch(
                kinds=list(renamed_on_default_branch),
                branch=branch.name,
                branched_from=branched_from,
                max_listed=SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES,
            )
            refusals.extend(
                self._refusals(
                    renames=renamed_on_default_branch, changes=changes, renamed_by=ConflictSide.DEFAULT_BRANCH
                )
            )
        if renamed_on_branch:
            changes = await self.node_change_reader.get_nodes_changed_on_default_branch(
                kinds=list(renamed_on_branch),
                branched_from=branched_from,
                max_listed=SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES,
            )
            refusals.extend(self._refusals(renames=renamed_on_branch, changes=changes, renamed_by=ConflictSide.BRANCH))
        return refusals

    def _kind_renames(self, *, steps: Sequence[PlannedStep], as_applied: bool) -> dict[str, str]:
        """Return the last name of each kind that the schema changes of these steps renamed, by its name before them.

        Args:
            as_applied: Whether a kind has the name of the schema that the steps are applied to, or the name that the
                side of the schema changes gave it before them.

        """
        schema_changes = [
            replace(step.schema_change, operations=step.operations) if as_applied else step.schema_change
            for step in sorted(steps, key=lambda step: step.schema_change.version)
        ]
        renamed: dict[SchemaElementKey, SchemaElementKey] = self.lineage_builder.build(
            schema_changes=schema_changes
        ).renamed()
        return {
            kind.kind: new.kind
            for kind, new in sorted(renamed.items(), key=lambda item: item[0].kind)
            if kind.section is None
        }

    def _refusals(
        self, *, renames: dict[str, str], changes: Sequence[KindNodeChanges], renamed_by: ConflictSide
    ) -> list[RenamedKindNodeRefusal]:
        changes_by_kind = {change.kind: change for change in changes}
        return [
            self._refusal(kind=kind, new_name=new_name, changes=changes_by_kind[kind], renamed_by=renamed_by)
            for kind, new_name in renames.items()
            if kind in changes_by_kind
        ]

    def _refusal(
        self, *, kind: str, new_name: str, changes: KindNodeChanges, renamed_by: ConflictSide
    ) -> RenamedKindNodeRefusal:
        nodes = f"{changes.total} node" if changes.total == 1 else f"{changes.total} nodes"
        first = f"the first {len(changes.node_ids)}: " if len(changes.node_ids) < changes.total else ""
        nodes = f"{nodes} of that kind ({first}{', '.join(changes.node_ids)})"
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
            node_ids=changes.node_ids,
            nodes_total=changes.total,
            message=message,
        )
