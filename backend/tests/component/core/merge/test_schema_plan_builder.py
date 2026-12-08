"""What the plan of a merge reads: the applied schema changes of both sides, their versions, the schemas and the resolutions.

The tests of the class read one plan, built once for a branch and a default branch that both changed the schema.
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
from infrahub.core.merge.schema_plan_builder import MergeSchemaPlanBuilder
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import (
    SchemaChangeLeftOutReason,
    SchemaChangeStepDirection,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_schema_change_repository, build_schema_replay_planner
from infrahub.core.schema_change.replay.conflict_resolutions import (
    ConflictSide,
    SchemaConflictResolutionReader,
    SchemaConflictResolutions,
    SchemaPropertyResolution,
)
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from tests.component.core.schema_change.helpers import load_schema_file, set_schema_change_status
from tests.helpers.db_query_counter import CountingInfrahubDatabase

from .helpers import CountingStoredSchemaReader, SchemaDatabaseLoad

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


def _widget_file(attributes: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [{"name": "Widget", "namespace": "Testing", "include_in_menu": False, "attributes": attributes}],
    }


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
    schema_reader: CountingStoredSchemaReader
    nbr_applied_list_queries: int


async def _build_plan(db: InfrahubDatabase, default_branch: Branch, branch: Branch) -> BuiltPlan:
    counting_db = CountingInfrahubDatabase.from_db(db=db)
    schema_reader = CountingStoredSchemaReader(
        reader=DatabaseStoredSchemaReader(db=counting_db, schema_manager=registry.schema)
    )
    diff_repository = await get_component_registry().get_component(DiffRepository, db=counting_db, branch=branch)
    builder = MergeSchemaPlanBuilder(
        schema_source=registry.schema,
        schema_reader=schema_reader,
        records=build_schema_change_repository(db=counting_db),
        resolution_reader=SchemaConflictResolutionReader(diff_reader=diff_repository),
        planner=build_schema_replay_planner(),
    )
    plan = await builder.build(source_branch=branch, destination_branch=default_branch)
    return BuiltPlan(
        plan=plan, schema_reader=schema_reader, nbr_applied_list_queries=counting_db.count_for(APPLIED_LIST_QUERY)
    )


@dataclass(frozen=True)
class BothSidesChanged:
    default_branch: Branch
    branch: Branch
    built: BuiltPlan


class TestPlanOfABranchWhenBothSidesChangedTheSchema:
    @pytest.fixture(scope="class")
    async def default_branch_with_widgets(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Branch:
        """Store the whole schema of the default branch in the database, then load the widget kind as its first schema change."""
        default_branch = default_branch_scope_class
        await registry.schema.load_schema_to_db(
            schema=register_core_models_schema_scope_class, branch=default_branch, db=db, at=Timestamp()
        )
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        registry.schema.set_schema_branch(name=default_branch.name, schema=stored_schema)
        default_branch.update_schema_hash()
        await default_branch.save(db=db)
        await load_schema_file(db=db, branch=default_branch, schema_file=_widget_file([NAME, COLOR, FINISH]))
        return default_branch

    @pytest.fixture(scope="class")
    async def both_sides_changed(self, db: InfrahubDatabase, default_branch_with_widgets: Branch) -> BothSidesChanged:
        """Change the schema on both sides after the branch is created, with one schema change of each side left `staged`.

        Both sides set the label of `finish`, and the conflict is resolved for the branch.
        """
        default_branch = default_branch_with_widgets
        branch = await create_branch(db=db, branch_name="widgets-with-serial")

        await load_schema_file(
            db=db, branch=default_branch, schema_file=_widget_file([WEIGHT, {**FINISH, "label": "Surface"}])
        )
        await load_schema_file(db=db, branch=default_branch, schema_file=_widget_file([{**NAME, "label": "Title"}]))
        await _stage_latest_schema_change(db=db, branch=default_branch)

        await load_schema_file(db=db, branch=branch, schema_file=_widget_file([{**FINISH, "label": "Coating"}]))
        await load_schema_file(db=db, branch=branch, schema_file=_widget_file([SERIAL]))
        await load_schema_file(db=db, branch=branch, schema_file=_widget_file([{**COLOR, "label": "Hue"}]))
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
            built=await _build_plan(db=db, default_branch=default_branch, branch=branch),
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

    async def test_plan_reads_the_schema_of_the_default_branch_at_branched_from_once(
        self, both_sides_changed: BothSidesChanged
    ) -> None:
        built = both_sides_changed.built

        assert built.schema_reader.database_loads == [
            SchemaDatabaseLoad(
                branch=both_sides_changed.default_branch.name, at=both_sides_changed.branch.get_branched_from()
            )
        ]
        assert built.plan.ancestor_schema is not None
        assert _widget_attributes(built.plan.ancestor_schema) == {"name": "Name", "color": "Color", "finish": "Finish"}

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

    async def test_plan_of_a_branch_created_after_the_schema_changes_has_no_step_and_reads_no_schema_from_the_database(
        self, db: InfrahubDatabase, both_sides_changed: BothSidesChanged
    ) -> None:
        default_branch = both_sides_changed.default_branch
        branch = await create_branch(db=db, branch_name="widgets-unchanged")

        built = await _build_plan(db=db, default_branch=default_branch, branch=branch)

        assert built.schema_reader.database_loads == []
        assert built.nbr_applied_list_queries == 1
        assert (built.plan.plan.default_on_branch, built.plan.plan.branch_on_default) == ((), ())
        assert built.plan.plan.final_schema is registry.schema.get_schema_branch(name=default_branch.name)
        assert built.plan.ancestor_schema is None
        assert built.plan.resolutions == SchemaConflictResolutions()
        assert (built.plan.branch_version, built.plan.default_branch_version) == (None, 2)
        assert built.plan.branched_from == branch.branched_from

    async def test_plan_of_a_branch_whose_only_schema_change_is_staged_has_no_step(
        self, db: InfrahubDatabase, both_sides_changed: BothSidesChanged
    ) -> None:
        default_branch = both_sides_changed.default_branch
        branch = await create_branch(db=db, branch_name="widgets-with-a-staged-change")
        await load_schema_file(db=db, branch=branch, schema_file=_widget_file([{**COLOR, "label": "Shade"}]))
        await _stage_latest_schema_change(db=db, branch=branch)

        diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=branch)
        builder = build_merge_schema_plan_builder(
            db=db,
            diff_repository=diff_repository,
            schema_reader=await get_component_registry().get_component(
                DatabaseStoredSchemaReader, db=db, branch=branch
            ),
        )

        plan = await builder.build(source_branch=branch, destination_branch=default_branch)

        assert (plan.plan.default_on_branch, plan.plan.branch_on_default) == ((), ())
        assert plan.ancestor_schema is None
        assert (plan.branch_version, plan.default_branch_version) == (None, 2)
