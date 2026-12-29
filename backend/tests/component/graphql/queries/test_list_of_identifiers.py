from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.graphql import graphql

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

LIST_QUERY = "node_get_list"
NODE_QUERY = "node_list_get_info"
COUNT_QUERY = "node_get_list_count"


@dataclass(frozen=True)
class IdentifierListCase:
    name: str
    arguments: str
    node_selection: str
    expected_node_queries: int
    expected_animals: tuple[str, ...]


IDENTIFIER_LIST_CASES = [
    IdentifierListCase(
        name="id_and_kind",
        arguments='(order: {by: [{field: "name__value"}]})',
        node_selection="id __typename",
        expected_node_queries=0,
        expected_animals=("Fido", "Kitty", "Rex"),
    ),
    IdentifierListCase(
        name="page_in_descending_order",
        arguments='(offset: 1, limit: 1, order: {by: [{field: "name__value", direction: DESC}]})',
        node_selection="id __typename",
        expected_node_queries=0,
        expected_animals=("Kitty",),
    ),
    IdentifierListCase(
        name="filter",
        arguments='(name__value: "Rex")',
        node_selection="id __typename",
        expected_node_queries=0,
        expected_animals=("Rex",),
    ),
    IdentifierListCase(
        name="filter_without_match",
        arguments='(name__value: "Nobody")',
        node_selection="id __typename",
        expected_node_queries=0,
        expected_animals=(),
    ),
    IdentifierListCase(
        name="with_an_attribute",
        arguments='(order: {by: [{field: "name__value"}]})',
        node_selection="id __typename name { value }",
        expected_node_queries=1,
        expected_animals=("Fido", "Kitty", "Rex"),
    ),
]


@pytest.fixture
async def animals(db: InfrahubDatabase, default_branch: Branch, animal_person_schema: SchemaBranch) -> dict[str, Node]:
    owner = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await owner.new(db=db, name="Ada")
    await owner.save(db=db)

    nodes: dict[str, Node] = {}
    for name, kind, breed in (
        ("Rex", "TestDog", "Labrador"),
        ("Kitty", "TestCat", "Persian"),
        ("Fido", "TestDog", "Beagle"),
    ):
        node = await Node.init(db=db, schema=kind, branch=default_branch)
        await node.new(db=db, name=name, breed=breed, owner=owner)
        await node.save(db=db)
        nodes[name] = node
    return nodes


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in IDENTIFIER_LIST_CASES])
async def test_a_list_of_identifiers_of_a_generic_names_the_concrete_kinds(
    db: InfrahubDatabase, default_branch: Branch, animals: dict[str, Node], case: IdentifierListCase
) -> None:
    default_branch.update_schema_hash()
    counting_db = CountingInfrahubDatabase.from_db(db=db)
    gql_params = await prepare_graphql_params(db=counting_db, branch=default_branch)

    result = await graphql(
        schema=gql_params.schema,
        source=f"query {{ TestAnimal{case.arguments} {{ edges {{ node {{ {case.node_selection} }} }} }} }}",
        context_value=gql_params.context,
    )

    assert result.errors is None
    assert result.data
    nodes = [edge["node"] for edge in result.data["TestAnimal"]["edges"]]
    assert [(node["id"], node["__typename"]) for node in nodes] == [
        (animals[name].id, animals[name].get_kind()) for name in case.expected_animals
    ]
    assert counting_db.count_for(LIST_QUERY) == 1
    assert counting_db.count_for(NODE_QUERY) == case.expected_node_queries
    expected_ids = {animals[name].id for name in case.expected_animals}
    assert gql_params.context.related_node_ids is not None
    assert expected_ids <= gql_params.context.related_node_ids


async def test_a_list_of_identifiers_follows_the_deletions_of_the_branch(
    db: InfrahubDatabase, default_branch: Branch, animals: dict[str, Node]
) -> None:
    branch = await create_branch(branch_name="without-rex", db=db)
    rex = await NodeManager.get_one(db=db, id=animals["Rex"].id, branch=branch, raise_on_error=True)
    await rex.delete(db=db)
    gql_params = await prepare_graphql_params(db=db, branch=branch)

    result = await graphql(
        schema=gql_params.schema,
        source="query { TestDog { edges { node { id } } } }",
        context_value=gql_params.context,
    )

    assert result.errors is None
    assert result.data
    assert [edge["node"]["id"] for edge in result.data["TestDog"]["edges"]] == [animals["Fido"].id]


@pytest.mark.parametrize(
    ("arguments", "expected_nodes", "expected_total", "expected_count_queries"),
    [
        pytest.param("", 3, 3, 0, id="every_node"),
        pytest.param("(offset: 0, limit: 2)", 2, 3, 1, id="first_page"),
        pytest.param('(name__value: "Rex", limit: 2)', 1, 1, 0, id="filter_with_fewer_matches_than_the_limit"),
        pytest.param("(offset: 5, limit: 2)", 0, 3, 1, id="page_past_the_end"),
    ],
)
async def test_a_list_of_identifiers_reports_the_total(
    db: InfrahubDatabase,
    default_branch: Branch,
    animals: dict[str, Node],
    arguments: str,
    expected_nodes: int,
    expected_total: int,
    expected_count_queries: int,
) -> None:
    default_branch.update_schema_hash()
    counting_db = CountingInfrahubDatabase.from_db(db=db)
    gql_params = await prepare_graphql_params(db=counting_db, branch=default_branch)

    result = await graphql(
        schema=gql_params.schema,
        source=f"query {{ TestAnimal{arguments} {{ count edges {{ node {{ id }} }} }} }}",
        context_value=gql_params.context,
    )

    assert result.errors is None
    assert result.data
    assert result.data["TestAnimal"]["count"] == expected_total
    ids = {edge["node"]["id"] for edge in result.data["TestAnimal"]["edges"]}
    assert len(ids) == expected_nodes
    assert ids <= {node.id for node in animals.values()}
    assert counting_db.count_for(COUNT_QUERY) == expected_count_queries
    assert counting_db.count_for(NODE_QUERY) == 0
