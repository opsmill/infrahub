"""Attributes with default values, then two node-kind/inheritance migrations, applied in sequence on one branch.

Schema-level default values are applied and reverted on merge/rollback.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import SYSTEM_USER_ID, MetadataOptions
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.metadata.query.node_metadata import NodeMetadataDefaultBranchQuery
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.attribute_schema import AttributeSchema
from infrahub.core.schema.generic_schema import GenericSchema
from infrahub.database.validation import verify_graph
from infrahub.exceptions import NodeNotFoundError, SchemaNotFoundError
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.schema_load import store_default_branch_schema
from tests.node_creation import create_and_save

from .helpers import merge_with_the_components_of_a_merge, roll_back_completed_merge

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


GAZ_CAR_ATTRIBUTES_WITH_DEFAULT_VALUES: dict[str, Any] = {
    "version": "1.0",
    "extensions": {
        "nodes": [
            {
                "kind": "TestGazCar",
                "attributes": [
                    {"name": "num_cupholders", "kind": "Number", "default_value": 15},
                    {"name": "is_cool", "kind": "Boolean", "default_value": False},
                    {"name": "nickname", "kind": "Text", "default_value": "car"},
                ],
            }
        ]
    },
}


def _electric_car_file(*, inherit_from: list[str], kind_id: str | None = None) -> dict[str, Any]:
    """Return a schema file that holds the electric car under its new name and namespace.

    Args:
        kind_id: The ID of the stored kind, which makes the load rename that kind.

    """
    definition: dict[str, Any] = {
        "name": "NewElectricCar",
        "namespace": "Test2",
        "display_label": "{{ name__value }} {{ color__value }}",
        "inherit_from": inherit_from,
        "default_filter": "name__value",
        "attributes": [{"name": "nbr_engine", "kind": "Number"}],
    }
    if kind_id is not None:
        definition["id"] = kind_id
    return {"version": "1.0", "nodes": [definition]}


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
async def test_diff_and_merge_with_default_values_migrated_node_kind_and_migrated_inheritance(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema_generics: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    # schema with multiple generics
    root_with_another_generic = SchemaRoot(
        generics=[
            GenericSchema(
                name="Vehicle",
                namespace="Test",
                attributes=[AttributeSchema(name="speed", kind="Text", optional=True)],
            )
        ]
    )
    registry.schema.register_schema(schema=root_with_another_generic, branch=default_branch.name)
    # The test renames a kind by the ID of its stored schema and reloads the schema from the database itself, so the whole schema is stored.
    await store_default_branch_schema(db=db, default_branch=default_branch)

    # initial data
    person_1 = await create_and_save(db=db, branch=default_branch, schema="TestPerson", name="One", height=171)
    person_2 = await create_and_save(db=db, branch=default_branch, schema="TestPerson", name="Two", height=172)
    person_3 = await create_and_save(db=db, branch=default_branch, schema="TestPerson", name="Three", height=173)
    await create_and_save(
        db=db, branch=default_branch, schema="TestGazCar", name="Gaz", nbr_seats=3, mpg=32, owner=person_1
    )
    e_car_1 = await create_and_save(
        db=db,
        branch=default_branch,
        schema="TestElectricCar",
        name="Eee",
        nbr_seats=4,
        nbr_engine=1,
        owner=person_2,
    )
    e_car_1_created_at = e_car_1._get_created_at()
    e_car_2 = await create_and_save(
        db=db,
        branch=default_branch,
        schema="TestElectricCar",
        name="Eee2",
        nbr_seats=5,
        nbr_engine=2,
        owner=person_3,
    )
    e_car_2_created_at = e_car_2._get_created_at()
    original_e_car_1_owner = person_2

    # new branch
    branch2 = await create_branch(db=db, branch_name="branch2")
    await load_schema_file(db=db, branch=branch2, schema_file=GAZ_CAR_ATTRIBUTES_WITH_DEFAULT_VALUES)

    # migrate TestElectricCar to be Test2NewElectricCar
    schema_branch = registry.schema.get_schema_branch(name=branch2.name)
    original_car_schema = schema_branch.get(name="TestElectricCar", duplicate=True)
    await load_schema_file(
        db=db,
        branch=branch2,
        schema_file=_electric_car_file(inherit_from=["TestCar", "CoreArtifactTarget"], kind_id=original_car_schema.id),
    )
    assert registry.schema.get_schema_branch(name=branch2.name).has(name="Test2NewElectricCar")

    # update car owner
    migrated_car = await NodeManager.get_one(db=db, branch=branch2, id=e_car_1.id)
    await migrated_car.owner.update(db=db, data=person_1.id)
    new_color = "#654321"
    migrated_car.color.value = new_color
    await migrated_car.save(db=db, user_id="branch-user")

    # migrate Test2NewElectricCar to inherit from TestVehicle
    await load_schema_file(
        db=db,
        branch=branch2,
        schema_file=_electric_car_file(inherit_from=["TestCar", "CoreArtifactTarget", "TestVehicle"]),
    )

    # delete a car
    migrated_car_to_delete = await NodeManager.get_one(db=db, branch=branch2, id=e_car_2.id)
    await migrated_car_to_delete.delete(db=db, user_id="branch-user-delete")

    merge = await merge_with_the_components_of_a_merge(
        compare_before_merge=True,
        db=db,
        branch=branch2,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id="merge-user",
    )
    merge_at = merge.merge_at

    updated_schema_branch = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    registry.schema.set_schema_branch(name=default_branch.name, schema=updated_schema_branch)
    car_schema_main = updated_schema_branch.get(name="Test2NewElectricCar", duplicate=False)
    assert "TestVehicle" in car_schema_main.inherit_from
    assert car_schema_main.id == original_car_schema.id
    with pytest.raises(SchemaNotFoundError):
        updated_schema_branch.get(name="TestElectricCar", duplicate=False)
    gaz_car_schema_main = updated_schema_branch.get(name="TestGazCar", duplicate=False)
    new_int_attr = gaz_car_schema_main.get_attribute(name="num_cupholders")
    assert new_int_attr.default_value == 15
    new_bool_attr = gaz_car_schema_main.get_attribute(name="is_cool")
    assert new_bool_attr.default_value is False
    new_str_attr = gaz_car_schema_main.get_attribute(name="nickname")
    assert new_str_attr.default_value == "car"

    retrieved_migrated_car = await NodeManager.get_one(db=db, branch=default_branch, id=e_car_1.id)
    assert retrieved_migrated_car.get_kind() == "Test2NewElectricCar"
    for attr_name in car_schema_main.attribute_names:
        if attr_name == "color":
            assert retrieved_migrated_car.color.value == new_color
        elif attr_name == "speed":
            assert retrieved_migrated_car.speed is not None
            assert not hasattr(e_car_1, "speed")
        else:
            assert getattr(retrieved_migrated_car, attr_name).value == getattr(e_car_1, attr_name).value
    retrieved_owner_rels = await retrieved_migrated_car.owner.get_relationships(db=db)
    assert {r.get_peer_id() for r in retrieved_owner_rels} == {person_1.id}
    with pytest.raises(SchemaNotFoundError):
        await NodeManager.query(db=db, branch=default_branch, schema="TestElectricCar")
    # try to get deleted node
    with pytest.raises(NodeNotFoundError):
        await NodeManager.get_one(db=db, branch=branch2, id=e_car_2.id, raise_on_error=True)

    # Validate node-level metadata on migrated car after merge
    migrated_car_with_metadata = await NodeManager.get_one(
        db=db,
        branch=default_branch,
        id=e_car_1.id,
        include_metadata=MetadataQueryOptions(
            node_level=MetadataOptions.USER_TIMESTAMPS,
            attribute_level=MetadataOptions.USER_TIMESTAMPS,
            relationship_level=MetadataOptions.USER_TIMESTAMPS,
        ),
        prefetch_relationships=True,
    )
    # Node created_at is from first migration time (when the new kind was created on branch)
    assert migrated_car_with_metadata._get_created_at() == e_car_1_created_at
    assert migrated_car_with_metadata._get_created_by() == SYSTEM_USER_ID
    # The last change of the node on the branch is the attribute that its new generic gave it
    assert migrated_car_with_metadata._get_updated_at() == merge_at
    assert migrated_car_with_metadata._get_updated_by() == SYSTEM_USER_ID

    # Validate attribute-level metadata on migrated car after merge
    # Color attribute was updated by branch-user
    assert migrated_car_with_metadata.color._get_created_at() == e_car_1_created_at
    assert migrated_car_with_metadata.color._get_created_by() == SYSTEM_USER_ID
    assert migrated_car_with_metadata.color._get_updated_at() == merge_at
    assert migrated_car_with_metadata.color._get_updated_by() == "branch-user"

    # Other attributes should have migration1 created_at, updated_at from last migration
    assert migrated_car_with_metadata.name._get_created_at() == e_car_1_created_at
    assert migrated_car_with_metadata.name._get_created_by() == SYSTEM_USER_ID
    assert migrated_car_with_metadata.name._get_updated_at() == e_car_1_created_at
    assert migrated_car_with_metadata.name._get_updated_by() == SYSTEM_USER_ID

    # Validate relationship-level metadata on migrated car after merge
    # Owner relationship was updated by branch-user
    owner_rel = await migrated_car_with_metadata.owner.get(db=db)
    assert owner_rel._get_created_at() == merge_at
    assert owner_rel._get_created_by() == "branch-user"
    assert owner_rel._get_updated_at() == merge_at
    assert owner_rel._get_updated_by() == "branch-user"

    # Validate metadata on deleted car using NodeMetadataDefaultBranchQuery
    node_metadata_query = await NodeMetadataDefaultBranchQuery.init(
        db=db,
        branch=default_branch,
        node_uuids=[e_car_2.id],
    )
    await node_metadata_query.execute(db=db)
    node_metadatas = node_metadata_query.get_metadatas()
    assert len(node_metadatas) == 1

    deleted_car_meta = node_metadatas[0]
    assert deleted_car_meta.uuid == e_car_2.id
    assert deleted_car_meta.is_deleted is True
    # Deleted car should have migration1 created_at, updated_at from branch user delete
    assert deleted_car_meta.created_at == e_car_2_created_at
    assert deleted_car_meta.created_by == SYSTEM_USER_ID
    assert deleted_car_meta.updated_at == merge_at
    assert deleted_car_meta.updated_by == "branch-user-delete"

    # Validate deleted car's attributes metadata
    for attr in deleted_car_meta.attributes:
        assert attr.is_deleted is True
        assert attr.created_at == e_car_2_created_at
        assert attr.created_by == SYSTEM_USER_ID
        assert attr.updated_at == merge_at
        assert attr.updated_by == "branch-user-delete"

    # Validate deleted car's relationships metadata
    for rel in deleted_car_meta.relationships:
        assert rel.is_deleted is True
        assert rel.created_at == e_car_2_created_at
        assert rel.created_by == SYSTEM_USER_ID
        assert rel.updated_at == merge_at
        assert rel.updated_by == "branch-user-delete"

    await verify_graph(db=db)

    await roll_back_completed_merge(db=db, default_branch=default_branch, merge=merge)

    rolled_back_schema_branch = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    registry.schema.set_schema_branch(name=default_branch.name, schema=rolled_back_schema_branch)
    car_schema_main = rolled_back_schema_branch.get(name="TestElectricCar", duplicate=False)
    assert "TestVehicle" not in car_schema_main.inherit_from
    with pytest.raises(SchemaNotFoundError):
        rolled_back_schema_branch.get(name="Test2NewElectricCar", duplicate=False)
    gaz_car_schema_main = rolled_back_schema_branch.get(name="TestGazCar", duplicate=False)
    attribute_names = gaz_car_schema_main.attribute_names
    assert "num_cupholders" not in attribute_names
    assert "is_cool" not in attribute_names
    assert "nickname" not in attribute_names
    retrieved_unmigrated_car = await NodeManager.get_one(db=db, branch=default_branch, id=e_car_1.id)
    assert retrieved_unmigrated_car.get_kind() == "TestElectricCar"
    assert retrieved_unmigrated_car.color.value == e_car_1.color.value
    retrieved_owner_rels = await retrieved_unmigrated_car.owner.get_relationships(db=db)
    assert {r.get_peer_id() for r in retrieved_owner_rels} == {original_e_car_1_owner.id}
    with pytest.raises(SchemaNotFoundError):
        await NodeManager.query(db=db, branch=default_branch, schema="Test2NewElectricCar")
    # get undeleted node
    undeleted_car = await NodeManager.get_one(db=db, branch=default_branch, id=e_car_2.id)
    assert undeleted_car.get_kind() == "TestElectricCar"

    # Validate node-level metadata after rollback for e_car_1
    rolled_back_car_with_metadata = await NodeManager.get_one(
        db=db,
        branch=default_branch,
        id=e_car_1.id,
        include_metadata=MetadataQueryOptions(
            node_level=MetadataOptions.USER_TIMESTAMPS,
            attribute_level=MetadataOptions.USER_TIMESTAMPS,
            relationship_level=MetadataOptions.USER_TIMESTAMPS,
        ),
        prefetch_relationships=True,
    )
    # After rollback, should have original created_at and no user updates
    assert rolled_back_car_with_metadata._get_created_at() == e_car_1_created_at
    assert rolled_back_car_with_metadata._get_created_by() == SYSTEM_USER_ID
    assert rolled_back_car_with_metadata._get_updated_at() == e_car_1_created_at
    assert rolled_back_car_with_metadata._get_updated_by() == SYSTEM_USER_ID

    # Validate attribute-level metadata after rollback
    assert rolled_back_car_with_metadata.color._get_created_at() == e_car_1_created_at
    assert rolled_back_car_with_metadata.color._get_created_by() == SYSTEM_USER_ID
    assert rolled_back_car_with_metadata.color._get_updated_at() == e_car_1_created_at
    assert rolled_back_car_with_metadata.color._get_updated_by() == SYSTEM_USER_ID

    assert rolled_back_car_with_metadata.name._get_created_at() == e_car_1_created_at
    assert rolled_back_car_with_metadata.name._get_created_by() == SYSTEM_USER_ID
    assert rolled_back_car_with_metadata.name._get_updated_at() == e_car_1_created_at
    assert rolled_back_car_with_metadata.name._get_updated_by() == SYSTEM_USER_ID

    # Validate relationship-level metadata after rollback for e_car_1
    # After rollback, owner relationship should have original timestamps restored
    owner_rel_manager = rolled_back_car_with_metadata.get_relationship(name="owner")
    owner_rel = await owner_rel_manager.get(db=db)
    assert owner_rel._get_created_at() == e_car_1_created_at
    assert owner_rel._get_created_by() == SYSTEM_USER_ID
    assert owner_rel._get_updated_at() == e_car_1_created_at
    assert owner_rel._get_updated_by() == SYSTEM_USER_ID

    # Validate undeleted car (e_car_2) metadata after rollback
    undeleted_car_with_metadata = await NodeManager.get_one(
        db=db,
        branch=default_branch,
        id=e_car_2.id,
        include_metadata=MetadataQueryOptions(
            node_level=MetadataOptions.USER_TIMESTAMPS,
            attribute_level=MetadataOptions.USER_TIMESTAMPS,
            relationship_level=MetadataOptions.USER_TIMESTAMPS,
        ),
        prefetch_relationships=True,
    )
    # Should have original timestamps restored
    assert undeleted_car_with_metadata._get_created_at() == e_car_2_created_at
    assert undeleted_car_with_metadata._get_created_by() == SYSTEM_USER_ID
    assert undeleted_car_with_metadata._get_updated_at() == e_car_2_created_at
    assert undeleted_car_with_metadata._get_updated_by() == SYSTEM_USER_ID

    # Validate attribute metadata on undeleted car
    assert undeleted_car_with_metadata.color._get_created_at() == e_car_2_created_at
    assert undeleted_car_with_metadata.color._get_created_by() == SYSTEM_USER_ID
    assert undeleted_car_with_metadata.color._get_updated_at() == e_car_2_created_at
    assert undeleted_car_with_metadata.color._get_updated_by() == SYSTEM_USER_ID

    # Validate relationship metadata on undeleted car after rollback
    owner_rel_manager = undeleted_car_with_metadata.get_relationship(name="owner")
    owner_rel = await owner_rel_manager.get(db=db)
    assert owner_rel._get_created_at() == e_car_2_created_at
    assert owner_rel._get_created_by() == SYSTEM_USER_ID
    assert owner_rel._get_updated_at() == e_car_2_created_at
    assert owner_rel._get_updated_by() == SYSTEM_USER_ID

    await verify_graph(db=db)
