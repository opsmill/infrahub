"""Unit tests for schema update rollback functionality.

Tests the full schema update flow including migrations and rollback,
closely mimicking the actual /load schema endpoint behavior.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.schema.node_scope import CreatedNodesScope
from infrahub.core.node import Node
from infrahub.core.query.rollback import RollbackScope
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.attribute_schema import AttributeSchema
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from tests.adapters.workflow import WorkflowRecorder
from tests.component.core.migrations.schema.metadata_helpers import VertexMetadata, get_node_vertex_metadata
from tests.component.core.migrations.schema.selection_dataset import changed_node_ids

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

FINAL_STEP_ERROR = "The final step of the schema update failed"
MISSING_CONTEXT_ERROR = "A context is required to run the migrations through the workflow service"
CAR_KIND = "TestCar"
MIGRATION_USER_ID = "migration-user"


@dataclass(frozen=True)
class CarAttributeUpdate:
    """A schema update that adds one optional text attribute with a default value to the car kind."""

    origin_schema: SchemaBranch
    candidate_schema: SchemaBranch
    diff: SchemaDiff
    migrations: list[SchemaUpdateMigrationInfo]


async def store_registered_schema(db: InfrahubDatabase, branch: Branch) -> None:
    """Store the schema that the registry holds for the branch, so that its elements get their IDs."""
    schema = registry.schema.get_schema_branch(name=branch.name)
    await registry.schema.load_schema_to_db(schema=schema, branch=branch, db=db, at=Timestamp())


def build_car_attribute_update(branch: Branch, attribute_name: str) -> CarAttributeUpdate:
    current_schema = registry.schema.get_schema_branch(name=branch.name)
    candidate_schema = current_schema.duplicate()
    car_schema = candidate_schema.get_node(name=CAR_KIND).duplicate()
    car_schema.attributes.append(
        AttributeSchema(name=attribute_name, kind="Text", optional=True, default_value="available")
    )
    candidate_schema.set(name=CAR_KIND, schema=car_schema)
    candidate_schema.process()
    diff = current_schema.diff(other=candidate_schema)
    validation_result = current_schema.validate_update(other=candidate_schema, diff=diff)
    assert [migration.migration_name for migration in validation_result.migrations] == ["node.attribute.add"]
    return CarAttributeUpdate(
        origin_schema=current_schema.duplicate(),
        candidate_schema=candidate_schema,
        diff=diff,
        migrations=validation_result.migrations,
    )


def build_direct_coordinator(db: InfrahubDatabase) -> SchemaUpdateCoordinator:
    return SchemaUpdateCoordinator(
        db=db,
        schema_manager=registry.schema,
        rollbacker=GraphRollbacker(db=db),
        migration_runner=SchemaUpdateMigrationRunner(executor=MigrationExecutor.DIRECT),
    )


async def add_car_attribute(
    db: InfrahubDatabase, branch: Branch, attribute_name: str, at: Timestamp, operation_ats: Sequence[Timestamp]
) -> None:
    """Add the attribute to the car kind at `at`, as a schema update that was given the earlier timestamps."""
    update = build_car_attribute_update(branch=branch, attribute_name=attribute_name)
    await build_direct_coordinator(db=db).execute(
        branch=branch,
        origin_schema=update.origin_schema,
        rollback_schema=update.origin_schema,
        candidate_schema=update.candidate_schema,
        at=at,
        diff=update.diff,
        migrations=update.migrations,
        limit=update.diff.all,
        update_db=True,
        user_id=MIGRATION_USER_ID,
        step_id=None,
        operation_ats=operation_ats,
    )


async def create_car(db: InfrahubDatabase, branch: Branch, name: str, owner: Node) -> Node:
    car = await Node.init(db=db, schema=CAR_KIND, branch=branch)
    await car.new(db=db, name=name, nbr_seats=5, is_electric=False, owner=owner.id)
    await car.save(db=db)
    return car


def car_attribute_names(schema: SchemaBranch) -> set[str]:
    return {attribute.name for attribute in schema.get(name=CAR_KIND).attributes}


class TestSchemaUpdateAndRollback:
    """Test schema update operations with migrations and rollback.

    This test class contains a comprehensive test that mimics the actual
    /load schema endpoint behavior, including migrations.
    """

    async def test_schema_update_with_migrations_and_rollback(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
        car_accord_main: Node,
        person_john_main: Node,
    ) -> None:
        """Test full schema update flow with migrations and rollback.

        This test mimics the actual /load schema endpoint behavior:
        1. Start with existing schema (TestCar/TestPerson with 'owner' relationship)
        2. Create instance data with the relationship populated
        3. Update schema: remove relationship (state=absent), add attribute with default
        4. Run schema_apply_migrations() with same `at` timestamp
        5. Verify: relationship removed from schema, new attribute has default value
        6. Run rollback
        7. Verify: schema reverted (load from DB and compare to original)
        8. Verify: data still accessible
        """
        # Step 1 & 2: Data already created by fixtures (car_accord_main has owner relationship to person)
        # Verify the relationship exists
        loaded_car = await NodeManager.get_one(db=db, id=car_accord_main.id)
        owner = await loaded_car.owner.get_peer(db=db)
        assert owner is not None, "Car should have an owner"
        assert owner.id == person_john_main.id, "Owner should be John"

        # Save schema to DB and reload to ensure IDs are set (fixtures may only register in memory)
        current_schema = registry.schema.get_schema_branch(name=default_branch.name)
        await registry.schema.load_schema_to_db(schema=current_schema, branch=default_branch, db=db, at=Timestamp())
        # reloaded_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        # registry.schema.set_schema_branch(name=default_branch.name, schema=reloaded_schema)

        # Step 3: Capture original state, prepare updated schema
        original_schema_branch = registry.schema.get_schema_branch(name=default_branch.name)
        original_schema_copy = original_schema_branch.duplicate()
        original_car_attrs = {attr.name for attr in original_schema_branch.get(name="TestCar").attributes}

        # Get schema objects and their IDs for the update
        car_schema = original_schema_branch.get(name="TestCar")
        owner_rel = car_schema.get_relationship(name="owner")

        # Create updated schema dict with:
        # - owner relationship marked as absent (with ID to identify it)
        # - new 'status' attribute with default value
        updated_schema_dict = {
            "version": "1.0",
            "nodes": [
                {
                    "id": car_schema.id,
                    "name": "Car",
                    "namespace": "Test",
                    "attributes": [
                        {"name": "name", "kind": "Text"},
                        {"name": "nbr_seats", "kind": "Number", "optional": True},
                        {"name": "color", "kind": "Text", "default_value": "#444444", "optional": True},
                        {"name": "is_electric", "kind": "Boolean", "optional": True},
                        {"name": "transmission", "kind": "Text", "optional": True},
                        # New attribute with default value
                        {"name": "status", "kind": "Text", "optional": True, "default_value": "available"},
                    ],
                    "relationships": [
                        {
                            "id": owner_rel.id,
                            "name": "owner",
                            "peer": "TestPerson",
                            "kind": "Attribute",
                            "cardinality": "one",
                            "optional": True,
                            "state": "absent",  # Mark for deletion
                        },
                    ],
                },
            ],
        }

        # Load updated schema using the standard flow
        updated_schema_branch = original_schema_branch.duplicate()
        updated_schema_branch.load_schema(schema=SchemaRoot(**updated_schema_dict))
        # updated_schema_branch.process()

        # Get diff and validate to generate migrations
        diff = original_schema_branch.diff(other=updated_schema_branch)
        validation_result = original_schema_branch.validate_update(other=updated_schema_branch, diff=diff)

        # Verify we have migrations to run
        assert validation_result.migrations, "Should have migrations to apply"

        # Steps 3 & 4: Apply schema update and run migrations using SchemaUpdateCoordinator
        schema_update_at = Timestamp()

        coordinator = SchemaUpdateCoordinator(
            db=db,
            schema_manager=registry.schema,
            rollbacker=GraphRollbacker(db=db),
            migration_runner=SchemaUpdateMigrationRunner(executor=MigrationExecutor.DIRECT),
        )
        await coordinator.execute(
            branch=default_branch,
            origin_schema=original_schema_copy,
            rollback_schema=original_schema_copy,
            candidate_schema=updated_schema_branch,
            at=schema_update_at,
            diff=diff,
            migrations=validation_result.migrations,
            update_db=True,
            step_id=None,
        )

        # Step 5: Verify changes applied
        # - Relationship should be removed from schema
        updated_car_schema = registry.schema.get_node_schema(name="TestCar")
        with pytest.raises(ValueError, match="Unable to find the relationship owner"):
            updated_car_schema.get_relationship(name="owner")

        # - New attribute should exist in schema with default value
        status_attr_schema = updated_car_schema.get_attribute(name="status")
        assert status_attr_schema is not None, "New 'status' attribute should exist"
        assert status_attr_schema.default_value == "available", "Status should have default value 'available'"

        # Retrieve car instance and validate the relationship is removed and the attribute exists with the correct value
        loaded_car_after_migration = await NodeManager.get_one(db=db, id=car_accord_main.id)
        assert loaded_car_after_migration is not None, "Car should still exist after migration"

        # Verify relationship is removed
        with pytest.raises(ValueError, match="owner is not a relationship"):
            loaded_car_after_migration.get_relationship(name="owner")

        # Verify new attribute exists with default value
        status_attr = loaded_car_after_migration.get_attribute(name="status")
        assert status_attr.value == "available", (
            f"status should have default value 'available', got {status_attr.value}"
        )

        # Step 6: Run rollback
        await GraphRollbacker(db=db).rollback(
            target_branch=default_branch,
            ats=[schema_update_at],
            scope=RollbackScope.AT_TIMESTAMP,
        )

        # Step 7: Verify schema reverted by loading from DB and comparing to original
        # Load fresh schema from database (this verifies DB state was rolled back)
        rolled_back_schema_branch = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        registry.schema.set_schema_branch(name=default_branch.name, schema=rolled_back_schema_branch)

        # Compare rolled back schema to original
        rolled_back_car_schema = rolled_back_schema_branch.get(name="TestCar")

        # Verify relationship is restored
        assert rolled_back_car_schema.get_relationship(name="owner") is not None, (
            "owner relationship should be restored"
        )

        # Verify new attribute is gone (rolled back)
        rolled_back_car_attrs = {attr.name for attr in rolled_back_car_schema.attributes}
        assert rolled_back_car_attrs == original_car_attrs, (
            f"Car attributes should match original. Got {rolled_back_car_attrs}, expected {original_car_attrs}"
        )
        assert "status" not in rolled_back_car_attrs, "status attribute should be rolled back"

        # Step 8: Verify data still accessible
        loaded_car = await NodeManager.get_one(db=db, id=car_accord_main.id, prefetch_relationships=True)
        assert loaded_car is not None, "Car should still exist"
        assert loaded_car.name.value == "accord", "Car name should still be accessible"

        # Validate relationship exists again
        owner_rel = loaded_car.get_relationship(name="owner")
        owner_after_rollback = await owner_rel.get_peer(db=db)
        assert owner_after_rollback is not None, "owner relationship should be restored after rollback"
        assert owner_after_rollback.id == person_john_main.id, "Owner should still be John after rollback"

        # Verify status attribute is gone (rolled back)
        with pytest.raises(ValueError, match="status is not an attribute"):
            loaded_car.get_attribute(name="status")

    async def test_schema_update_rolls_back_on_post_write_process_failure(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: SchemaBranch,
    ) -> None:
        """Failures raised by schema.process() after the DB write must trigger rollback."""
        parent_child_schema_dict = {
            "generics": [
                {
                    "name": "Parent",
                    "namespace": "Testing",
                    "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                },
            ],
            "nodes": [
                {
                    "name": "Child",
                    "namespace": "Testing",
                    "inherit_from": ["TestingParent"],
                    "attributes": [{"name": "description", "kind": "Text", "optional": True}],
                },
            ],
        }
        seed_schema = register_core_models_schema.duplicate()
        seed_schema.load_schema(schema=SchemaRoot(**parent_child_schema_dict))
        seed_schema.process()
        registry.schema.set_schema_branch(name=default_branch.name, schema=seed_schema)
        await registry.schema.load_schema_to_db(schema=seed_schema, branch=default_branch, db=db, at=Timestamp())

        original_schema_branch = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        registry.schema.set_schema_branch(name=default_branch.name, schema=original_schema_branch)
        origin_schema_copy = original_schema_branch.duplicate()

        parent_generic = original_schema_branch.get(name="TestingParent")
        assert parent_generic.id is not None, "Generic should have a persisted id after load_schema_to_db"

        absent_generic_dict = {
            "version": "1.0",
            "generics": [
                {
                    "id": parent_generic.id,
                    "name": "Parent",
                    "namespace": "Testing",
                    "state": "absent",
                },
            ],
        }
        candidate_schema = original_schema_branch.duplicate()
        candidate_schema.load_schema(schema=SchemaRoot(**absent_generic_dict))
        candidate_schema.process()

        diff = original_schema_branch.diff(other=candidate_schema)
        assert "TestingParent" in diff.removed

        coordinator = SchemaUpdateCoordinator(
            db=db,
            schema_manager=registry.schema,
            rollbacker=GraphRollbacker(db=db),
            migration_runner=SchemaUpdateMigrationRunner(executor=MigrationExecutor.DIRECT),
        )
        with pytest.raises(ValueError, match="Unable to find the generic"):
            await coordinator.execute(
                branch=default_branch,
                origin_schema=origin_schema_copy,
                rollback_schema=origin_schema_copy,
                candidate_schema=candidate_schema,
                at=Timestamp(),
                diff=diff,
                update_db=True,
                step_id=None,
            )

        try:
            reloaded_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        except ValueError as exc:
            pytest.fail(
                "Rollback did not run: loading schema from DB after the coordinator exception still "
                f"raises {exc!r}. The coordinator must call _rollback and _restore_registry_state "
                "when schema.process() fails after the DB write."
            )

        assert reloaded_schema.has(name="TestingParent"), (
            "Rollback should have restored the TestingParent generic after the post-write process_inheritance failure."
        )
        assert reloaded_schema.has(name="TestingChild"), (
            "Rollback should leave TestingChild intact after the post-write process_inheritance failure."
        )

    async def test_schema_update_rolls_back_when_the_final_step_fails(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
        car_accord_main: Node,
    ) -> None:
        current_schema = registry.schema.get_schema_branch(name=default_branch.name)
        await registry.schema.load_schema_to_db(schema=current_schema, branch=default_branch, db=db, at=Timestamp())
        original_schema = registry.schema.get_schema_branch(name=default_branch.name)
        original_car_attributes = {attribute.name for attribute in original_schema.get(name="TestCar").attributes}
        origin_schema = original_schema.duplicate()

        candidate_schema = original_schema.duplicate()
        new_car_schema = candidate_schema.get_node(name="TestCar").duplicate()
        new_car_schema.attributes.append(
            AttributeSchema(name="status", kind="Text", optional=True, default_value="available")
        )
        candidate_schema.set(name="TestCar", schema=new_car_schema)
        candidate_schema.process()
        diff = original_schema.diff(other=candidate_schema)
        validation_result = original_schema.validate_update(other=candidate_schema, diff=diff)
        assert [migration.migration_name for migration in validation_result.migrations] == ["node.attribute.add"]

        final_step_calls: list[str] = []

        async def failing_final_step() -> None:
            final_step_calls.append("final_step")
            raise RuntimeError(FINAL_STEP_ERROR)

        coordinator = SchemaUpdateCoordinator(
            db=db,
            schema_manager=registry.schema,
            rollbacker=GraphRollbacker(db=db),
            migration_runner=SchemaUpdateMigrationRunner(executor=MigrationExecutor.DIRECT),
        )
        with pytest.raises(RuntimeError, match=rf"^{FINAL_STEP_ERROR}$"):
            await coordinator.execute(
                branch=default_branch,
                origin_schema=origin_schema,
                rollback_schema=origin_schema,
                candidate_schema=candidate_schema,
                at=Timestamp(),
                diff=diff,
                migrations=validation_result.migrations,
                limit=diff.all,
                update_db=True,
                step_id=None,
                final_step=failing_final_step,
            )

        assert final_step_calls == ["final_step"]
        registry_car_schema = registry.schema.get_schema_branch(name=default_branch.name).get(name="TestCar")
        assert {attribute.name for attribute in registry_car_schema.attributes} == original_car_attributes
        reloaded_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        assert {
            attribute.name for attribute in reloaded_schema.get(name="TestCar").attributes
        } == original_car_attributes
        loaded_car = await NodeManager.get_one(db=db, id=car_accord_main.id)
        assert loaded_car is not None
        with pytest.raises(ValueError, match=r"^status is not an attribute of TestCar$"):
            loaded_car.get_attribute(name="status")

    async def test_schema_update_whose_workflow_migrations_have_no_context_is_refused_before_any_write(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
        car_accord_main: Node,
    ) -> None:
        current_schema = registry.schema.get_schema_branch(name=default_branch.name)
        await registry.schema.load_schema_to_db(schema=current_schema, branch=default_branch, db=db, at=Timestamp())
        original_schema = registry.schema.get_schema_branch(name=default_branch.name)
        original_car_attributes = {attribute.name for attribute in original_schema.get(name="TestCar").attributes}
        origin_schema = original_schema.duplicate()

        candidate_schema = original_schema.duplicate()
        new_car_schema = candidate_schema.get_node(name="TestCar").duplicate()
        new_car_schema.attributes.append(
            AttributeSchema(name="status", kind="Text", optional=True, default_value="available")
        )
        candidate_schema.set(name="TestCar", schema=new_car_schema)
        candidate_schema.process()
        diff = original_schema.diff(other=candidate_schema)
        validation_result = original_schema.validate_update(other=candidate_schema, diff=diff)
        assert [migration.migration_name for migration in validation_result.migrations] == ["node.attribute.add"]
        workflow = WorkflowRecorder()
        coordinator = SchemaUpdateCoordinator(
            db=db,
            schema_manager=registry.schema,
            rollbacker=GraphRollbacker(db=db),
            migration_runner=SchemaUpdateMigrationRunner(executor=MigrationExecutor.WORKFLOW, workflow=workflow),
        )

        with pytest.raises(RuntimeError, match=rf"^{MISSING_CONTEXT_ERROR}$"):
            await coordinator.execute(
                branch=default_branch,
                origin_schema=origin_schema,
                rollback_schema=origin_schema,
                candidate_schema=candidate_schema,
                at=Timestamp(),
                diff=diff,
                migrations=validation_result.migrations,
                limit=diff.all,
                update_db=True,
                step_id=None,
            )

        assert workflow.calls == []
        registry_car_schema = registry.schema.get_schema_branch(name=default_branch.name).get(name="TestCar")
        assert {attribute.name for attribute in registry_car_schema.attributes} == original_car_attributes
        reloaded_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        assert {
            attribute.name for attribute in reloaded_schema.get(name="TestCar").attributes
        } == original_car_attributes

    async def test_schema_update_with_a_node_scope_migrates_only_the_nodes_of_the_scope(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
        person_john_main: Node,
    ) -> None:
        await store_registered_schema(db=db, branch=default_branch)
        await create_car(db=db, branch=default_branch, name="accord", owner=person_john_main)
        window_start = Timestamp()
        car_in_window = await create_car(db=db, branch=default_branch, name="civic", owner=person_john_main)
        window_end = Timestamp()
        await create_car(db=db, branch=default_branch, name="prius", owner=person_john_main)
        update = build_car_attribute_update(branch=default_branch, attribute_name="status")
        at = Timestamp()

        await build_direct_coordinator(db=db).execute(
            branch=default_branch,
            origin_schema=update.origin_schema,
            rollback_schema=update.origin_schema,
            candidate_schema=update.candidate_schema,
            at=at,
            diff=update.diff,
            migrations=update.migrations,
            limit=update.diff.all,
            update_db=True,
            step_id=None,
            node_scope=CreatedNodesScope(
                branches=[default_branch.name, GLOBAL_BRANCH_NAME], created_from=window_start, created_to=window_end
            ),
        )

        assert await changed_node_ids(db=db, kinds=[CAR_KIND], at=at) == {CAR_KIND: {car_in_window.id}}
        migrated_car = await NodeManager.get_one(db=db, id=car_in_window.id, branch=default_branch)
        assert migrated_car is not None
        assert migrated_car.get_attribute(name="status").value == "available"
        reloaded_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        assert car_attribute_names(schema=reloaded_schema) == car_attribute_names(schema=update.origin_schema) | {
            "status"
        }
        await verify_graph(db=db, kinds=[CAR_KIND])

    async def test_schema_update_given_an_earlier_timestamp_keeps_the_metadata_from_before_that_timestamp(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
        car_accord_main: Node,
    ) -> None:
        await store_registered_schema(db=db, branch=default_branch)
        before = await get_node_vertex_metadata(db=db, node_uuid=car_accord_main.id)
        first_at = Timestamp()
        await add_car_attribute(db=db, branch=default_branch, attribute_name="smell", at=first_at, operation_ats=[])
        second_at = Timestamp()

        await add_car_attribute(
            db=db, branch=default_branch, attribute_name="taste", at=second_at, operation_ats=[first_at]
        )

        assert await get_node_vertex_metadata(db=db, node_uuid=car_accord_main.id) == VertexMetadata(
            updated_at=second_at.to_string(),
            updated_by=MIGRATION_USER_ID,
            previous_updated_at=before.updated_at,
            previous_updated_by=before.updated_by,
        )
        await verify_graph(db=db, kinds=[CAR_KIND])

    async def test_migration_runner_writes_no_schema_and_changes_no_registry_schema_and_no_branch_hash(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_schema_db: None,
        car_accord_main: Node,
    ) -> None:
        await store_registered_schema(db=db, branch=default_branch)
        default_branch.update_schema_hash()
        await default_branch.save(db=db)
        update = build_car_attribute_update(branch=default_branch, attribute_name="status")
        registry_schema_hash = registry.schema.get_schema_branch(name=default_branch.name).get_hash()
        stored_branch = await Branch.get_by_name(db=db, name=default_branch.name)
        at = Timestamp()

        result = await SchemaUpdateMigrationRunner(executor=MigrationExecutor.DIRECT).run(
            branch=default_branch,
            origin_schema=update.origin_schema,
            candidate_schema=update.candidate_schema,
            at=at,
            migrations=update.migrations,
            context=None,
            user_id=MIGRATION_USER_ID,
            step_id=None,
            node_scope=None,
            operation_ats=[],
        )

        assert result == ([], None)
        assert await changed_node_ids(db=db, kinds=[CAR_KIND], at=at) == {CAR_KIND: {car_accord_main.id}}
        assert registry.schema.get_schema_branch(name=default_branch.name).get_hash() == registry_schema_hash
        reloaded_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        assert car_attribute_names(schema=reloaded_schema) == car_attribute_names(schema=update.origin_schema)
        branch_after = await Branch.get_by_name(db=db, name=default_branch.name)
        assert stored_branch.schema_hash is not None
        assert (branch_after.schema_hash, branch_after.schema_changed_at) == (
            stored_branch.schema_hash,
            stored_branch.schema_changed_at,
        )
        assert (default_branch.schema_hash, default_branch.schema_changed_at) == (
            stored_branch.schema_hash,
            stored_branch.schema_changed_at,
        )
        await verify_graph(db=db, kinds=[CAR_KIND])
