from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import HashableModelState, InfrahubKind, SchemaPathType
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.merge.cleared_value_resolver import ClearedValueResolver
from infrahub.core.merge.schema_analyzer import MergeSchemaAnalyzer
from infrahub.core.models import SchemaUpdateMigrationInfo
from infrahub.core.node import Node
from infrahub.core.path import SchemaPath
from infrahub.core.schema import AttributeSchema
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.dependencies.registry import get_component_registry


async def _get_schema_analyzer(
    db: InfrahubDatabase, source_branch: Branch, destination_branch: Branch
) -> MergeSchemaAnalyzer:
    component_registry = get_component_registry()
    diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=source_branch)
    return MergeSchemaAnalyzer(
        db=db,
        source_branch=source_branch,
        destination_branch=destination_branch,
        diff_repository=diff_repository,
        schema_manager=registry.schema,
        cleared_value_resolver=ClearedValueResolver(),
    )


async def test_merge_graph(
    db: InfrahubDatabase, default_branch: Branch, base_dataset_02: dict, register_core_models_schema: SchemaBranch
) -> None:
    branch1 = await Branch.get_by_name(name="branch1", db=db)
    at = Timestamp()
    component_registry = get_component_registry()
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch1)
    diff_merger = await component_registry.get_component(DiffMerger, db=db, branch=branch1)
    await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch1)
    await diff_merger.merge_graph(at=at)

    # Query all cars in MAIN, AFTER the merge
    cars = sorted(await NodeManager.query(schema="TestCar", db=db), key=lambda c: c.id)
    assert len(cars) == 3
    assert cars[0].id == "c1"
    assert cars[0].nbr_seats.value == 4
    assert cars[0].nbr_seats.is_protected is True
    assert cars[2].id == "c3"
    assert cars[2].name.value == "volt"

    # Query All cars in MAIN, BEFORE the merge
    cars = sorted(await NodeManager.query(schema="TestCar", at=base_dataset_02["time0"], db=db), key=lambda c: c.id)
    assert len(cars) == 2
    assert cars[0].id == "c1"
    assert cars[0].nbr_seats.value == 5
    assert cars[0].nbr_seats.is_protected is False

    # Query all cars in BRANCH1, AFTER the merge. BRANCH1 does not see c2, created on main after
    # BRANCH1 forked.
    cars = sorted(await NodeManager.query(schema="TestCar", branch=branch1, db=db), key=lambda c: c.id)
    assert [car.id for car in cars] == ["c1", "c3"]
    assert cars[1].name.value == "volt"

    # Query all cars in BRANCH1, BEFORE the merge — same isolated two-car view (still no c2).
    cars = sorted(
        await NodeManager.query(schema="TestCar", branch=branch1, at=base_dataset_02["time0"], db=db),
        key=lambda c: c.id,
    )
    assert [car.id for car in cars] == ["c1", "c3"]
    assert cars[0].nbr_seats.value == 4

    # It should be possible to merge a graph even without changes
    await diff_merger.merge_graph(at=at)


async def test_merge_graph_delete(
    db: InfrahubDatabase, default_branch: Branch, base_dataset_02: dict, register_core_models_schema: SchemaBranch
) -> None:
    branch1 = await Branch.get_by_name(name="branch1", db=db)
    component_registry = get_component_registry()
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch1)

    persons = sorted(await NodeManager.query(schema="TestPerson", db=db), key=lambda p: p.id)
    assert len(persons) == 3

    p3 = await NodeManager.get_one(id="p3", branch=branch1, db=db)
    await p3.delete(db=db)

    await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch1)
    diff_merger = await component_registry.get_component(DiffMerger, db=db, branch=branch1)
    await diff_merger.merge_graph(at=Timestamp())

    # Query all persons in MAIN, AFTER the merge
    persons = sorted(await NodeManager.query(schema="TestPerson", db=db), key=lambda p: p.id)
    assert len(persons) == 2
    assert {p.id for p in persons} == {"p1", "p2"}


async def test_merge_relationship_many(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    register_organization_schema: SchemaBranch,
) -> None:
    blue = await Node.init(db=db, schema=InfrahubKind.TAG, branch=default_branch)
    await blue.new(db=db, name="Blue", description="The Blue tag")
    await blue.save(db=db)

    red = await Node.init(db=db, schema=InfrahubKind.TAG, branch=default_branch)
    await red.new(db=db, name="red", description="The red tag")
    await red.save(db=db)

    yellow = await Node.init(db=db, schema=InfrahubKind.TAG, branch=default_branch)
    await yellow.new(db=db, name="yellow", description="The yellow tag")
    await yellow.save(db=db)

    org1 = await Node.init(db=db, schema="CoreOrganization", branch=default_branch)
    await org1.new(db=db, name="org1", tags=[blue])
    await org1.save(db=db)

    branch1 = await create_branch(branch_name="branch1", db=db)
    component_registry = get_component_registry()
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch1)

    org1_branch = await NodeManager.get_one(id=org1.id, branch=branch1, db=db)
    await org1_branch.tags.update(data=[blue, red], db=db)
    await org1_branch.save(db=db)

    org1_main = await NodeManager.get_one(id=org1.id, db=db)
    await org1_main.tags.update(data=[blue, yellow], db=db)
    await org1_main.save(db=db)

    await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch1)
    diff_merger = await component_registry.get_component(DiffMerger, db=db, branch=branch1)
    await diff_merger.merge_graph(at=Timestamp())

    org1_main = await NodeManager.get_one(id=org1.id, db=db)
    assert len(await org1_main.tags.get(db=db)) == 3


async def test_merge_relationship_one(
    db: InfrahubDatabase,
    person_tag_schema: None,
    default_branch: Branch,
    tag_blue_main: Node,
    tag_red_main: Node,
    tag_black_main: Node,
    person_jack_main: Node,
) -> None:
    await person_jack_main.primary_tag.update(db=db, data=[tag_blue_main])
    await person_jack_main.save(db=db)

    branch1 = await create_branch(db=db, branch_name="branch1")
    component_registry = get_component_registry()
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch1)

    person_jack_branch = await NodeManager.get_one(id=person_jack_main.id, branch=branch1, db=db)
    await person_jack_branch.primary_tag.update(db=db, data=[tag_red_main])
    await person_jack_branch.save(db=db)

    await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch1)
    diff_merger = await component_registry.get_component(DiffMerger, db=db, branch=branch1)
    await diff_merger.merge_graph(at=Timestamp())

    # check person on main
    fresh_jack_on_main = await NodeManager.get_one(db=db, id=person_jack_main.id)
    tag_rels = await fresh_jack_on_main.primary_tag.get_relationships(db=db)
    assert len(tag_rels) == 1
    assert tag_rels[0].peer_id == tag_red_main.id

    # update person on main
    await fresh_jack_on_main.primary_tag.update(db=db, data=[tag_black_main])
    await fresh_jack_on_main.save(db=db)
    refreshed_jack_on_main = await NodeManager.get_one(db=db, id=person_jack_main.id)
    tag_rels = await refreshed_jack_on_main.primary_tag.get_relationships(db=db)
    assert len(tag_rels) == 1
    assert tag_rels[0].peer_id == tag_black_main.id

    # check person on branch
    fresh_jack_on_branch = await NodeManager.get_one(db=db, branch=branch1, id=person_jack_main.id)
    tag_rels = await fresh_jack_on_branch.primary_tag.get_relationships(db=db)
    assert len(tag_rels) == 1
    assert tag_rels[0].peer_id == tag_red_main.id

    # update person on branch
    await fresh_jack_on_branch.primary_tag.update(db=db, data=[tag_black_main])
    await fresh_jack_on_branch.save(db=db)
    refreshed_jack_on_branch = await NodeManager.get_one(db=db, branch=branch1, id=person_jack_main.id)

    tag_rels = await refreshed_jack_on_branch.primary_tag.get_relationships(db=db)
    assert len(tag_rels) == 1
    assert tag_rels[0].peer_id == tag_black_main.id


async def test_merge_update_schema(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_schema_db: None,
    car_accord_main: Node,
    car_volt_main: Node,
    person_john_main: Node,
) -> None:
    schema_main = registry.schema.get_schema_branch(name=default_branch.name)
    await registry.schema.update_schema_branch(
        db=db, branch=default_branch, schema=schema_main, limit=["TestCar", "TestPerson"], update_db=True
    )

    branch2 = await create_branch(db=db, branch_name="branch2")

    # Update Schema in MAIN
    person_schema_main = schema_main.get(name="TestPerson")
    height_attr = person_schema_main.get_attribute(name="height")
    height_attr.state = HashableModelState.ABSENT
    person_schema_main.attributes.append(AttributeSchema(name="color", kind="Text", optional=True))
    schema_main.set(name="TestPerson", schema=person_schema_main)
    schema_main.process()
    await registry.schema.update_schema_branch(
        db=db, branch=default_branch, schema=schema_main, limit=["TestCar", "TestPerson"], update_db=True
    )

    # Update Schema in BRANCH
    schema_branch = registry.schema.get_schema_branch(name=branch2.name)
    schema_branch.duplicate()
    car_schema_branch = schema_main.get(name="TestCar")
    car_attribute_names = {attr.name: idx for idx, attr in enumerate(car_schema_branch.attributes)}
    car_schema_branch.attributes.pop(car_attribute_names["transmission"])

    car_schema_branch.attributes.append(AttributeSchema(name="4motion", kind="Boolean", default_value=False))
    schema_branch.set(name="TestCar", schema=car_schema_branch)
    schema_branch.process()
    await registry.schema.update_schema_branch(
        db=db, branch=branch2, schema=schema_branch, limit=["TestCar", "TestPerson"], update_db=True
    )
    schema_branch = registry.schema.get_schema_branch(name=branch2.name)

    component_registry = get_component_registry()
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch2)
    await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch2)
    schema_analyzer = await _get_schema_analyzer(db=db, source_branch=branch2, destination_branch=default_branch)
    migrations = await schema_analyzer.calculate_migrations(target_schema=schema_branch)
    assert sorted(migrations, key=lambda x: x.path.get_path()) == sorted(
        [
            SchemaUpdateMigrationInfo(
                path=SchemaPath(
                    path_type=SchemaPathType.ATTRIBUTE,
                    schema_kind="TestCar",
                    schema_id=None,
                    field_name="4motion",
                    property_name=None,
                ),
                migration_name="node.attribute.add",
            ),
            SchemaUpdateMigrationInfo(
                path=SchemaPath(
                    path_type=SchemaPathType.ATTRIBUTE,
                    schema_kind="TestCar",
                    schema_id=None,
                    field_name="transmission",
                    property_name=None,
                ),
                migration_name="node.attribute.remove",
            ),
            SchemaUpdateMigrationInfo(
                path=SchemaPath(
                    path_type=SchemaPathType.ATTRIBUTE,
                    schema_kind="TestPerson",
                    schema_id=None,
                    field_name="color",
                    property_name=None,
                ),
                migration_name="node.attribute.add",
            ),
            SchemaUpdateMigrationInfo(
                path=SchemaPath(
                    path_type=SchemaPathType.ATTRIBUTE,
                    schema_kind="TestPerson",
                    schema_id=None,
                    field_name="height",
                    property_name=None,
                ),
                migration_name="node.attribute.remove",
            ),
        ],
        key=lambda x: x.path.get_path(),
    )


async def test_source_validations_hold_the_branch_changes_with_their_migration_validators(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_schema_db: None,
    car_accord_main: Node,
    person_john_main: Node,
) -> None:
    schema_main = registry.schema.get_schema_branch(name=default_branch.name)
    await registry.schema.update_schema_branch(
        db=db, branch=default_branch, schema=schema_main, limit=["TestCar", "TestPerson"], update_db=True
    )
    branch2 = await create_branch(db=db, branch_name="branch2")

    schema_main = registry.schema.get_schema_branch(name=default_branch.name)
    car_schema_main = schema_main.get(name="TestCar")
    car_schema_main.attributes.append(AttributeSchema(name="serial", kind="Text", optional=False))
    schema_main.set(name="TestCar", schema=car_schema_main)
    schema_main.process()
    await registry.schema.update_schema_branch(
        db=db, branch=default_branch, schema=schema_main, limit=["TestCar"], update_db=True
    )

    schema_branch = registry.schema.get_schema_branch(name=branch2.name)
    person_schema_branch = schema_branch.get(name="TestPerson")
    height_attr = person_schema_branch.get_attribute(name="height")
    height_attr.unique = True
    height_attr.optional = False
    person_schema_branch.attributes.append(AttributeSchema(name="nickname", kind="Text", optional=False))
    schema_branch.set(name="TestPerson", schema=person_schema_branch)
    schema_branch.process()
    await registry.schema.update_schema_branch(
        db=db, branch=branch2, schema=schema_branch, limit=["TestPerson"], update_db=True
    )
    schema_analyzer = await _get_schema_analyzer(db=db, source_branch=branch2, destination_branch=default_branch)

    validations = await schema_analyzer.calculate_source_validations(
        target_schema=await schema_analyzer.get_candidate_schema(schemas_differ=True)
    )

    assert sorted(
        (
            validation.constraint_name,
            validation.path.schema_kind,
            validation.path.field_name,
            validation.path.property_name,
        )
        for validation in validations
    ) == [
        ("attribute.optional.update", "TestPerson", "height", "optional"),
        ("attribute.unique.update", "TestPerson", "height", "unique"),
        ("node.attribute.add", "TestPerson", "nickname", None),
        ("node.hierarchical.update", "CoreGroup", "hierarchical", "hierarchical"),
        ("node.uniqueness_constraints.update", "TestPerson", "uniqueness_constraints", "uniqueness_constraints"),
    ]
