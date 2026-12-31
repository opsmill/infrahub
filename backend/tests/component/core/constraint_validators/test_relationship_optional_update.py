import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import PathType, SchemaPathType
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.path import DataPath, SchemaPath
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.validators.model import SchemaConstraintValidatorRequest
from infrahub.core.validators.relationship.optional import RelationshipOptionalChecker
from infrahub.database import InfrahubDatabase


async def _nodes_without_relationship(
    db: InfrahubDatabase, branch: Branch, kind: str, relationship_name: str, is_isolated: bool = True
) -> list[DataPath]:
    """Return what the check of a relationship that becomes mandatory reports."""
    node_schema = registry.schema.get_node_schema(name=kind, branch=branch)
    node_schema.get_relationship(name=relationship_name).optional = False
    request = SchemaConstraintValidatorRequest(
        branch=branch,
        constraint_name="relationship.optional.update",
        node_schema=node_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.RELATIONSHIP, schema_kind=kind, field_name=relationship_name),
        schema_branch=SchemaBranch(cache={}, name="test"),
        is_isolated=is_isolated,
    )
    [grouped_data_paths] = await RelationshipOptionalChecker(db=db, branch=branch).check(request)
    return grouped_data_paths.get_all_data_paths()


async def test_check_on_a_branch(
    db: InfrahubDatabase, branch: Branch, car_accord_main: Node, car_volt_main: Node, person_john_main: Node
) -> None:
    person = await Node.init(db=db, schema="TestPerson", branch=branch)
    await person.new(db=db, name="Alfred", height=160)
    await person.save(db=db)

    assert await _nodes_without_relationship(db=db, branch=branch, kind="TestPerson", relationship_name="cars") == [
        DataPath(branch=branch.name, path_type=PathType.NODE, node_id=person.id, kind="TestPerson")
    ]


@pytest.mark.parametrize(
    ("is_isolated", "expected_names"),
    [
        pytest.param(True, {"Alfred"}, id="branch-view"),
        pytest.param(False, {"Alfred", "Bob", "John"}, id="merge-view"),
    ],
)
async def test_check_on_a_branch_reads_the_requested_view_of_main(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_accord_main: Node,
    person_john_main: Node,
    is_isolated: bool,
    expected_names: set[str],
) -> None:
    alfred = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await alfred.new(db=db, name="Alfred", height=160)
    await alfred.save(db=db)
    branch = await create_branch(branch_name="branch2", db=db)
    bob = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await bob.new(db=db, name="Bob", height=150)
    await bob.save(db=db)
    await car_accord_main.delete(db=db)
    names = {alfred.id: "Alfred", bob.id: "Bob", person_john_main.id: "John"}

    data_paths = await _nodes_without_relationship(
        db=db, branch=branch, kind="TestPerson", relationship_name="cars", is_isolated=is_isolated
    )

    assert len(data_paths) == len(expected_names)
    assert {names[data_path.node_id] for data_path in data_paths} == expected_names


async def test_check_reports_every_node_when_none_has_the_relationship(
    db: InfrahubDatabase, default_branch: Branch, person_john_main: Node, person_jane_main: Node
) -> None:
    data_paths = await _nodes_without_relationship(
        db=db, branch=default_branch, kind="TestPerson", relationship_name="cars"
    )

    assert {data_path.node_id for data_path in data_paths} == {person_john_main.id, person_jane_main.id}


async def test_validator(
    db: InfrahubDatabase, default_branch: Branch, car_accord_main: Node, car_volt_main: Node, person_john_main: Node
) -> None:
    person = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await person.new(db=db, name="Alfred", height=160)
    await person.save(db=db)

    person2 = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await person2.new(db=db, name="Bob", height=150)
    await person2.save(db=db)

    person_schema = registry.schema.get(name="TestPerson")
    name_rel = person_schema.get_relationship(name="cars")
    name_rel.optional = False

    request = SchemaConstraintValidatorRequest(
        branch=default_branch,
        constraint_name="attribute.regex.update",
        node_schema=person_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.RELATIONSHIP, schema_kind="TestPerson", field_name="cars"),
        schema_branch=SchemaBranch(cache={}, name="test"),
    )

    constraint_checker = RelationshipOptionalChecker(db=db, branch=default_branch)
    grouped_data_paths = await constraint_checker.check(request)

    assert len(grouped_data_paths) == 1
    data_paths = grouped_data_paths[0].get_all_data_paths()
    assert len(data_paths) == 2
    assert {dp.node_id for dp in data_paths} == {person.id, person2.id}


async def test_check_reports_a_node_without_a_parent_that_has_children(
    db: InfrahubDatabase, default_branch: Branch, hierarchical_location_data_simple: dict[str, Node]
) -> None:
    site_schema = registry.schema.get_node_schema(name="LocationSite", branch=default_branch, duplicate=False)
    site_schema.get_relationship(name="parent").optional = True
    site = await Node.init(db=db, schema="LocationSite", branch=default_branch)
    await site.new(db=db, name="site-without-parent")
    await site.save(db=db)
    rack = await Node.init(db=db, schema="LocationRack", branch=default_branch)
    await rack.new(db=db, name="rack-of-site-without-parent", parent=site)
    await rack.save(db=db)

    assert await _nodes_without_relationship(
        db=db, branch=default_branch, kind="LocationSite", relationship_name="parent"
    ) == [DataPath(branch=default_branch.name, path_type=PathType.NODE, node_id=site.id, kind="LocationSite")]


async def test_check_reports_the_nodes_without_children(
    db: InfrahubDatabase, default_branch: Branch, hierarchical_location_data_simple: dict[str, Node]
) -> None:
    site = await Node.init(db=db, schema="LocationSite", branch=default_branch)
    await site.new(db=db, name="site-without-rack", parent=hierarchical_location_data_simple["europe"])
    await site.save(db=db)

    assert await _nodes_without_relationship(
        db=db, branch=default_branch, kind="LocationSite", relationship_name="children"
    ) == [DataPath(branch=default_branch.name, path_type=PathType.NODE, node_id=site.id, kind="LocationSite")]


async def test_check_reports_a_parent_removed_on_a_branch_on_that_branch_only(
    db: InfrahubDatabase, default_branch: Branch, hierarchical_location_data_simple: dict[str, Node]
) -> None:
    site_schema = registry.schema.get_node_schema(name="LocationSite", branch=default_branch, duplicate=False)
    site_schema.get_relationship(name="parent").optional = True
    branch = await create_branch(branch_name="branch2", db=db)
    paris = await NodeManager.get_one(
        db=db, id=hierarchical_location_data_simple["paris"].id, branch=branch, raise_on_error=True
    )
    await paris.get_relationship("parent").update(db=db, data=[None])
    await paris.save(db=db)

    assert await _nodes_without_relationship(db=db, branch=branch, kind="LocationSite", relationship_name="parent") == [
        DataPath(branch=default_branch.name, path_type=PathType.NODE, node_id=paris.id, kind="LocationSite")
    ]
    assert not await _nodes_without_relationship(
        db=db, branch=default_branch, kind="LocationSite", relationship_name="parent"
    )


async def test_check_accepts_a_node_that_keeps_one_of_its_relationships(
    db: InfrahubDatabase, default_branch: Branch, car_accord_main: Node, car_volt_main: Node, person_john_main: Node
) -> None:
    await car_volt_main.delete(db=db)

    assert not await _nodes_without_relationship(
        db=db, branch=default_branch, kind="TestPerson", relationship_name="cars"
    )
