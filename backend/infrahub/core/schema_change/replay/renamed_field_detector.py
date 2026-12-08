from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from infrahub.core.constants import PathResourceType
from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES
from infrahub.core.schema_change.enums import SchemaOperationSection
from infrahub.core.schema_change.replay.conflict_resolutions import (
    CONFLICT_PATH_FIELD_INDEX,
    CONFLICT_PATH_SEPARATOR,
    CONFLICT_PATH_VERTEX_ID_INDEX,
    ConflictSide,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import NodeDiffFieldSummary
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.protocols import BranchDiffReader
    from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey, SchemaNameLineageBuilder
    from infrahub.core.schema_change.replay.planner import PlannedStep, SchemaReplayPlan, StoredSchemaChange


@dataclass(frozen=True)
class RenamedFieldRefusal:
    """Why a merge is refused for one attribute or relationship that one side renamed while the other side changed its value."""

    field: SchemaElementKey
    """The attribute or the relationship, named as the side that changed its value names it."""

    new_name: str
    renamed_by: ConflictSide
    schema_change: StoredSchemaChange
    """The schema change that gave the field its new name."""

    node_ids: tuple[str, ...]
    """The first nodes whose value changed, in the order of their IDs; the message lists the same ones."""

    nodes_total: int
    message: str


@dataclass(frozen=True)
class _Rename:
    """An attribute or a relationship that one side kept under another name."""

    field: SchemaElementKey
    """The names before the schema changes of the side."""

    renamed: SchemaElementKey
    """The names after the schema changes of the side."""

    schema_change: StoredSchemaChange


class RenamedFieldChangeDetector:
    """Finds the values that a merge would lose, because one side changed them on a field that the other side renamed.

    It reads the renames from the planned steps and the changed values from the stored diff of the branch, and runs no
    query on the nodes.
    """

    def __init__(self, diff_reader: BranchDiffReader, lineage_builder: SchemaNameLineageBuilder) -> None:
        self.diff_reader = diff_reader
        self.lineage_builder = lineage_builder

    async def detect(self, *, plan: SchemaReplayPlan, branch: Branch) -> list[RenamedFieldRefusal]:
        """Return one refusal for each renamed field whose value the other side changed.

        The fields that the default branch renamed come first, then those that the branch renamed, each in the order of
        their kind and name. A node whose vertex the branch added, because it created the node or changed its kind, is
        not counted for a field that the default branch renamed. The diff is not read when no side renamed a field.
        """
        renamed_on_default_branch = self._renames(steps=plan.default_on_branch, as_applied=True)
        renamed_on_branch = self._renames(steps=plan.branch_on_default, as_applied=False)
        if not renamed_on_default_branch and not renamed_on_branch:
            return []

        tracking_id = BranchTrackingId(name=branch.name)
        summaries = await self.diff_reader.get_node_field_summaries(
            diff_branch_name=branch.name, tracking_id=tracking_id
        )
        # Without a step of the default branch, the schema after the last step names every kind as the branch does.
        branch_schema = plan.default_on_branch[0].origin_schema if plan.default_on_branch else plan.final_schema

        changed_nodes = [
            self._changed_nodes(
                summaries=summaries,
                kinds=self._kinds_holding(schema=branch_schema, kind=rename.field.kind),
                rename=rename,
            )
            for rename in renamed_on_default_branch
        ]
        # The default branch's step renames the field on each vertex that the branch added, after the graph merge.
        added_nodes: set[str] = set()
        if any(changed_nodes):
            added_nodes = set(
                await self.diff_reader.get_added_node_uuids(diff_branch_name=branch.name, tracking_id=tracking_id)
            )
        refusals = [
            self._refusal(rename=rename, renamed_by=ConflictSide.DEFAULT_BRANCH, node_ids=node_ids - added_nodes)
            for rename, node_ids in zip(renamed_on_default_branch, changed_nodes, strict=True)
            if node_ids - added_nodes
        ]
        if not renamed_on_branch:
            return refusals

        conflicting_nodes = await self._nodes_with_a_conflict_by_field(branch=branch, tracking_id=tracking_id)
        for rename in renamed_on_branch:
            kinds = {rename.field.kind} | self._kinds_holding(schema=branch_schema, kind=rename.renamed.kind)
            node_ids = self._changed_nodes(summaries=summaries, kinds=kinds, rename=rename) & conflicting_nodes.get(
                self._name(key=rename.field), set()
            )
            if node_ids:
                refusals.append(self._refusal(rename=rename, renamed_by=ConflictSide.BRANCH, node_ids=node_ids))
        return refusals

    def _renames(self, *, steps: Sequence[PlannedStep], as_applied: bool) -> list[_Rename]:
        """Return the fields that the schema changes of these steps renamed, each with the schema change that gave it its last name.

        Args:
            as_applied: Whether a field has the names of the schema that the steps are applied to, or the names that
                the side of the schema changes had before them.

        """
        schema_changes = [
            replace(step.schema_change, operations=step.operations) if as_applied else step.schema_change
            for step in sorted(steps, key=lambda step: step.schema_change.version)
        ]
        stored = {step.schema_change.schema_change_id: step.schema_change for step in steps}
        lineage = self.lineage_builder.build(schema_changes=schema_changes)
        renames: list[_Rename] = []
        for field, renamed in lineage.renamed().items():
            if field.section is None:
                continue
            last_rename = next(
                schema_change.schema_change_id
                for schema_change in reversed(schema_changes)
                if lineage.before(schema_change_id=schema_change.schema_change_id).current(origin=field) != renamed
            )
            renames.append(_Rename(field=field, renamed=renamed, schema_change=stored[last_rename]))
        return sorted(renames, key=lambda rename: (rename.field.kind, self._name(key=rename.field)))

    def _kinds_holding(self, *, schema: SchemaBranch | None, kind: str) -> set[str]:
        """Return the kind and, for a generic that the schema holds, the kinds that inherit its fields."""
        if schema is None or kind not in schema.generics:
            return {kind}
        return {kind, *schema.get_generic(name=kind, duplicate=False).used_by}

    def _changed_nodes(
        self, *, summaries: Sequence[NodeDiffFieldSummary], kinds: set[str], rename: _Rename
    ) -> set[str]:
        """Return the nodes of these kinds on which the diff lists a change of the field under its first name."""
        node_ids: set[str] = set()
        for summary in summaries:
            if summary.kind not in kinds:
                continue
            changed_fields = (
                summary.attribute_node_uuids
                if rename.field.section == SchemaOperationSection.ATTRIBUTES
                else summary.relationship_node_uuids
            )
            node_ids |= changed_fields.get(self._name(key=rename.field), set())
        return node_ids

    async def _nodes_with_a_conflict_by_field(
        self, *, branch: Branch, tracking_id: BranchTrackingId
    ) -> dict[str, set[str]]:
        """Return the nodes that have a conflict on a field or under it, by the name of the field."""
        nodes: dict[str, set[str]] = {}
        async for conflict_path, _ in self.diff_reader.get_all_conflicts_for_diff(
            diff_branch_name=branch.name, tracking_id=tracking_id
        ):
            path_parts = conflict_path.split(CONFLICT_PATH_SEPARATOR)
            if len(path_parts) <= CONFLICT_PATH_FIELD_INDEX or path_parts[0] != PathResourceType.DATA.value:
                continue
            nodes.setdefault(path_parts[CONFLICT_PATH_FIELD_INDEX], set()).add(
                path_parts[CONFLICT_PATH_VERTEX_ID_INDEX]
            )
        return nodes

    def _refusal(self, *, rename: _Rename, renamed_by: ConflictSide, node_ids: set[str]) -> RenamedFieldRefusal:
        listed = tuple(sorted(node_ids)[:SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES])
        new_name = self._name(key=rename.renamed)
        nodes = f"{len(node_ids)} node" if len(node_ids) == 1 else f"{len(node_ids)} nodes"
        first = f"the first {len(listed)}: " if len(listed) < len(node_ids) else ""
        nodes = f"{nodes} ({first}{', '.join(listed)})"
        match renamed_by:
            case ConflictSide.DEFAULT_BRANCH:
                message = (
                    f"The default branch renamed {rename.field.description} to '{new_name}', and the branch changed "
                    f"its value on {nodes}. Rebase the branch, then set the value again under the name '{new_name}'."
                )
            case ConflictSide.BRANCH:
                message = (
                    f"The branch renamed {rename.field.description} to '{new_name}', and the default branch changed "
                    f"its value on {nodes}. Set the value of '{self._name(key=rename.field)}' on the default branch "
                    f"back to its value when the branch was created, then set it under the name '{new_name}' on the "
                    "branch."
                )
        return RenamedFieldRefusal(
            field=rename.field,
            new_name=new_name,
            renamed_by=renamed_by,
            schema_change=rename.schema_change,
            node_ids=listed,
            nodes_total=len(node_ids),
            message=message,
        )

    def _name(self, *, key: SchemaElementKey) -> str:
        return "" if key.name is None else key.name
