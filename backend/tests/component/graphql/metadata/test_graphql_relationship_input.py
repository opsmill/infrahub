from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.constants import RelationshipCardinality
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from tests.helpers.graphql import graphql_query
from tests.helpers.ownership import add_node, create, create_groups, own, read_node, run

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

GROUP_NAMES = ("server-team", "network-team")

SERVER_SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(
            name="Address", namespace="Test", attributes=[AttributeSchema(name="name", kind="Text", unique=True)]
        ),
        NodeSchema(
            name="Server",
            namespace="Test",
            attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
            relationships=[
                RelationshipSchema(
                    name="ip_addresses",
                    peer="TestAddress",
                    optional=True,
                    cardinality=RelationshipCardinality.MANY,
                    identifier="server__ip_addresses",
                ),
                RelationshipSchema(
                    name="primary_address",
                    peer="TestAddress",
                    optional=True,
                    cardinality=RelationshipCardinality.ONE,
                    identifier="server__primary_address",
                ),
            ],
        ),
        NodeSchema(
            name="DeletedServer",
            namespace="Test",
            attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
            relationships=[
                RelationshipSchema(
                    name="primary_address",
                    peer="TestAddress",
                    optional=True,
                    cardinality=RelationshipCardinality.ONE,
                    identifier="deleted_server__primary_address",
                )
            ],
        ),
        NodeSchema(
            name="Rack",
            namespace="Test",
            attributes=[
                AttributeSchema(name="name", kind="Text", unique=True),
                AttributeSchema(name="items", kind="Text", optional=True),
            ],
            relationships=[
                RelationshipSchema(
                    name="primary_address",
                    peer="TestAddress",
                    optional=True,
                    cardinality=RelationshipCardinality.ONE,
                    identifier="rack__primary_address",
                )
            ],
        ),
    ]
)

READ_SERVER = """
query($ids: [ID]) {
    TestServer(ids: $ids) {
        edges {
            node {
                ip_addresses {
                    edges { node { name { value } } }
                    ownership { state origin origin_node { id } owners { id } }
                    sources { id }
                }
                primary_address {
                    node { name { value } }
                    ownership { state origin origin_node { id } owners { id } }
                    sources { id }
                }
            }
        }
    }
}
"""

CREATE_SERVER = """
mutation($name: String!, $addresses: RelationshipManyInput, $primary: RelationshipOneInput) {
    TestServerCreate(data: {name: {value: $name}, ip_addresses: $addresses, primary_address: $primary}) {
        object { id }
    }
}
"""

UPDATE_SERVER = """
mutation($id: String!, $addresses: RelationshipManyInput, $primary: RelationshipOneInput) {
    TestServerUpdate(data: {id: $id, ip_addresses: $addresses, primary_address: $primary}) { ok }
}
"""


def peers(*ids: str) -> list[dict[str, str]]:
    return [{"id": node_id} for node_id in ids]


def addresses(*names: str) -> list[dict[str, Any]]:
    return [{"node": {"name": {"value": name}}} for name in names]


@dataclass
class RefusedRelationshipInputTestCase:
    name: str
    relationships: dict[str, Any]
    """The relationship inputs. The mutation refuses them before it reads a node, so the IDs need no node."""

    expected_message: str


REFUSED_RELATIONSHIP_INPUT_TEST_CASES = [
    RefusedRelationshipInputTestCase(
        name="null_relationship_input",
        relationships={"ip_addresses": None},
        expected_message=(
            "A relationship input cannot be null. To remove peers, use `peer: null` or `peers: []` at ip_addresses"
        ),
    ),
    RefusedRelationshipInputTestCase(
        name="null_peers",
        relationships={"ip_addresses": {"peers": None}},
        expected_message="`peers` cannot be null. To remove all peers, use `peers: []` at ip_addresses.peers",
    ),
    RefusedRelationshipInputTestCase(
        name="link_owner_in_a_peer",
        relationships={"primary_address": {"peer": {"id": "address-id", "_relation__owner": "group-id"}}},
        expected_message=(
            "Links have no owners. Use `owners` on the relationship input to set the owners of the relationship"
            " at primary_address.peer"
        ),
    ),
    RefusedRelationshipInputTestCase(
        name="null_sources",
        relationships={"ip_addresses": {"peers": [{"id": "address-id"}], "sources": None}},
        expected_message="Sources must be a list at ip_addresses.sources",
    ),
]


@dataclass
class KindTestCase:
    name: str
    kind: str


KIND_TEST_CASES = [
    KindTestCase(name="kind_name_holds_a_mutation_action", kind="TestDeletedServer"),
    KindTestCase(name="attribute_named_like_a_dict_method", kind="TestRack"),
]


class TestRelationshipInput:
    """Each relationship input is an object with the peers, the owners and the sources of the relationship."""

    @pytest.fixture(scope="class")
    async def groups(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> dict[str, str]:
        registry.schema.register_schema(schema=SERVER_SCHEMA, branch=default_branch_scope_class.name)
        default_branch_scope_class.update_schema_hash()
        return await create_groups(db=db, names=GROUP_NAMES)

    @pytest.fixture(scope="class")
    async def address_ids(self, db: InfrahubDatabase, groups: dict[str, str]) -> list[str]:
        return [(await add_node(db=db, kind="TestAddress", name=f"10.0.0.{index}")).id for index in range(3)]

    async def test_create_sets_the_peers_the_owners_and_the_sources_of_each_relationship(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, groups: dict[str, str], address_ids: list[str]
    ) -> None:
        branch = default_branch_scope_class
        server_team, network_team = groups["server-team"], groups["network-team"]

        server_id = await create(
            db,
            branch,
            CREATE_SERVER,
            "TestServer",
            name="srv-create",
            addresses={"peers": peers(*address_ids[:2]), "owners": peers(network_team), "sources": peers(server_team)},
            primary={"peer": {"id": address_ids[2]}, "owners": []},
        )

        assert await read_node(db=db, branch=branch, query=READ_SERVER, kind="TestServer", node_id=server_id) == {
            "ip_addresses": {
                "edges": addresses("10.0.0.0", "10.0.0.1"),
                "ownership": own(server_id, network_team),
                "sources": [{"id": server_team}],
            },
            "primary_address": {"node": {"name": {"value": "10.0.0.2"}}, "ownership": own(server_id), "sources": []},
        }

    async def test_update_without_peers_changes_only_the_owners_and_the_sources(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, groups: dict[str, str], address_ids: list[str]
    ) -> None:
        branch = default_branch_scope_class
        server_team, network_team = groups["server-team"], groups["network-team"]
        server_id = await create(
            db,
            branch,
            CREATE_SERVER,
            "TestServer",
            name="srv-lists-only",
            addresses={"peers": peers(address_ids[0])},
            primary={"peer": {"id": address_ids[1]}},
        )

        await run(
            db=db,
            branch=branch,
            query=UPDATE_SERVER,
            variables={
                "id": server_id,
                "addresses": {"owners": peers(network_team), "sources": peers(server_team)},
                "primary": {"sources": peers(network_team)},
            },
        )

        assert await read_node(db=db, branch=branch, query=READ_SERVER, kind="TestServer", node_id=server_id) == {
            "ip_addresses": {
                "edges": addresses("10.0.0.0"),
                "ownership": own(server_id, network_team),
                "sources": [{"id": server_team}],
            },
            "primary_address": {
                "node": {"name": {"value": "10.0.0.1"}},
                "ownership": {"state": "INHERIT", "origin": None, "origin_node": None, "owners": []},
                "sources": [{"id": network_team}],
            },
        }

    async def test_null_peer_and_empty_peers_remove_the_peers_and_keep_the_lists(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, groups: dict[str, str], address_ids: list[str]
    ) -> None:
        branch = default_branch_scope_class
        network_team = groups["network-team"]
        server_id = await create(
            db,
            branch,
            CREATE_SERVER,
            "TestServer",
            name="srv-remove-peers",
            addresses={"peers": peers(*address_ids[:2]), "owners": peers(network_team)},
            primary={"peer": {"id": address_ids[2]}, "sources": peers(network_team)},
        )

        await run(
            db=db,
            branch=branch,
            query=UPDATE_SERVER,
            variables={"id": server_id, "addresses": {"peers": []}, "primary": {"peer": None}},
        )

        assert await read_node(db=db, branch=branch, query=READ_SERVER, kind="TestServer", node_id=server_id) == {
            "ip_addresses": {"edges": [], "ownership": own(server_id, network_team), "sources": []},
            "primary_address": {
                "node": None,
                "ownership": {"state": "INHERIT", "origin": None, "origin_node": None, "owners": []},
                "sources": [{"id": network_team}],
            },
        }

    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in KIND_TEST_CASES])
    async def test_create_reads_the_relationship_input_of_each_kind(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        groups: dict[str, str],
        address_ids: list[str],
        test_case: KindTestCase,
    ) -> None:
        branch = default_branch_scope_class
        network_team = groups["network-team"]
        create_query = f"""
        mutation($name: String!, $primary: RelationshipOneInput) {{
            {test_case.kind}Create(data: {{name: {{value: $name}}, primary_address: $primary}}) {{ object {{ id }} }}
        }}
        """
        read_query = f"""
        query($ids: [ID]) {{
            {test_case.kind}(ids: $ids) {{
                edges {{
                    node {{
                        primary_address {{
                            node {{ name {{ value }} }}
                            ownership {{ state origin origin_node {{ id }} owners {{ id }} }}
                        }}
                    }}
                }}
            }}
        }}
        """

        node_id = await create(
            db,
            branch,
            create_query,
            test_case.kind,
            name=test_case.name,
            primary={"peer": {"id": address_ids[0]}, "owners": peers(network_team)},
        )

        assert await read_node(db=db, branch=branch, query=read_query, kind=test_case.kind, node_id=node_id) == {
            "primary_address": {"node": {"name": {"value": "10.0.0.0"}}, "ownership": own(node_id, network_team)}
        }

    @pytest.mark.parametrize(
        "test_case", [pytest.param(tc, id=tc.name) for tc in REFUSED_RELATIONSHIP_INPUT_TEST_CASES]
    )
    async def test_input_is_refused_and_creates_nothing(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        groups: dict[str, str],
        test_case: RefusedRelationshipInputTestCase,
    ) -> None:
        branch = default_branch_scope_class
        data = {"name": {"value": test_case.name}} | test_case.relationships

        result = await graphql_query(
            query="mutation($data: TestServerCreateInput!) { TestServerCreate(data: $data) { ok } }",
            db=db,
            branch=branch,
            variables={"data": data},
        )

        assert result.errors is not None
        assert [error.message for error in result.errors] == [test_case.expected_message]
        listed = await run(
            db=db,
            branch=branch,
            query="query($name: String!) { TestServer(name__value: $name) { count } }",
            variables={"name": test_case.name},
        )
        assert listed == {"TestServer": {"count": 0}}

    async def test_list_of_peers_is_refused_before_the_mutation_runs(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, address_ids: list[str]
    ) -> None:
        query = """
        mutation($address: String!) {
            TestServerCreate(data: {name: {value: "srv-list"}, ip_addresses: [{id: $address}]}) { ok }
        }
        """

        result = await graphql_query(
            query=query, db=db, branch=default_branch_scope_class, variables={"address": address_ids[0]}
        )

        assert result.errors is not None
        assert [(error.message, error.path) for error in result.errors] == [
            ("Expected value of type 'RelationshipManyInput', found [{id: $address}].", None)
        ]
