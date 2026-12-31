from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import NULL_VALUE, SchemaPathType
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.schema.node_kind_update import NodeKindUpdateMigration
from infrahub.core.migrations.shared import MigrationInput
from infrahub.core.node import Node
from infrahub.core.path import SchemaPath
from infrahub.core.registry import registry
from infrahub.core.validators.uniqueness.model import (
    NodeUniquenessQueryRequestValued,
    QueryAttributePathValued,
    QueryRelationshipPathValued,
)
from infrahub.core.validators.uniqueness.query import UniquenessValidationQuery
from infrahub.core.validators.uniqueness.query.builder import UniquenessValidationQueryBuilder
from infrahub.core.validators.uniqueness.query.index_start import UniquenessIndexStartQuery
from infrahub.dependencies.builder.constraint.node.grouped_uniqueness import NodeGroupedUniquenessConstraintDependency
from infrahub.dependencies.interface import DependencyBuilderContext
from infrahub.exceptions import UniquenessViolationError
from tests.helpers.db_query_counter import CountingInfrahubDatabase

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

MAIN = "main"
BRANCH = "changes"
FLEET_CAR_COUNT = 60
DEFAULT_COLOR = "#444444"


@dataclass
class CarData:
    branches: dict[str, Branch]
    car_ids: dict[str, str]
    """By the name each car was created with."""
    person_ids: dict[str, str]


@pytest.fixture(scope="class")
async def car_data(
    db: InfrahubDatabase, default_branch_scope_class: Branch, car_person_schema_scope_class: SchemaBranch
) -> CarData:
    """Cars that share an owner, a driver, a number of seats or nothing, then changes on a branch.

    On main:
    - every car has the default color
    - fleet owns fleet-0 to fleet-59, which have 4 seats; jane drives fleet-0 and fleet-1
    - jane owns janes-car with 4 seats and jane as driver, and janes-van with 7 seats
    - fleet-2 is renamed to fleet-2-renamed, fleet-3 is deleted

    On the branch:
    - fleet-4 gets 7 seats, fleet-5 moves to jane, fleet-6 is deleted
    - fleet-new is created with 7 seats and fleet as owner
    - the kind of the persons is renamed, which leaves two vertices with the id of each person
    """
    persons: dict[str, Node] = {}
    for name in ("fleet", "jane"):
        person = await Node.init(db=db, schema="TestPerson", branch=default_branch_scope_class)
        await person.new(db=db, name=name)
        await person.save(db=db)
        persons[name] = person

    async def create_car(branch: Branch, name: str, owner: str, **details: Any) -> str:
        car = await Node.init(db=db, schema="TestCar", branch=branch)
        await car.new(db=db, name=name, owner=persons[owner], **details)
        await car.save(db=db)
        return car.id

    async def get_car(branch: Branch, name: str) -> Node:
        return await NodeManager.get_one(db=db, id=car_ids[name], branch=branch, raise_on_error=True)

    main = default_branch_scope_class
    car_ids: dict[str, str] = {}
    for index in range(FLEET_CAR_COUNT):
        drivers = {"driver": persons["jane"]} if index < 2 else {}
        car_ids[f"fleet-{index}"] = await create_car(main, f"fleet-{index}", "fleet", nbr_seats=4, **drivers)
    car_ids["janes-car"] = await create_car(main, "janes-car", "jane", nbr_seats=4, driver=persons["jane"])
    car_ids["janes-van"] = await create_car(main, "janes-van", "jane", nbr_seats=7)

    renamed = await get_car(main, "fleet-2")
    renamed.get_attribute("name").value = "fleet-2-renamed"
    await renamed.save(db=db)
    await (await get_car(main, "fleet-3")).delete(db=db)

    branch = await create_branch(branch_name=BRANCH, db=db)
    changed = await get_car(branch, "fleet-4")
    changed.get_attribute("nbr_seats").value = 7
    await changed.save(db=db)
    moved = await get_car(branch, "fleet-5")
    await moved.get_relationship("owner").update(db=db, data=persons["jane"])
    await moved.save(db=db)
    await (await get_car(branch, "fleet-6")).delete(db=db)
    car_ids["fleet-new"] = await create_car(branch, "fleet-new", "fleet", nbr_seats=7)
    await _rename_person_kind(db=db, main=main, branch=branch)

    return CarData(
        branches={MAIN: main, BRANCH: branch},
        car_ids=car_ids,
        person_ids={name: person.id for name, person in persons.items()},
    )


async def _rename_person_kind(db: InfrahubDatabase, main: Branch, branch: Branch) -> None:
    schema_branch = registry.schema.get_schema_branch(name=main.name)
    new_schema = schema_branch.get_node(name="TestPerson")
    new_schema.name = "Driver"
    registry.schema.set(name="TestDriver", schema=new_schema, branch=branch.name)
    migration = NodeKindUpdateMigration(
        previous_node_schema=schema_branch.get(name="TestPerson"),
        new_node_schema=new_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestDriver", field_name="name"),
    )
    result = await migration.execute(migration_input=MigrationInput(db=db), branch=branch)
    assert not result.errors


Values = dict[str, Any]
"""The values of a constraint in the order of its fields. `owner` and `driver` name a person, None for no person."""


@dataclass
class SameResultTestCase:
    name: str
    values: Values
    expected: list[str]
    """The names the cars were created with."""
    branch: str = MAIN
    exclude: str | None = None


SAME_RESULT_TEST_CASES: list[SameResultTestCase] = [
    SameResultTestCase(
        name="shared_peer_and_value_of_one_node", values={"owner": "fleet", "name": "fleet-7"}, expected=["fleet-7"]
    ),
    SameResultTestCase(
        name="node_being_saved", values={"owner": "fleet", "name": "fleet-7"}, expected=[], exclude="fleet-7"
    ),
    SameResultTestCase(
        name="value_of_a_node_of_another_peer", values={"owner": "fleet", "name": "janes-car"}, expected=[]
    ),
    SameResultTestCase(name="value_replaced_by_a_rename", values={"owner": "fleet", "name": "fleet-2"}, expected=[]),
    SameResultTestCase(
        name="value_set_by_a_rename", values={"owner": "fleet", "name": "fleet-2-renamed"}, expected=["fleet-2"]
    ),
    SameResultTestCase(name="deleted_node", values={"owner": "fleet", "name": "fleet-3"}, expected=[]),
    SameResultTestCase(
        name="node_deleted_on_the_branch", values={"owner": "fleet", "name": "fleet-6"}, expected=[], branch=BRANCH
    ),
    SameResultTestCase(
        name="value_changed_and_node_created_on_the_branch",
        values={"owner": "fleet", "nbr_seats": 7},
        expected=["fleet-4", "fleet-new"],
        branch=BRANCH,
    ),
    SameResultTestCase(name="value_changed_on_another_branch", values={"owner": "fleet", "nbr_seats": 7}, expected=[]),
    SameResultTestCase(
        name="peer_changed_on_the_branch",
        values={"owner": "jane", "nbr_seats": 4},
        expected=["fleet-5", "janes-car"],
        branch=BRANCH,
    ),
    SameResultTestCase(
        name="former_peer_on_the_branch", values={"owner": "fleet", "name": "fleet-5"}, expected=[], branch=BRANCH
    ),
    SameResultTestCase(
        name="empty_value", values={"owner": "jane", "transmission": NULL_VALUE}, expected=["janes-car", "janes-van"]
    ),
    SameResultTestCase(
        name="only_attributes", values={"nbr_seats": 7, "is_electric": NULL_VALUE}, expected=["janes-van"]
    ),
    SameResultTestCase(
        name="only_relationships", values={"owner": "fleet", "driver": "jane"}, expected=["fleet-0", "fleet-1"]
    ),
    SameResultTestCase(
        name="three_fields", values={"owner": "fleet", "nbr_seats": 4, "name": "fleet-7"}, expected=["fleet-7"]
    ),
]


@dataclass
class StartTestCase:
    name: str
    values: Values
    expected: str
    """The field the query starts from."""
    counts: int = 1
    """The number of queries that count edges."""


START_TEST_CASES: list[StartTestCase] = [
    StartTestCase(
        name="value_of_one_node_after_a_shared_peer", values={"owner": "fleet", "name": "fleet-7"}, expected="name"
    ),
    StartTestCase(
        name="value_that_no_node_holds_after_a_shared_peer",
        values={"owner": "fleet", "name": "missing"},
        expected="name",
    ),
    StartTestCase(
        name="peer_of_few_nodes_after_a_shared_value", values={"nbr_seats": 4, "owner": "jane"}, expected="owner"
    ),
    StartTestCase(
        name="peer_of_few_nodes_before_a_value_that_no_node_holds",
        values={"owner": "jane", "name": "missing"},
        expected="owner",
    ),
    StartTestCase(
        name="shared_empty_value_before_a_peer_of_few_nodes",
        values={"transmission": NULL_VALUE, "driver": "jane"},
        expected="driver",
    ),
    StartTestCase(
        name="last_of_three_fields", values={"owner": "fleet", "nbr_seats": 4, "name": "fleet-7"}, expected="name"
    ),
    StartTestCase(
        name="first_field_when_both_are_shared",
        values={"nbr_seats": 4, "color": DEFAULT_COLOR},
        expected="nbr_seats",
    ),
    StartTestCase(
        name="first_field_when_both_are_shared_in_the_other_order",
        values={"color": DEFAULT_COLOR, "nbr_seats": 4},
        expected="color",
    ),
    StartTestCase(
        name="only_field_with_an_indexed_vertex",
        values={"driver": None, "nbr_seats": 4},
        expected="nbr_seats",
        counts=0,
    ),
    StartTestCase(name="single_field", values={"nbr_seats": 4}, expected="nbr_seats", counts=0),
]


def _build_request(
    db: InfrahubDatabase, data: CarData, branch: str, values: Values
) -> NodeUniquenessQueryRequestValued:
    schema = db.schema.get("TestCar", branch=data.branches[branch], duplicate=False)
    paths: list[QueryAttributePathValued | QueryRelationshipPathValued] = []
    for field, value in values.items():
        if field in schema.relationship_names:
            paths.append(
                QueryRelationshipPathValued(
                    relationship_schema=schema.get_relationship(field),
                    peer_id=data.person_ids[value] if value else None,
                    attribute_name=None,
                    attribute_value=None,
                )
            )
        else:
            paths.append(QueryAttributePathValued(attribute_name=field, value=value))
    return NodeUniquenessQueryRequestValued(kind="TestCar", unique_valued_paths=paths)


def _get_field(path: QueryAttributePathValued | QueryRelationshipPathValued) -> str:
    if isinstance(path, QueryAttributePathValued):
        return path.attribute_name
    return path.relationship_schema.name


class TestUniquenessValidationQueryBuilder:
    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in SAME_RESULT_TEST_CASES])
    async def test_every_start_returns_the_same_nodes(
        self, db: InfrahubDatabase, car_data: CarData, test_case: SameResultTestCase
    ) -> None:
        request = _build_request(db=db, data=car_data, branch=test_case.branch, values=test_case.values)
        node_ids_to_exclude = [car_data.car_ids[test_case.exclude]] if test_case.exclude else None

        car_names = {car_id: name for name, car_id in car_data.car_ids.items()}
        car_names_by_fields: dict[tuple[str, ...], list[str]] = {}
        for paths in permutations(request.unique_valued_paths):
            query = await UniquenessValidationQuery.init(
                db=db,
                branch=car_data.branches[test_case.branch],
                query_request=NodeUniquenessQueryRequestValued(kind=request.kind, unique_valued_paths=list(paths)),
                node_ids_to_exclude=node_ids_to_exclude,
            )
            await query.execute(db=db)
            car_names_by_fields[tuple(_get_field(path) for path in paths)] = sorted(
                car_names[node_id] for node_id, _ in query.get_violation_nodes()
            )

        assert car_names_by_fields == dict.fromkeys(car_names_by_fields, test_case.expected)

    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in START_TEST_CASES])
    async def test_starts_from_the_field_with_clearly_fewer_edges(
        self, db: InfrahubDatabase, car_data: CarData, test_case: StartTestCase
    ) -> None:
        request = _build_request(db=db, data=car_data, branch=MAIN, values=test_case.values)
        counting_db = CountingInfrahubDatabase.from_db(db=db)

        query = await UniquenessValidationQueryBuilder(db=counting_db).build(
            branch=car_data.branches[MAIN], query_request=request
        )

        fields = [_get_field(path) for path in query.query_request.unique_valued_paths]
        assert fields[0] == test_case.expected
        assert sorted(fields) == sorted(test_case.values)
        assert [_get_field(path) for path in request.unique_valued_paths] == list(test_case.values)
        assert counting_db.count_for(UniquenessIndexStartQuery.name) == test_case.counts

    @pytest.mark.parametrize(
        ("values", "expected_counts"),
        [
            pytest.param({"owner": "jane", "name": "missing"}, 1, id="first_field_with_few_edges"),
            pytest.param({"owner": "fleet", "name": "missing"}, 3, id="first_field_with_many_edges"),
        ],
    )
    async def test_counts_once_for_a_cheap_value_of_the_first_field(
        self, db: InfrahubDatabase, car_data: CarData, values: Values, expected_counts: int
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        builder = UniquenessValidationQueryBuilder(db=counting_db)

        for _ in range(3):
            await builder.build(
                branch=car_data.branches[MAIN],
                query_request=_build_request(db=db, data=car_data, branch=MAIN, values=values),
            )

        assert counting_db.count_for(UniquenessIndexStartQuery.name) == expected_counts

    async def test_selects_the_start_again_for_another_value_of_the_first_field(
        self, db: InfrahubDatabase, car_data: CarData
    ) -> None:
        """One van has 7 seats and most cars have 4, so only the second check starts from the owner."""
        builder = UniquenessValidationQueryBuilder(db=db)

        starts = []
        for nbr_seats in (7, 4):
            query = await builder.build(
                branch=car_data.branches[MAIN],
                query_request=_build_request(
                    db=db, data=car_data, branch=MAIN, values={"nbr_seats": nbr_seats, "owner": "jane"}
                ),
            )
            starts.append(_get_field(query.query_request.unique_valued_paths[0]))

        assert starts == ["nbr_seats", "owner"]

    async def test_violation_names_the_fields_in_the_order_of_the_schema(
        self, db: InfrahubDatabase, car_data: CarData
    ) -> None:
        """The check starts from the name, because the owner has many cars."""
        main = car_data.branches[MAIN]
        car = await Node.init(db=db, schema="TestCar", branch=main)
        await car.new(db=db, name="fleet-7", owner=car_data.person_ids["fleet"])
        car.get_schema().uniqueness_constraints = [["owner", "name__value"]]
        constraint = NodeGroupedUniquenessConstraintDependency.build(DependencyBuilderContext(db=db, branch=main))

        with pytest.raises(
            UniquenessViolationError, match=r"^Violates uniqueness constraint 'owner-name'$"
        ) as exc_info:
            await constraint.check(node=car)

        assert exc_info.value.fields == ["owner", "name"]
