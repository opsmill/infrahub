from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.schema_change.factory import build_planned_kind_renames
from infrahub.core.schema_change.kind_node_change_repository import KindNodeChanges
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.renamed_kind_node_detector import (
    ADDED_ATTRIBUTE_CHANGES,
    EVERY_NODE_CHANGE,
    RenamedKindNodeChangeDetector,
    RenamedKindNodeRefusal,
)
from infrahub.core.timestamp import Timestamp
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    RELATIONSHIPS,
    FakeRenamedKindNodeChangeReader,
    KindNodeChangeRequest,
    plan_two_sides,
    rename_element,
    rename_kind,
    set_element_property,
    set_kind_property,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import SchemaReplayPlan
    from infrahub.core.schema_change.replay.renamed_kind_node_detector import UncarriedNodeChanges

BRANCH_NAME = "branch-1"
BRANCHED_FROM = "2026-12-08T09:00:00.000000Z"
TAG = "TestingTag"
DEVICE = "TestingDevice"
INTERFACE = "TestingInterface"
INTERFACE_HOLDER = "TestingInterfaceHolder"
CHASSIS = "TestingChassis"
ATLANTA_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
ELEVEN_NODE_IDS = [f"18a2cd60-{number:04d}-4a6b-9c3d-2e4f6a8b0c1d" for number in range(1, 12)]

RENAME_TAG_TO_LABEL = rename_kind(kind=TAG, namespace="Testing", name="Label")
RENAME_MANUFACTURER_TO_VENDOR = rename_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="vendor")
RENAME_INTERFACE_HOLDER_TO_CHASSIS = [
    rename_kind(kind=INTERFACE_HOLDER, namespace="Testing", name="Chassis"),
    set_kind_property(kind=DEVICE, property_name="inherit_from", value=[CHASSIS]),
    set_element_property(kind=INTERFACE, section=RELATIONSHIPS, name="device", property_name="peer", value=CHASSIS),
]


def build_plan(
    *,
    base_schema: SchemaBranch,
    default_branch_changes: Sequence[Sequence[SchemaOperation]] = (),
    branch_changes: Sequence[Sequence[SchemaOperation]] = (),
) -> SchemaReplayPlan:
    plan = plan_two_sides(
        base_schema=base_schema, default_branch_changes=default_branch_changes, branch_changes=branch_changes
    )
    assert plan.refusals == []
    return plan


async def detect(
    plan: SchemaReplayPlan,
    reader: FakeRenamedKindNodeChangeReader,
    ancestor_schema: SchemaBranch,
    branch_changes: UncarriedNodeChanges = ADDED_ATTRIBUTE_CHANGES,
) -> list[RenamedKindNodeRefusal]:
    detector = RenamedKindNodeChangeDetector(
        node_change_reader=reader,
        kind_renames=build_planned_kind_renames(),
        branch_changes=branch_changes,
    )
    return await detector.detect(
        plan=plan, ancestor_schema=ancestor_schema, branch=Branch(name=BRANCH_NAME, branched_from=BRANCHED_FROM)
    )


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

    refusals = await detect(plan, reader, equivalence_base_schema)

    assert refusals == [
        RenamedKindNodeRefusal(
            kind=TAG,
            new_name="TestingLabel",
            renamed_by=ConflictSide.DEFAULT_BRANCH,
            node_ids=(ATLANTA_ID,),
            nodes_total=1,
        )
    ]
    assert refusals[0].message == (
        "The default branch renamed the kind 'TestingTag' to 'TestingLabel', and the branch added an attribute "
        "to 1 node of that kind (18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d). Make the branch's changes again on a "
        "new branch created after the rename."
    )
    assert reader.requests == [request(BRANCH_NAME)]


async def test_nodes_that_the_branch_changed_are_refused_when_every_change_counts(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_plan(base_schema=equivalence_base_schema, default_branch_changes=[[RENAME_TAG_TO_LABEL]])
    reader = FakeRenamedKindNodeChangeReader(
        branch_changes=[KindNodeChanges(kind=TAG, node_ids=tuple(ELEVEN_NODE_IDS[:2]), total=2)]
    )

    refusals = await detect(plan, reader, equivalence_base_schema, branch_changes=EVERY_NODE_CHANGE)

    assert [refusal.message for refusal in refusals] == [
        "The default branch renamed the kind 'TestingTag' to 'TestingLabel', and the branch changed 2 nodes of that kind "
        "(18a2cd60-0001-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0002-4a6b-9c3d-2e4f6a8b0c1d): it deleted them, added or removed "
        "an attribute, changed their peers, owners or sources, or changed the nodes that have them as an owner or a "
        "source. Make the branch's changes again on a new branch created after the rename."
    ]
    assert reader.requests == [request(BRANCH_NAME)]
    assert reader.requested_edge_statuses == [EVERY_NODE_CHANGE.edge_statuses]


async def test_nodes_that_the_default_branch_changed_of_a_kind_that_the_branch_renamed_are_refused_with_the_first_ten(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_plan(base_schema=equivalence_base_schema, branch_changes=[[RENAME_TAG_TO_LABEL]])
    reader = FakeRenamedKindNodeChangeReader(
        default_branch_changes=[KindNodeChanges(kind=TAG, node_ids=tuple(ELEVEN_NODE_IDS[:10]), total=11)]
    )

    refusals = await detect(plan, reader, equivalence_base_schema)

    assert [refusal.message for refusal in refusals] == [
        "The branch renamed the kind 'TestingTag' to 'TestingLabel', and the default branch deleted, added an attribute "
        "to or changed the peers of 11 nodes of that kind (the first 10: "
        "18a2cd60-0001-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0002-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0003-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0004-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0005-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0006-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0007-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0008-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0009-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0010-4a6b-9c3d-2e4f6a8b0c1d). Make the branch's changes "
        "again on a new branch without the rename."
    ]
    assert refusals[0].renamed_by == ConflictSide.BRANCH
    assert refusals[0].nodes_total == 11
    assert refusals[0].count_message == (
        "The branch renamed the kind 'TestingTag' to 'TestingLabel', and the default branch deleted, added an "
        "attribute to or changed the peers of 11 nodes of that kind. Make the branch's changes again on a new "
        "branch without the rename."
    )
    assert reader.requests == [request("default")]


async def test_changed_node_of_a_kind_renamed_before_a_refused_step_is_detected(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = plan_two_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[RENAME_TAG_TO_LABEL], [RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
    )
    assert plan.refusals == [plan.default_on_branch[1], plan.branch_on_default[0]]
    assert plan.final_schema is None
    reader = FakeRenamedKindNodeChangeReader(
        branch_changes=[KindNodeChanges(kind=TAG, node_ids=(ATLANTA_ID,), total=1)]
    )

    (refusal,) = await detect(plan=plan, reader=reader, ancestor_schema=equivalence_base_schema)

    assert refusal.node_ids == (ATLANTA_ID,)
    assert refusal.count_message == (
        "The default branch renamed the kind 'TestingTag' to 'TestingLabel', and the branch added an attribute "
        "to 1 node of that kind. Make the branch's changes again on a new branch created after the rename."
    )


async def test_renamed_kind_whose_nodes_the_other_side_did_not_change_is_not_refused(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_plan(base_schema=equivalence_base_schema, branch_changes=[[RENAME_TAG_TO_LABEL]])
    reader = FakeRenamedKindNodeChangeReader(
        branch_changes=[KindNodeChanges(kind=TAG, node_ids=(ATLANTA_ID,), total=1)]
    )

    refusals = await detect(plan, reader, equivalence_base_schema)

    assert refusals == []
    assert reader.requests == [request("default")]


async def test_nodes_are_not_read_when_no_side_renamed_a_kind(equivalence_base_schema: SchemaBranch) -> None:
    plan = build_plan(base_schema=equivalence_base_schema, default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]])
    reader = FakeRenamedKindNodeChangeReader(
        default_branch_changes=[KindNodeChanges(kind=DEVICE, node_ids=(ATLANTA_ID,), total=1)]
    )

    refusals = await detect(plan, reader, equivalence_base_schema)

    assert refusals == []
    assert reader.requests == []


async def test_nodes_that_the_default_branch_changed_of_a_kind_inheriting_from_a_generic_that_the_branch_renamed_are_refused(
    equivalence_base_schema: SchemaBranch,
) -> None:
    """The migration of the generic's rename moves the nodes of every kind that inherits from it."""
    plan = build_plan(base_schema=equivalence_base_schema, branch_changes=[RENAME_INTERFACE_HOLDER_TO_CHASSIS])
    reader = FakeRenamedKindNodeChangeReader(
        default_branch_changes=[KindNodeChanges(kind=DEVICE, node_ids=(ATLANTA_ID,), total=1)]
    )

    refusals = await detect(plan, reader, equivalence_base_schema)

    assert [(refusal.kind, refusal.node_ids, refusal.message) for refusal in refusals] == [
        (
            INTERFACE_HOLDER,
            (ATLANTA_ID,),
            "The branch renamed the kind 'TestingInterfaceHolder' to 'TestingChassis', and the default branch deleted, "
            "added an attribute to or changed the peers of 1 node of that kind (18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d). "
            "Make the branch's changes again on a new branch without the rename.",
        )
    ]
    assert [request.kinds for request in reader.requests] == [
        (
            "ProfileTestingDevice",
            "ProfileTestingInterfaceHolder",
            "TemplateTestingDevice",
            "TemplateTestingInterfaceHolder",
            DEVICE,
            INTERFACE_HOLDER,
        )
    ]


async def test_profile_that_the_default_branch_changed_of_a_kind_inheriting_from_a_generic_that_the_branch_renamed_is_refused(
    equivalence_base_schema: SchemaBranch,
) -> None:
    """The migration of the generic's rename also moves the profiles and templates of the kinds that inherit from it."""
    plan = build_plan(base_schema=equivalence_base_schema, branch_changes=[RENAME_INTERFACE_HOLDER_TO_CHASSIS])
    reader = FakeRenamedKindNodeChangeReader(
        default_branch_changes=[KindNodeChanges(kind="ProfileTestingDevice", node_ids=(ATLANTA_ID,), total=1)]
    )

    refusals = await detect(plan, reader, equivalence_base_schema)

    assert [(refusal.kind, refusal.node_ids) for refusal in refusals] == [(INTERFACE_HOLDER, (ATLANTA_ID,))]
    assert [request.kinds for request in reader.requests] == [
        (
            "ProfileTestingDevice",
            "ProfileTestingInterfaceHolder",
            "TemplateTestingDevice",
            "TemplateTestingInterfaceHolder",
            DEVICE,
            INTERFACE_HOLDER,
        )
    ]
