from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.constants.database import DatabaseType
from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.timestamp import Timestamp
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.resolvers.many_relationship import ManyRelationshipResolver
from infrahub.graphql.resolvers.single_relationship import SingleRelationshipResolver
from infrahub.profiles.data_reader import ProfileDataReader
from infrahub.profiles.node_applier import NodeProfilesApplier
from tests.helpers.graphql import graphql

if TYPE_CHECKING:
    from graphql import FormattedExecutionResult

    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema import NodeSchema
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

CANONICAL_READ_POLICY = GroupedAttributeReadPolicy(database_type=DatabaseType.MEMGRAPH)
"""Never applies, because a grouped read is made only on Neo4j."""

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

ANIMAL_QUERY = """
query {
    TestAnimal(order: {node_metadata: {created_at: ASC}}) {
        count
        edges {
            node {
                id
                hfid
                display_label
                __typename
                name { value }
                weight { value is_default }
                owner { node { id hfid display_label __typename } }
                best_friend { node { id hfid display_label __typename } }
            }
        }
    }
}
"""

PEER_VALUE_QUERY = """
query {
    TestDog {
        edges {
            node {
                hfid
                owner { node { display_label height { value is_from_profile } } }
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


async def _execute_with_policy(
    *, db: InfrahubDatabase, branch: Branch, query: str, policy: GroupedAttributeReadPolicy
) -> tuple[FormattedExecutionResult, set[str] | None]:
    """Return the response and the related node ids of a query whose resolvers decide with this policy."""
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch)
    context = gql_params.context
    context.grouped_attribute_read_policy = policy
    context.single_relationship_resolver = SingleRelationshipResolver(grouped_attribute_read_policy=policy)
    context.many_relationship_resolver = ManyRelationshipResolver(grouped_attribute_read_policy=policy)
    result = await graphql(schema=gql_params.schema, source=query, context_value=context)
    return result.formatted, context.related_node_ids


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


@dataclass(frozen=True)
class AnimalBranchCase:
    name: str
    read_on_feature_branch: bool
    expected_hfids: list[list[str]]
    expected_best_friends: list[str | None]


ANIMAL_BRANCH_CASES = [
    AnimalBranchCase(
        name="default_branch",
        read_on_feature_branch=False,
        expected_hfids=[["Ada", "Rex"], ["Bea", "Tom"]],
        expected_best_friends=["Bea", None],
    ),
    AnimalBranchCase(
        name="feature_branch",
        read_on_feature_branch=True,
        expected_hfids=[["Ada", "Bolt"], ["Bea", "Tom"]],
        expected_best_friends=[None, None],
    ),
]


class TestGroupedReadOfLabelsAndPeers:
    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in ANIMAL_BRANCH_CASES])
    async def test_labels_and_peers_match_the_canonical_read_on_every_branch(
        self, db: InfrahubDatabase, default_branch: Branch, animal_person_schema: SchemaBranch, case: AnimalBranchCase
    ) -> None:
        ada = await Node.init(db=db, schema="TestPerson", branch=default_branch)
        await ada.new(db=db, name="Ada", height=170)
        await ada.save(db=db)
        bea = await Node.init(db=db, schema="TestPerson", branch=default_branch)
        await bea.new(db=db, name="Bea")
        await bea.save(db=db)
        dog = await Node.init(db=db, schema="TestDog", branch=default_branch)
        await dog.new(db=db, name="Rex", breed="Labrador", weight=30, owner=ada, best_friend=bea)
        await dog.save(db=db)
        cat = await Node.init(db=db, schema="TestCat", branch=default_branch)
        await cat.new(db=db, name="Tom", breed="Persian", owner=bea)
        await cat.save(db=db)
        feature_branch = await create_branch(branch_name="grouped-labels", db=db)
        branch_dog = await NodeManager.get_one(db=db, id=dog.id, branch=feature_branch, raise_on_error=True)
        branch_dog.get_attribute("name").value = "Bolt"
        await branch_dog.get_relationship("best_friend").update(db=db, data=None)
        await branch_dog.save(db=db)
        branch = feature_branch if case.read_on_feature_branch else default_branch

        grouped, grouped_related_ids = await _execute_with_policy(
            db=db, branch=branch, query=ANIMAL_QUERY, policy=GroupedAttributeReadPolicy(database_type=db.db_type)
        )
        canonical, canonical_related_ids = await _execute_with_policy(
            db=db, branch=branch, query=ANIMAL_QUERY, policy=CANONICAL_READ_POLICY
        )

        assert grouped.get("errors") is None
        assert grouped == canonical
        assert grouped_related_ids == canonical_related_ids
        assert grouped["data"]
        nodes = [edge["node"] for edge in grouped["data"]["TestAnimal"]["edges"]]
        assert [node["hfid"] for node in nodes] == case.expected_hfids
        best_friends = [node["best_friend"]["node"] for node in nodes]
        assert [peer["display_label"] if peer else None for peer in best_friends] == case.expected_best_friends

    async def test_the_profile_of_a_peer_value_stays_a_related_node(
        self, db: InfrahubDatabase, default_branch: Branch, animal_person_schema: SchemaBranch
    ) -> None:
        profile = await Node.init(db=db, schema="ProfileTestPerson", branch=default_branch)
        await profile.new(db=db, profile_name="tall", height=190)
        await profile.save(db=db)
        owner = await Node.init(db=db, schema="TestPerson", branch=default_branch)
        await owner.new(db=db, name="Ada", profiles=[profile])
        await owner.save(db=db)
        profiles_applier = NodeProfilesApplier(
            db=db, branch=default_branch, profile_data_reader=ProfileDataReader(db=db, branch=default_branch)
        )
        await profiles_applier.apply_profiles(node=owner)
        await owner.save(db=db)
        dog = await Node.init(db=db, schema="TestDog", branch=default_branch)
        await dog.new(db=db, name="Rex", breed="Labrador", owner=owner)
        await dog.save(db=db)

        response, related_ids = await _execute_with_policy(
            db=db,
            branch=default_branch,
            query=PEER_VALUE_QUERY,
            policy=GroupedAttributeReadPolicy(database_type=db.db_type),
        )

        assert response.get("errors") is None
        assert response["data"] == {
            "TestDog": {
                "edges": [
                    {
                        "node": {
                            "hfid": ["Ada", "Rex"],
                            "owner": {
                                "node": {"display_label": "Ada", "height": {"value": 190, "is_from_profile": True}}
                            },
                        }
                    }
                ]
            }
        }
        assert related_ids == {dog.id, owner.id, profile.id}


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
