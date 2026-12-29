from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.node import Node
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.graphql import graphql


async def test_iphost_hfid_roundtrip_via_graphql(
    db: InfrahubDatabase, default_branch: Branch, data_schema: None
) -> None:
    """A bare IPHost value provided at creation time is exposed in canonical form via GraphQL.

    The returned hfid can be fed back as input to retrieve the same node.
    """
    schema_root = SchemaRoot(
        nodes=[
            {
                "name": "HostAddress",
                "namespace": "Test",
                "human_friendly_id": ["address__value"],
                "display_label": "address__value",
                "attributes": [{"name": "address", "kind": "IPHost", "unique": True}],
            }
        ]
    )
    registry.schema.register_schema(schema=schema_root, branch=default_branch.name)

    node = await Node.init(db=db, schema="TestHostAddress", branch=default_branch)
    await node.new(db=db, address="192.0.2.10")
    await node.save(db=db)

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    fetch_query = """
    query {
        TestHostAddress {
            edges {
                node {
                    id
                    hfid
                    address { value }
                }
            }
        }
    }
    """
    fetch_result = await graphql(
        schema=gql_params.schema,
        source=fetch_query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert fetch_result.errors is None
    assert fetch_result.data
    edges = fetch_result.data["TestHostAddress"]["edges"]
    assert len(edges) == 1
    returned_node = edges[0]["node"]
    assert returned_node["address"]["value"] == "192.0.2.10/32"
    assert returned_node["hfid"] == ["192.0.2.10/32"]

    lookup_query = """
    query LookupByHfid($hfid: [String]) {
        TestHostAddress(hfid: $hfid) {
            edges {
                node {
                    id
                    hfid
                }
            }
        }
    }
    """
    lookup_result = await graphql(
        schema=gql_params.schema,
        source=lookup_query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"hfid": returned_node["hfid"]},
    )

    assert lookup_result.errors is None
    assert lookup_result.data
    looked_up = lookup_result.data["TestHostAddress"]["edges"]
    assert len(looked_up) == 1
    assert looked_up[0]["node"]["id"] == node.id
    assert looked_up[0]["node"]["hfid"] == ["192.0.2.10/32"]


async def test_hfid_of_a_page_of_peers_does_not_read_the_relationships_of_each_peer(
    db: InfrahubDatabase, default_branch: Branch, animal_person_schema: SchemaBranch
) -> None:
    """The HFID of an animal holds the name of its owner, so computing it would read the owner of every peer."""
    walker = await Node.init(db=db, schema="TestPerson", branch=default_branch)
    await walker.new(db=db, name="Walker")
    await walker.save(db=db)
    for owner_name, dog_name in (("Ada", "Rex"), ("Bea", "Rex"), ("Cid", "Bolt")):
        owner = await Node.init(db=db, schema="TestPerson", branch=default_branch)
        await owner.new(db=db, name=owner_name)
        await owner.save(db=db)
        dog = await Node.init(db=db, schema="TestDog", branch=default_branch)
        await dog.new(db=db, name=dog_name, breed="Labrador", owner=owner, best_friend=walker)
        await dog.save(db=db)

    query = """
    query BestFriends($id: ID!) {
        TestPerson(ids: [$id]) {
            edges {
                node {
                    best_friends(limit: 10) {
                        edges { node { hfid } }
                    }
                }
            }
        }
    }
    """
    default_branch.update_schema_hash()
    counting_db = CountingInfrahubDatabase.from_db(db=db)
    gql_params = await prepare_graphql_params(db=counting_db, branch=default_branch)
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"id": walker.id},
    )

    assert result.errors is None
    assert result.data
    peers = result.data["TestPerson"]["edges"][0]["node"]["best_friends"]["edges"]
    assert sorted(peer["node"]["hfid"] for peer in peers) == [["Ada", "Rex"], ["Bea", "Rex"], ["Cid", "Bolt"]]
    assert counting_db.count_for("relationship_get_peer") == 1
