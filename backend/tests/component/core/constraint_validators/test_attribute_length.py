from dataclasses import dataclass

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import PathType, SchemaPathType
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.path import DataPath, SchemaPath
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.validators.attribute.length import AttributeLengthChecker, AttributeLengthUpdateValidatorQuery
from infrahub.core.validators.enum import ConstraintIdentifier
from infrahub.core.validators.model import SchemaConstraintValidatorRequest
from infrahub.database import InfrahubDatabase
from tests.helpers.branch_rebase import rebase_branch_graph


@pytest.mark.parametrize(("min_length", "max_length"), [(None, None), (None, 30), (1, None), (2, 10), (4, 4)])
async def test_query_length_success(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_john_main: Node,
    person_jane_main: Node,
    min_length: int | None,
    max_length: int | None,
) -> None:
    person_schema = registry.schema.get(name="TestPerson")
    name_attr = person_schema.get_attribute(name="name")
    name_attr.parameters.min_length = min_length
    name_attr.parameters.max_length = max_length

    node_schema = person_schema
    schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestPerson", field_name="name")

    query = await AttributeLengthUpdateValidatorQuery.init(
        db=db, branch=default_branch, node_schema=node_schema, schema_path=schema_path
    )

    await query.execute(db=db)

    grouped_paths = await query.get_paths()
    all_data_paths = grouped_paths.get_all_data_paths()
    assert len(all_data_paths) == 0


async def test_query_length_too_short(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_john_main: Node,
    person_jane_main: Node,
    person_albert_main: Node,
) -> None:
    person_schema = registry.schema.get(name="TestPerson")
    name_attr = person_schema.get_attribute(name="name")
    name_attr.parameters.min_length = 5
    name_attr.parameters.max_length = None

    node_schema = person_schema
    schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestPerson", field_name="name")

    query = await AttributeLengthUpdateValidatorQuery.init(
        db=db, branch=default_branch, node_schema=node_schema, schema_path=schema_path
    )

    await query.execute(db=db)

    grouped_paths = await query.get_paths()
    all_data_paths = grouped_paths.get_all_data_paths()
    assert len(all_data_paths) == 2
    assert (
        DataPath(
            branch=default_branch.name,
            path_type=PathType.ATTRIBUTE,
            node_id=person_john_main.id,
            kind="TestPerson",
            field_name="name",
        )
        in all_data_paths
    )
    assert (
        DataPath(
            branch=default_branch.name,
            path_type=PathType.ATTRIBUTE,
            node_id=person_jane_main.id,
            kind="TestPerson",
            field_name="name",
        )
        in all_data_paths
    )


async def test_query_length_too_long(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_john_main: Node,
    person_jane_main: Node,
    person_albert_main: Node,
) -> None:
    person_schema = registry.schema.get(name="TestPerson")
    name_attr = person_schema.get_attribute(name="name")
    name_attr.parameters.min_length = 2
    name_attr.parameters.max_length = 5

    node_schema = person_schema
    schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestPerson", field_name="name")

    query = await AttributeLengthUpdateValidatorQuery.init(
        db=db, branch=default_branch, node_schema=node_schema, schema_path=schema_path
    )

    await query.execute(db=db)

    grouped_paths = await query.get_paths()
    all_data_paths = grouped_paths.get_all_data_paths()
    assert len(all_data_paths) == 1
    assert (
        DataPath(
            branch=default_branch.name,
            path_type=PathType.ATTRIBUTE,
            node_id=person_albert_main.id,
            kind="TestPerson",
            field_name="name",
        )
        in all_data_paths
    )


async def test_query_update_on_branch(
    db: InfrahubDatabase,
    branch: Branch,
    default_branch: Branch,
    person_john_main: Node,
    person_jane_main: Node,
    person_albert_main: Node,
) -> None:
    person_john_main.name.value = "Jawnsy"
    await person_john_main.save(db=db)

    await rebase_branch_graph(db=db, branch=branch)
    person_john = await NodeManager.get_one(db=db, id=person_john_main.id, branch=branch)
    person_john.name.value = "Jon"
    await person_john.save(db=db)

    person_schema = registry.schema.get(name="TestPerson")
    name_attr = person_schema.get_attribute(name="name")
    name_attr.parameters.min_length = 2
    name_attr.parameters.max_length = 5

    node_schema = person_schema
    schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestPerson", field_name="name")

    query = await AttributeLengthUpdateValidatorQuery.init(
        db=db, branch=branch, node_schema=node_schema, schema_path=schema_path
    )

    await query.execute(db=db)

    grouped_paths = await query.get_paths()
    all_data_paths = grouped_paths.get_all_data_paths()
    assert len(all_data_paths) == 1
    assert (
        DataPath(
            branch=default_branch.name,
            path_type=PathType.ATTRIBUTE,
            node_id=person_albert_main.id,
            kind="TestPerson",
            field_name="name",
        )
        in all_data_paths
    )


async def test_query_delete_on_branch(
    db: InfrahubDatabase,
    branch: Branch,
    default_branch: Branch,
    person_john_main: Node,
    person_jane_main: Node,
    person_albert_main: Node,
) -> None:
    person_john_main.name.value = "Jawnsy-John-Johnny"
    await person_john_main.save(db=db)

    await rebase_branch_graph(db=db, branch=branch)
    person_john = await NodeManager.get_one(db=db, id=person_john_main.id, branch=branch)
    await person_john.delete(db=db)

    person_schema = registry.schema.get(name="TestPerson")
    name_attr = person_schema.get_attribute(name="name")
    name_attr.parameters.min_length = 2
    name_attr.parameters.max_length = 5

    node_schema = person_schema
    schema_path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestPerson", field_name="name")

    query = await AttributeLengthUpdateValidatorQuery.init(
        db=db, branch=branch, node_schema=node_schema, schema_path=schema_path
    )

    await query.execute(db=db)

    grouped_paths = await query.get_paths()
    all_data_paths = grouped_paths.get_all_data_paths()
    assert len(all_data_paths) == 1
    assert (
        DataPath(
            branch=default_branch.name,
            path_type=PathType.ATTRIBUTE,
            node_id=person_albert_main.id,
            kind="TestPerson",
            field_name="name",
        )
        in all_data_paths
    )


async def test_validator(
    db: InfrahubDatabase, branch: Branch, default_branch: Branch, person_john_main: Node, person_albert_main: Node
) -> None:
    await rebase_branch_graph(db=db, branch=branch)
    person_schema = registry.schema.get(name="TestPerson", branch=branch)
    name_attr = person_schema.get_attribute(name="name")
    name_attr.parameters.min_length = 3
    name_attr.parameters.max_length = 5
    registry.schema.set(name="TestPerson", schema=person_schema, branch=branch.name)

    request = SchemaConstraintValidatorRequest(
        branch=branch,
        constraint_name=ConstraintIdentifier.ATTRIBUTE_PARAMETERS_MIN_LENGTH_UPDATE.value,
        node_schema=person_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestPerson", field_name="name"),
        schema_branch=SchemaBranch(cache={}, name="test"),
    )

    constraint_checker = AttributeLengthChecker(db=db, branch=branch)
    grouped_data_paths = await constraint_checker.check(request)

    assert len(grouped_data_paths) == 1
    data_paths = grouped_data_paths[0].get_all_data_paths()
    assert len(data_paths) == 1
    assert (
        DataPath(
            branch=default_branch.name,
            path_type=PathType.ATTRIBUTE,
            node_id=person_albert_main.id,
            kind="TestPerson",
            field_name="name",
        )
        in data_paths
    )


async def test_validator_checks_only_the_listed_nodes(
    db: InfrahubDatabase, default_branch: Branch, person_john_main: Node, person_albert_main: Node
) -> None:
    person = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await person.new(db=db, name="Maximilian")
    await person.save(db=db)

    person_schema = registry.schema.get(name="TestPerson", branch=default_branch)
    person_schema.get_attribute(name="name").parameters.max_length = 5

    request = SchemaConstraintValidatorRequest(
        branch=default_branch,
        constraint_name=ConstraintIdentifier.ATTRIBUTE_PARAMETERS_MAX_LENGTH_UPDATE.value,
        node_schema=person_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestPerson", field_name="name"),
        schema_branch=SchemaBranch(cache={}, name="test"),
        node_uuids=[person_john_main.id, person.id],
    )

    grouped_data_paths = await AttributeLengthChecker(db=db, branch=default_branch).check(request)

    # Albert is too long as well, but he is not listed
    assert [path.node_id for paths in grouped_data_paths for path in paths.get_all_data_paths()] == [person.id]


@dataclass(frozen=True)
class ViewCase:
    name: str
    is_isolated: bool
    reports_the_node_created_on_main_after_branching: bool


VIEW_CASES = [
    ViewCase(name="branch-view", is_isolated=True, reports_the_node_created_on_main_after_branching=False),
    ViewCase(name="merge-view", is_isolated=False, reports_the_node_created_on_main_after_branching=True),
]


@pytest.mark.parametrize("case", VIEW_CASES, ids=lambda case: case.name)
async def test_validator_on_branch_reads_the_requested_view_of_main(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch, case: ViewCase
) -> None:
    valid = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await valid.new(db=db, name="Alfred")
    await valid.save(db=db)
    branch = await create_branch(db=db, branch_name="branch-adds-min-length")
    created_after_branching = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await created_after_branching.new(db=db, name="Bob")
    await created_after_branching.save(db=db)

    person_schema = registry.schema.get(name="TestPerson", branch=branch).duplicate()
    person_schema.get_attribute(name="name").parameters.min_length = 5
    request = SchemaConstraintValidatorRequest(
        branch=branch,
        constraint_name=ConstraintIdentifier.ATTRIBUTE_PARAMETERS_MIN_LENGTH_UPDATE.value,
        node_schema=person_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestPerson", field_name="name"),
        schema_branch=SchemaBranch(cache={}, name="test"),
        is_isolated=case.is_isolated,
    )

    grouped_data_paths = await AttributeLengthChecker(db=db, branch=branch).check(request)

    expected = [
        DataPath(
            branch=default_branch.name,
            path_type=PathType.ATTRIBUTE,
            node_id=created_after_branching.id,
            kind="TestPerson",
            field_name="name",
        )
    ]
    assert len(grouped_data_paths) == 1
    assert grouped_data_paths[0].get_all_data_paths() == (
        expected if case.reports_the_node_created_on_main_after_branching else []
    )
