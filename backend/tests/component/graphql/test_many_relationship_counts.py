from typing import Any

import pytest

from infrahub.auth.session import AccountSession
from infrahub.core.account import ObjectPermission
from infrahub.core.branch import Branch
from infrahub.core.constants import PermissionAction, PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import PermissionDeniedError
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.auth.query_permission_checker.object_permission_checker import ObjectPermissionChecker
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.graphql import graphql_query
from tests.helpers.permissions import define_permissions


async def _graphql_data(
    db: InfrahubDatabase,
    branch: Branch,
    query: str,
    variables: dict[str, Any],
    account_session: AccountSession | None = None,
    at: Timestamp | str | None = None,
) -> dict[str, Any]:
    result = await graphql_query(
        query=query,
        db=db,
        branch=branch,
        variables=variables,
        account_session=account_session,
        at=at,
    )
    assert result.errors is None, result.errors
    assert result.data is not None
    return result.data


async def test_nested_count_database_calls(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    people = []
    for index in range(8):
        person = await Node.init(db=db, schema="TestPerson", branch=default_branch)
        await person.new(db=db, name=f"count-person-{index}", height=180)
        await person.save(db=db)
        people.append(person)

    for index, owner in enumerate((people[0], people[0], people[1])):
        car = await Node.init(db=db, schema="TestCar", branch=default_branch)
        await car.new(
            db=db,
            name=f"count-car-{index}",
            is_electric=True,
            owner=owner,
        )
        await car.save(db=db)

    count_calls = 0
    execute_query = InfrahubDatabase.execute_query

    async def count_execute_query(self: InfrahubDatabase, *args: Any, **kwargs: Any) -> Any:
        nonlocal count_calls
        if kwargs.get("name") == "relationship_get_peer_count":
            count_calls += 1
        return await execute_query(self, *args, **kwargs)

    monkeypatch.setattr(InfrahubDatabase, "execute_query", count_execute_query)
    query = """
    query($ids: [ID!]!) {
        TestPerson(ids: $ids) {
            edges {
                node {
                    id
                    electric_cars: cars(is_electric__value: true) { count }
                    repeated_cars: cars(is_electric__value: true) { count }
                }
            }
        }
    }
    """
    values_by_size: dict[int, dict[str, tuple[int, int]]] = {}
    calls_by_size: dict[int | str, int] = {}
    for size in (1, 2, 8):
        start_calls = count_calls
        data = await _graphql_data(
            db=db,
            branch=default_branch,
            query=query,
            variables={"ids": [person.id for person in people[:size]]},
        )
        values_by_size[size] = {
            edge["node"]["id"]: (
                edge["node"]["electric_cars"]["count"],
                edge["node"]["repeated_cars"]["count"],
            )
            for edge in data["TestPerson"]["edges"]
        }
        calls_by_size[size] = count_calls - start_calls

    start_calls = count_calls
    await _graphql_data(
        db=db,
        branch=default_branch,
        query=query,
        variables={"ids": ["missing-count-parent"]},
    )
    calls_by_size["missing"] = count_calls - start_calls

    assert values_by_size == {
        1: {people[0].id: (2, 2)},
        2: {people[0].id: (2, 2), people[1].id: (1, 1)},
        8: {
            person.id: (2, 2) if index == 0 else (1, 1) if index == 1 else (0, 0) for index, person in enumerate(people)
        },
    }
    assert calls_by_size == {1: 1, 2: 1, 8: 1, "missing": 0}


async def test_nested_count_distinguishes_boolean_and_integer_filters(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema_unregistered: SchemaRoot,
) -> None:
    car_schema = next(schema for schema in car_person_schema_unregistered.nodes if schema.name == "Car")
    car_schema.attributes.append(AttributeSchema(name="flags", kind="List", optional=True))
    registry.schema.register_schema(schema=car_person_schema_unregistered, branch=default_branch.name)

    owner = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await owner.new(db=db, name="typed-filter-owner", height=180)
    await owner.save(db=db)

    for name, flag in (
        ("boolean-flag-car", True),
        ("integer-flag-car-one", 1),
        ("integer-flag-car-two", 1),
    ):
        car = await Node.init(db=db, schema="TestCar", branch=default_branch)
        await car.new(db=db, name=name, owner=owner, flags=[flag])
        await car.save(db=db)

    query = """
    query($owner_id: ID!) {
        TestPerson(ids: [$owner_id]) {
            edges {
                node {
                    bool_flags: cars(flags__values: [true]) { count }
                    int_flags: cars(flags__values: [1]) { count }
                }
            }
        }
    }
    """
    data = await _graphql_data(
        db=db,
        branch=default_branch,
        query=query,
        variables={"owner_id": owner.id},
    )

    node = data["TestPerson"]["edges"][0]["node"]
    assert (node["bool_flags"]["count"], node["int_flags"]["count"]) == (1, 2)


async def test_nested_count_filters_and_pagination(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
) -> None:
    owner = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await owner.new(db=db, name="filtered-count-owner", height=180)
    await owner.save(db=db)

    cars = []
    for name, color, electric in (
        ("red-electric-car", "#ff0000", True),
        ("red-gas-car", "#ff0000", False),
        ("blue-gas-car", "#0000ff", False),
    ):
        car = await Node.init(db=db, schema="TestCar", branch=default_branch)
        await car.new(db=db, name=name, color=color, is_electric=electric, owner=owner)
        await car.save(db=db)
        cars.append(car)

    query = """
    query($owner_id: ID!, $car_ids: [ID!]!, $car_name: String!) {
        TestPerson(ids: [$owner_id]) {
            edges {
                node {
                    red_page: cars(color__value: "#ff0000", limit: 1) {
                        count
                        edges { node { id } }
                    }
                    electric: cars(is_electric__value: true) { count }
                    no_match: cars(color__value: "#000000") { count }
                    selected: cars(ids: $car_ids) { count }
                    named: cars(name__value: $car_name) { count }
                }
            }
        }
    }
    """
    data = await _graphql_data(
        db=db,
        branch=default_branch,
        query=query,
        variables={
            "owner_id": owner.id,
            "car_ids": [cars[0].id, cars[1].id],
            "car_name": "blue-gas-car",
        },
    )
    node = data["TestPerson"]["edges"][0]["node"]

    assert node["red_page"]["count"] == 2
    assert len(node["red_page"]["edges"]) == 1
    assert node["electric"]["count"] == 1
    assert node["no_match"]["count"] == 0
    assert node["selected"]["count"] == 2
    assert node["named"]["count"] == 1


async def test_nested_count_includes_descendants(
    db: InfrahubDatabase,
    default_branch: Branch,
    hierarchical_location_data_thing: dict[str, Node],
) -> None:
    query = """
    query($asia_id: ID!) {
        LocationRegion(ids: [$asia_id]) {
            edges {
                node {
                    direct: things(limit: 1) {
                        count
                        edges { node { id } }
                    }
                    inclusive: things(include_descendants: true, limit: 1) {
                        count
                        edges { node { id } }
                    }
                }
            }
        }
    }
    """
    data = await _graphql_data(
        db=db,
        branch=default_branch,
        query=query,
        variables={"asia_id": hierarchical_location_data_thing["asia"].id},
    )
    node = data["LocationRegion"]["edges"][0]["node"]

    assert node["direct"]["count"] == 1
    assert len(node["direct"]["edges"]) == 1
    assert node["inclusive"]["count"] == 7
    assert len(node["inclusive"]["edges"]) == 1


async def test_nested_count_feature_branch_history(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    person_john_main: Node,
    person_jane_main: Node,
    car_accord_main: Node,
) -> None:
    before_change = Timestamp()
    branch = await create_branch(
        db=db,
        branch_name="nested-count-history",
        at=before_change.to_string(),
    )
    car = await NodeManager.get_one(db=db, id=car_accord_main.id, branch=branch)
    await car.owner.update(db=db, data=person_jane_main)
    await car.save(db=db)

    query = """
    query($person_ids: [ID!]!) {
        TestPerson(ids: $person_ids) {
            edges {
                node {
                    id
                    cars { count }
                }
            }
        }
    }
    """
    variables = {"person_ids": [person_john_main.id, person_jane_main.id]}
    historical = await _graphql_data(
        db=db,
        branch=branch,
        query=query,
        variables=variables,
        at=before_change,
    )
    current = await _graphql_data(db=db, branch=branch, query=query, variables=variables)
    historical_counts = {
        edge["node"]["id"]: edge["node"]["cars"]["count"] for edge in historical["TestPerson"]["edges"]
    }
    current_counts = {edge["node"]["id"]: edge["node"]["cars"]["count"] for edge in current["TestPerson"]["edges"]}

    assert historical_counts == {person_john_main.id: 1, person_jane_main.id: 0}
    assert current_counts == {person_john_main.id: 0, person_jane_main.id: 1}


async def test_nested_count_with_restricted_account_permissions(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    default_permission_backend: None,
    first_account: Node,
    session_first_account: AccountSession,
    person_john_main: Node,
    car_accord_main: Node,
    car_volt_main: Node,
) -> None:
    await define_permissions(
        account=first_account,
        db=db,
        object_permissions=[
            ObjectPermission(
                namespace="Test",
                name="Person",
                action=PermissionAction.VIEW.value,
                decision=PermissionDecision.ALLOW_DEFAULT.value,
            ),
            ObjectPermission(
                namespace="Test",
                name="Car",
                action=PermissionAction.VIEW.value,
                decision=PermissionDecision.ALLOW_DEFAULT.value,
            ),
        ],
        role_name="relationship-count-viewer",
        group_name="relationship-count-viewers",
    )
    query = """
    query($person_id: ID!) {
        TestPerson(ids: [$person_id]) {
            edges {
                node {
                    id
                    cars { count }
                }
            }
        }
    }
    """
    variables = {"person_id": person_john_main.id}
    data = await _graphql_data(
        db=db,
        branch=default_branch,
        query=query,
        variables=variables,
        account_session=session_first_account,
    )

    assert data["TestPerson"]["edges"][0]["node"]["cars"]["count"] == 2

    branch = await create_branch(branch_name="relationship-count-permission-branch", db=db)
    gql_params = await prepare_graphql_params(db=db, branch=branch, account_session=session_first_account)
    analyzed_query = InfrahubGraphQLQueryAnalyzer(
        query=query,
        schema=gql_params.schema,
        schema_branch=db.schema.get_schema_branch(name=branch.name),
        query_variables=variables,
        branch=branch,
    )

    with pytest.raises(PermissionDeniedError, match=":Person:view:"):
        await ObjectPermissionChecker().check(
            db=db,
            account_session=session_first_account,
            analyzed_query=analyzed_query,
            query_parameters=gql_params,
            branch=branch,
        )
