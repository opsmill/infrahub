"""What the plan of a merge reads: the applied schema changes of both sides, their versions, the schemas and the resolutions.

The tests of a class share the schema changes of the branch and of the default branch, which are loaded once.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.model.path import BranchTrackingId, ConflictSelection
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.merge.builder import build_merge_schema_plan_builder
from infrahub.core.merge.schema_plan_builder import MergeRegistrySchemaReader
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import (
    SchemaChangeLeftOutReason,
    SchemaChangeStepDirection,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_schema_change_repository, build_stored_schema_changes_reader
from infrahub.core.schema_change.replay.conflict_resolutions import (
    ConflictSide,
    SchemaConflictResolutions,
    SchemaPropertyResolution,
)
from infrahub.core.schema_change.replay.deciders.conflict import MERGE_UNRESOLVED_CONFLICT_ADVICE
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from tests.component.core.schema_change.helpers import load_schema_file, set_schema_change_status
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.schema_change import read_schema_change_records
from tests.helpers.schema_load import store_default_branch_schema, widget_file

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
APPLIED_LIST_QUERY = "schema-change-applied-list"

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
FINISH: dict[str, Any] = {"name": "finish", "kind": "Text", "optional": True}
WEIGHT: dict[str, Any] = {"name": "weight", "kind": "Number", "optional": True}
SERIAL: dict[str, Any] = {"name": "serial", "kind": "Text", "optional": True}

OperationSummary = tuple[SchemaOperationType, str, SchemaOperationSection | None, str | None, str | None, object]


@dataclass(frozen=True)
class StepSummary:
    direction: SchemaChangeStepDirection
    version: int
    saves_schema: bool
    operations: list[OperationSummary]
    left_out: list[tuple[int, SchemaChangeLeftOutReason]]
    refusal: str | None


def _summarize(steps: Sequence[PlannedStep]) -> list[StepSummary]:
    return [
        StepSummary(
            direction=step.direction,
            version=step.schema_change.version,
            saves_schema=step.saves_schema,
            operations=[
                (
                    operation.operation_type,
                    operation.kind,
                    operation.section,
                    operation.element_name,
                    operation.property_name,
                    None if operation.operation_type == SchemaOperationType.ELEMENT_ADD else operation.value,
                )
                for operation in step.operations
            ],
            left_out=[(left_out.position, left_out.reason) for left_out in step.left_out],
            refusal=step.refusal,
        )
        for step in steps
    ]


def _widget_attributes(schema: SchemaBranch) -> dict[str, str | None]:
    """Return the label of each attribute of the widget kind, by the name of the attribute."""
    widget = schema.get(name=WIDGET_KIND, duplicate=False)
    return {attribute.name: attribute.label for attribute in widget.attributes}


async def _stage_latest_schema_change(db: InfrahubDatabase, branch: Branch) -> None:
    """Give the status `staged` to the applied schema change of the branch with the highest version."""
    applied = await build_schema_change_repository(db=db).list_applied_schema_changes(
        ranges=[AppliedSchemaChangeRange(branch=branch.name)]
    )
    latest = applied[branch.name].schema_changes[-1]
    await set_schema_change_status(db=db, schema_change_id=latest.schema_change_id, status="staged")


@dataclass(frozen=True)
class BuiltPlan:
    plan: MergeSchemaPlan
    nbr_applied_list_queries: int


async def _build_plan(db: InfrahubDatabase, default_branch: Branch, branch: Branch, at: Timestamp) -> BuiltPlan:
    counting_db = CountingInfrahubDatabase.from_db(db=db)
    builder = build_merge_schema_plan_builder(
        current_schemas=MergeRegistrySchemaReader(schema_source=registry.schema),
        db=counting_db,
        schema_reader=DatabaseStoredSchemaReader(db=counting_db, schema_manager=registry.schema),
        schema_changes_reader=build_stored_schema_changes_reader(db=counting_db),
        unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE,
    )
    plan = await builder.build(branch=branch, default_branch=default_branch, at=at)
    return BuiltPlan(plan=plan, nbr_applied_list_queries=counting_db.count_for(APPLIED_LIST_QUERY))


@pytest.fixture(scope="class")
async def default_branch_with_widgets(
    db: InfrahubDatabase,
    default_branch_scope_class: Branch,
    register_core_models_schema_scope_class: SchemaBranch,
) -> Branch:
    """Store the whole schema of the default branch in the database, then load the widget kind as its first schema change."""
    default_branch = default_branch_scope_class
    await store_default_branch_schema(db=db, default_branch=default_branch)
    await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([NAME, COLOR, FINISH]))
    return default_branch


@dataclass(frozen=True)
class BothSidesChanged:
    default_branch: Branch
    branch: Branch
    built: BuiltPlan


class TestPlanOfABranchWhenBothSidesChangedTheSchema:
    @pytest.fixture(scope="class")
    async def both_sides_changed(self, db: InfrahubDatabase, default_branch_with_widgets: Branch) -> BothSidesChanged:
        """Change the schema on both sides after the branch is created, with one schema change of each side left `staged`.

        Both sides set the label of `finish`, and the conflict is resolved for the branch.
        """
        default_branch = default_branch_with_widgets
        branch = await create_branch(db=db, branch_name="widgets-with-serial")

        await load_schema_file(
            db=db, branch=default_branch, schema_file=widget_file([WEIGHT, {**FINISH, "label": "Surface"}])
        )
        await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([{**NAME, "label": "Title"}]))
        await _stage_latest_schema_change(db=db, branch=default_branch)

        await load_schema_file(db=db, branch=branch, schema_file=widget_file([{**FINISH, "label": "Coating"}]))
        await load_schema_file(db=db, branch=branch, schema_file=widget_file([SERIAL]))
        await load_schema_file(db=db, branch=branch, schema_file=widget_file([{**COLOR, "label": "Hue"}]))
        await _stage_latest_schema_change(db=db, branch=branch)

        component_registry = get_component_registry()
        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
        await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
        diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=branch)
        conflicts = [
            conflict
            async for _, conflict in diff_repository.get_all_conflicts_for_diff(
                diff_branch_name=branch.name, tracking_id=BranchTrackingId(name=branch.name)
            )
        ]
        assert len(conflicts) == 1
        await diff_repository.update_conflict_by_id(
            conflict_id=conflicts[0].uuid, selection=ConflictSelection.DIFF_BRANCH
        )

        return BothSidesChanged(
            default_branch=default_branch,
            branch=branch,
            built=await _build_plan(db=db, default_branch=default_branch, branch=branch, at=Timestamp()),
        )

    async def test_plan_holds_one_step_for_each_applied_schema_change_of_each_side_and_none_for_a_staged_one(
        self, both_sides_changed: BothSidesChanged
    ) -> None:
        plan = both_sides_changed.built.plan.plan

        assert _summarize(plan.default_on_branch) == [
            StepSummary(
                direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
                version=2,
                saves_schema=False,
                operations=[(SchemaOperationType.ELEMENT_ADD, WIDGET_KIND, ATTRIBUTES, "weight", None, None)],
                left_out=[(0, SchemaChangeLeftOutReason.CONFLICT_RESOLVED_FOR_BRANCH)],
                refusal=None,
            )
        ]
        assert _summarize(plan.branch_on_default) == [
            StepSummary(
                direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                version=2,
                saves_schema=True,
                operations=[
                    (SchemaOperationType.ELEMENT_PROPERTY, WIDGET_KIND, ATTRIBUTES, "finish", "label", "Coating")
                ],
                left_out=[],
                refusal=None,
            ),
            StepSummary(
                direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                version=3,
                saves_schema=True,
                operations=[(SchemaOperationType.ELEMENT_ADD, WIDGET_KIND, ATTRIBUTES, "serial", None, None)],
                left_out=[],
                refusal=None,
            ),
        ]

    async def test_plan_holds_the_highest_applied_version_of_each_side_and_the_branched_from_of_the_branch(
        self, both_sides_changed: BothSidesChanged
    ) -> None:
        plan = both_sides_changed.built.plan

        assert (plan.branch_version, plan.default_branch_version) == (3, 2)
        assert plan.branched_from == both_sides_changed.branch.branched_from

    async def test_plan_reads_the_schema_changes_of_both_sides_in_one_query(
        self, both_sides_changed: BothSidesChanged
    ) -> None:
        assert both_sides_changed.built.nbr_applied_list_queries == 1

    async def test_plan_holds_the_schema_of_the_default_branch_at_branched_from(
        self, both_sides_changed: BothSidesChanged
    ) -> None:
        ancestor_schema = both_sides_changed.built.plan.ancestor_schema

        assert ancestor_schema is not None
        assert _widget_attributes(ancestor_schema) == {"name": "Name", "color": "Color", "finish": "Finish"}

    async def test_plan_ends_with_the_schema_of_the_default_branch_after_the_steps_of_the_branch(
        self, both_sides_changed: BothSidesChanged
    ) -> None:
        final_schema = both_sides_changed.built.plan.plan.final_schema

        assert final_schema is not None
        assert _widget_attributes(final_schema) == {
            "name": "Title",
            "color": "Color",
            "finish": "Coating",
            "weight": "Weight",
            "serial": "Serial",
        }

    async def test_plan_holds_the_resolution_of_the_conflict_on_a_schema_vertex(
        self, both_sides_changed: BothSidesChanged
    ) -> None:
        assert both_sides_changed.built.plan.resolutions == SchemaConflictResolutions(
            resolutions=(
                SchemaPropertyResolution(
                    element=SchemaElementKey(kind=WIDGET_KIND, section=ATTRIBUTES, name="finish"),
                    property_name="label",
                    selected=ConflictSide.BRANCH,
                ),
            )
        )

    async def test_plan_of_a_branch_created_after_the_schema_changes_has_no_step_and_no_ancestor_schema(
        self, db: InfrahubDatabase, both_sides_changed: BothSidesChanged
    ) -> None:
        default_branch = both_sides_changed.default_branch
        branch = await create_branch(db=db, branch_name="widgets-unchanged")

        built = await _build_plan(db=db, default_branch=default_branch, branch=branch, at=Timestamp())

        assert built.nbr_applied_list_queries == 1
        assert (built.plan.plan.default_on_branch, built.plan.plan.branch_on_default) == ((), ())
        assert built.plan.plan.final_schema is not None
        assert built.plan.plan.final_schema.get_hash() == _schema_hash(branch=default_branch)
        assert built.plan.ancestor_schema is None
        assert built.plan.resolutions == SchemaConflictResolutions()
        assert (built.plan.branch_version, built.plan.default_branch_version) == (None, 2)
        assert built.plan.branched_from == branch.branched_from

    async def test_plan_of_a_branch_whose_only_schema_change_is_staged_has_no_step(
        self, db: InfrahubDatabase, both_sides_changed: BothSidesChanged
    ) -> None:
        default_branch = both_sides_changed.default_branch
        branch = await create_branch(db=db, branch_name="widgets-with-a-staged-change")
        await load_schema_file(db=db, branch=branch, schema_file=widget_file([{**COLOR, "label": "Shade"}]))
        await _stage_latest_schema_change(db=db, branch=branch)

        builder = build_merge_schema_plan_builder(
            current_schemas=MergeRegistrySchemaReader(schema_source=registry.schema),
            db=db,
            schema_reader=await get_component_registry().get_component(
                DatabaseStoredSchemaReader, db=db, branch=branch
            ),
            schema_changes_reader=build_stored_schema_changes_reader(db=db),
            unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE,
        )

        plan = await builder.build(branch=branch, default_branch=default_branch, at=Timestamp())

        assert (plan.plan.default_on_branch, plan.plan.branch_on_default) == ((), ())
        assert plan.ancestor_schema is None
        assert (plan.branch_version, plan.default_branch_version) == (None, 2)


def _schema_hash(branch: Branch) -> str:
    return registry.schema.get_schema_branch(name=branch.name).get_hash()


async def _latest_applied_at(db: InfrahubDatabase, branch: Branch) -> Timestamp:
    applied = await build_schema_change_repository(db=db).list_applied_schema_changes(
        ranges=[AppliedSchemaChangeRange(branch=branch.name)]
    )
    records = await read_schema_change_records(db=db)
    applied_at = records[applied[branch.name].schema_changes[-1].schema_change_id].properties["applied_at"]
    assert isinstance(applied_at, str)
    return Timestamp(applied_at)


@dataclass(frozen=True)
class SchemaChangesAroundATime:
    default_branch: Branch
    branch: Branch
    branch_without_schema_change: Branch
    """A branch created after the last schema change that the default branch applied before the time."""

    at: Timestamp
    """The time at which the last schema change before the later ones was applied."""

    branch_hash_at_time: str
    default_branch_hash_at_time: str


class TestPlanAtATimeBeforeTheLastSchemaChangeOfEachSide:
    @pytest.fixture(scope="class")
    async def around_a_time(
        self, db: InfrahubDatabase, default_branch_with_widgets: Branch
    ) -> SchemaChangesAroundATime:
        """Load one schema change on each side, keep the time of the last one, then load one more on each side."""
        default_branch = default_branch_with_widgets
        branch = await create_branch(db=db, branch_name="widgets-with-serial")
        await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([WEIGHT]))
        branch_without_schema_change = await create_branch(db=db, branch_name="widgets-unchanged")
        await load_schema_file(db=db, branch=branch, schema_file=widget_file([SERIAL]))

        at = await _latest_applied_at(db=db, branch=branch)
        branch_hash = _schema_hash(branch=branch)
        default_branch_hash = _schema_hash(branch=default_branch)

        await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([{**NAME, "label": "Title"}]))
        await load_schema_file(db=db, branch=branch, schema_file=widget_file([{**COLOR, "label": "Hue"}]))
        return SchemaChangesAroundATime(
            default_branch=default_branch,
            branch=branch,
            branch_without_schema_change=branch_without_schema_change,
            at=at,
            branch_hash_at_time=branch_hash,
            default_branch_hash_at_time=default_branch_hash,
        )

    @pytest.fixture(scope="class")
    async def built_at_the_time(self, db: InfrahubDatabase, around_a_time: SchemaChangesAroundATime) -> BuiltPlan:
        return await _build_plan(
            db=db, default_branch=around_a_time.default_branch, branch=around_a_time.branch, at=around_a_time.at
        )

    async def test_plan_holds_the_steps_of_the_schema_changes_applied_at_or_before_the_time_only(
        self, built_at_the_time: BuiltPlan
    ) -> None:
        plan = built_at_the_time.plan.plan

        assert _summarize(plan.default_on_branch) == [
            StepSummary(
                direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
                version=2,
                saves_schema=False,
                operations=[(SchemaOperationType.ELEMENT_ADD, WIDGET_KIND, ATTRIBUTES, "weight", None, None)],
                left_out=[],
                refusal=None,
            )
        ]
        assert _summarize(plan.branch_on_default) == [
            StepSummary(
                direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                version=2,
                saves_schema=True,
                operations=[(SchemaOperationType.ELEMENT_ADD, WIDGET_KIND, ATTRIBUTES, "serial", None, None)],
                left_out=[],
                refusal=None,
            )
        ]
        assert built_at_the_time.nbr_applied_list_queries == 1

    async def test_plan_holds_the_highest_version_of_each_side_at_the_time(self, built_at_the_time: BuiltPlan) -> None:
        plan = built_at_the_time.plan

        assert (plan.branch_version, plan.default_branch_version) == (2, 2)

    async def test_plan_holds_the_hash_of_the_schema_of_each_side_at_the_time(
        self, around_a_time: SchemaChangesAroundATime, built_at_the_time: BuiltPlan
    ) -> None:
        plan = built_at_the_time.plan

        assert plan.schema_hash == around_a_time.branch_hash_at_time
        assert plan.default_branch_schema_hash == around_a_time.default_branch_hash_at_time

    async def test_plan_ends_with_the_schema_of_the_default_branch_at_the_time_after_the_steps_of_the_branch(
        self, built_at_the_time: BuiltPlan
    ) -> None:
        final_schema = built_at_the_time.plan.plan.final_schema

        assert final_schema is not None
        assert _widget_attributes(final_schema) == {
            "name": "Name",
            "color": "Color",
            "finish": "Finish",
            "weight": "Weight",
            "serial": "Serial",
        }

    async def test_plan_leaves_out_the_only_schema_change_of_the_default_branch_when_it_is_later_than_the_time(
        self, db: InfrahubDatabase, around_a_time: SchemaChangesAroundATime
    ) -> None:
        branch = around_a_time.branch_without_schema_change

        plan = (
            await _build_plan(db=db, default_branch=around_a_time.default_branch, branch=branch, at=around_a_time.at)
        ).plan

        assert (plan.plan.default_on_branch, plan.plan.branch_on_default) == ((), ())
        assert (plan.branch_version, plan.default_branch_version) == (None, 2)
        assert plan.default_branch_schema_hash == around_a_time.default_branch_hash_at_time
        assert plan.plan.final_schema is not None
        assert plan.plan.final_schema.get_hash() == around_a_time.default_branch_hash_at_time

    async def test_plan_at_a_time_after_every_schema_change_holds_them_all_and_the_current_schemas(
        self, db: InfrahubDatabase, around_a_time: SchemaChangesAroundATime
    ) -> None:
        default_branch, branch = around_a_time.default_branch, around_a_time.branch

        built = await _build_plan(db=db, default_branch=default_branch, branch=branch, at=Timestamp())

        plan = built.plan
        assert [step.schema_change.version for step in plan.plan.default_on_branch] == [2, 3]
        assert [step.schema_change.version for step in plan.plan.branch_on_default] == [2, 3]
        assert (plan.branch_version, plan.default_branch_version) == (3, 3)
        assert plan.schema_hash == _schema_hash(branch=branch) != around_a_time.branch_hash_at_time
        assert (
            plan.default_branch_schema_hash
            == _schema_hash(branch=default_branch)
            != around_a_time.default_branch_hash_at_time
        )
        assert built.nbr_applied_list_queries == 1

    async def test_plan_keeps_the_schemas_it_loaded_when_the_registry_deletes_the_node_schemas_that_no_branch_uses(
        self, built_at_the_time: BuiltPlan
    ) -> None:
        registry.schema.purge_inactive_branches(active_branches=registry.schema.get_branches())

        ancestor_schema = built_at_the_time.plan.ancestor_schema
        final_schema = built_at_the_time.plan.plan.final_schema
        assert ancestor_schema is not None
        assert final_schema is not None
        assert _widget_attributes(ancestor_schema) == {"name": "Name", "color": "Color", "finish": "Finish"}
        assert set(_widget_attributes(final_schema)) == {"name", "color", "finish", "weight", "serial"}
