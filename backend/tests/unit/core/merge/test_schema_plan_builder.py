from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.branch import Branch
from infrahub.core.diff.model.path import ConflictSelection, DataConflictPath
from infrahub.core.merge.schema_plan_builder import (
    MergeRegistrySchemaReader,
    MergeSchemaPlanBuilder,
    SchemaChangesOfBothBranches,
    SchemaChangesReader,
    StoredSchemaChangesReader,
)
from infrahub.core.schema_change.factory import build_schema_replay_planner
from infrahub.core.schema_change.replay.conflict_resolutions import (
    ConflictSide,
    SchemaConflictSelection,
    SchemaConflictSelections,
)
from infrahub.core.schema_change.replay.deciders.conflict import MERGE_UNRESOLVED_CONFLICT_ADVICE
from infrahub.core.schema_change.repository import AppliedSchemaChanges
from infrahub.core.timestamp import Timestamp
from tests.unit.core.merge.helpers import BRANCHED_FROM, FixedMergeSchemaSource, FixedStoredSchemaChangeReader
from tests.unit.core.schema_change.before_merge.helpers import RecordingSelectionReader
from tests.unit.core.schema_change.helpers import RecordingStoredSchemaReader, StoredSchemaRead, schema_element_id
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    BRANCH_FIRST_VERSION,
    add_element,
    schema_after,
    side_schema_changes,
)

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "branch-1"
DEVICE = "TestingDevice"
AT = Timestamp("2026-12-07T10:00:00Z")
NO_SCHEMA_CHANGE = AppliedSchemaChanges(schema_changes=(), highest_version=None, highest_version_at_or_before=None)


def _build_plan_builder(
    *,
    base_schema: SchemaBranch,
    branch_changes: AppliedSchemaChanges,
    schema_reader: RecordingStoredSchemaReader,
    selection_reader: RecordingSelectionReader,
) -> MergeSchemaPlanBuilder:
    return MergeSchemaPlanBuilder(
        current_schemas=MergeRegistrySchemaReader(
            schema_source=FixedMergeSchemaSource(
                {
                    DEFAULT_BRANCH_NAME: base_schema,
                    BRANCH_NAME: schema_after(schema=base_schema, schema_changes=branch_changes.schema_changes),
                }
            )
        ),
        schema_reader=schema_reader,
        schema_changes_reader=StoredSchemaChangesReader(
            records=FixedStoredSchemaChangeReader({DEFAULT_BRANCH_NAME: NO_SCHEMA_CHANGE, BRANCH_NAME: branch_changes})
        ),
        selection_reader=selection_reader,
        planner=build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE),
    )


async def test_plan_reads_the_stored_schema_of_the_default_branch_at_the_creation_of_the_branch(
    equivalence_base_schema: SchemaBranch,
) -> None:
    schema_changes = side_schema_changes(
        [
            [
                add_element(
                    kind=DEVICE, section=ATTRIBUTES, definition={"name": "serial", "kind": "Text", "optional": True}
                )
            ]
        ],
        first_version=BRANCH_FIRST_VERSION,
    )
    schema_reader = RecordingStoredSchemaReader(schema=equivalence_base_schema)
    branch = Branch(name=BRANCH_NAME, branched_from=BRANCHED_FROM)
    element_id = schema_element_id(schema=equivalence_base_schema, kind=DEVICE, element_name="manufacturer")
    selections = SchemaConflictSelections(
        selections=(
            SchemaConflictSelection(
                path=DataConflictPath(node_id=element_id, field_name="label"),
                selected=ConflictSelection.DIFF_BRANCH,
                resolvable=True,
            ),
        )
    )
    conflicts = RecordingSelectionReader(selections=selections)
    builder = _build_plan_builder(
        selection_reader=conflicts,
        base_schema=equivalence_base_schema,
        branch_changes=AppliedSchemaChanges(
            schema_changes=tuple(schema_changes),
            highest_version=BRANCH_FIRST_VERSION,
            highest_version_at_or_before=BRANCH_FIRST_VERSION,
        ),
        schema_reader=schema_reader,
    )

    plan = await builder.build(
        branch=branch,
        default_branch=Branch(name=DEFAULT_BRANCH_NAME),
        at=AT,
    )

    assert conflicts.requests == [branch]
    (resolution,) = plan.resolutions.resolutions
    assert (resolution.element.name, resolution.property_name, resolution.selected) == (
        "manufacturer",
        "label",
        ConflictSide.BRANCH,
    )
    assert plan.resolutions_hash == selections.hash(
        branch_schema=equivalence_base_schema, default_branch_schema=equivalence_base_schema
    )
    assert plan.schema_hash == schema_after(schema=equivalence_base_schema, schema_changes=schema_changes).get_hash()
    assert plan.default_branch_schema_hash == equivalence_base_schema.get_hash()
    assert schema_reader.reads == [StoredSchemaRead(branch=DEFAULT_BRANCH_NAME, at=BRANCHED_FROM)]
    assert plan.ancestor_schema is not None
    assert plan.ancestor_schema.get_hash() == equivalence_base_schema.get_hash()
    assert [step.schema_change.version for step in plan.plan.branch_on_default] == [BRANCH_FIRST_VERSION]


class FixedSchemaChangesReader(SchemaChangesReader):
    """Returns the schema changes that it was built with."""

    def __init__(self, schema_changes: SchemaChangesOfBothBranches) -> None:
        self.schema_changes = schema_changes

    @override
    async def read(self, *, branch: Branch, default_branch: Branch, at: Timestamp) -> SchemaChangesOfBothBranches:
        return self.schema_changes


async def test_plan_holds_the_schema_from_the_creation_of_the_branch_that_came_with_the_schema_changes(
    equivalence_base_schema: SchemaBranch,
) -> None:
    schema_changes = side_schema_changes(
        [
            [
                add_element(
                    kind=DEVICE, section=ATTRIBUTES, definition={"name": "serial", "kind": "Text", "optional": True}
                )
            ]
        ],
        first_version=BRANCH_FIRST_VERSION,
    )
    ancestor_schema = equivalence_base_schema.duplicate()
    builder = MergeSchemaPlanBuilder(
        current_schemas=MergeRegistrySchemaReader(
            schema_source=FixedMergeSchemaSource(
                {
                    DEFAULT_BRANCH_NAME: equivalence_base_schema,
                    BRANCH_NAME: schema_after(schema=equivalence_base_schema, schema_changes=schema_changes),
                }
            )
        ),
        schema_reader=RecordingStoredSchemaReader(schema=equivalence_base_schema),
        schema_changes_reader=FixedSchemaChangesReader(
            SchemaChangesOfBothBranches(
                branch=AppliedSchemaChanges(
                    schema_changes=tuple(schema_changes),
                    highest_version=BRANCH_FIRST_VERSION,
                    highest_version_at_or_before=BRANCH_FIRST_VERSION,
                ),
                default_branch=NO_SCHEMA_CHANGE,
                ancestor_schema=ancestor_schema,
            )
        ),
        selection_reader=RecordingSelectionReader(),
        planner=build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE),
    )

    plan = await builder.build(
        branch=Branch(name=BRANCH_NAME, branched_from=BRANCHED_FROM),
        default_branch=Branch(name=DEFAULT_BRANCH_NAME),
        at=AT,
    )

    assert plan.ancestor_schema is ancestor_schema
    assert [step.schema_change.version for step in plan.plan.branch_on_default] == [BRANCH_FIRST_VERSION]


async def test_plan_without_a_schema_change_reads_no_stored_schema(equivalence_base_schema: SchemaBranch) -> None:
    schema_reader = RecordingStoredSchemaReader(schema=equivalence_base_schema)
    builder = _build_plan_builder(
        base_schema=equivalence_base_schema,
        branch_changes=NO_SCHEMA_CHANGE,
        schema_reader=schema_reader,
        selection_reader=RecordingSelectionReader(),
    )

    plan = await builder.build(
        branch=Branch(name=BRANCH_NAME, branched_from=BRANCHED_FROM),
        default_branch=Branch(name=DEFAULT_BRANCH_NAME),
        at=AT,
    )

    assert schema_reader.reads == []
    assert plan.ancestor_schema is None
