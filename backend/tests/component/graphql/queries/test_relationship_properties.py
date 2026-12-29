from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.node import Node
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.graphql import graphql

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

OWNER_NAMES = ("Ada", "Bea", "Cid", "Dan")
RELATIONSHIP_QUERY = "relationship_get_peer"
NODE_QUERY = "node_list_get_info"
PROPERTIES = "properties { is_protected owner { id display_label __typename } source { id display_label __typename } }"


@dataclass(frozen=True)
class RelationshipPropertiesCase:
    name: str
    relation_owner: bool
    relation_source: bool
    expected_node_queries: int


RELATIONSHIP_PROPERTIES_CASES = [
    RelationshipPropertiesCase(
        name="unset_owner_and_source", relation_owner=False, relation_source=False, expected_node_queries=2
    ),
    RelationshipPropertiesCase(name="source", relation_owner=False, relation_source=True, expected_node_queries=3),
    RelationshipPropertiesCase(
        name="owner_and_source_of_the_same_account", relation_owner=True, relation_source=True, expected_node_queries=3
    ),
]


async def _create_cars(
    db: InfrahubDatabase, branch: Branch, relation_data: dict[str, str]
) -> dict[str, tuple[str, str]]:
    """Create one car per person, and return the ids of the car and of its owner by the name of the owner."""
    ids: dict[str, tuple[str, str]] = {}
    for name in OWNER_NAMES:
        person = await Node.init(db=db, schema="TestPerson", branch=branch)
        await person.new(db=db, name=name)
        await person.save(db=db)
        car = await Node.init(db=db, schema="TestCar", branch=branch)
        await car.new(db=db, name=f"car-{name}", owner={"id": person.id, **relation_data})
        await car.save(db=db)
        ids[name] = (car.id, person.id)
    return ids


async def _execute(db: InfrahubDatabase, branch: Branch, query: str) -> dict[str, Any]:
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch)
    result = await graphql(schema=gql_params.schema, source=query, context_value=gql_params.context)
    assert result.errors is None
    assert result.data
    return result.data


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in RELATIONSHIP_PROPERTIES_CASES])
class TestPropertiesOfARelationship:
    async def test_a_page_of_nodes_reads_the_properties_of_one_relationship_together(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        first_account: Node,
        case: RelationshipPropertiesCase,
    ) -> None:
        relation_data = _get_relation_data(case=case, account=first_account)
        ids = await _create_cars(db=db, branch=default_branch, relation_data=relation_data)
        counting_db = CountingInfrahubDatabase.from_db(db=db)

        data = await _execute(
            db=counting_db,
            branch=default_branch,
            query=f"query {{ TestCar {{ edges {{ node {{ id owner {{ node {{ id name {{ value }} }} {PROPERTIES} }} }} }} }} }}",
        )

        owners_by_car_id = {edge["node"]["id"]: edge["node"]["owner"] for edge in data["TestCar"]["edges"]}
        assert owners_by_car_id == {
            car_id: {
                "node": {"id": person_id, "name": {"value": name}},
                "properties": await _get_expected_properties(db=db, case=case, account=first_account),
            }
            for name, (car_id, person_id) in ids.items()
        }
        assert counting_db.count_for(RELATIONSHIP_QUERY) == 1
        assert counting_db.count_for(NODE_QUERY) == case.expected_node_queries

    async def test_a_page_of_nodes_reads_the_properties_of_many_relationships_together(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        first_account: Node,
        case: RelationshipPropertiesCase,
    ) -> None:
        relation_data = _get_relation_data(case=case, account=first_account)
        ids = await _create_cars(db=db, branch=default_branch, relation_data=relation_data)
        counting_db = CountingInfrahubDatabase.from_db(db=db)

        data = await _execute(
            db=counting_db,
            branch=default_branch,
            query=f"query {{ TestPerson {{ edges {{ node {{ id cars {{ edges {{ node {{ id }} {PROPERTIES} }} }} }} }} }} }}",
        )

        cars_by_person_id = {edge["node"]["id"]: edge["node"]["cars"]["edges"] for edge in data["TestPerson"]["edges"]}
        assert cars_by_person_id == {
            person_id: [
                {
                    "node": {"id": car_id},
                    "properties": await _get_expected_properties(db=db, case=case, account=first_account),
                }
            ]
            for car_id, person_id in ids.values()
        }
        assert counting_db.count_for(RELATIONSHIP_QUERY) == 1
        assert counting_db.count_for(NODE_QUERY) == case.expected_node_queries


def _get_relation_data(case: RelationshipPropertiesCase, account: Node) -> dict[str, str]:
    relation_data: dict[str, str] = {}
    if case.relation_owner:
        relation_data["_relation__owner"] = account.id
    if case.relation_source:
        relation_data["_relation__source"] = account.id
    return relation_data


async def _get_expected_properties(
    db: InfrahubDatabase, case: RelationshipPropertiesCase, account: Node
) -> dict[str, Any]:
    account_reference = {
        "id": account.id,
        "display_label": await account.get_display_label(db=db),
        "__typename": account.get_kind(),
    }
    return {
        # An unprotected relationship reports no value.
        "is_protected": None,
        "owner": account_reference if case.relation_owner else None,
        "source": account_reference if case.relation_source else None,
    }


async def test_a_deleted_source_of_a_relationship_reads_as_unset(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch, first_account: Node
) -> None:
    await _create_cars(db=db, branch=default_branch, relation_data={"_relation__source": first_account.id})
    await first_account.delete(db=db)

    data = await _execute(
        db=db,
        branch=default_branch,
        query="query { TestCar { edges { node { owner { node { id } properties { source { id } } } } } } }",
    )

    sources = [edge["node"]["owner"]["properties"]["source"] for edge in data["TestCar"]["edges"]]
    assert sources == [None] * len(OWNER_NAMES)


async def test_the_human_friendly_id_of_a_peer_does_not_depend_on_the_selected_attributes(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch, first_account: Node
) -> None:
    await _create_cars(db=db, branch=default_branch, relation_data={"_relation__source": first_account.id})

    data = await _execute(
        db=db,
        branch=default_branch,
        query="query { TestCar { edges { node { owner { node { id hfid } properties { source { id } } } } } } }",
    )

    hfids = [edge["node"]["owner"]["node"]["hfid"] for edge in data["TestCar"]["edges"]]
    assert sorted(hfids) == [[name] for name in sorted(OWNER_NAMES)]
