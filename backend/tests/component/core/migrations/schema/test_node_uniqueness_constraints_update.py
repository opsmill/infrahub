import uuid

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.schema.node_uniqueness_constraints_update import (
    NodeUniquenessConstraintsUpdateMigration,
)
from infrahub.core.migrations.shared import MigrationInput
from infrahub.core.node import Node
from infrahub.core.path import SchemaPath
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from tests.db_snapshot import DbSnapshotter
from tests.helpers.db_validation import assert_attribute_path_status
from tests.helpers.edge_timestamps import assert_edge_timestamps
from tests.helpers.nodes import create_node


def _make_schema_path(schema_kind: str) -> SchemaPath:
    return SchemaPath(
        path_type=SchemaPathType.NODE,
        schema_kind=schema_kind,
        field_name="uniqueness_constraints",
        property_name="uniqueness_constraints",
    )


@pytest.fixture
async def car_person_schema(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema_unregistered: SchemaRoot
) -> SchemaBranch:
    """Schema where nbr_seats is NOT in a uniqueness constraint — profiles include nbr_seats."""
    return registry.schema.register_schema(schema=car_person_schema_unregistered, branch=default_branch.name)


@pytest.fixture
async def car_person_schema_nbr_seats_in_constraint(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema_unregistered: SchemaRoot
) -> SchemaBranch:
    """Schema where nbr_seats IS in a uniqueness constraint — profiles exclude nbr_seats."""
    car_node = next(n for n in car_person_schema_unregistered.nodes if n.name == "Car")
    car_node.uniqueness_constraints = [["name__value", "nbr_seats__value"]]
    return registry.schema.register_schema(schema=car_person_schema_unregistered, branch=default_branch.name)


@pytest.fixture
async def car_profile1_main(db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch) -> Node:
    profile = await Node.init(db=db, schema="ProfileTestCar", branch=default_branch)
    await profile.new(db=db, profile_name="car-profile1", nbr_seats=5, is_electric=False)
    await profile.save(db=db)
    return profile


@pytest.fixture
async def car_profile1_no_nbr_seats(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema_nbr_seats_in_constraint: SchemaBranch
) -> Node:
    """Profile node created when nbr_seats is excluded from profiles (it's in a uniqueness constraint)."""
    profile = await Node.init(db=db, schema="ProfileTestCar", branch=default_branch)
    await profile.new(db=db, profile_name="car-profile1", is_electric=False)
    await profile.save(db=db)
    return profile


async def test_migration_attribute_added_to_uniqueness_constraint(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    car_profile1_main: Node,
) -> None:
    """Adding nbr_seats to a uniqueness constraint removes it from profile nodes."""
    await assert_attribute_path_status(
        db=db,
        node_label="ProfileTestCar",
        attr_name="nbr_seats",
        branch_name=default_branch.name,
        expected_status="active",
    )

    schema = registry.schema.get_schema_branch(name=default_branch.name)
    prev_car_schema = schema.get(name="TestCar")

    candidate_schema = schema.duplicate()
    new_car_schema = candidate_schema.get(name="TestCar")
    new_car_schema.uniqueness_constraints = [["name__value", "nbr_seats__value"]]

    migration = NodeUniquenessConstraintsUpdateMigration(
        previous_node_schema=prev_car_schema,
        new_node_schema=new_car_schema,
        schema_path=_make_schema_path("TestCar"),
    )

    execution_result = await migration.execute(migration_input=MigrationInput(db=db), branch=default_branch)

    assert not execution_result.errors
    assert execution_result.nbr_migrations_executed > 0
    await assert_attribute_path_status(
        db=db,
        node_label="ProfileTestCar",
        attr_name="nbr_seats",
        branch_name=default_branch.name,
        expected_status="deleted",
    )


async def test_migration_attribute_removed_from_uniqueness_constraint(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema_nbr_seats_in_constraint: SchemaBranch,
    car_profile1_no_nbr_seats: Node,
) -> None:
    """Removing nbr_seats from a uniqueness constraint adds it to profile nodes."""
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    prev_car_schema = schema.get(name="TestCar")

    candidate_schema = schema.duplicate()
    new_car_schema = candidate_schema.get(name="TestCar")
    new_car_schema.uniqueness_constraints = [["name__value"]]

    migration = NodeUniquenessConstraintsUpdateMigration(
        previous_node_schema=prev_car_schema,
        new_node_schema=new_car_schema,
        schema_path=_make_schema_path("TestCar"),
    )

    execution_result = await migration.execute(migration_input=MigrationInput(db=db), branch=default_branch)

    assert not execution_result.errors
    assert execution_result.nbr_migrations_executed > 0
    await assert_attribute_path_status(
        db=db,
        node_label="ProfileTestCar",
        attr_name="nbr_seats",
        branch_name=default_branch.name,
        expected_status="active",
    )


async def test_migration_no_change_when_optional_attr_not_affected(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    car_profile1_main: Node,
) -> None:
    """Uniqueness constraint changes that don't involve optional+support_profiles attrs produce no migrations."""
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    prev_car_schema = schema.get(name="TestCar")

    candidate_schema = schema.duplicate()
    new_car_schema = candidate_schema.get(name="TestCar")
    new_car_schema.uniqueness_constraints = [["name__value"]]

    migration = NodeUniquenessConstraintsUpdateMigration(
        previous_node_schema=prev_car_schema,
        new_node_schema=new_car_schema,
        schema_path=_make_schema_path("TestCar"),
    )

    execution_result = await migration.execute(migration_input=MigrationInput(db=db), branch=default_branch)

    assert not execution_result.errors
    assert execution_result.nbr_migrations_executed == 0


async def test_migration_no_change_for_schema_without_profile(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    car_profile1_main: Node,
) -> None:
    """Migration does nothing when the schema has generate_profile=False."""
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    prev_car_schema = schema.get(name="TestCar")

    candidate_schema = schema.duplicate()
    new_car_schema = candidate_schema.get(name="TestCar")
    new_car_schema.uniqueness_constraints = [["name__value", "nbr_seats__value"]]
    new_car_schema.generate_profile = False

    migration = NodeUniquenessConstraintsUpdateMigration(
        previous_node_schema=prev_car_schema,
        new_node_schema=new_car_schema,
        schema_path=_make_schema_path("TestCar"),
    )

    execution_result = await migration.execute(migration_input=MigrationInput(db=db), branch=default_branch)

    assert not execution_result.errors
    assert execution_result.nbr_migrations_executed == 0
    # Profile attribute should be untouched
    await assert_attribute_path_status(
        db=db,
        node_label="ProfileTestCar",
        attr_name="nbr_seats",
        branch_name=default_branch.name,
        expected_status="active",
    )


async def test_migration_edge_timestamps(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    car_profile1_main: Node,
) -> None:
    """Edges created/modified during migration use the 'at' timestamp."""
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    prev_car_schema = schema.get(name="TestCar")

    candidate_schema = schema.duplicate()
    new_car_schema = candidate_schema.get(name="TestCar")
    new_car_schema.uniqueness_constraints = [["name__value", "nbr_seats__value"]]

    snapshotter = DbSnapshotter(db)
    before_snapshot = await snapshotter.snapshot()

    at = Timestamp()

    migration = NodeUniquenessConstraintsUpdateMigration(
        previous_node_schema=prev_car_schema,
        new_node_schema=new_car_schema,
        schema_path=_make_schema_path("TestCar"),
    )
    execution_result = await migration.execute(migration_input=MigrationInput(db=db, at=at), branch=default_branch)

    assert not execution_result.errors
    after_snapshot = await snapshotter.snapshot()
    assert_edge_timestamps(before_snapshot, after_snapshot, at.to_string())


async def test_migration_unique_node_copy_of_an_inherited_attribute_leaves_the_profiles(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema_generics: SchemaRoot,
) -> None:
    """A node's own unique copy of an inherited attribute removes the attribute from the node's profiles.

    The copy has an ID that the inherited attribute never had, so its previous version is found by name.
    """
    await create_node(
        db=db, branch=default_branch, kind="ProfileTestElectricCar", profile_name="electric-profile1", color="#111111"
    )
    await assert_attribute_path_status(
        db=db,
        node_label="ProfileTestElectricCar",
        attr_name="color",
        branch_name=default_branch.name,
        expected_status="active",
    )

    schema = registry.schema.get_schema_branch(name=default_branch.name)
    prev_electric_car_schema = schema.get(name="TestElectricCar")
    prev_attr = prev_electric_car_schema.get_attribute(name="color")
    assert (prev_attr.inherited, prev_attr.id) == (True, None)

    candidate_schema = schema.duplicate()
    new_electric_car_schema = candidate_schema.get(name="TestElectricCar")
    new_attr = new_electric_car_schema.get_attribute(name="color")
    new_attr.inherited = False
    new_attr.id = str(uuid.uuid4())
    new_attr.source_attribute_id = None
    new_attr.unique = True
    new_electric_car_schema.uniqueness_constraints = [
        *(prev_electric_car_schema.uniqueness_constraints or []),
        ["color__value"],
    ]

    migration = NodeUniquenessConstraintsUpdateMigration(
        previous_node_schema=prev_electric_car_schema,
        new_node_schema=new_electric_car_schema,
        schema_path=_make_schema_path("TestElectricCar"),
    )

    execution_result = await migration.execute(migration_input=MigrationInput(db=db), branch=default_branch)

    assert not execution_result.errors
    assert execution_result.nbr_migrations_executed > 0
    await assert_attribute_path_status(
        db=db,
        node_label="ProfileTestElectricCar",
        attr_name="color",
        branch_name=default_branch.name,
        expected_status="deleted",
    )
