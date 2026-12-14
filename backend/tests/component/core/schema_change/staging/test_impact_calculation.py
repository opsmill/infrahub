"""The impact of a schema change staged on a branch is calculated from the schema and the nodes that the database holds."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub import lock
from infrahub.core.initialization import create_branch
from infrahub.core.migrations.shared import MigrationKindCount
from infrahub.core.models import SchemaDiff
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY,
)
from infrahub.core.schema_change.enums import (
    SchemaChangeImpactStatus,
    SchemaChangeMigrationCountUnknownReason,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import (
    build_schema_change_history_reader,
    build_schema_change_impact_repository,
    build_schema_change_repository,
    build_staged_impact_calculator,
)
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner, WorkflowMigrationValidator
from infrahub.core.schema_change.staging.migration_counter import MigrationImpactCounter
from infrahub.core.timestamp import Timestamp
from infrahub.tasks.registry import reload_branch_registry
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.schema_load import schema_file, store_default_branch_schema

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.models import SchemaChangeImpact, SchemaChangeMigration
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "slot-removal"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
TASK_ID = "0d9f6c1e-3333-4b7a-8e21-6f5a4c3b2a10"
SLOT_KIND = "TestingSlot"
POWER_SLOT_KIND = "TestingPowerSlot"
SLOT: dict[str, Any] = {
    "name": "Slot",
    "namespace": "Testing",
    "attributes": [{"name": "name", "kind": "Text", "unique": True}],
}
POWER_SLOT: dict[str, Any] = {
    "name": "PowerSlot",
    "namespace": "Testing",
    "inherit_from": [SLOT_KIND],
    "attributes": [{"name": "watts", "kind": "Number", "optional": True}],
}


RENAME_BRANCH_NAME = "car-rename"
CAR_KIND = "TestingCar"
AUTO_KIND = "TestingAuto"
NBR_CARS = 3
CAR: dict[str, Any] = {
    "name": "Car",
    "namespace": "Testing",
    "attributes": [
        {"name": "name", "kind": "Text", "unique": True},
        {"name": "color", "kind": "Text", "optional": True},
    ],
}


def remove_kind(kind: str) -> SchemaOperation:
    return SchemaOperation(operation_type=SchemaOperationType.NODE_REMOVE, kind=kind)


async def stage_and_calculate(
    *, db: InfrahubDatabase, branch: Branch, operations: Sequence[SchemaOperation]
) -> SchemaChangeImpact:
    """Stage the operations on the branch, calculate the impact of the staged schema change, and return the stored impact."""
    staged = await build_schema_change_repository(db=db).stage_schema_change(
        branch=branch.name, operations=operations, at=Timestamp(), user_id=USER_ID
    )
    calculator = build_staged_impact_calculator(
        db=db,
        schema_manager=registry.schema,
        lock_registry=lock.registry,
        registry_reloader=reload_branch_registry,
        default_branch_name=registry.default_branch,
        validation_runner=StepValidationRunner(migration_validator=WorkflowMigrationValidator()),
        migration_counter=MigrationImpactCounter(
            database=db, concurrency=SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY
        ),
    )
    await calculator.calculate(branch_name=branch.name, impact_id=staged.impact_id, task_id=TASK_ID)
    impact = await build_schema_change_impact_repository(db=db).get_impact(impact_id=staged.impact_id)
    assert impact is not None
    return impact


class TestStagedKindRemovalImpact:
    """The tests share a default branch that holds a generic and a node that inherits from it, and a branch of it."""

    @pytest.fixture(scope="class")
    async def branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Branch:
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        await load_schema_file(
            db=db, branch=default_branch_scope_class, schema_file=schema_file(POWER_SLOT, generics=[SLOT])
        )
        return await create_branch(db=db, branch_name=BRANCH_NAME)

    async def test_removal_of_a_generic_and_of_the_node_that_inherits_from_it_holds_both_kinds_in_the_schema_diff(
        self, db: InfrahubDatabase, branch: Branch
    ) -> None:
        impact = await stage_and_calculate(
            db=db, branch=branch, operations=[remove_kind(POWER_SLOT_KIND), remove_kind(SLOT_KIND)]
        )

        assert (impact.status, impact.error, impact.schema_error, impact.invalid_operations) == (
            SchemaChangeImpactStatus.DONE,
            None,
            None,
            (),
        )
        assert impact.schema_diff == SchemaDiff(removed={POWER_SLOT_KIND: None, SLOT_KIND: None})

    async def test_removal_of_a_generic_that_a_node_still_inherits_from_completes_the_impact_with_a_schema_error(
        self, db: InfrahubDatabase, branch: Branch
    ) -> None:
        impact = await stage_and_calculate(db=db, branch=branch, operations=[remove_kind(SLOT_KIND)])

        assert (impact.status, impact.error, impact.invalid_operations, impact.schema_diff) == (
            SchemaChangeImpactStatus.DONE,
            None,
            (),
            None,
        )
        assert impact.schema_error == (
            "'TestingSlot' has been removed but is still referenced in 'TestingPowerSlot.inherit_from'; keep it or "
            "remove the inherit_from reference"
        )


async def list_planned_migrations(db: InfrahubDatabase, impact_id: str) -> list[SchemaChangeMigration]:
    reader = build_schema_change_history_reader(db=db)
    impact_steps = await reader.list_impact_steps(impact_ids=[impact_id], limit=1, offset=0)
    (step,) = impact_steps[impact_id].steps
    pages = await reader.list_migrations(step_ids=[step.uuid], limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, offset=0)
    return pages[step.uuid].migrations


class TestStagedKindRenameImpact:
    """The tests share a branch that holds cars, whose kind a staged schema change renames."""

    @pytest.fixture(scope="class")
    async def branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Branch:
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        await load_schema_file(db=db, branch=default_branch_scope_class, schema_file=schema_file(CAR))
        branch = await create_branch(db=db, branch_name=RENAME_BRANCH_NAME)
        car_schema = registry.schema.get_node_schema(name=CAR_KIND, branch=branch)
        for index in range(NBR_CARS):
            car = await Node.init(db=db, schema=car_schema, branch=branch)
            await car.new(db=db, name=f"car-{index}", color="red")
            await car.save(db=db)
        return branch

    async def test_removal_of_an_attribute_of_the_renamed_kind_has_no_count_and_the_rename_keeps_its_count(
        self, db: InfrahubDatabase, branch: Branch
    ) -> None:
        impact = await stage_and_calculate(
            db=db,
            branch=branch,
            operations=[
                SchemaOperation(
                    operation_type=SchemaOperationType.NODE_RENAME,
                    kind=CAR_KIND,
                    value={"name": "Auto", "namespace": "Testing"},
                ),
                SchemaOperation(
                    operation_type=SchemaOperationType.ELEMENT_REMOVE,
                    kind=AUTO_KIND,
                    section=SchemaOperationSection.ATTRIBUTES,
                    element_name="color",
                ),
            ],
        )

        assert (impact.status, impact.error, impact.schema_error) == (SchemaChangeImpactStatus.DONE, None, None)
        assert sorted(
            (migration.migration_name, migration.kind_counts, migration.kind_counts_unknown_reason)
            for migration in await list_planned_migrations(db=db, impact_id=impact.uuid)
        ) == [
            (
                "node.attribute.remove",
                (),
                SchemaChangeMigrationCountUnknownReason.KIND_RENAMED,
            ),
            (
                "node.name.update",
                (MigrationKindCount(kind=CAR_KIND, node_count=NBR_CARS, deleted_count=0),),
                None,
            ),
        ]
