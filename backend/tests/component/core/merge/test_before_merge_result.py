from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_STEPS_MAX_LIMIT,
    SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT,
)
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeImpactStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.factory import build_before_merge_result_repository, build_schema_change_history_reader
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import (
    MergeConstraintsViolatedError,
    MergeRefusedError,
    MergeSchemaChangesRefusedError,
    StagedSchemaChangeRefusedError,
)
from tests.component.core.schema_change.helpers import load_schema_file
from tests.constants import TestKind
from tests.helpers.schema import CAR_SCHEMA
from tests.helpers.schema_change import stage_seeded_change
from tests.helpers.schema_load import (
    build_schema_file,
    kind_definition,
    schema_file,
    store_default_branch_schema,
    widget_file,
)
from tests.node_creation import create_and_save

from .helpers import (
    WIDGET_KIND,
    WIDGET_NAME,
    calculate_before_merge,
    components_of_a_merge,
    latest_merge_application,
    merge_branch,
    merge_with_the_components_of_a_merge,
    read_default_branch_state,
    read_merge_migration_counts,
)

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.models import SchemaChangeImpact, SchemaChangeStep, SchemaChangeValidationSummary
    from infrahub.database import InfrahubDatabase

DEVICE = "DcimDevice"
SERIAL: dict[str, Any] = {"name": "serial", "kind": "Text", "optional": True}
DESCRIPTION: dict[str, Any] = {"name": "description", "kind": "Text", "optional": True}
CODE: dict[str, Any] = {"name": "code", "kind": "Text", "optional": True}
ASSET_TAG: dict[str, Any] = {"name": "asset_tag", "kind": "Text", "optional": True}
MERGER = "merge-user"


def _device(*attributes: dict[str, Any]) -> dict[str, Any]:
    return kind_definition("Device", namespace="Dcim", attributes=attributes)


@dataclass(frozen=True)
class StoredResult:
    impact: SchemaChangeImpact
    steps: list[SchemaChangeStep]
    data: list[SchemaChangeValidationSummary]


async def _read(db: InfrahubDatabase, impact: SchemaChangeImpact) -> StoredResult:
    reader = build_schema_change_history_reader(db=db)
    steps = await reader.list_impact_steps(impact_ids=[impact.uuid], limit=SCHEMA_CHANGE_STEPS_MAX_LIMIT, offset=0)
    data = await reader.list_impact_validations(
        impact_ids=[impact.uuid], limit=SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT, offset=0
    )
    assert len(steps[impact.uuid].steps) == steps[impact.uuid].count
    assert len(data[impact.uuid].validations) == data[impact.uuid].count
    return StoredResult(
        impact=impact, steps=steps[impact.uuid].steps, data=[item.validation for item in data[impact.uuid].validations]
    )


async def _assert_duplicate_name(db: InfrahubDatabase, result: StoredResult, device_ids: set[str]) -> None:
    assert result.steps == []
    assert result.impact.refusals == ()
    failed = [item for item in result.data if item.result is not SchemaChangeValidationResult.PASSED]
    # A unique attribute also contributes a node-level uniqueness constraint.
    assert sorted((item.constraint_name, item.result, item.failing_nodes_total) for item in failed) == [
        ("attribute.unique.update", SchemaChangeValidationResult.FAILED, 2),
        ("node.uniqueness_constraints.update", SchemaChangeValidationResult.FAILED, 2),
    ]
    nodes = await build_schema_change_history_reader(db=db).get_failing_nodes(
        validation_ids=[item.uuid for item in failed]
    )
    for item in failed:
        assert set(nodes[item.uuid].node_ids) == device_ids


@dataclass(frozen=True)
class MergeChecks:
    db: InfrahubDatabase
    main: Branch
    provider: Provider

    async def calculate(self, branch: Branch, *, refused: bool) -> StoredResult:
        async with components_of_a_merge(db=self.db, dependency_provider=self.provider):
            before, stored = await calculate_before_merge(
                db=self.db,
                branch=await Branch.get_by_name(db=self.db, name=branch.name),
                default_branch=self.main,
                user_id="reviewer",
            )
        assert before.is_refused is refused
        return await _read(db=self.db, impact=stored)

    async def merge(self, branch: Branch) -> None:
        await merge_with_the_components_of_a_merge(
            db=self.db, branch=branch, default_branch=self.main, dependency_provider=self.provider, user_id=MERGER
        )

    async def assert_conflict(self, branch: Branch, message: str) -> None:
        result = await self.calculate(branch, refused=True)
        assert result.impact.refusals == ()
        assert result.data == []
        assert [(step.direction, step.status, step.error) for step in result.steps] == [
            (SchemaChangeStepDirection.DEFAULT_ON_BRANCH, SchemaChangeStepStatus.CONFLICT, message),
            (SchemaChangeStepDirection.BRANCH_ON_DEFAULT, SchemaChangeStepStatus.CONFLICT, message),
        ]
        with pytest.raises(MergeSchemaChangesRefusedError, match=re.escape(message)):
            await self.merge(branch)
        assert await build_before_merge_result_repository(db=self.db).get(branch=branch.name) == result.impact


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
class TestBeforeMergeResult:
    @pytest.fixture(scope="class")
    async def main(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Branch:
        main = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=main)
        schema = build_schema_file(CAR_SCHEMA.duplicate())
        schema["nodes"].extend(
            [_device(WIDGET_NAME, SERIAL, DESCRIPTION), kind_definition("Widget", attributes=[WIDGET_NAME, CODE])]
        )
        await load_schema_file(db=db, branch=main, schema_file=schema)
        await create_and_save(db=db, branch=main, schema=DEVICE, name="core-01", serial="001")
        return main

    @pytest.fixture
    def checks(self, db: InfrahubDatabase, main: Branch, dependency_provider: Provider) -> MergeChecks:
        return MergeChecks(db=db, main=main, provider=dependency_provider)

    async def test_mandatory_serial_fails_for_the_device_created_on_main(
        self, db: InfrahubDatabase, checks: MergeChecks
    ) -> None:
        branch = await create_branch(db=db, branch_name="serial-mandatory")
        await load_schema_file(db=db, branch=branch, schema_file=schema_file(_device({**SERIAL, "optional": False})))
        device = await create_and_save(db=db, branch=checks.main, schema=DEVICE, name="missing-serial")
        result = await checks.calculate(branch, refused=True)
        assert result.impact.refusals == ()
        assert result.data == []
        (step,) = result.steps
        assert step.status is SchemaChangeStepStatus.WOULD_FAIL
        reader = build_schema_change_history_reader(db=db)
        pages = await reader.list_validations(step_ids=[step.uuid], limit=SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT, offset=0)
        (failed,) = [
            item.validation
            for item in pages[step.uuid].validations
            if item.validation.result is SchemaChangeValidationResult.FAILED
        ]
        assert (failed.constraint_name, failed.schema_kind, failed.field_name) == (
            "attribute.optional.update",
            DEVICE,
            "serial",
        )
        nodes = await reader.get_failing_nodes(validation_ids=[failed.uuid])
        assert (failed.failing_nodes_total, nodes[failed.uuid].node_ids) == (1, (device.id,))

        before = await read_default_branch_state(db=db, default_branch=checks.main)
        with pytest.raises(
            MergeSchemaChangesRefusedError,
            match=r"attribute\.optional\.update of the attribute 'serial' of 'DcimDevice' failed for 1 object",
        ):
            await checks.merge(branch)
        assert await read_default_branch_state(db=db, default_branch=checks.main) == before

    @pytest.mark.parametrize(
        ("name", "after_checks"), [("edge-01", False), ("edge-02", True)], ids=["duplicate", "duplicate-after-checks"]
    )
    async def test_duplicate_name_refuses_the_merge(
        self, db: InfrahubDatabase, checks: MergeChecks, name: str, after_checks: bool
    ) -> None:
        branch = await create_branch(db=db, branch_name=f"duplicate-{name}")
        main_device = await create_and_save(db=db, branch=checks.main, schema=DEVICE, name=name)
        if after_checks:
            await create_and_save(db=db, branch=branch, schema=DEVICE, name="another-device")
            checked = await checks.calculate(branch, refused=False)
            assert {item.result for item in checked.data} == {SchemaChangeValidationResult.PASSED}

        device = await create_and_save(db=db, branch=branch, schema=DEVICE, name=name)
        device_ids = {device.id, main_device.id}
        if not after_checks:
            checked = await checks.calculate(branch, refused=True)
            await _assert_duplicate_name(db=db, result=checked, device_ids=device_ids)

        before = await read_default_branch_state(db=db, default_branch=checks.main)
        with pytest.raises(
            MergeConstraintsViolatedError, match="Cannot merge because data constraints failed"
        ) as error:
            await checks.merge(branch)
        assert {item.node_id for item in error.value.violations} == device_ids
        refused = await latest_merge_application(db=db, branch_name=branch.name)
        assert refused.steps == ()
        assert refused.application.status is SchemaChangeApplicationStatus.REFUSED
        assert refused.application.error == error.value.message
        assert await read_default_branch_state(db=db, default_branch=checks.main) == before
        stored = await build_before_merge_result_repository(db=db).get(branch=branch.name)
        assert stored is not None
        assert (stored.status, stored.calculated_by) == (SchemaChangeImpactStatus.DONE, MERGER)
        assert stored.uuid != checked.impact.uuid
        await _assert_duplicate_name(db=db, result=await _read(db=db, impact=stored), device_ids=device_ids)

    async def test_staged_schema_change_refuses_the_whole_merge(
        self, db: InfrahubDatabase, checks: MergeChecks
    ) -> None:
        branch = await create_branch(db=db, branch_name="staged")
        staged = await stage_seeded_change(db=db, branch_name=branch.name, user_id=MERGER)
        result = await checks.calculate(branch, refused=True)
        refusal = (
            "A schema change is staged on branch 'staged'. Apply it with SchemaChangeStagedApply or discard it with "
            "SchemaChangeStagedDiscard before you merge the branch."
        )
        assert result.impact.staged_schema_change_id == staged.schema_change_id
        assert result.impact.refusals == (refusal,)
        with pytest.raises(StagedSchemaChangeRefusedError, match=f"^{re.escape(refusal)}$"):
            await checks.merge(branch)

    async def test_description_conflict_is_left_to_the_data_check(
        self, db: InfrahubDatabase, checks: MergeChecks
    ) -> None:
        device = await create_and_save(db=db, branch=checks.main, schema=DEVICE, name="rival-descriptions")
        branch = await create_branch(db=db, branch_name="edit-description")
        for side in (checks.main, branch):
            on_side = await NodeManager.get_one(db=db, id=device.id, branch=side, raise_on_error=True)
            on_side.get_attribute(name="description").value = side.name
            await on_side.save(db=db)

        result = await checks.calculate(branch, refused=False)
        assert result.impact.refusals == ()
        assert result.steps == []
        assert {item.result for item in result.data} == {SchemaChangeValidationResult.PASSED}
        with pytest.raises(
            MergeRefusedError, match=r"Branch edit-description contains conflicts with the default branch"
        ) as error:
            await checks.merge(branch)
        assert await build_before_merge_result_repository(db=db).get(branch=branch.name) == result.impact
        refused = await latest_merge_application(db=db, branch_name=branch.name)
        assert refused.steps == ()
        assert refused.application.status is SchemaChangeApplicationStatus.REFUSED
        assert refused.application.error == error.value.message

    async def test_migrations_count_only_the_new_devices_of_the_opposite_branch(
        self, db: InfrahubDatabase, checks: MergeChecks
    ) -> None:
        branch = await create_branch(db=db, branch_name="device-attributes")
        await load_schema_file(
            db=db, branch=branch, schema_file=schema_file(_device({**ASSET_TAG, "default_value": "unassigned"}))
        )
        await load_schema_file(
            db=db,
            branch=checks.main,
            schema_file=schema_file(_device({"name": "model", "kind": "Text", "optional": True})),
        )
        for side, count in ((checks.main, 3), (branch, 5)):
            for index in range(count):
                await create_and_save(db=db, branch=side, schema=DEVICE, name=f"{side.name}-{index}")

        result = await checks.calculate(branch, refused=False)
        pages = await build_schema_change_history_reader(db=db).list_migrations(
            step_ids=[step.uuid for step in result.steps], limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, offset=0
        )
        assert [
            (step.direction, entry.migration.field_name, count.kind, count.node_count)
            for step in result.steps
            for entry in pages[step.uuid].migrations
            for count in entry.migration.kind_counts
            if count.kind == DEVICE
        ] == [
            (SchemaChangeStepDirection.DEFAULT_ON_BRANCH, "model", DEVICE, 5),
            (SchemaChangeStepDirection.BRANCH_ON_DEFAULT, "asset_tag", DEVICE, 3),
        ]
        await checks.merge(branch)
        assert await build_before_merge_result_repository(db=db).get(branch=branch.name) == result.impact
        assert [
            (entry.direction, entry.nbr_nodes)
            for entry in await read_merge_migration_counts(db=db, branch_name=branch.name)
        ] == [
            (SchemaChangeStepDirection.DEFAULT_ON_BRANCH, 5),
            (SchemaChangeStepDirection.BRANCH_ON_DEFAULT, 3),
        ]
        await verify_graph(db=db, kinds=[DEVICE])

    async def test_schema_conflict_since_the_last_diff_update(self, db: InfrahubDatabase, checks: MergeChecks) -> None:
        branch = await create_branch(db=db, branch_name="serial-label")
        await load_schema_file(db=db, branch=branch, schema_file=schema_file(_device({**SERIAL, "label": "Number"})))
        coordinator = await get_component_registry().get_component(DiffCoordinator, db=db, branch=branch)
        await coordinator.update_branch_diff(base_branch=checks.main, diff_branch=branch)
        await load_schema_file(
            db=db, branch=checks.main, schema_file=schema_file(_device({**SERIAL, "label": "Serial number"}))
        )

        await checks.assert_conflict(
            branch=branch,
            message=(
                "The conflict on the property 'label' of the attribute 'serial' of 'DcimDevice' is not resolved. "
                "Select the branch to keep for this conflict in a proposed change, and merge the proposed change."
            ),
        )

    async def test_regex_added_on_main_rejects_the_code_created_on_the_branch(
        self, db: InfrahubDatabase, checks: MergeChecks
    ) -> None:
        branch = await create_branch(db=db, branch_name="widget-code")
        widget = await create_and_save(db=db, branch=branch, schema=WIDGET_KIND, name="gear", code="ABC")
        regex = "^[a-z]+$"
        await load_schema_file(
            db=db, branch=checks.main, schema_file=widget_file([{**CODE, "parameters": {"regex": regex}}])
        )
        assert registry.schema.get(name=WIDGET_KIND, branch=branch.name).get_attribute("code").parameters.regex is None
        assert (
            registry.schema.get(name=WIDGET_KIND, branch=checks.main.name).get_attribute("code").parameters.regex
            == regex
        )

        result = await checks.calculate(branch, refused=True)
        failed = [item for item in result.data if item.result is SchemaChangeValidationResult.FAILED]
        assert sorted((item.constraint_name, item.field_name, item.failing_nodes_total) for item in failed) == [
            ("attribute.kind.update", "code", 1),
            ("attribute.parameters.regex.update", "code", 1),
            ("attribute.regex.update", "code", 1),
        ]
        nodes = await build_schema_change_history_reader(db=db).get_failing_nodes(
            validation_ids=[item.uuid for item in failed]
        )
        assert [nodes[item.uuid].node_ids for item in failed] == [(widget.id,)] * len(failed)
        with pytest.raises(
            MergeConstraintsViolatedError, match="Cannot merge because data constraints failed"
        ) as error:
            await checks.merge(branch)
        assert sorted((item.type, item.id) for item in error.value.schema_conflicts) == sorted(
            (item.constraint_name, widget.id) for item in failed
        )

    async def test_car_color_and_manufacturer_changed_together(self, db: InfrahubDatabase, checks: MergeChecks) -> None:
        owner = await create_and_save(db=db, branch=checks.main, schema=TestKind.PERSON, name="John")
        first = await create_and_save(db=db, branch=checks.main, schema=TestKind.MANUFACTURER, name="First")
        second = await create_and_save(db=db, branch=checks.main, schema=TestKind.MANUFACTURER, name="Second")
        car = await create_and_save(
            db=db, branch=checks.main, schema=TestKind.CAR, name="Coupe", color="Red", owner=owner, manufacturer=first
        )
        branch = await create_branch(db=db, branch_name="car-details")
        edited = await NodeManager.get_one(db=db, branch=branch, id=car.id, raise_on_error=True)
        edited.get_attribute(name="color").value = "Blue"
        await edited.get_relationship(name="manufacturer").update(db=db, data=second.id)
        await edited.save(db=db)

        result = await checks.calculate(branch, refused=False)
        diff = await get_component_registry().get_component(DiffRepository, db=db, branch=branch)
        summaries = await diff.get_node_field_summaries(
            diff_branch_name=branch.name, tracking_id=BranchTrackingId(name=branch.name)
        )
        (changes,) = [summary for summary in summaries if summary.kind == TestKind.CAR]
        assert changes.attribute_node_uuids == {"color": {car.id}, "display_label": {car.id}}
        assert changes.relationship_node_uuids == {"manufacturer": {car.id}}
        assert {
            (item.path_type, item.field_name)
            for item in result.data
            if item.schema_kind == TestKind.CAR and item.path_type is not SchemaPathType.NODE
        } == {(SchemaPathType.ATTRIBUTE, "color"), (SchemaPathType.RELATIONSHIP, "manufacturer")}
        assert {item.result for item in result.data} == {SchemaChangeValidationResult.PASSED}

        await merge_branch(
            db=db, branch=branch, default_branch=checks.main, dependency_provider=checks.provider, user_id=MERGER
        )
        merged = await NodeManager.get_one(db=db, branch=checks.main, id=car.id, raise_on_error=True)
        assert merged.get_attribute(name="color").value == "Blue"
        assert set(await merged.get_relationship(name="manufacturer").get_peers(db=db)) == {second.id}
        await verify_graph(db=db, kinds=[TestKind.CAR, TestKind.MANUFACTURER])

    async def test_same_optional_attribute_added_on_both_branches(
        self, db: InfrahubDatabase, checks: MergeChecks
    ) -> None:
        branch = await create_branch(db=db, branch_name="tag-asset")
        for side in (branch, checks.main):
            await load_schema_file(
                db=db,
                branch=side,
                schema_file=schema_file(kind_definition("Tag", attributes=[ASSET_TAG], include_in_menu=True)),
            )
        await create_and_save(db=db, branch=branch, schema=TestKind.TAG, name="router")
        await checks.assert_conflict(
            branch=branch,
            message=(
                "Both branches added the attribute 'asset_tag' of 'TestingTag'. "
                "Remove it on the branch, or rename it on the branch."
            ),
        )
        assert await NodeManager.query(db=db, branch=checks.main, schema=TestKind.TAG) == []
