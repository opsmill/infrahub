from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.merge.schema_plan_builder import MergeSchemaPlanBuilder
from infrahub.core.schema_change.factory import build_schema_replay_planner
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutionReader
from infrahub.core.schema_change.repository import AppliedSchemaChanges
from tests.unit.core.merge.helpers import BRANCHED_FROM, FixedMergeSchemaSource, FixedStoredSchemaChangeReader
from tests.unit.core.schema_change.helpers import RecordingStoredSchemaReader, StoredSchemaRead
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    BRANCH_FIRST_VERSION,
    FakeBranchDiffReader,
    add_element,
    schema_after,
    side_schema_changes,
)

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "branch-1"
DEVICE = "TestingDevice"
NO_SCHEMA_CHANGE = AppliedSchemaChanges(schema_changes=(), highest_version=None)


def _build_plan_builder(
    *, base_schema: SchemaBranch, branch_changes: AppliedSchemaChanges, schema_reader: RecordingStoredSchemaReader
) -> MergeSchemaPlanBuilder:
    return MergeSchemaPlanBuilder(
        schema_source=FixedMergeSchemaSource(
            {
                DEFAULT_BRANCH_NAME: base_schema,
                BRANCH_NAME: schema_after(schema=base_schema, schema_changes=branch_changes.schema_changes),
            }
        ),
        schema_reader=schema_reader,
        records=FixedStoredSchemaChangeReader({DEFAULT_BRANCH_NAME: NO_SCHEMA_CHANGE, BRANCH_NAME: branch_changes}),
        resolution_reader=SchemaConflictResolutionReader(diff_reader=FakeBranchDiffReader()),
        planner=build_schema_replay_planner(),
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
    builder = _build_plan_builder(
        base_schema=equivalence_base_schema,
        branch_changes=AppliedSchemaChanges(schema_changes=tuple(schema_changes), highest_version=BRANCH_FIRST_VERSION),
        schema_reader=schema_reader,
    )

    plan = await builder.build(
        source_branch=Branch(name=BRANCH_NAME, branched_from=BRANCHED_FROM),
        destination_branch=Branch(name=DEFAULT_BRANCH_NAME),
    )

    assert schema_reader.reads == [StoredSchemaRead(branch=DEFAULT_BRANCH_NAME, at=BRANCHED_FROM)]
    assert plan.ancestor_schema is equivalence_base_schema
    assert [step.schema_change.version for step in plan.plan.branch_on_default] == [BRANCH_FIRST_VERSION]


async def test_plan_without_a_schema_change_reads_no_stored_schema(equivalence_base_schema: SchemaBranch) -> None:
    schema_reader = RecordingStoredSchemaReader(schema=equivalence_base_schema)
    builder = _build_plan_builder(
        base_schema=equivalence_base_schema, branch_changes=NO_SCHEMA_CHANGE, schema_reader=schema_reader
    )

    plan = await builder.build(
        source_branch=Branch(name=BRANCH_NAME, branched_from=BRANCHED_FROM),
        destination_branch=Branch(name=DEFAULT_BRANCH_NAME),
    )

    assert schema_reader.reads == []
    assert plan.ancestor_schema is None
