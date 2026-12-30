from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.core.query import (
    Query,
    QueryNode,
    QueryRel,
    QueryRelDirection,
    QueryResult,
    QueryType,
    cleanup_return_labels,
    sort_results_by_time,
)
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase


class Query01(Query):
    type = QueryType.READ

    async def query_init(self, db: InfrahubDatabase, *args, **kwargs) -> None:
        self.order_by = ["at.name", "r2.from"]

        query = """
        MATCH (n) WHERE n.uuid = $uuid
        MATCH (n)-[r1]-(at:Attribute)-[r2]-(av)
        """

        self.return_labels = ["n", "at", "av", "r1", "r2"]
        self.params["uuid"] = "5ffa45d4"

        self.add_to_query(query)


class Query02(Query):
    type = QueryType.WRITE

    async def query_init(self, db: InfrahubDatabase, *args, **kwargs) -> None:
        query = """
        CREATE (n1:NewNode { name: "test1"})-[:IS_CONNECTED]->(n2:NewNode { name: "test2"})
        """

        self.return_labels = ["n1", "n2"]
        self.add_to_query(query)


def test_cleanup_return_labels() -> None:
    assert cleanup_return_labels(["r", "n", "l"]) == ["r", "n", "l"]
    assert cleanup_return_labels(["r.uuid", "n", "l"]) == ["r.uuid", "n", "l"]
    assert cleanup_return_labels(["ID(r) as  myid", "n", "l"]) == ["myid", "n", "l"]


async def test_query_base(db: InfrahubDatabase) -> None:
    query = await Query01.init(db=db)
    expected_query = "MATCH (n) WHERE n.uuid = $uuid\nMATCH (n)-[r1]-(at:Attribute)-[r2]-(av)\nRETURN n,at,av,r1,r2\nORDER BY at.name,r2.from"

    assert query.get_query() == expected_query


async def test_insert_variables_in_query(db: InfrahubDatabase, simple_dataset_01: dict) -> None:
    params = {
        "my": "tooshort",
        "mystring": "5ffa45d4",
        "mylist1": ["1", "2", "3"],
        "mylist2": [1, 2, 3],
        "myint": 198,
        "mydict": {"name": "myprop", "value": 12},
    }

    query_lines = [
        "MATCH (n1) WHERE n1.uuid = $mystring",
        "MATCH (n2) WHERE n2.uuid in $mylist1",
        "MATCH (n3) WHERE n3.uuid in $mylist2",
        "MATCH (n4) WHERE n4.uuid in $myint",
        "CREATE (a)-[:HAS_VALUE $mydict ]->(av)",
        "MATCH (n6) WHERE n4.uuid = $mydict.name",
    ]

    expected_query_lines = [
        'MATCH (n1) WHERE n1.uuid = "5ffa45d4"',
        "MATCH (n2) WHERE n2.uuid in ['1', '2', '3']",
        "MATCH (n3) WHERE n3.uuid in [1, 2, 3]",
        "MATCH (n4) WHERE n4.uuid in 198",
        'CREATE (a)-[:HAS_VALUE { name: "myprop", value: 12 } ]->(av)',
        'MATCH (n6) WHERE n4.uuid = "myprop"',
    ]

    result = Query.insert_variables_in_query(query="\n".join(query_lines), variables=params)
    assert result == "\n".join(expected_query_lines)


async def test_query_results(db: InfrahubDatabase, simple_dataset_01: dict) -> None:
    query = await Query01.init(db=db)

    assert query.has_been_executed is False
    await query.execute(db=db)

    assert query.has_been_executed is True

    assert query.num_of_results == 3
    assert query.results[0].get("at") is not None


async def test_query_stats(db: InfrahubDatabase, simple_dataset_01: dict) -> None:
    query = await Query02.init(db=db)
    await query.execute(db=db)

    assert query.has_been_executed is True
    assert query.stats.stats
    assert query.stats.get_counter("nodes_created") == 2
    assert query.stats.get_counter("relationships_created") == 1


async def test_query_results_limit_offset(db: InfrahubDatabase, simple_dataset_01: dict) -> None:
    query = await Query01.init(db=db, limit=2, offset=1)
    await query.execute(db=db)
    assert query.num_of_results == 2
    expected_values = [result.get("av").get("value") for result in query.results]
    assert expected_values == ["accord", 5]

    query = await Query01.init(db=db, limit=2)
    await query.execute(db=db)
    assert query.num_of_results == 2
    expected_values = [result.get("av").get("value") for result in query.results]
    assert set(expected_values) == {"accord", "volt"}

    query = await Query01.init(db=db, offset=2)
    await query.execute(db=db)
    assert query.num_of_results == 1
    expected_values = [result.get("av").get("value") for result in query.results]
    assert expected_values == [5]


async def test_query_async(db: InfrahubDatabase, simple_dataset_01: dict) -> None:
    query = await Query01.init(db=db)

    assert query.has_been_executed is False
    await query.execute(db=db)

    assert query.has_been_executed is True

    assert query.num_of_results == 3
    assert query.results[0].get("at") is not None


async def test_query_count(db: InfrahubDatabase, simple_dataset_01: dict) -> None:
    query = await Query01.init(db=db)
    assert await query.count(db=db) == 3


async def test_query_result_getters(neo4j_factory: Any) -> None:
    time0 = Timestamp()

    n1 = neo4j_factory.hydrate_node(111, {"Car"}, {"uuid": "n1"}, "111")
    n2 = neo4j_factory.hydrate_node(222, {"AttributeValue"}, {"uuid": "n1a1", "name": "name"}, "222")
    r1 = neo4j_factory.hydrate_relationship(
        1112221,
        111,
        222,
        "HAS_ATTRIBUTE",
        {
            "branch": "main",
            "from": time0.subtract(seconds=60).to_string(),
            "to": time0.subtract(seconds=30).to_string(),
            "status": "active",
        },
    )
    r2 = neo4j_factory.hydrate_relationship(
        1112222,
        111,
        222,
        "HAS_ATTRIBUTE",
        {"branch": "main", "from": time0.subtract(seconds=30).to_string(), "to": None, "status": "active"},
    )

    qr = QueryResult(
        data=[n1, r1, r2, n2],
        labels=cleanup_return_labels(
            [
                "n1",
                "r1",
                "r2",
                "n2",
            ]
        ),
    )
    assert list(qr.get_rels()) == [r1, r2]
    assert list(qr.get_nodes()) == [n1, n2]
    assert qr.get("n1") == n1
    assert qr.get("r1") == r1
    assert qr.get("r2") == r2

    with pytest.raises(ValueError):
        qr.get("r3")


async def test_sort_results_by_time(neo4j_factory: Any) -> None:
    time0 = Timestamp()

    n1 = neo4j_factory.hydrate_node(111, {"Car"}, {"uuid": "n1"}, "111")
    n2 = neo4j_factory.hydrate_node(222, {"AttributeValue"}, {"uuid": "n1a1", "name": "name"}, "222")
    r1 = neo4j_factory.hydrate_relationship(
        1112221,
        111,
        222,
        "HAS_ATTRIBUTE",
        {
            "branch": "main",
            "from": time0.subtract(seconds=60).to_string(),
            "to": time0.subtract(seconds=30).to_string(),
            "status": "active",
        },
    )
    r2 = neo4j_factory.hydrate_relationship(
        1112222,
        111,
        222,
        "HAS_ATTRIBUTE",
        {"branch": "main", "from": time0.subtract(seconds=30).to_string(), "to": None, "status": "active"},
    )
    r3 = neo4j_factory.hydrate_relationship(
        1112223,
        111,
        222,
        "HAS_ATTRIBUTE",
        {
            "branch": "main",
            "from": time0.subtract(seconds=90).to_string(),
            "to": time0.subtract(seconds=60).to_string(),
            "status": "active",
        },
    )

    qr1 = QueryResult(data=[n1, n2, r1], labels=cleanup_return_labels(["n1", "n2", "r"]))
    qr2 = QueryResult(data=[n1, n2, r2], labels=cleanup_return_labels(["n1", "n2", "r"]))
    qr3 = QueryResult(data=[n1, n2, r3], labels=cleanup_return_labels(["n1", "n2", "r"]))

    results = sort_results_by_time(results=[qr1, qr2, qr3], rel_label="r")
    assert list(results) == [qr3, qr1, qr2]

    results = sort_results_by_time(results=[qr3, qr2, qr1], rel_label="r")
    assert list(results) == [qr3, qr1, qr2]


@dataclass(frozen=True)
class RelationshipScoreCase:
    name: str
    first_id: int
    """The hydrator of the session keeps the entities it built by ID, so each case uses IDs of its own."""
    relationships: list[dict[str, Any]]
    branch_score: int
    time_score: int
    has_deleted_rels: bool


RELATIONSHIP_SCORE_CASES = [
    RelationshipScoreCase(
        name="active_and_deleted_on_two_branches",
        first_id=9100,
        relationships=[
            {
                "branch": "main",
                "branch_level": 1,
                "from": "2026-01-01T00:00:00Z",
                "to": "2026-01-02T00:00:00Z",
                "status": "active",
            },
            {"branch": "branch1", "branch_level": 2, "from": "2026-01-02T00:00:00Z", "status": "deleted"},
            {"branch": "main", "branch_level": 1, "from": "2026-01-03T00:00:00Z", "status": "active"},
            {"name": "no-branch-properties"},
        ],
        branch_score=4,
        time_score=5,
        has_deleted_rels=True,
    ),
    RelationshipScoreCase(
        name="active_on_the_default_branch",
        first_id=9200,
        relationships=[
            {"branch": "main", "branch_level": 1, "from": "2026-01-01T00:00:00Z", "status": "active"},
        ],
        branch_score=1,
        time_score=2,
        has_deleted_rels=False,
    ),
    RelationshipScoreCase(
        name="branch_and_branch_level_on_different_relationships",
        first_id=9300,
        relationships=[
            {"branch": "main", "from": "2026-01-01T00:00:00Z", "status": "active"},
            {"branch_level": 2, "status": "active"},
        ],
        branch_score=2,
        time_score=2,
        has_deleted_rels=False,
    ),
]


@pytest.mark.parametrize("case", RELATIONSHIP_SCORE_CASES, ids=lambda case: case.name)
def test_query_result_scores_its_relationships(neo4j_factory: Any, case: RelationshipScoreCase) -> None:
    node = neo4j_factory.hydrate_node(case.first_id, {"Node"}, {"uuid": "n1"}, str(case.first_id))
    relationships = [
        neo4j_factory.hydrate_relationship(case.first_id + 1 + index, case.first_id, 222, "HAS_ATTRIBUTE", properties)
        for index, properties in enumerate(case.relationships)
    ]
    labels = ["n", *(f"r{index}" for index in range(len(relationships)))]

    result = QueryResult(data=[node, *relationships], labels=cleanup_return_labels(labels))

    assert (result.branch_score, result.time_score, result.has_deleted_rels) == (
        case.branch_score,
        case.time_score,
        case.has_deleted_rels,
    )


def test_query_node() -> None:
    assert str(QueryNode()) == "()"
    assert str(QueryNode(name="n")) == "(n)"
    assert str(QueryNode(name="n", labels=["MyObject"])) == "(n:MyObject)"
    assert str(QueryNode(labels=["MyObject"])) == "(:MyObject)"
    assert str(QueryNode(name="n", labels=["MyObject", "OtherClass"])) == "(n:MyObject:OtherClass)"
    assert str(QueryNode(name="n", labels=["MyObject"], params={"name": "john"})) == '(n:MyObject { name: "john" })'
    assert str(QueryNode(name="n", labels=["MyObject"], params={"name": "$myvar"})) == "(n:MyObject { name: $myvar })"


def test_query_rel() -> None:
    assert str(QueryRel()) == "-[]-"
    assert str(QueryRel(name="r2")) == "-[r2]-"
    assert str(QueryRel(name="r2", direction=QueryRelDirection.INBOUND)) == "<-[r2]-"
    assert str(QueryRel(name="r2", direction=QueryRelDirection.OUTBOUND)) == "-[r2]->"
    assert str(QueryRel(name="r2", labels=["HAS_VALUE"])) == "-[r2:HAS_VALUE]-"
    assert str(QueryRel(labels=["HAS_VALUE"])) == "-[:HAS_VALUE]-"
    assert str(QueryRel(name="r2", labels=["HAS_VALUE", "IS_RELATED"])) == "-[r2:HAS_VALUE:IS_RELATED]-"
    assert (
        str(QueryRel(name="r2", labels=["HAS_VALUE"], params={"name": "john"})) == '-[r2:HAS_VALUE { name: "john" }]-'
    )
    assert str(QueryRel(labels=["HAS_VALUE"], params={"name": "john"})) == '-[:HAS_VALUE { name: "john" }]-'
    assert (
        str(QueryRel(labels=["HAS_VALUE"], params={"name": "$myvar"}, direction=QueryRelDirection.OUTBOUND))
        == "-[:HAS_VALUE { name: $myvar }]->"
    )
    assert (
        str(QueryRel(labels=["HAS_VALUE"], direction=QueryRelDirection.OUTBOUND, length_max=3))
        == "-[:HAS_VALUE*1..3]->"
    )
