from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.query.node import NodeListGetAttributeQuery
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import PermissionDeniedError
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.api.dependencies import build_graphql_query_permission_checker
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.graphql import graphql

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema import NodeSchema
    from infrahub.core.schema.schema_branch import SchemaBranch

VALUE_QUERY = """
query {
    TestCriticality {
        edges {
            node {
                name { value is_default }
                label { value is_default }
                description { value is_default }
                color { value is_default }
                is_false { value is_default }
            }
        }
    }
}
"""

VALUE_QUERY_WITH_METADATA = """
query {
    TestCriticality {
        edges {
            node_metadata { created_at }
            node {
                name { value is_default }
            }
        }
    }
}
"""

RESTRICTED_QUERY = """
query {
    TestCriticality {
        permissions {
            edges {
                node {
                    kind
                    view
                }
            }
        }
        edges {
            node {
                name { value is_default }
            }
        }
    }
}
"""

NESTED_QUERY = """
query {
    TestPerson {
        edges {
            node {
                name { value is_default }
                cars {
                    edges {
                        node {
                            name { value is_default }
                        }
                    }
                }
                limited_cars: cars(limit: 1) {
                    edges {
                        node {
                            name { value is_default }
                        }
                    }
                }
            }
        }
    }
}
"""

EMPTY_ROOT_QUERY = """
query {
    TestCriticality(name__value: "no-such-criticality") {
        edges {
            node {
                name { value }
            }
        }
    }
    }
"""


@pytest.fixture
def attribute_query_rows(monkeypatch: pytest.MonkeyPatch) -> list[list[dict[str, Any]]]:
    rows_by_query: list[list[dict[str, Any]]] = []
    execute_query = InfrahubDatabase.execute_query

    async def capture_rows(self: InfrahubDatabase, *args: Any, **kwargs: Any) -> list[Any]:
        results = await execute_query(self, *args, **kwargs)
        if kwargs.get("name") == NodeListGetAttributeQuery.name:
            rows_by_query.append([dict(record) for record in results])
        return results

    monkeypatch.setattr(InfrahubDatabase, "execute_query", capture_rows)
    return rows_by_query


async def _execute_graphql(
    *,
    db: InfrahubDatabase,
    branch: Branch,
    query: str,
    rows_by_query: list[list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
    at: Timestamp | None = None,
    account_session: AccountSession | None = None,
    force_canonical: bool = False,
) -> tuple[dict[str, Any], list[list[dict[str, Any]]]]:
    rows_by_query.clear()
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(
        db=db,
        branch=branch,
        at=at,
        account_session=account_session,
    )

    if force_canonical:
        original_init = NodeListGetAttributeQuery.init

        async def canonical_init(cls: type[NodeListGetAttributeQuery], *args: Any, **kwargs: Any) -> Any:
            kwargs.pop("group_values", None)
            return await original_init(*args, **kwargs)

        with monkeypatch.context() as canonical_patch:
            canonical_patch.setattr(NodeListGetAttributeQuery, "init", classmethod(canonical_init))
            result = await graphql(schema=gql_params.schema, source=query, context_value=gql_params.context)
    else:
        result = await graphql(schema=gql_params.schema, source=query, context_value=gql_params.context)

    return result.formatted, list(rows_by_query)


async def _assert_permission_checker_denies_before_resolution(
    *,
    db: InfrahubDatabase,
    branch: Branch,
    account_session: AccountSession,
    query: str,
    rows_by_query: list[list[dict[str, Any]]],
) -> None:
    rows_by_query.clear()
    gql_params = await prepare_graphql_params(
        db=db,
        branch=branch,
        account_session=account_session,
    )
    analyzed_query = InfrahubGraphQLQueryAnalyzer(
        query=query,
        schema_branch=db.schema.get_schema_branch(name=branch.name),
        schema=gql_params.schema,
        branch=branch,
    )

    with pytest.raises(PermissionDeniedError):
        await build_graphql_query_permission_checker().check(
            db=db,
            account_session=account_session,
            analyzed_query=analyzed_query,
            query_parameters=gql_params,
            branch=branch,
        )

    assert rows_by_query == []


@pytest.mark.parametrize("invalid_default", [False, True], ids=["values", "errors"])
async def test_value_only_graphql_read_matches_canonical_and_returns_grouped_rows(
    db: InfrahubDatabase,
    default_branch: Branch,
    criticality_schema: NodeSchema,
    attribute_query_rows: list[list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
    invalid_default: bool,
) -> None:
    for name, description in [("equal-a", "present"), ("equal-b", None), ("third", None)]:
        node = await Node.init(db=db, schema=criticality_schema, branch=default_branch)
        await node.new(db=db, name=name, label="shared" if name != "third" else None, level=4, description=description)
        await node.save(db=db)

    if invalid_default:
        await db.execute_query(
            query="""
            MATCH (:Attribute {name: "name"})-[:HAS_VALUE]->(av:AttributeValue {value: $name})
            SET av.is_default = $invalid
            """,
            params={"name": "equal-a", "invalid": "not-a-boolean"},
        )

    grouped_response, grouped_rows = await _execute_graphql(
        db=db,
        branch=default_branch,
        query=VALUE_QUERY,
        rows_by_query=attribute_query_rows,
        monkeypatch=monkeypatch,
    )
    canonical_response, canonical_rows = await _execute_graphql(
        db=db,
        branch=default_branch,
        query=VALUE_QUERY,
        rows_by_query=attribute_query_rows,
        monkeypatch=monkeypatch,
        force_canonical=True,
    )

    assert grouped_response == canonical_response
    if invalid_default:
        errors = grouped_response["errors"]
        assert len(errors) == 1
        assert errors[0]["path"][-2:] == ["name", "is_default"]

    assert len(grouped_rows) == 1
    assert len(grouped_rows[0]) == 3
    assert all(tuple(row) == ("node_uuid", "attributes") for row in grouped_rows[0])
    assert canonical_rows
    assert all({"n", "a", "av"} <= set(row) for query_rows in canonical_rows for row in query_rows)

    if invalid_default:
        return
    assert grouped_response.get("errors") is None
    edges = grouped_response["data"]["TestCriticality"]["edges"]
    assert len(edges) == 3
    labels = [edge["node"]["label"]["value"] if edge["node"]["label"] else None for edge in edges]
    assert Counter(labels)["shared"] == 2
    by_name = {edge["node"]["name"]["value"]: edge["node"] for edge in edges}
    assert by_name["equal-a"]["description"]["value"] == "present"
    assert by_name["equal-b"]["description"]["value"] is None
    assert by_name["equal-b"]["description"]["is_default"] is True
    assert by_name["equal-a"]["color"] == {"value": "#444444", "is_default": True}
    assert by_name["equal-a"]["is_false"] == {"value": False, "is_default": True}


async def test_value_reads_preserve_branch_history_and_restricted_session(
    db: InfrahubDatabase,
    default_branch: Branch,
    criticality_schema: NodeSchema,
    session_first_account: AccountSession,
    attribute_query_rows: list[list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    node = await Node.init(db=db, schema=criticality_schema, branch=default_branch)
    await node.new(db=db, name="before", level=4)
    await node.save(db=db)
    feature_branch = await create_branch(branch_name="grouped-attribute-values", db=db)
    before_change = Timestamp()
    branch_node = await NodeManager.get_one(db=db, id=node.id, branch=feature_branch)
    branch_node.name.value = "after"
    await branch_node.save(db=db)

    contexts = [
        (default_branch, None, None, VALUE_QUERY),
        (feature_branch, None, None, VALUE_QUERY),
        (feature_branch, before_change, None, VALUE_QUERY),
        (feature_branch, None, session_first_account, RESTRICTED_QUERY),
    ]
    observed_shapes: list[list[dict[str, Any]]] = []
    for branch, at, account_session, query in contexts:
        grouped_response, grouped_rows = await _execute_graphql(
            db=db,
            branch=branch,
            query=query,
            rows_by_query=attribute_query_rows,
            monkeypatch=monkeypatch,
            at=at,
            account_session=account_session,
        )
        canonical_response, canonical_rows = await _execute_graphql(
            db=db,
            branch=branch,
            query=query,
            rows_by_query=attribute_query_rows,
            monkeypatch=monkeypatch,
            at=at,
            account_session=account_session,
            force_canonical=True,
        )

        assert grouped_response == canonical_response
        observed_shapes.extend(grouped_rows)
        assert grouped_response.get("errors") is None
        assert grouped_response["data"]["TestCriticality"]["edges"][0]["node"]["name"]["value"] == (
            "before" if branch is default_branch or at else "after"
        )
        assert canonical_rows
        if account_session:
            assert grouped_response["data"]["TestCriticality"]["permissions"]["edges"][0]["node"]["view"] == "DENY"
            for permission_query in (VALUE_QUERY, VALUE_QUERY_WITH_METADATA):
                await _assert_permission_checker_denies_before_resolution(
                    db=db,
                    branch=branch,
                    account_session=account_session,
                    query=permission_query,
                    rows_by_query=attribute_query_rows,
                )

    assert len(observed_shapes) == 4
    assert all(tuple(row) == ("node_uuid", "attributes") for rows in observed_shapes for row in rows)


async def test_value_only_read_with_no_matching_roots_returns_empty_edges(
    db: InfrahubDatabase,
    default_branch: Branch,
    criticality_low: Node,
    attribute_query_rows: list[list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    grouped_response, grouped_rows = await _execute_graphql(
        db=db,
        branch=default_branch,
        query=EMPTY_ROOT_QUERY,
        rows_by_query=attribute_query_rows,
        monkeypatch=monkeypatch,
    )
    canonical_response, canonical_rows = await _execute_graphql(
        db=db,
        branch=default_branch,
        query=EMPTY_ROOT_QUERY,
        rows_by_query=attribute_query_rows,
        monkeypatch=monkeypatch,
        force_canonical=True,
    )

    assert grouped_response == canonical_response
    assert grouped_response.get("errors") is None
    assert grouped_response["data"]["TestCriticality"]["edges"] == []
    assert grouped_rows == canonical_rows == []
    assert criticality_low.id


async def test_unsupported_metadata_selection_uses_canonical_rows(
    db: InfrahubDatabase,
    default_branch: Branch,
    criticality_low: Node,
    attribute_query_rows: list[list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    grouped_response, grouped_rows = await _execute_graphql(
        db=db,
        branch=default_branch,
        query=VALUE_QUERY_WITH_METADATA,
        rows_by_query=attribute_query_rows,
        monkeypatch=monkeypatch,
    )
    canonical_response, canonical_rows = await _execute_graphql(
        db=db,
        branch=default_branch,
        query=VALUE_QUERY_WITH_METADATA,
        rows_by_query=attribute_query_rows,
        monkeypatch=monkeypatch,
        force_canonical=True,
    )

    assert grouped_response == canonical_response
    assert [[tuple(row) for row in query_rows] for query_rows in grouped_rows] == [
        [tuple(row) for row in query_rows] for query_rows in canonical_rows
    ]
    assert grouped_rows
    assert all({"n", "a", "av"} <= set(row) for query_rows in grouped_rows for row in query_rows)
    assert grouped_response["data"]["TestCriticality"]["edges"][0]["node"]["name"]["value"] == "low"
    assert criticality_low.id


async def test_duplicate_attribute_candidates_use_canonical_fallback(
    db: InfrahubDatabase,
    default_branch: Branch,
    criticality_low: Node,
    attribute_query_rows: list[list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await db.execute_query(
        query="""
        MATCH (n:Node {uuid: $uuid})-[ha:HAS_ATTRIBUTE]->(a:Attribute {name: "name"})
        MATCH (a)-[hv:HAS_VALUE]->(av:AttributeValue)
        MATCH (a)-[hp:IS_PROTECTED]->(protected:Boolean)
        WHERE ha.status = "active" AND ha.to IS NULL
            AND hv.status = "active" AND hv.to IS NULL
            AND hp.status = "active" AND hp.to IS NULL
        CREATE (n)-[duplicate_ha:HAS_ATTRIBUTE]->(duplicate:Attribute {
            uuid: randomUUID(), name: a.name, branch_support: a.branch_support
        })
        SET duplicate_ha = properties(ha)
        CREATE (duplicate)-[duplicate_hv:HAS_VALUE]->(av)
        SET duplicate_hv = properties(hv)
        CREATE (duplicate)-[duplicate_hp:IS_PROTECTED]->(protected)
        SET duplicate_hp = properties(hp)
        """,
        params={"uuid": criticality_low.id},
    )

    grouped_response, grouped_rows = await _execute_graphql(
        db=db,
        branch=default_branch,
        query=VALUE_QUERY,
        rows_by_query=attribute_query_rows,
        monkeypatch=monkeypatch,
    )
    canonical_response, canonical_rows = await _execute_graphql(
        db=db,
        branch=default_branch,
        query=VALUE_QUERY,
        rows_by_query=attribute_query_rows,
        monkeypatch=monkeypatch,
        force_canonical=True,
    )

    assert grouped_response == canonical_response
    assert len(grouped_rows) == 2
    assert len(grouped_rows[0]) == 1
    assert tuple(grouped_rows[0][0]) == ("node_uuid", "attributes")
    assert Counter(attribute["name"] for attribute in grouped_rows[0][0]["attributes"])["name"] == 2
    assert grouped_rows[1]
    assert all({"n", "a", "av"} <= set(row) for row in grouped_rows[1])
    assert canonical_rows


async def test_many_relationship_peer_reads_group_values_and_keep_empty_parents(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    attribute_query_rows: list[list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    person_schema = car_person_schema.get_node(name="TestPerson")
    car_schema = car_person_schema.get_node(name="TestCar")
    person_with_cars = await Node.init(db=db, schema=person_schema, branch=default_branch)
    await person_with_cars.new(db=db, name="Rae", height=180)
    await person_with_cars.save(db=db)
    person_without_cars = await Node.init(db=db, schema=person_schema, branch=default_branch)
    await person_without_cars.new(db=db, name="Sol", height=170)
    await person_without_cars.save(db=db)
    for name in ("shared-car-a", "shared-car-b"):
        car = await Node.init(db=db, schema=car_schema, branch=default_branch)
        await car.new(db=db, name=name, nbr_seats=4, is_electric=True, owner=person_with_cars)
        await car.save(db=db)

    grouped_response, grouped_rows = await _execute_graphql(
        db=db,
        branch=default_branch,
        query=NESTED_QUERY,
        rows_by_query=attribute_query_rows,
        monkeypatch=monkeypatch,
    )
    canonical_response, canonical_rows = await _execute_graphql(
        db=db,
        branch=default_branch,
        query=NESTED_QUERY,
        rows_by_query=attribute_query_rows,
        monkeypatch=monkeypatch,
        force_canonical=True,
    )

    assert grouped_response == canonical_response
    assert len(grouped_rows) == 3
    canonical_grouped_rows = [
        query_rows for query_rows in grouped_rows if query_rows and {"n", "a", "av"} <= set(query_rows[0])
    ]
    value_grouped_rows = [
        query_rows for query_rows in grouped_rows if query_rows and tuple(query_rows[0]) == ("node_uuid", "attributes")
    ]
    assert len(canonical_grouped_rows) == 1
    assert len(canonical_grouped_rows[0]) == 2
    assert len(value_grouped_rows) == 2
    assert sorted(len(query_rows) for query_rows in value_grouped_rows) == [1, 2]
    assert canonical_rows
    assert all({"n", "a", "av"} <= set(row) for query_rows in canonical_rows for row in query_rows)
    people = grouped_response["data"]["TestPerson"]["edges"]
    assert len(people) == 2
    assert next(edge["node"] for edge in people if edge["node"]["name"]["value"] == "Sol")["cars"]["edges"] == []
    assert all(
        len(edge["node"]["limited_cars"]["edges"]) == (1 if edge["node"]["name"]["value"] == "Rae" else 0)
        for edge in people
    )
