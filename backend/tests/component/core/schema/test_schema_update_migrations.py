"""The migrations of a schema update that adds an attribute to the car kind, run in the process that applies it."""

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
from infrahub.core.schema.attribute_schema import AttributeSchema
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from tests.component.core.migrations.schema.metadata_helpers import VertexMetadata, get_node_vertex_metadata
from tests.component.core.migrations.schema.schema_load_helpers import store_schema_ids
from tests.component.core.migrations.schema.selection_dataset import changed_node_ids
from tests.helpers.schema_load import build_direct_coordinator

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo
    from infrahub.core.schema import SchemaRoot
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

CAR_KIND = "TestCar"
MIGRATION_USER_ID = "migration-user"


@dataclass(frozen=True)
class CarAttributeUpdate:
    """A schema update that adds one optional text attribute with a default value to the car kind."""

    origin_schema: SchemaBranch
    candidate_schema: SchemaBranch
    diff: SchemaDiff
    migrations: list[SchemaUpdateMigrationInfo]


def _build_car_attribute_update(branch: Branch, attribute_name: str) -> CarAttributeUpdate:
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


async def _add_car_attribute(
    db: InfrahubDatabase, branch: Branch, attribute_name: str, at: Timestamp, operation_ats: Sequence[Timestamp]
) -> None:
    """Add the attribute to the car kind at `at`, as a schema update that was given the earlier timestamps."""
    update = _build_car_attribute_update(branch=branch, attribute_name=attribute_name)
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


async def _create_car(db: InfrahubDatabase, branch: Branch, name: str, owner: Node) -> Node:
    car = await Node.init(db=db, schema=CAR_KIND, branch=branch)
    await car.new(db=db, name=name, nbr_seats=5, is_electric=False, owner=owner.id)
    await car.save(db=db)
    return car


@pytest.fixture
async def car_person_schema(
    default_branch: Branch, register_internal_models_schema: SchemaBranch, car_person_schema_unregistered: SchemaRoot
) -> SchemaBranch:
    """The car and person schema, registered over the internal schema that a schema update stores its kinds with."""
    return registry.schema.register_schema(schema=car_person_schema_unregistered, branch=default_branch.name)


def _car_attribute_names(schema: SchemaBranch) -> set[str]:
    return {attribute.name for attribute in schema.get(name=CAR_KIND).attributes}


async def test_schema_update_with_a_node_scope_migrates_only_the_nodes_of_the_scope(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    person_john_main: Node,
) -> None:
    await store_schema_ids(db=db, default_branch=default_branch)
    await _create_car(db=db, branch=default_branch, name="accord", owner=person_john_main)
    window_start = Timestamp()
    car_in_window = await _create_car(db=db, branch=default_branch, name="civic", owner=person_john_main)
    window_end = Timestamp()
    await _create_car(db=db, branch=default_branch, name="prius", owner=person_john_main)
    update = _build_car_attribute_update(branch=default_branch, attribute_name="status")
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
    assert _car_attribute_names(schema=reloaded_schema) == _car_attribute_names(schema=update.origin_schema) | {
        "status"
    }
    await verify_graph(db=db, kinds=[CAR_KIND])


async def test_schema_update_given_an_earlier_timestamp_keeps_the_metadata_from_before_that_timestamp(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    car_accord_main: Node,
) -> None:
    await store_schema_ids(db=db, default_branch=default_branch)
    before = await get_node_vertex_metadata(db=db, node_uuid=car_accord_main.id)
    first_at = Timestamp()
    await _add_car_attribute(db=db, branch=default_branch, attribute_name="smell", at=first_at, operation_ats=[])
    second_at = Timestamp()

    await _add_car_attribute(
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
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    car_accord_main: Node,
) -> None:
    await store_schema_ids(db=db, default_branch=default_branch)
    default_branch.update_schema_hash()
    await default_branch.save(db=db)
    update = _build_car_attribute_update(branch=default_branch, attribute_name="status")
    registry_schema_hash = registry.schema.get_schema_branch(name=default_branch.name).get_hash()
    stored_branch = await Branch.get_by_name(db=db, name=default_branch.name)
    at = Timestamp()

    result = await SchemaUpdateMigrationRunner(
        executor=MigrationExecutor.DIRECT, record_store=build_schema_change_repository(db=db)
    ).run(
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
    assert _car_attribute_names(schema=reloaded_schema) == _car_attribute_names(schema=update.origin_schema)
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
