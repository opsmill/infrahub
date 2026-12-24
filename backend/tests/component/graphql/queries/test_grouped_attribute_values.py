from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.timestamp import Timestamp
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.graphql import graphql

if TYPE_CHECKING:
    from graphql import FormattedExecutionResult

    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema import NodeSchema
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

ATTRIBUTE_FIELDS: dict[str, Any] = {
    "id": None,
    "__typename": None,
    "value": None,
    "is_default": None,
    "is_from_profile": None,
    "is_protected": None,
}
CRITICALITY_FIELDS: dict[str, Any] = dict.fromkeys(
    ("name", "label", "description", "color", "is_false"), ATTRIBUTE_FIELDS
)

VALUE_QUERY = """
query {
    TestCriticality {
        edges {
            node {
                id
                __typename
                name { id __typename value is_default is_from_profile is_protected }
                description { value is_default }
                color { value is_default }
                is_false { value is_default }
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
    TestPerson(order: {node_metadata: {created_at: ASC}}) {
        edges {
            node {
                name { value }
                cars(order: {node_metadata: {created_at: ASC}}) {
                    edges {
                        node {
                            name { value is_default }
                        }
                    }
                }
                limited_cars: cars(limit: 1, order: {node_metadata: {created_at: ASC}}) {
                    edges {
                        node {
                            name { value }
                        }
                    }
                }
            }
        }
    }
}
"""


async def _execute_graphql(
    *,
    db: InfrahubDatabase,
    branch: Branch,
    query: str,
    account_session: AccountSession | None = None,
) -> FormattedExecutionResult:
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch, account_session=account_session)
    result = await graphql(schema=gql_params.schema, source=query, context_value=gql_params.context)
    return result.formatted


async def _load_criticalities(
    *, db: InfrahubDatabase, branch: Branch, at: Timestamp | None, grouped: bool
) -> dict[str, dict[str, Any]]:
    nodes = await NodeManager.query(
        db=db,
        schema="TestCriticality",
        branch=branch,
        at=at,
        fields=CRITICALITY_FIELDS,
        grouped_attribute_read_policy=GroupedAttributeReadPolicy(database_type=db.db_type) if grouped else None,
    )
    return {node.id: await node.to_graphql(db=db, fields=CRITICALITY_FIELDS) for node in nodes}


async def _create_criticalities(*, db: InfrahubDatabase, branch: Branch, schema: NodeSchema) -> list[Node]:
    nodes = []
    for name, label, description in [
        ("equal-a", "shared", "present"),
        ("equal-b", "shared", None),
        ("third", None, None),
    ]:
        node = await Node.init(db=db, schema=schema, branch=branch)
        await node.new(db=db, name=name, label=label, level=4, description=description)
        await node.save(db=db)
        nodes.append(node)
    return nodes


@dataclass(frozen=True)
class BranchReadCase:
    name: str
    read_on_feature_branch: bool
    read_before_change: bool
    expected_name: str


BRANCH_READ_CASES = [
    BranchReadCase(
        name="default_branch_keeps_its_value",
        read_on_feature_branch=False,
        read_before_change=False,
        expected_name="equal-a",
    ),
    BranchReadCase(
        name="feature_branch_reads_its_change",
        read_on_feature_branch=True,
        read_before_change=False,
        expected_name="after",
    ),
    BranchReadCase(
        name="feature_branch_reads_the_value_before_its_change",
        read_on_feature_branch=True,
        read_before_change=True,
        expected_name="equal-a",
    ),
]


DUPLICATE_IDS = {
    "duplicate-sorts-first": "00000000-0000-0000-0000-000000000000",
    "duplicate-sorts-last": "ffffffff-ffff-ffff-ffff-ffffffffffff",
}


async def _duplicate_name_attribute(*, db: InfrahubDatabase, node_id: str, duplicate_id: str) -> str:
    """Give the node a second `name` attribute, a copy of the first with another id, and return the id of the first."""
    records = await db.execute_query(
        query="""
            MATCH (n:Node {uuid: $uuid})-[ha:HAS_ATTRIBUTE]->(a:Attribute {name: "name"})
            MATCH (a)-[hv:HAS_VALUE]->(av:AttributeValue)
            MATCH (a)-[hp:IS_PROTECTED]->(protected:Boolean)
            WHERE ha.status = "active" AND ha.to IS NULL
                AND hv.status = "active" AND hv.to IS NULL
                AND hp.status = "active" AND hp.to IS NULL
            CREATE (n)-[duplicate_ha:HAS_ATTRIBUTE]->(duplicate:Attribute {
                uuid: $duplicate_id, name: a.name, branch_support: a.branch_support
            })
            SET duplicate_ha = properties(ha)
            CREATE (duplicate)-[duplicate_hv:HAS_VALUE]->(av)
            SET duplicate_hv = properties(hv)
            CREATE (duplicate)-[duplicate_hp:IS_PROTECTED]->(protected)
            SET duplicate_hp = properties(hp)
            RETURN a.uuid AS original_id
            """,
        params={"uuid": node_id, "duplicate_id": duplicate_id},
    )
    return records[0]["original_id"]


class TestGroupedReadMatchesCanonicalRead:
    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in BRANCH_READ_CASES])
    async def test_values_and_flags_match_on_every_branch_and_time(
        self, db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema, case: BranchReadCase
    ) -> None:
        nodes = await _create_criticalities(db=db, branch=default_branch, schema=criticality_schema)
        changed = nodes[0]
        feature_branch = await create_branch(branch_name="grouped-attribute-values", db=db)
        before_change = Timestamp()
        branch_node = await NodeManager.get_one(db=db, id=changed.id, branch=feature_branch)
        branch_node.get_attribute("name").value = "after"
        await branch_node.save(db=db)
        branch = feature_branch if case.read_on_feature_branch else default_branch
        at = before_change if case.read_before_change else None

        grouped = await _load_criticalities(db=db, branch=branch, at=at, grouped=True)
        canonical = await _load_criticalities(db=db, branch=branch, at=at, grouped=False)

        assert len(grouped) == 3
        assert grouped == canonical
        assert grouped[changed.id]["name"]["value"] == case.expected_name

    async def test_duplicate_attributes_fall_back_to_the_canonical_read(
        self, db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
    ) -> None:
        nodes = await _create_criticalities(db=db, branch=default_branch, schema=criticality_schema)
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
            params={"uuid": nodes[0].id},
        )

        grouped = await _load_criticalities(db=db, branch=default_branch, at=None, grouped=True)
        canonical = await _load_criticalities(db=db, branch=default_branch, at=None, grouped=False)

        assert len(grouped) == 3
        assert grouped == canonical

    @pytest.mark.parametrize("duplicate_id", [pytest.param(value, id=name) for name, value in DUPLICATE_IDS.items()])
    async def test_duplicate_attributes_read_as_the_attribute_with_the_lowest_id(
        self, db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema, duplicate_id: str
    ) -> None:
        """Two attributes with the same name, branch and time read as one attribute, whatever the order of the rows."""
        nodes = await _create_criticalities(db=db, branch=default_branch, schema=criticality_schema)
        original_id = await _duplicate_name_attribute(db=db, node_id=nodes[0].id, duplicate_id=duplicate_id)

        grouped = await _load_criticalities(db=db, branch=default_branch, at=None, grouped=True)
        canonical = await _load_criticalities(db=db, branch=default_branch, at=None, grouped=False)

        assert grouped[nodes[0].id]["name"]["id"] == min(original_id, duplicate_id)
        assert canonical[nodes[0].id]["name"]["id"] == min(original_id, duplicate_id)


async def test_value_only_graphql_read_returns_attribute_values_and_flags(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    nodes = await _create_criticalities(db=db, branch=default_branch, schema=criticality_schema)

    response = await _execute_graphql(db=db, branch=default_branch, query=VALUE_QUERY)

    assert response.get("errors") is None
    data = response["data"]
    assert data is not None
    edges = data["TestCriticality"]["edges"]
    assert len(edges) == 3
    assert {edge["node"]["id"]: edge["node"] for edge in edges} == {
        node.id: {
            "id": node.id,
            "__typename": "TestCriticality",
            "name": {
                "id": node.get_attribute("name").id,
                "__typename": "TextAttribute",
                "value": node.get_attribute("name").value,
                "is_default": False,
                "is_from_profile": False,
                "is_protected": False,
            },
            "description": {"value": description, "is_default": description is None},
            "color": {"value": "#444444", "is_default": True},
            "is_false": {"value": False, "is_default": True},
        }
        for node, description in zip(nodes, ["present", None, None], strict=True)
    }


async def test_value_only_graphql_read_reports_an_invalid_stored_default_flag(
    db: InfrahubDatabase, default_branch: Branch, criticality_schema: NodeSchema
) -> None:
    await _create_criticalities(db=db, branch=default_branch, schema=criticality_schema)
    await db.execute_query(
        query="""
        MATCH (:Attribute {name: "name"})-[:HAS_VALUE]->(av:AttributeValue {value: $name})
        SET av.is_default = $invalid
        """,
        params={"name": "equal-a", "invalid": "not-a-boolean"},
    )

    response = await _execute_graphql(db=db, branch=default_branch, query=VALUE_QUERY)

    assert len(response["errors"]) == 1
    assert response["errors"][0]["message"] == "Boolean cannot represent a non boolean value: 'not-a-boolean'"
    assert response["errors"][0]["path"][-2:] == ["name", "is_default"]


async def test_value_only_graphql_read_keeps_permissions_of_a_restricted_session(
    db: InfrahubDatabase,
    default_branch: Branch,
    criticality_schema: NodeSchema,
    session_first_account: AccountSession,
) -> None:
    node = await Node.init(db=db, schema=criticality_schema, branch=default_branch)
    await node.new(db=db, name="restricted", level=4)
    await node.save(db=db)

    response = await _execute_graphql(
        db=db, branch=default_branch, query=RESTRICTED_QUERY, account_session=session_first_account
    )

    assert response.get("errors") is None
    assert response["data"] == {
        "TestCriticality": {
            "permissions": {"edges": [{"node": {"kind": "TestCriticality", "view": "DENY"}}]},
            "edges": [{"node": {"name": {"value": "restricted", "is_default": False}}}],
        }
    }


async def test_many_relationship_peer_reads_group_values_and_keep_empty_parents(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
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

    response = await _execute_graphql(db=db, branch=default_branch, query=NESTED_QUERY)

    assert response.get("errors") is None
    assert response["data"] == {
        "TestPerson": {
            "edges": [
                {
                    "node": {
                        "name": {"value": "Rae"},
                        "cars": {
                            "edges": [
                                {"node": {"name": {"value": "shared-car-a", "is_default": False}}},
                                {"node": {"name": {"value": "shared-car-b", "is_default": False}}},
                            ]
                        },
                        "limited_cars": {"edges": [{"node": {"name": {"value": "shared-car-a"}}}]},
                    }
                },
                {"node": {"name": {"value": "Sol"}, "cars": {"edges": []}, "limited_cars": {"edges": []}}},
            ]
        }
    }
