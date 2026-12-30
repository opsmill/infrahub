from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import DiffAction
from infrahub.core.diff.model.path import BranchTrackingId, EnrichedDiffConflict, NodeDiffFieldSummary
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineageBuilder
from infrahub.core.schema_change.replay.renamed_field_detector import (
    RenamedFieldChangeDetector,
    RenamedFieldRefusal,
)
from tests.unit.core.schema_change.helpers import with_physical_interface_attributes
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    RELATIONSHIPS,
    DiffRequest,
    FakeBranchDiffReader,
    add_element,
    attribute_key,
    plan_two_sides,
    relationship_key,
    rename_element,
    rename_kind,
    set_element_property,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import SchemaReplayPlan

BRANCH_NAME = "branch-1"
DEVICE = "TestingDevice"
INTERFACE = "TestingInterface"
PHYSICAL_INTERFACE = "TestingPhysicalInterface"
VIRTUAL_INTERFACE = "TestingVirtualInterface"
SFP = "TestingSfp"
ATLANTA_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
BOSTON_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
ELEVEN_NODE_IDS = [f"18a2cd60-{number:04d}-4a6b-9c3d-2e4f6a8b0c1d" for number in range(1, 12)]

RENAME_MANUFACTURER_TO_VENDOR = rename_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="vendor")
LABEL_HEIGHT = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="height", property_name="label", value="Rack units"
)
BRANCH_REQUEST = DiffRequest(diff_branch_name=BRANCH_NAME, tracking_id=BranchTrackingId(name=BRANCH_NAME))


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


@pytest.fixture(scope="module")
def default_branch_rename_plan(equivalence_base_schema: SchemaBranch) -> SchemaReplayPlan:
    """The plan of a default branch that renames the manufacturer, built once for the module, so no test may change it."""
    return build_plan(base_schema=equivalence_base_schema, default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]])


@pytest.fixture(scope="module")
def branch_rename_plan(equivalence_base_schema: SchemaBranch) -> SchemaReplayPlan:
    """The plan of a branch that renames the manufacturer, built once for the module, so no test may change it."""
    return build_plan(base_schema=equivalence_base_schema, branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]])


async def detect(plan: SchemaReplayPlan, diff_reader: FakeBranchDiffReader) -> list[RenamedFieldRefusal]:
    detector = RenamedFieldChangeDetector(diff_reader=diff_reader, lineage_builder=SchemaNameLineageBuilder())
    return await detector.detect(plan=plan, branch=Branch(name=BRANCH_NAME))


def changed_attribute(kind: str, name: str, node_ids: Sequence[str]) -> NodeDiffFieldSummary:
    return NodeDiffFieldSummary(kind=kind, attribute_node_uuids={name: set(node_ids)})


def value_conflict(node_id: str, field_name: str) -> tuple[str, EnrichedDiffConflict]:
    """Return a conflict on a value that the default branch updated and the branch removed, with its path in the diff."""
    return (
        f"data/{node_id}/{field_name}/value",
        EnrichedDiffConflict(
            uuid=f"conflict-{node_id}-{field_name}",
            base_branch_action=DiffAction.UPDATED,
            base_branch_value="Juniper",
            diff_branch_action=DiffAction.REMOVED,
            diff_branch_value=None,
        ),
    )


async def test_value_that_the_branch_changed_on_a_field_that_the_default_branch_renamed_is_refused(
    default_branch_rename_plan: SchemaReplayPlan,
) -> None:
    plan = default_branch_rename_plan
    diff_reader = FakeBranchDiffReader(
        field_summaries=[
            NodeDiffFieldSummary(
                kind=DEVICE, attribute_node_uuids={"manufacturer": {BOSTON_ID, ATLANTA_ID}, "height": {ATLANTA_ID}}
            )
        ]
    )

    refusals = await detect(plan, diff_reader)

    assert refusals == [
        RenamedFieldRefusal(
            field=attribute_key(DEVICE, "manufacturer"),
            new_name="vendor",
            renamed_by=ConflictSide.DEFAULT_BRANCH,
            schema_change=plan.default_on_branch[0].schema_change,
            node_ids=(ATLANTA_ID, BOSTON_ID),
            nodes_total=2,
        )
    ]
    assert refusals[0].message == (
        "The default branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the branch "
        "changed its value on 2 nodes (18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d). Rebase the branch, then set the value again under the name "
        "'vendor'."
    )
    assert diff_reader.field_summary_requests == [BRANCH_REQUEST]
    assert diff_reader.created_node_requests == [BRANCH_REQUEST]
    assert diff_reader.conflict_requests == []


async def test_node_that_the_branch_created_is_not_refused_for_a_field_that_the_default_branch_renamed(
    default_branch_rename_plan: SchemaReplayPlan,
) -> None:
    plan = default_branch_rename_plan
    diff_reader = FakeBranchDiffReader(
        field_summaries=[changed_attribute(DEVICE, "manufacturer", [ATLANTA_ID])], created_node_uuids=[ATLANTA_ID]
    )

    refusals = await detect(plan, diff_reader)

    assert refusals == []
    assert diff_reader.created_node_requests == [BRANCH_REQUEST]


async def test_only_the_nodes_that_the_branch_changed_are_asked_about_as_created_nodes(
    default_branch_rename_plan: SchemaReplayPlan,
) -> None:
    plan = default_branch_rename_plan
    diff_reader = FakeBranchDiffReader(
        field_summaries=[changed_attribute(DEVICE, "manufacturer", [BOSTON_ID, ATLANTA_ID])],
        created_node_uuids=[ATLANTA_ID, "18a2cd60-ffff-4a6b-9c3d-2e4f6a8b0c1d"],
    )

    await detect(plan, diff_reader)

    assert diff_reader.created_node_candidates == [[ATLANTA_ID, BOSTON_ID]]


async def test_refusal_lists_the_node_whose_value_the_branch_changed_and_not_the_node_that_the_branch_created(
    default_branch_rename_plan: SchemaReplayPlan,
) -> None:
    plan = default_branch_rename_plan
    diff_reader = FakeBranchDiffReader(
        field_summaries=[changed_attribute(DEVICE, "manufacturer", [ATLANTA_ID, BOSTON_ID])],
        created_node_uuids=[ATLANTA_ID],
    )

    (refusal,) = await detect(plan, diff_reader)

    assert refusal.node_ids == (BOSTON_ID,)
    assert refusal.nodes_total == 1
    assert refusal.message == (
        "The default branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the branch "
        "changed its value on 1 node (18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d). Rebase the branch, then set the value "
        "again under the name 'vendor'."
    )


async def test_created_nodes_are_not_read_when_the_branch_changed_no_field_that_the_default_branch_renamed(
    default_branch_rename_plan: SchemaReplayPlan,
) -> None:
    plan = default_branch_rename_plan
    diff_reader = FakeBranchDiffReader(
        field_summaries=[changed_attribute(DEVICE, "height", [ATLANTA_ID])], created_node_uuids=[ATLANTA_ID]
    )

    refusals = await detect(plan, diff_reader)

    assert refusals == []
    assert diff_reader.field_summary_requests == [BRANCH_REQUEST]
    assert diff_reader.created_node_requests == []


async def test_value_that_the_default_branch_changed_on_a_field_that_the_branch_renamed_is_refused(
    branch_rename_plan: SchemaReplayPlan,
) -> None:
    plan = branch_rename_plan
    diff_reader = FakeBranchDiffReader(
        conflicts=[value_conflict(ATLANTA_ID, "manufacturer")],
        field_summaries=[
            NodeDiffFieldSummary(
                kind=DEVICE,
                attribute_node_uuids={"manufacturer": {ATLANTA_ID, BOSTON_ID}, "vendor": {ATLANTA_ID, BOSTON_ID}},
            )
        ],
    )

    refusals = await detect(plan, diff_reader)

    assert [refusal.count_message for refusal in refusals] == [
        "The branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the default branch "
        "changed its value on 1 node. Set the value of 'manufacturer' on the default branch back to its value "
        "when the branch was created, then set it under the name 'vendor' on the branch."
    ]
    assert refusals == [
        RenamedFieldRefusal(
            field=attribute_key(DEVICE, "manufacturer"),
            new_name="vendor",
            renamed_by=ConflictSide.BRANCH,
            schema_change=plan.branch_on_default[0].schema_change,
            node_ids=(ATLANTA_ID,),
            nodes_total=1,
        )
    ]
    assert refusals[0].message == (
        "The branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the default branch "
        "changed its value on 1 node (18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d). Set the value of 'manufacturer' "
        "on the default branch back to its value when the branch was created, then set it under the name "
        "'vendor' on the branch."
    )
    assert diff_reader.field_summary_requests == [BRANCH_REQUEST]
    assert diff_reader.conflict_requests == [BRANCH_REQUEST]


async def test_refusal_of_a_field_changed_on_eleven_nodes_lists_ten_nodes_and_the_total(
    default_branch_rename_plan: SchemaReplayPlan,
) -> None:
    plan = default_branch_rename_plan
    diff_reader = FakeBranchDiffReader(field_summaries=[changed_attribute(DEVICE, "manufacturer", ELEVEN_NODE_IDS)])

    (refusal,) = await detect(plan, diff_reader)

    assert refusal.nodes_total == 11
    assert refusal.count_message == (
        "The default branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the branch "
        "changed its value on 11 nodes. Rebase the branch, then set the value again under the name 'vendor'."
    )
    assert refusal.node_ids == (
        "18a2cd60-0001-4a6b-9c3d-2e4f6a8b0c1d",
        "18a2cd60-0002-4a6b-9c3d-2e4f6a8b0c1d",
        "18a2cd60-0003-4a6b-9c3d-2e4f6a8b0c1d",
        "18a2cd60-0004-4a6b-9c3d-2e4f6a8b0c1d",
        "18a2cd60-0005-4a6b-9c3d-2e4f6a8b0c1d",
        "18a2cd60-0006-4a6b-9c3d-2e4f6a8b0c1d",
        "18a2cd60-0007-4a6b-9c3d-2e4f6a8b0c1d",
        "18a2cd60-0008-4a6b-9c3d-2e4f6a8b0c1d",
        "18a2cd60-0009-4a6b-9c3d-2e4f6a8b0c1d",
        "18a2cd60-0010-4a6b-9c3d-2e4f6a8b0c1d",
    )
    assert refusal.message == (
        "The default branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the branch "
        "changed its value on 11 nodes (the first 10: 18a2cd60-0001-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0002-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0003-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0004-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0005-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0006-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0007-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0008-4a6b-9c3d-2e4f6a8b0c1d, 18a2cd60-0009-4a6b-9c3d-2e4f6a8b0c1d, "
        "18a2cd60-0010-4a6b-9c3d-2e4f6a8b0c1d). Rebase the branch, then set the value again under the name 'vendor'."
    )


async def test_changed_field_is_detected_before_a_refused_step(equivalence_base_schema: SchemaBranch) -> None:
    rename_part_number = rename_element(kind=DEVICE, section=ATTRIBUTES, name="part_number", new_name="sku")
    plan = plan_two_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR], [rename_part_number]],
        branch_changes=[[rename_part_number]],
    )
    assert plan.refusals == [plan.default_on_branch[1], plan.branch_on_default[0]]
    assert plan.final_schema is None
    reader = FakeBranchDiffReader(field_summaries=[changed_attribute(DEVICE, "manufacturer", [ATLANTA_ID])])

    (refusal,) = await detect(plan=plan, diff_reader=reader)

    assert refusal.node_ids == (ATLANTA_ID,)
    assert refusal.count_message == (
        "The default branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the branch "
        "changed its value on 1 node. Rebase the branch, then set the value again under the name 'vendor'."
    )


async def test_change_on_a_field_that_no_side_renamed_is_not_refused(equivalence_base_schema: SchemaBranch) -> None:
    plan = build_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[rename_element(kind=DEVICE, section=ATTRIBUTES, name="part_number", new_name="sku")]],
    )
    diff_reader = FakeBranchDiffReader(
        conflicts=[value_conflict(ATLANTA_ID, "weight")],
        field_summaries=[
            NodeDiffFieldSummary(kind=DEVICE, attribute_node_uuids={"height": {ATLANTA_ID}, "weight": {ATLANTA_ID}})
        ],
    )

    refusals = await detect(plan, diff_reader)

    assert refusals == []
    assert diff_reader.field_summary_requests == [BRANCH_REQUEST]
    assert diff_reader.conflict_requests == [BRANCH_REQUEST]


async def test_plan_without_a_rename_reads_nothing_from_the_diff(equivalence_base_schema: SchemaBranch) -> None:
    plan = build_plan(
        base_schema=equivalence_base_schema, default_branch_changes=[[LABEL_HEIGHT]], branch_changes=[[LABEL_HEIGHT]]
    )
    diff_reader = FakeBranchDiffReader(
        conflicts=[value_conflict(ATLANTA_ID, "height")],
        field_summaries=[changed_attribute(DEVICE, "height", [ATLANTA_ID])],
    )

    refusals = await detect(plan, diff_reader)

    assert refusals == []
    assert diff_reader.field_summary_requests == []
    assert diff_reader.conflict_requests == []


async def test_change_on_a_field_of_another_kind_with_the_name_of_a_renamed_field_is_not_refused(
    equivalence_base_schema: SchemaBranch,
) -> None:
    rename_port_type = rename_element(
        kind=PHYSICAL_INTERFACE, section=ATTRIBUTES, name="phys_type", new_name="port_type"
    )
    plan = build_plan(base_schema=equivalence_base_schema, default_branch_changes=[[rename_port_type]])
    diff_reader = FakeBranchDiffReader(field_summaries=[changed_attribute(SFP, "phys_type", [ATLANTA_ID])])

    assert await detect(plan, diff_reader) == []


async def test_conflict_on_a_node_whose_renamed_field_the_branch_did_not_change_is_not_refused(
    branch_rename_plan: SchemaReplayPlan,
) -> None:
    plan = branch_rename_plan
    diff_reader = FakeBranchDiffReader(
        conflicts=[
            value_conflict(BOSTON_ID, "manufacturer"),
            (f"data/{ATLANTA_ID}", value_conflict(ATLANTA_ID, "manufacturer")[1]),
        ],
        field_summaries=[changed_attribute(DEVICE, "manufacturer", [ATLANTA_ID])],
    )

    assert await detect(plan, diff_reader) == []


async def test_field_that_the_default_branch_renamed_twice_is_refused_with_its_last_name_and_schema_change(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[
            [rename_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="maker")],
            [LABEL_HEIGHT],
            [rename_element(kind=DEVICE, section=ATTRIBUTES, name="maker", new_name="vendor")],
            [LABEL_HEIGHT.model_copy(update={"value": "Units"})],
        ],
    )
    diff_reader = FakeBranchDiffReader(field_summaries=[changed_attribute(DEVICE, "manufacturer", [ATLANTA_ID])])

    (refusal,) = await detect(plan, diff_reader)

    assert refusal.field == attribute_key(DEVICE, "manufacturer")
    assert refusal.new_name == "vendor"
    assert refusal.schema_change is plan.default_on_branch[2].schema_change
    assert refusal.message == (
        "The default branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the branch "
        "changed its value on 1 node (18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d). Rebase the branch, then set the value "
        "again under the name 'vendor'."
    )


async def test_relationship_that_the_default_branch_renamed_and_the_branch_changed_is_refused(
    equivalence_base_schema: SchemaBranch,
) -> None:
    rename_spare_sfps = rename_element(kind=DEVICE, section=RELATIONSHIPS, name="spare_sfps", new_name="spares")
    plan = build_plan(base_schema=equivalence_base_schema, default_branch_changes=[[rename_spare_sfps]])
    diff_reader = FakeBranchDiffReader(
        field_summaries=[
            NodeDiffFieldSummary(
                kind=DEVICE,
                attribute_node_uuids={"spare_sfps": {BOSTON_ID}},
                relationship_node_uuids={"spare_sfps": {ATLANTA_ID}},
            )
        ]
    )

    (refusal,) = await detect(plan, diff_reader)

    assert refusal.field == relationship_key(DEVICE, "spare_sfps")
    assert refusal.node_ids == (ATLANTA_ID,)
    assert refusal.message == (
        "The default branch renamed the relationship 'spare_sfps' of 'TestingDevice' to 'spares', and the branch "
        "changed its value on 1 node (18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d). Rebase the branch, then set the value "
        "again under the name 'spares'."
    )


async def test_field_renamed_on_a_generic_is_refused_for_a_node_of_a_kind_that_inherits_it(
    equivalence_base_schema: SchemaBranch,
) -> None:
    rename_enabled = rename_element(kind=INTERFACE, section=ATTRIBUTES, name="enabled", new_name="is_enabled")
    plan = build_plan(base_schema=equivalence_base_schema, default_branch_changes=[[rename_enabled]])
    diff_reader = FakeBranchDiffReader(field_summaries=[changed_attribute(PHYSICAL_INTERFACE, "enabled", [ATLANTA_ID])])

    (refusal,) = await detect(plan, diff_reader)

    assert refusal.field == attribute_key(INTERFACE, "enabled")
    assert refusal.node_ids == (ATLANTA_ID,)


@pytest.mark.parametrize(
    "default_branch_changes", [[], [[LABEL_HEIGHT]]], ids=["default_branch_unchanged", "default_branch_changed"]
)
async def test_field_that_the_branch_renamed_on_a_generic_is_refused_for_a_node_of_a_kind_that_inherits_it(
    default_branch_changes: list[list[SchemaOperation]], equivalence_base_schema: SchemaBranch
) -> None:
    rename_enabled = rename_element(kind=INTERFACE, section=ATTRIBUTES, name="enabled", new_name="is_enabled")
    plan = build_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=default_branch_changes,
        branch_changes=[[rename_enabled]],
    )
    diff_reader = FakeBranchDiffReader(
        conflicts=[value_conflict(ATLANTA_ID, "enabled")],
        field_summaries=[changed_attribute(PHYSICAL_INTERFACE, "enabled", [ATLANTA_ID, BOSTON_ID])],
    )

    (refusal,) = await detect(plan, diff_reader)

    assert refusal.field == attribute_key(INTERFACE, "enabled")
    assert refusal.renamed_by == ConflictSide.BRANCH
    assert refusal.node_ids == (ATLANTA_ID,)


@pytest.fixture(scope="module")
def own_enabled_base_schema(equivalence_base_schema: SchemaBranch) -> SchemaBranch:
    """The base schema in which the physical interface defines its own `enabled`, built once for the module, so no test may change it."""
    return with_physical_interface_attributes(equivalence_base_schema, ["enabled"])


PORT = "TestingPort"
RENAME_ENABLED = [rename_element(kind=INTERFACE, section=ATTRIBUTES, name="enabled", new_name="is_enabled")]
RENAME_PHYSICAL_INTERFACE_TO_PORT = [
    rename_kind(kind=PHYSICAL_INTERFACE, namespace="Testing", name="Port"),
    set_element_property(kind=SFP, section=RELATIONSHIPS, name="interface", property_name="peer", value=PORT),
]


def _add_own_enabled(kind: str) -> list[SchemaOperation]:
    return [
        add_element(kind=kind, section=ATTRIBUTES, definition={"name": "enabled", "kind": "Boolean", "optional": True})
    ]


@dataclass(frozen=True)
class OwnAttributeSequence:
    """The schema changes of the side that renames `enabled` on the generic, in order."""

    name: str
    has_own_attribute_before_the_rename: bool
    """Whether the physical interface defines its own `enabled` in the schema that both sides start from."""

    schema_changes: list[list[SchemaOperation]]


OWN_ATTRIBUTE_SEQUENCES: list[OwnAttributeSequence] = [
    OwnAttributeSequence(
        name="kind_inherits_the_attribute",
        has_own_attribute_before_the_rename=False,
        schema_changes=[RENAME_ENABLED],
    ),
    OwnAttributeSequence(
        name="kind_inherits_the_attribute_and_is_renamed_before",
        has_own_attribute_before_the_rename=False,
        schema_changes=[RENAME_PHYSICAL_INTERFACE_TO_PORT, RENAME_ENABLED],
    ),
    OwnAttributeSequence(
        name="kind_inherits_the_attribute_and_is_renamed_after",
        has_own_attribute_before_the_rename=False,
        schema_changes=[RENAME_ENABLED, RENAME_PHYSICAL_INTERFACE_TO_PORT],
    ),
    OwnAttributeSequence(
        name="kind_defines_the_attribute",
        has_own_attribute_before_the_rename=True,
        schema_changes=[RENAME_ENABLED],
    ),
    OwnAttributeSequence(
        name="kind_defines_the_attribute_and_is_renamed_before",
        has_own_attribute_before_the_rename=True,
        schema_changes=[RENAME_PHYSICAL_INTERFACE_TO_PORT, RENAME_ENABLED],
    ),
    OwnAttributeSequence(
        name="kind_defines_the_attribute_and_is_renamed_after",
        has_own_attribute_before_the_rename=True,
        schema_changes=[RENAME_ENABLED, RENAME_PHYSICAL_INTERFACE_TO_PORT],
    ),
    OwnAttributeSequence(
        name="kind_defines_the_attribute_after_the_rename",
        has_own_attribute_before_the_rename=False,
        schema_changes=[RENAME_ENABLED, _add_own_enabled(PHYSICAL_INTERFACE)],
    ),
    OwnAttributeSequence(
        name="kind_is_renamed_then_defines_the_attribute_after_the_rename",
        has_own_attribute_before_the_rename=False,
        schema_changes=[RENAME_PHYSICAL_INTERFACE_TO_PORT, RENAME_ENABLED, _add_own_enabled(PORT)],
    ),
    OwnAttributeSequence(
        name="kind_is_renamed_after_the_rename_then_defines_the_attribute",
        has_own_attribute_before_the_rename=False,
        schema_changes=[RENAME_ENABLED, RENAME_PHYSICAL_INTERFACE_TO_PORT, _add_own_enabled(PORT)],
    ),
    OwnAttributeSequence(
        name="kind_defines_the_attribute_after_the_rename_then_is_renamed",
        has_own_attribute_before_the_rename=False,
        schema_changes=[RENAME_ENABLED, _add_own_enabled(PHYSICAL_INTERFACE), RENAME_PHYSICAL_INTERFACE_TO_PORT],
    ),
]


@dataclass(frozen=True)
class OwnAttributeCase:
    """One side renames `enabled` on the generic, and the other side changes its value on a physical and a virtual interface.

    The rename changes the nodes of the physical interface unless the kind defined its own `enabled` before the
    rename, so only then is its node not refused.
    """

    name: str
    renamed_by: ConflictSide
    sequence: OwnAttributeSequence

    @property
    def physical_interface_kind_on_branch(self) -> str:
        is_renamed_on_branch = (
            self.renamed_by == ConflictSide.BRANCH and RENAME_PHYSICAL_INTERFACE_TO_PORT in self.sequence.schema_changes
        )
        return PORT if is_renamed_on_branch else PHYSICAL_INTERFACE

    @property
    def expected_node_ids(self) -> tuple[str, ...]:
        return (BOSTON_ID,) if self.sequence.has_own_attribute_before_the_rename else (ATLANTA_ID, BOSTON_ID)


OWN_ATTRIBUTE_CASES: list[OwnAttributeCase] = [
    OwnAttributeCase(name=f"{renamed_by.value}_renames_and_{sequence.name}", renamed_by=renamed_by, sequence=sequence)
    for renamed_by in (ConflictSide.DEFAULT_BRANCH, ConflictSide.BRANCH)
    for sequence in OWN_ATTRIBUTE_SEQUENCES
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in OWN_ATTRIBUTE_CASES])
async def test_field_renamed_on_a_generic_is_refused_for_the_nodes_of_the_kinds_that_the_rename_changed(
    case: OwnAttributeCase, equivalence_base_schema: SchemaBranch, own_enabled_base_schema: SchemaBranch
) -> None:
    schema_changes = case.sequence.schema_changes
    plan = build_plan(
        base_schema=(
            own_enabled_base_schema if case.sequence.has_own_attribute_before_the_rename else equivalence_base_schema
        ),
        default_branch_changes=schema_changes if case.renamed_by == ConflictSide.DEFAULT_BRANCH else [],
        branch_changes=schema_changes if case.renamed_by == ConflictSide.BRANCH else [],
    )
    diff_reader = FakeBranchDiffReader(
        conflicts=[value_conflict(ATLANTA_ID, "enabled"), value_conflict(BOSTON_ID, "enabled")],
        field_summaries=[
            changed_attribute(case.physical_interface_kind_on_branch, "enabled", [ATLANTA_ID]),
            changed_attribute(VIRTUAL_INTERFACE, "enabled", [BOSTON_ID]),
        ],
    )

    refusals = await detect(plan, diff_reader)

    assert [(refusal.field, refusal.renamed_by, refusal.node_ids) for refusal in refusals] == [
        (attribute_key(INTERFACE, "enabled"), case.renamed_by, case.expected_node_ids)
    ]
