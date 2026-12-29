from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.node import Node
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.db_query_failer import FailingQueryInfrahubDatabase
from tests.helpers.graphql import graphql

if TYPE_CHECKING:
    from graphql import ExecutionResult

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

LIST_QUERY = "node_get_list"
COUNT_QUERY = "node_get_list_count"

PERSON_HEIGHTS = {"Ada": 170, "Bea": 170, "Cid": 170, "Dan": 180, "Eve": 180}


@dataclass(frozen=True)
class ListTotalCase:
    name: str
    arguments: str
    expected_nodes: int
    expected_total: int
    expected_count_queries: int


LIST_TOTAL_CASES = [
    ListTotalCase(
        name="no_page",
        arguments="",
        expected_nodes=5,
        expected_total=5,
        expected_count_queries=0,
    ),
    ListTotalCase(
        name="zero_limit",
        arguments="(offset: 0, limit: 0)",
        expected_nodes=5,
        expected_total=5,
        expected_count_queries=0,
    ),
    ListTotalCase(
        name="first_page",
        arguments="(offset: 0, limit: 2)",
        expected_nodes=2,
        expected_total=5,
        expected_count_queries=1,
    ),
    ListTotalCase(
        name="last_page",
        arguments="(offset: 4, limit: 2)",
        expected_nodes=1,
        expected_total=5,
        expected_count_queries=1,
    ),
    ListTotalCase(
        name="page_past_the_end",
        arguments="(offset: 10, limit: 2)",
        expected_nodes=0,
        expected_total=5,
        expected_count_queries=1,
    ),
    ListTotalCase(
        name="offset_without_limit",
        arguments="(offset: 3)",
        expected_nodes=2,
        expected_total=5,
        expected_count_queries=0,
    ),
    ListTotalCase(
        name="offset_past_the_end_without_limit",
        arguments="(offset: 10)",
        expected_nodes=0,
        expected_total=5,
        expected_count_queries=1,
    ),
    ListTotalCase(
        name="filter_with_fewer_matches_than_the_limit",
        arguments="(height__value: 180, offset: 0, limit: 3)",
        expected_nodes=2,
        expected_total=2,
        expected_count_queries=0,
    ),
    ListTotalCase(
        name="filter_with_more_matches_than_the_limit",
        arguments="(height__value: 170, offset: 0, limit: 2)",
        expected_nodes=2,
        expected_total=3,
        expected_count_queries=1,
    ),
    ListTotalCase(
        name="filter_without_match",
        arguments="(height__value: 1, offset: 0, limit: 2)",
        expected_nodes=0,
        expected_total=0,
        expected_count_queries=0,
    ),
    ListTotalCase(
        name="hfid",
        arguments='(hfid: ["Cid"])',
        expected_nodes=1,
        expected_total=1,
        expected_count_queries=0,
    ),
]


@pytest.fixture
async def person_ids(
    db: InfrahubDatabase, default_branch: Branch, animal_person_schema: SchemaBranch
) -> dict[str, str]:
    ids: dict[str, str] = {}
    for name, height in PERSON_HEIGHTS.items():
        person = await Node.init(db=db, schema="TestPerson", branch=default_branch)
        await person.new(db=db, name=name, height=height)
        await person.save(db=db)
        ids[name] = person.id
    return ids


async def _read_persons(db: InfrahubDatabase, branch: Branch, arguments: str) -> ExecutionResult:
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch)
    return await graphql(
        schema=gql_params.schema,
        source=f"query {{ TestPerson{arguments} {{ count edges {{ node {{ name {{ value }} }} }} }} }}",
        context_value=gql_params.context,
    )


def _get_names(result: ExecutionResult) -> list[str]:
    assert result.data
    return sorted(edge["node"]["name"]["value"] for edge in result.data["TestPerson"]["edges"])


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in LIST_TOTAL_CASES])
async def test_a_page_reports_the_total_and_counts_only_when_it_does_not_show_it(
    db: InfrahubDatabase, default_branch: Branch, person_ids: dict[str, str], case: ListTotalCase
) -> None:
    counting_db = CountingInfrahubDatabase.from_db(db=db)

    result = await _read_persons(db=counting_db, branch=default_branch, arguments=case.arguments)

    assert result.errors is None
    assert result.data
    assert result.data["TestPerson"]["count"] == case.expected_total
    assert len(_get_names(result=result)) == case.expected_nodes
    assert counting_db.count_for(COUNT_QUERY) == case.expected_count_queries


async def test_a_full_page_with_every_requested_id_needs_no_count(
    db: InfrahubDatabase, default_branch: Branch, person_ids: dict[str, str]
) -> None:
    counting_db = CountingInfrahubDatabase.from_db(db=db)
    arguments = f'(ids: ["{person_ids["Ada"]}", "{person_ids["Eve"]}"], limit: 2)'

    result = await _read_persons(db=counting_db, branch=default_branch, arguments=arguments)

    assert result.errors is None
    assert result.data
    assert result.data["TestPerson"]["count"] == 2
    assert _get_names(result=result) == ["Ada", "Eve"]
    assert counting_db.count_for(COUNT_QUERY) == 0


@pytest.mark.parametrize("failing_query", [LIST_QUERY, COUNT_QUERY])
async def test_a_failure_of_the_page_or_of_its_count_is_the_error_of_the_request(
    db: InfrahubDatabase, default_branch: Branch, person_ids: dict[str, str], failing_query: str
) -> None:
    failing_db = FailingQueryInfrahubDatabase.from_db(db=db, failing_query_names={failing_query})

    result = await _read_persons(db=failing_db, branch=default_branch, arguments="(offset: 0, limit: 2)")

    assert result.errors
    assert [error.message for error in result.errors] == [f"Query '{failing_query}' failed on purpose"]
