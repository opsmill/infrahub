"""Source-branch node-kind migration matrix test.

The diff branch loads a schema file that renames a kind (TestCar -> Test2NewCar)
before staging every change type. When merged, the migration lands on the default
branch, all TestCar nodes become Test2NewCar, and the branch-side data changes
are applied on top.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from tests.component.core.diff.merge._main_data import (
    car_person_schema_with_manufacturer,
    create_car_with_driver,
    create_car_with_manufacturer,
    create_car_with_properties_to_clear,
    create_car_without_manufacturer,
    create_manufacturer,
    create_tagged_car,
)
from tests.component.core.diff.merge._matrix_setup import stage_all_change_types
from tests.component.core.diff.merge._validators import (
    validate_added_node,
    validate_added_relationship,
    validate_cleared_attribute_property,
    validate_cleared_attribute_value,
    validate_cleared_relationship_property,
    validate_deleted_node,
    validate_deleted_relationship,
    validate_rolled_back_added_node,
    validate_updated_attribute_property,
    validate_updated_attribute_value,
    validate_updated_relationship_property,
)
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.schema_load import store_default_branch_schema

from .helpers import merge_with_the_components_of_a_merge, roll_back_completed_merge

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


@pytest.fixture
async def car_person_schema(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> SchemaBranch:
    """Overrides the shared fixture with the schema of the matrix tests, which adds a manufacturer and tags to the car."""
    return registry.schema.register_schema(schema=car_person_schema_with_manufacturer(), branch=default_branch.name)


def _renamed_car_file(*, car_id: str) -> dict[str, Any]:
    """Return a schema file that renames ``TestCar`` to ``Test2NewCar`` and moves the relationships that name it.

    Args:
        car_id: The ID of the stored kind, which makes the load rename that kind.

    """
    schema_root = car_person_schema_with_manufacturer()
    schema_root.version = "1.0"
    for node in schema_root.nodes:
        if node.kind == "TestCar":
            node.id = car_id
            node.name = "NewCar"
            node.namespace = "Test2"
        for relationship in node.relationships:
            if relationship.peer == "TestCar":
                relationship.peer = "Test2NewCar"
    return schema_root.model_dump(exclude_unset=True)


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
async def test_source_branch_migration(
    db: InfrahubDatabase,
    default_branch: Branch,
    dependency_provider: Provider,
    person_john_main: Node,
    person_jane_main: Node,
    person_alfred_main: Node,
    car_accord_main: Node,
    car_camry_main: Node,
    car_yaris_main: Node,
) -> None:
    manufacturer_toyota_main = await create_manufacturer(db=db, branch=default_branch, name="Toyota")
    car_no_manufacturer_main = await create_car_without_manufacturer(
        db=db, branch=default_branch, owner=person_john_main
    )
    car_tagged_main = await create_tagged_car(db=db, branch=default_branch, owner=person_john_main)
    car_with_manufacturer_main = await create_car_with_manufacturer(
        db=db, branch=default_branch, owner=person_john_main, manufacturer=manufacturer_toyota_main
    )
    car_prop_cleared_main = await create_car_with_properties_to_clear(
        db=db, branch=default_branch, owner=person_john_main, driver=person_jane_main, source=person_alfred_main
    )
    car_driver_main = await create_car_with_driver(
        db=db, branch=default_branch, owner=person_john_main, driver=person_jane_main
    )
    # The test renames a kind by the ID of its stored schema and reloads the schema from the database itself, so the whole schema is stored.
    await store_default_branch_schema(db=db, default_branch=default_branch)
    branch = await create_branch(db=db, branch_name="matrix-src-migration")

    car_schema = registry.schema.get_node_schema(name="TestCar", branch=branch.name, duplicate=False)
    await load_schema_file(db=db, branch=branch, schema_file=_renamed_car_file(car_id=car_schema.get_id()))

    # After migration, existing TestCar nodes are Test2NewCar on the branch.
    # Stage every change type against the migrated kind.
    contexts = await stage_all_change_types(
        db=db,
        branch=branch,
        person_john=person_john_main,
        person_jane=person_jane_main,
        person_alfred=person_alfred_main,
        car_accord=car_accord_main,
        car_camry=car_camry_main,
        car_yaris=car_yaris_main,
        car_prop_cleared=car_prop_cleared_main,
        car_driver=car_driver_main,
        manufacturer_toyota=manufacturer_toyota_main,
        car_no_manufacturer=car_no_manufacturer_main,
        car_with_manufacturer=car_with_manufacturer_main,
        car_tagged=car_tagged_main,
        added_node_kind="Test2NewCar",
    )
    # Post-merge, active TestCars on main becomes Test2NewCars
    assert contexts.added_node
    contexts.added_node.expected_kind = "Test2NewCar"
    # Test2NewCars deleted on the source, cause the corresponding TestCar to be deleted on main
    assert contexts.deleted_node
    contexts.deleted_node.expected_kind = "TestCar"

    coordinator = await get_component_registry().get_component(DiffCoordinator, db=db, branch=branch)
    enriched_diff = await coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
    assert not enriched_diff.get_all_conflicts(), (
        f"source migration should be conflict-free; got {enriched_diff.get_all_conflicts()}"
    )

    merge = await merge_with_the_components_of_a_merge(
        compare_before_merge=True,
        db=db,
        branch=branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id="merge-user",
    )
    merge_at = merge.merge_at

    # Reload main schema so NodeManager uses the migrated kind.
    updated_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    registry.schema.set_schema_branch(name=default_branch.name, schema=updated_schema)

    await validate_added_node(db=db, branch=default_branch, ctx=contexts.added_node, merge_at=merge_at)
    await validate_deleted_node(db=db, branch=default_branch, ctx=contexts.deleted_node, merge_at=merge_at)
    for uav_ctx in contexts.updated_attribute_values:
        await validate_updated_attribute_value(db=db, branch=default_branch, ctx=uav_ctx, merge_at=merge_at)
    if contexts.cleared_attribute_value:
        await validate_cleared_attribute_value(
            db=db, branch=default_branch, ctx=contexts.cleared_attribute_value, merge_at=merge_at
        )
    for ar in contexts.added_relationships:
        await validate_added_relationship(db=db, branch=default_branch, ctx=ar, merge_at=merge_at)
    for dr in contexts.deleted_relationships:
        await validate_deleted_relationship(db=db, branch=default_branch, ctx=dr)
    for ap in contexts.updated_attribute_properties:
        await validate_updated_attribute_property(db=db, branch=default_branch, ctx=ap, merge_at=merge_at)
    for cap in contexts.cleared_attribute_properties:
        await validate_cleared_attribute_property(db=db, branch=default_branch, ctx=cap, merge_at=merge_at)
    for rp in contexts.updated_relationship_properties:
        await validate_updated_relationship_property(db=db, branch=default_branch, ctx=rp, merge_at=merge_at)
    for crp in contexts.cleared_relationship_properties:
        await validate_cleared_relationship_property(db=db, branch=default_branch, ctx=crp, merge_at=merge_at)

    await verify_graph(db=db)

    # Rollback reverts both the data changes and the migration.
    await roll_back_completed_merge(db=db, default_branch=default_branch, merge=merge)

    # After rollback, schema on default_branch reverts to TestCar.
    rolled_back_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    registry.schema.set_schema_branch(name=default_branch.name, schema=rolled_back_schema)

    # added_node is gone; original cars are TestCar again.
    await validate_rolled_back_added_node(db=db, branch=default_branch, ctx=contexts.added_node)
    accord_after = await NodeManager.get_one(db=db, branch=default_branch, id=car_accord_main.id)
    assert accord_after is not None
    assert accord_after.get_kind() == "TestCar"
    camry_after = await NodeManager.get_one(db=db, branch=default_branch, id=car_camry_main.id)
    assert camry_after is not None
    assert camry_after.get_kind() == "TestCar"
    assert accord_after.color.value == car_accord_main.color.value

    await verify_graph(db=db)
