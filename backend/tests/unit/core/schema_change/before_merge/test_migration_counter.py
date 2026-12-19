from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.schema_change.before_merge.models import (
    BeforeMergeNodeIds,
    BeforeMergeStepValidation,
    BeforeMergeValidation,
)
from infrahub.core.schema_change.enums import SchemaChangeMigrationCountUnknownReason, SchemaChangeStepStatus
from infrahub.core.schema_change.factory import build_before_merge_migration_counter
from tests.constants import TestKind
from tests.unit.core.merge.helpers import build_merge_plan, planned_steps
from tests.unit.core.schema_change.helpers import DEVICE_SPARE_SFPS_RELATIONSHIP
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    RELATIONSHIPS,
    add_element,
    remove_element,
    rename_element,
    rename_kind,
    set_element_property,
)
from tests.unit.core.schema_change.staging.helpers import RecordingMigrationCounter

from .helpers import build_reading

if TYPE_CHECKING:
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation

REMOVE_WEIGHT = remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="weight")
REMOVE_SPARES = remove_element(kind=TestKind.DEVICE, section=RELATIONSHIPS, name=DEVICE_SPARE_SFPS_RELATIONSHIP)
REQUIRE_PART_NUMBER = set_element_property(
    kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", property_name="optional", value=False
)
ADD_SERIAL = add_element(
    kind=TestKind.DEVICE, section=ATTRIBUTES, definition={"name": "serial", "kind": "Text", "optional": True}
)
REMOVE_SERIAL = remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="serial")
COUNT = (MigrationKindCount(kind=TestKind.DEVICE, node_count=3, deleted_count=0),)


def validation_for(plan: MergeSchemaPlan, *statuses: SchemaChangeStepStatus) -> BeforeMergeValidation:
    return BeforeMergeValidation(
        steps=tuple(
            BeforeMergeStepValidation(step=step, status=status, validations=(), target_version=None)
            for step, status in zip(planned_steps(plan), statuses, strict=True)
        ),
        constraint_result=None,
    )


async def test_counts_both_directions_in_the_merge_view_and_leaves_conflicted_steps_empty(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[
            [REQUIRE_PART_NUMBER, REMOVE_SPARES],
            [
                set_element_property(
                    kind=TestKind.DEVICE, section=ATTRIBUTES, name="weight", property_name="label", value="Mass"
                )
            ],
            [ADD_SERIAL],
        ],
    )
    reading = build_reading(plan=plan)
    node_ids = BeforeMergeNodeIds(
        default_on_branch=("branch-node",),
        branch_on_default=("main-node", "global-node"),
    )
    validation = validation_for(
        plan,
        SchemaChangeStepStatus.PASSES,
        SchemaChangeStepStatus.WOULD_FAIL,
        SchemaChangeStepStatus.CONFLICT,
        SchemaChangeStepStatus.NOT_CHECKED,
    )
    recorded = RecordingMigrationCounter(kind_counts={"attribute.optional.update": COUNT})
    counter = build_before_merge_migration_counter(migration_counter=recorded)

    counts = await counter.count(reading=reading, validation=validation, node_ids=node_ids)

    first, second, conflict, remaining = counts.by_step
    assert conflict == remaining == ()
    assert [entry.migration.migration_name for entry in first] == ["node.attribute.remove"]
    assert {entry.migration.migration_name: entry.kind_counts for entry in second} == {
        "attribute.optional.update": COUNT,
        "node.relationship.remove": (),
    }
    assert [
        (call.branch.name, call.branch.origin_branch, call.branch.is_isolated, call.at) for call in recorded.calls
    ] == [
        ("feature", "main", False, reading.facts.calculated_at),
        ("feature", "main", False, reading.facts.calculated_at),
    ]
    assert reading.source_branch.is_isolated
    assert {
        migration.migration_name: scope
        for call in recorded.calls
        for migration, scope in zip(call.migrations, call.scopes or (), strict=True)
    } == {
        "node.attribute.remove": frozenset({"branch-node"}),
        "attribute.optional.update": frozenset({"main-node", "global-node"}),
        "node.relationship.remove": None,
    }


@dataclass(frozen=True)
class DependencyCase:
    name: str
    first: SchemaOperation
    second: SchemaOperation
    expected_reason: SchemaChangeMigrationCountUnknownReason


CASES: list[DependencyCase] = [
    DependencyCase(
        name="renamed_kind",
        first=rename_kind(kind=TestKind.TAG, namespace="Testing", name="Label"),
        second=remove_element(kind="TestingLabel", section=ATTRIBUTES, name="description"),
        expected_reason=SchemaChangeMigrationCountUnknownReason.KIND_RENAMED,
    ),
    DependencyCase(
        name="attribute_removal_after_rename",
        first=rename_element(kind=TestKind.SFP, section=ATTRIBUTES, name="part_number", new_name="part_code"),
        second=remove_element(kind=TestKind.SFP, section=ATTRIBUTES, name="part_code"),
        expected_reason=SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_RENAMED,
    ),
    DependencyCase(
        name="second_kind_rename",
        first=rename_kind(kind=TestKind.TAG, namespace="Testing", name="Label"),
        second=rename_kind(kind="TestingLabel", namespace="Testing", name="Marker"),
        expected_reason=SchemaChangeMigrationCountUnknownReason.KIND_RENAMED,
    ),
    DependencyCase(
        name="second_attribute_rename",
        first=rename_element(kind=TestKind.SFP, section=ATTRIBUTES, name="part_number", new_name="part_code"),
        second=rename_element(kind=TestKind.SFP, section=ATTRIBUTES, name="part_code", new_name="model"),
        expected_reason=SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_RENAMED,
    ),
    DependencyCase(
        name="attribute_removal_after_addition",
        first=ADD_SERIAL,
        second=REMOVE_SERIAL,
        expected_reason=SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_ADDED_OR_REMOVED,
    ),
    DependencyCase(
        name="attribute_addition_after_removal",
        first=REMOVE_WEIGHT,
        second=add_element(
            kind=TestKind.DEVICE, section=ATTRIBUTES, definition={"name": "weight", "kind": "Text", "optional": True}
        ),
        expected_reason=SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_ADDED_OR_REMOVED,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CASES])
async def test_migration_that_reads_an_earlier_steps_write_has_a_reason_instead_of_a_count(
    case: DependencyCase, equivalence_base_schema: SchemaBranch
) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[case.first], [case.second]])
    recorded = RecordingMigrationCounter()
    counter = build_before_merge_migration_counter(migration_counter=recorded)

    counts = await counter.count(
        reading=build_reading(plan=plan),
        node_ids=BeforeMergeNodeIds(default_on_branch=(), branch_on_default=()),
        validation=validation_for(plan, SchemaChangeStepStatus.PASSES, SchemaChangeStepStatus.PASSES),
    )

    (first,), (second,) = counts.by_step
    assert first.kind_counts_unknown_reason is None
    assert (second.kind_counts, second.kind_counts_unknown_reason) == (None, case.expected_reason)
    assert [migration for call in recorded.calls for migration in call.migrations] == [first.migration]


async def test_a_rename_on_the_other_branch_does_not_prevent_a_count(equivalence_base_schema: SchemaBranch) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[rename_kind(kind=TestKind.TAG, namespace="Testing", name="Label")]],
        branch_changes=[[remove_element(kind=TestKind.TAG, section=ATTRIBUTES, name="description")]],
    )
    recorded = RecordingMigrationCounter()
    counter = build_before_merge_migration_counter(migration_counter=recorded)

    counts = await counter.count(
        reading=build_reading(plan=plan),
        node_ids=BeforeMergeNodeIds(default_on_branch=(), branch_on_default=()),
        validation=validation_for(plan, SchemaChangeStepStatus.PASSES, SchemaChangeStepStatus.PASSES),
    )

    (first,), (second,) = counts.by_step
    assert second.migration.path.schema_kind == "TestingLabel"
    assert first.kind_counts_unknown_reason is second.kind_counts_unknown_reason is None
    assert [call.scopes for call in recorded.calls] == [[frozenset()], [frozenset()]]
