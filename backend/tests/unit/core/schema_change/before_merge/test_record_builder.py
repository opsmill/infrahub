from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.merge.constraints import MergeConstraintValidationResult
from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.models import SchemaUpdateMigrationInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.before_merge.models import (
    BeforeMergeMigrationCounts,
    BeforeMergeResult,
    BeforeMergeStepValidation,
    BeforeMergeValidation,
)
from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecordBuilder
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES
from infrahub.core.schema_change.enums import (
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeMigrationCountUnknownReason,
    SchemaChangeMigrationStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.impact.impact_builder import PlannedMigration
from infrahub.core.schema_change.models import SchemaChangeImpact
from tests.constants import TestKind
from tests.unit.core.merge.helpers import (
    BRANCHED_FROM,
    SERIAL_UNIQUE_PATH,
    build_merge_plan,
    failed_outcome,
    planned_step,
)
from tests.unit.core.schema_change.before_merge.helpers import build_reading
from tests.unit.core.schema_change.helpers import derived, stated
from tests.unit.core.schema_change.replay.helpers import ATTRIBUTES, remove_element, set_element_property

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecords


WEIGHT = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=TestKind.DEVICE, field_name="weight")
PART_NUMBER = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind=TestKind.DEVICE, field_name="part_number", property_name="unique"
)
REMOVE_WEIGHT = remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="weight")
MAKE_UNIQUE = set_element_property(
    kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", property_name="unique", value=True
)
LIMIT = SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES
COUNT = MigrationKindCount(kind=TestKind.DEVICE, node_count=3, deleted_count=3)


class TestBeforeMergeRecords:
    @pytest.fixture(scope="class")
    def records(self, equivalence_base_schema: SchemaBranch) -> BeforeMergeRecords:
        plan = build_merge_plan(
            base_schema=equivalence_base_schema,
            default_branch_changes=[[REMOVE_WEIGHT]],
            branch_changes=[[MAKE_UNIQUE]],
        )
        reading = build_reading(plan=plan)
        reading = replace(
            reading,
            facts=replace(reading.facts, staged_schema_change_id="staged-change"),
            refusals=("The value changed on 1 node.", "A schema change is staged."),
            merge_refusals=("The value changed on node-1.", "A schema change is staged."),
        )
        outcome = failed_outcome(
            constraint_name="attribute.unique.update", path=PART_NUMBER, total=LIMIT + 1, causes=(stated(position=0),)
        )
        validation = BeforeMergeValidation(
            steps=(
                BeforeMergeStepValidation(
                    step=plan.plan.default_on_branch[0],
                    status=SchemaChangeStepStatus.PASSES,
                    validations=(),
                    target_version=None,
                ),
                BeforeMergeStepValidation(
                    step=plan.plan.branch_on_default[0],
                    status=SchemaChangeStepStatus.WOULD_FAIL,
                    validations=(outcome,),
                    target_version=2,
                ),
            ),
            constraint_result=MergeConstraintValidationResult(
                validations=(
                    failed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH, total=LIMIT + 2),
                ),
            ),
        )
        removal = PlannedMigration(
            migration=SchemaUpdateMigrationInfo(
                path=WEIGHT, migration_name="node.attribute.remove", causes=[stated(position=0)]
            ),
            kind_counts=(COUNT,),
        )
        change = PlannedMigration(
            migration=SchemaUpdateMigrationInfo(
                path=PART_NUMBER, migration_name="attribute.unique.update", causes=[derived(position=0)]
            ),
            kind_counts=None,
            kind_counts_unknown_reason=SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_RENAMED,
        )
        result = BeforeMergeResult(
            reading=reading, validation=validation, counts=BeforeMergeMigrationCounts(by_step=((removal,), (change,)))
        )
        return BeforeMergeRecordBuilder().build(result=result, user_id="requester")

    def test_impact_stores_facts_and_refusals_without_node_ids(self, records: BeforeMergeRecords) -> None:
        assert records.impact == SchemaChangeImpact(
            uuid=records.impact.uuid,
            impact_type=SchemaChangeImpactType.BEFORE_MERGE,
            branch="feature",
            status=SchemaChangeImpactStatus.DONE,
            calculated_at="2026-12-07T10:00:00.000000Z",
            calculated_by="requester",
            resolutions_hash="resolutions-hash",
            refusals=("The value changed on 1 node.", "A schema change is staged."),
            branched_from=BRANCHED_FROM,
            branch_version=101,
            default_branch_version=1,
            schema_hash="branch-hash",
            default_branch_schema_hash="default-hash",
            staged_schema_change_id="staged-change",
        )

    def test_step_positions_span_both_directions(self, records: BeforeMergeRecords) -> None:
        first, second = (item.step for item in records.steps)
        assert (first.position, first.direction, first.status, first.target_version) == (
            0,
            SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
            SchemaChangeStepStatus.PASSES,
            None,
        )
        assert (second.position, second.direction, second.status, second.target_version) == (
            1,
            SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
            SchemaChangeStepStatus.WOULD_FAIL,
            2,
        )
        assert (first.source_schema_change_id, first.summary) == ("schema-change-1", "schema_change_1")
        assert (second.source_schema_change_id, second.summary) == ("schema-change-101", "schema_change_101")

    def test_each_step_keeps_its_migrations_with_counts_or_the_reason_and_causes(
        self, records: BeforeMergeRecords
    ) -> None:
        first, second = records.steps
        (removal,) = first.migrations
        (change,) = second.migrations
        assert removal.causes == (stated(position=0),)
        assert change.causes == (derived(position=0),)
        assert (removal.migration.kind_counts, removal.migration.kind_counts_unknown_reason) == ((COUNT,), None)
        assert (change.migration.kind_counts, change.migration.kind_counts_unknown_reason) == (
            (),
            SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_RENAMED,
        )
        assert [
            (item.migration.position, item.migration.status, item.migration.field_name) for item in (removal, change)
        ] == [
            (0, SchemaChangeMigrationStatus.PLANNED, "weight"),
            (0, SchemaChangeMigrationStatus.PLANNED, "part_number"),
        ]

    def test_step_and_data_validations_keep_separate_totals_and_bounded_node_lists(
        self, records: BeforeMergeRecords
    ) -> None:
        first, second = records.steps
        assert first.validations == ()
        (caused,) = second.validations
        assert caused.causes == (stated(position=0),)
        step = caused.validation
        (data,) = records.data_validations
        assert (step.position, step.field_name, step.failing_nodes_total) == (0, "part_number", LIMIT + 1)
        assert (data.position, data.field_name, data.failing_nodes_total) == (0, "serial", LIMIT + 2)
        for validation in (step, data):
            assert validation.result is SchemaChangeValidationResult.FAILED
            assert validation.failing_node_ids == tuple(f"node-{index}" for index in range(LIMIT))
            assert validation.failing_node_details == ("serial='SN-48213'",) * LIMIT


def test_conflict_keeps_the_plan_refusal_on_its_step(equivalence_base_schema: SchemaBranch) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema)
    step = planned_step(
        schema_change_id="change", version=1, summary="Rename vendor", refusal="Both branches renamed vendor."
    )
    plan = replace(plan, plan=replace(plan.plan, branch_on_default=(step,), final_schema=None))
    result = BeforeMergeResult(
        reading=build_reading(plan=plan),
        validation=BeforeMergeValidation(
            steps=(
                BeforeMergeStepValidation(
                    step=step, status=SchemaChangeStepStatus.CONFLICT, validations=(), target_version=None
                ),
            ),
            constraint_result=None,
        ),
        counts=BeforeMergeMigrationCounts(by_step=((),)),
    )

    records = BeforeMergeRecordBuilder().build(result=result, user_id="requester")

    assert records.impact.refusals == ()
    (conflict,) = records.steps
    assert (conflict.step.status, conflict.step.error) == (
        SchemaChangeStepStatus.CONFLICT,
        "Both branches renamed vendor.",
    )
