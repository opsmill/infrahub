from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES
from infrahub.core.schema_change.enums import SchemaOperationSection
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.refusals import describe_changed_nodes

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import NodeDiffFieldSummary
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.protocols import BranchDiffReader
    from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineage, SchemaNameLineageBuilder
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

    @property
    def message(self) -> str:
        return self._message(node_ids=self.node_ids)

    @property
    def count_message(self) -> str:
        """Return the refusal without node IDs for readers who might not have access to the nodes."""
        return self._message(node_ids=None)

    def _message(self, *, node_ids: tuple[str, ...] | None) -> str:
        nodes = describe_changed_nodes(total=self.nodes_total, node_ids=node_ids)
        match self.renamed_by:
            case ConflictSide.DEFAULT_BRANCH:
                return (
                    f"The default branch renamed {self.field.description} to '{self.new_name}', and the branch changed "
                    f"its value on {nodes}. Rebase the branch, then set the value again under the name '{self.new_name}'."
                )
            case ConflictSide.BRANCH:
                return (
                    f"The branch renamed {self.field.description} to '{self.new_name}', and the default branch changed "
                    f"its value on {nodes}. Set the value of '{self.field.name}' on the default branch "
                    f"back to its value when the branch was created, then set it under the name '{self.new_name}' on the "
                    "branch."
                )


@dataclass(frozen=True)
class _Rename:
    """An attribute or a relationship that one side kept under another name."""

    field: SchemaElementKey
    """The names before the schema changes of the side."""

    renamed: SchemaElementKey
    """The names after the schema changes of the side."""

    schema_change: StoredSchemaChange
    kinds_with_own_attribute: frozenset[str]
    """The kinds that defined their own attribute with the first name of the field when the side first renamed it.

    Each kind has the name that the schema of the branch gives it.
    """


class RenamedFieldChangeDetector:
    """Finds the attribute values that a merge would lose, because one side changed them on an attribute that the other side renamed.

    A renamed relationship keeps its identifier, so the merge loses none of its peers, but a change of its peers is
    refused by the same rule as a change of an attribute value.

    It reads the renames from the planned steps and the changed values from the stored diff of the branch, and runs no
    query on the nodes.
    """

    def __init__(self, diff_reader: BranchDiffReader, lineage_builder: SchemaNameLineageBuilder) -> None:
        self.diff_reader = diff_reader
        self.lineage_builder = lineage_builder

    async def detect(self, *, plan: SchemaReplayPlan, branch: Branch) -> list[RenamedFieldRefusal]:
        """Return one refusal for each renamed field whose value the other side changed.

        The fields that the default branch renamed come first, then those that the branch renamed, each in the order of
        their kind and name. A node that the branch created is not counted for a field that the default branch
        renamed. The diff is not read when no side renamed a field.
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
                kinds=self._kinds_holding(schema=branch_schema, kind=rename.field.kind, rename=rename),
                rename=rename,
            )
            for rename in renamed_on_default_branch
        ]
        # The diff lists every field of a node that the branch created as changed, and the merge loses no value of it.
        created_nodes: set[str] = set()
        if any(changed_nodes):
            created_nodes = set(
                await self.diff_reader.get_created_node_uuids(
                    diff_branch_name=branch.name,
                    tracking_id=tracking_id,
                    node_ids=sorted(set().union(*changed_nodes)),
                )
            )
        refusals = [
            self._refusal(rename=rename, renamed_by=ConflictSide.DEFAULT_BRANCH, node_ids=node_ids - created_nodes)
            for rename, node_ids in zip(renamed_on_default_branch, changed_nodes, strict=True)
            if node_ids - created_nodes
        ]
        if not renamed_on_branch:
            return refusals

        conflicting_nodes = await self._nodes_with_a_conflict_by_field(branch=branch, tracking_id=tracking_id)
        for rename in renamed_on_branch:
            kinds = {rename.field.kind} | self._kinds_holding(
                schema=branch_schema, kind=rename.renamed.kind, rename=rename
            )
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
        steps_by_id = {step.schema_change.schema_change_id: step for step in steps}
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
            first_rename = next(
                schema_change.schema_change_id
                for schema_change in schema_changes
                if self._name_in(lineage=lineage.through(schema_change_id=schema_change.schema_change_id), origin=field)
                != field.name
            )
            renames.append(
                _Rename(
                    field=field,
                    renamed=renamed,
                    schema_change=steps_by_id[last_rename].schema_change,
                    kinds_with_own_attribute=self._kinds_with_own_attribute(
                        step=steps_by_id[first_rename], lineage=lineage, field=field, as_applied=as_applied
                    ),
                )
            )
        return sorted(renames, key=lambda rename: (rename.field.kind, self._name(key=rename.field)))

    def _name_in(self, *, lineage: SchemaNameLineage, origin: SchemaElementKey) -> str | None:
        current = lineage.current(origin=origin)
        return None if current is None else current.name

    def _kinds_with_own_attribute(
        self, *, step: PlannedStep, lineage: SchemaNameLineage, field: SchemaElementKey, as_applied: bool
    ) -> frozenset[str]:
        """Return the kinds that define their own attribute with the name of the field before or after the step that first renames it.

        The rename of a generic's attribute leaves the nodes of these kinds unchanged. The kinds are read at the step
        of the rename, because a kind that defines the attribute in a later schema change had its nodes renamed.
        Each kind is returned with the name that the schema of the branch gives it, because the side can rename the
        kind in another schema change. A kind that the side added is left out, because the other side has no node of
        it. A relationship has none.

        Args:
            as_applied: Whether the names that the lineage starts from are the names of the schema of the branch.

        """
        if field.section != SchemaOperationSection.ATTRIBUTES or field.name is None:
            return frozenset()
        schema_change_id = step.schema_change.schema_change_id
        generic = SchemaElementKey(kind=field.kind, section=None, name=None)
        schemas_with_names = (
            (step.origin_schema, lineage.before(schema_change_id=schema_change_id)),
            (step.candidate.schema if step.candidate else None, lineage.through(schema_change_id=schema_change_id)),
        )
        kinds: set[str] = set()
        for schema, names in schemas_with_names:
            generic_now = names.current(origin=generic)
            if schema is None or generic_now is None:
                continue
            for kind in schema.get_kinds_overriding_attribute(generic_kind=generic_now.kind, attribute_name=field.name):
                first_names = names.origin(current=SchemaElementKey(kind=kind, section=None, name=None))
                if first_names is None:
                    continue
                branch_names = first_names if as_applied else lineage.current(origin=first_names)
                if branch_names is not None:
                    kinds.add(branch_names.kind)
        return frozenset(kinds)

    def _kinds_holding(self, *, schema: SchemaBranch | None, kind: str, rename: _Rename) -> set[str]:
        """Return the kind and, for a generic that the schema holds, the kinds whose nodes the rename of the field changed.

        Args:
            kind: The name that the schema gives to the kind of the field.
            rename: The rename of the field.

        """
        if schema is None:
            return {kind}
        return {kind, *(set(schema.get_kinds_inheriting(name=kind)) - rename.kinds_with_own_attribute)}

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
        async for conflict_path, _ in self.diff_reader.get_data_conflicts_for_diff(
            diff_branch_name=branch.name, tracking_id=tracking_id
        ):
            if conflict_path.field_name is not None:
                nodes.setdefault(conflict_path.field_name, set()).add(conflict_path.node_id)
        return nodes

    def _refusal(self, *, rename: _Rename, renamed_by: ConflictSide, node_ids: set[str]) -> RenamedFieldRefusal:
        return RenamedFieldRefusal(
            field=rename.field,
            new_name=self._name(key=rename.renamed),
            renamed_by=renamed_by,
            schema_change=rename.schema_change,
            node_ids=tuple(sorted(node_ids)[:SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES]),
            nodes_total=len(node_ids),
        )

    def _name(self, *, key: SchemaElementKey) -> str:
        return "" if key.name is None else key.name
