from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.schema_change.kind_node_change_repository import KindNodeChanges
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineageBuilder
from infrahub.core.schema_change.replay.renamed_kind_node_detector import (
    RenamedKindNodeChangeDetector,
    RenamedKindNodeRefusal,
)
from infrahub.core.timestamp import Timestamp
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    FakeRenamedKindNodeChangeReader,
    KindNodeChangeRequest,
    plan_schema_changes,
    rename_element,
    rename_kind,
    side_schema_changes,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import SchemaReplayPlan

BRANCH_NAME = "branch-1"
BRANCHED_FROM = "2026-12-08T09:00:00.000000Z"
TAG = "TestingTag"
DEVICE = "TestingDevice"
DEFAULT_BRANCH_FIRST_VERSION = 1
BRANCH_FIRST_VERSION = 101
ATLANTA_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
ELEVEN_NODE_IDS = [f"18a2cd60-{number:04d}-4a6b-9c3d-2e4f6a8b0c1d" for number in range(1, 12)]

RENAME_TAG_TO_LABEL = rename_kind(kind=TAG, namespace="Testing", name="Label")
RENAME_MANUFACTURER_TO_VENDOR = rename_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="vendor")


def build_plan(
    *,
    base_schema: SchemaBranch,
    default_branch_changes: Sequence[Sequence[SchemaOperation]] = (),
    branch_changes: Sequence[Sequence[SchemaOperation]] = (),
) -> SchemaReplayPlan:
    plan = plan_schema_changes(
        base_schema=base_schema,
        default_branch_changes=side_schema_changes(default_branch_changes, first_version=DEFAULT_BRANCH_FIRST_VERSION),
        branch_changes=side_schema_changes(branch_changes, first_version=BRANCH_FIRST_VERSION),
    )
    assert plan.refusals == []
    return plan


async def detect(plan: SchemaReplayPlan, reader: FakeRenamedKindNodeChangeReader) -> list[RenamedKindNodeRefusal]:
    detector = RenamedKindNodeChangeDetector(node_change_reader=reader, lineage_builder=SchemaNameLineageBuilder())
    return await detector.detect(plan=plan, branch=Branch(name=BRANCH_NAME, branched_from=BRANCHED_FROM))


def request(changed_on: str) -> KindNodeChangeRequest:
    return KindNodeChangeRequest(
        changed_on=changed_on, kinds=(TAG,), branched_from=Timestamp(BRANCHED_FROM), max_listed=10
    )


async def test_attribute_that_the_branch_added_to_a_node_of_a_kind_that_the_default_branch_renamed_is_refused(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_plan(base_schema=equivalence_base_schema, default_branch_changes=[[RENAME_TAG_TO_LABEL]])
    reader = FakeRenamedKindNodeChangeReader(
        branch_changes=[KindNodeChanges(kind=TAG, node_ids=(ATLANTA_ID,), total=1)]
    )

    refusals = await detect(plan, reader)

    assert refusals == [
        RenamedKindNodeRefusal(
            kind=TAG,
            new_name="TestingLabel",
            renamed_by=ConflictSide.DEFAULT_BRANCH,
            node_ids=(ATLANTA_ID,),
            nodes_total=1,
            message=(
                "The default branch renamed the kind 'TestingTag' to 'TestingLabel', and the branch added an attribute "
                "to 1 node of that kind (18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d). Make the branch's changes again on a "
                "new branch created after the rename."
            ),
        )
    ]
    assert reader.requests == [request(BRANCH_NAME)]


async def test_nodes_that_the_default_branch_changed_of_a_kind_that_the_branch_renamed_are_refused_with_the_first_ten(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_plan(base_schema=equivalence_base_schema, branch_changes=[[RENAME_TAG_TO_LABEL]])
    reader = FakeRenamedKindNodeChangeReader(
        default_branch_changes=[KindNodeChanges(kind=TAG, node_ids=tuple(ELEVEN_NODE_IDS[:10]), total=11)]
    )

    refusals = await detect(plan, reader)

    assert [refusal.message for refusal in refusals] == [
        "The branch renamed the kind 'TestingTag' to 'TestingLabel', and the default branch deleted, added an attribute "
        "to, removed an attribute from or changed the peers of 11 nodes of that kind (the first 10: "
        "18a2cd60-0001-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0002-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0003-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0004-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0005-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0006-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0007-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0008-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0009-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0010-4a6b-9c3d-2e4f6a8b0c1d). Make the branch's changes "
        "again on a new branch without the rename."
    ]
    assert refusals[0].renamed_by == ConflictSide.BRANCH
    assert refusals[0].nodes_total == 11
    assert reader.requests == [request("default")]


async def test_renamed_kind_whose_nodes_the_other_side_did_not_change_is_not_refused(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_plan(base_schema=equivalence_base_schema, branch_changes=[[RENAME_TAG_TO_LABEL]])
    reader = FakeRenamedKindNodeChangeReader(
        branch_changes=[KindNodeChanges(kind=TAG, node_ids=(ATLANTA_ID,), total=1)]
    )

    refusals = await detect(plan, reader)

    assert refusals == []
    assert reader.requests == [request("default")]


async def test_nodes_are_not_read_when_no_side_renamed_a_kind(equivalence_base_schema: SchemaBranch) -> None:
    plan = build_plan(base_schema=equivalence_base_schema, default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]])
    reader = FakeRenamedKindNodeChangeReader(
        default_branch_changes=[KindNodeChanges(kind=DEVICE, node_ids=(ATLANTA_ID,), total=1)]
    )

    refusals = await detect(plan, reader)

    assert refusals == []
    assert reader.requests == []
