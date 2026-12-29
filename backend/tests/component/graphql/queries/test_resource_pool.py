from typing import Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch, initialization
from infrahub.core.ipam.constants import PrefixMemberType
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.resource_manager.ip_address_pool import CoreIPAddressPool
from infrahub.core.node.resource_manager.ip_prefix_pool import CoreIPPrefixPool
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.schema import NodeSchema, SchemaRoot
from infrahub.core.schema.attribute_parameters import NumberAttributeParameters
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from infrahub.graphql.initialization import GraphqlParams, prepare_graphql_params
from infrahub.pools.number_pool_repository import NumberPoolRepository
from tests.helpers.graphql import graphql
from tests.helpers.number_pool import add_pool_range, create_range_only_pool, ticket_schema_with_parameters
from tests.helpers.schema import TICKET, load_schema


@pytest.fixture
async def prefix_pools_02(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_ipam_extended_schema: SchemaBranch,
    init_nodes_registry: None,
    ip_dataset_01: dict[str, Any],
) -> dict[str, Any]:
    ns1 = ip_dataset_01["ns1"]
    ipv6_prefix_resource = ip_dataset_01["net161"]
    ipv4_prefix_resource = ip_dataset_01["net144"]
    ipv4_address_resource = ip_dataset_01["net145"]

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)
    address_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPADDRESSPOOL, branch=default_branch)

    ipv6_prefix_pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db, branch=default_branch)
    await ipv6_prefix_pool.new(
        db=db,
        name="ipv6_prefix",
        default_prefix_length=56,
        default_prefix_type="IpamIPPrefix",
        resources=[ipv6_prefix_resource],
        ip_namespace=ns1,
    )
    await ipv6_prefix_pool.save(db=db)

    ipv4_prefix_pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db, branch=default_branch)
    await ipv4_prefix_pool.new(
        db=db,
        name="ipv4_prefix",
        default_prefix_length=26,
        default_prefix_type="IpamIPPrefix",
        resources=[ipv4_prefix_resource],
        ip_namespace=ns1,
    )
    await ipv4_prefix_pool.save(db=db)

    ipv4_address_pool = await CoreIPAddressPool.init(schema=address_pool_schema, db=db, branch=default_branch)
    await ipv4_address_pool.new(
        db=db,
        name="ipv4_address",
        default_prefix_length=27,
        default_address_type="IpamIPAddress",
        resources=[ipv4_address_resource],
        ip_namespace=ns1,
    )
    await ipv4_address_pool.save(db=db)

    return {
        "ns1": ns1,
        "ipv4_address_pool": ipv4_address_pool,
        "ipv4_address_resource": ipv4_address_resource,
        "ipv4_prefix_pool": ipv4_prefix_pool,
        "ipv4_prefix_resource": ipv4_prefix_resource,
        "ipv6_prefix_pool": ipv6_prefix_pool,
        "ipv6_prefix_resource": ipv6_prefix_resource,
    }


ADDRESS_MUTATION = """
mutation CreateAddress($name: String!, $pool: String!, $identifier: String){
    TestMandatoryAddressCreate(data: {
        name: { value: $name }
        address: {
            peer: {
                from_pool: {
                    id: $pool
                    identifier: $identifier
                }
            }
        }
    }) {
        ok
        object {
            name {
                value
            }
            address {
                node {
                    address {
                        value
                    }
                }
                properties {
                    source {
                        id
                    }
                }
            }
        }
    }
}
"""

PREFIX_MUTATION = """
mutation CreatePrefix($name: String!, $pool: String!, $identifier: String){
    TestMandatoryPrefixCreate(data: {
        name: { value: $name }
        prefix: {
            peer: {
                from_pool: {
                    id: $pool
                    identifier: $identifier
                }
            }
        }
    }) {
        ok
        object {
            name {
                value
            }
            prefix {
                node {
                    prefix {
                        value
                    }
                }
                properties {
                    source {
                        id
                    }
                }
            }
        }
    }
}
"""

ALLOCATED = """
query Allocated($pool_id: String!, $resource_id: String!) {
  InfrahubResourcePoolAllocated(pool_id: $pool_id, resource_id: $resource_id) {
    count
    edges {
      node {
        branch
        display_label
        id
        identifier
        kind
        provenance
      }
    }
  }
}
"""

RESOURCES = """
query Resources($pool_ids: [ID]) {
  CoreIPAddressPool(ids: $pool_ids) {
    count
    edges {
      node {
        id
        resources {
          count
          edges {
            node {
              id
            }
          }
        }
      }
    }
  }
}
"""


@pytest.mark.neo4j
async def test_create_ipv6_prefix_and_read_allocations(
    db: InfrahubDatabase, default_branch: Branch, prefix_pools_02: dict[str, Any]
) -> None:
    ipv6_prefix_resource = prefix_pools_02["ipv6_prefix_resource"]
    ipv6_prefix_pool = prefix_pools_02["ipv6_prefix_pool"]

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    site1_result = await graphql(
        schema=gql_params.schema,
        source=PREFIX_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"name": "site1", "pool": ipv6_prefix_pool.id, "identifier": "site1"},
    )

    site2_result = await graphql(
        schema=gql_params.schema,
        source=PREFIX_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"name": "site2", "pool": ipv6_prefix_pool.id, "identifier": "site2"},
    )

    site3_result = await graphql(
        schema=gql_params.schema,
        source=PREFIX_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "name": "site3",
            "pool": ipv6_prefix_pool.id,
        },
    )

    assert not site1_result.errors
    assert site1_result.data
    assert site1_result.data["TestMandatoryPrefixCreate"]["ok"]
    site1_prefix = site1_result.data["TestMandatoryPrefixCreate"]["object"]["prefix"]["node"]["prefix"]["value"]

    assert not site2_result.errors
    assert site2_result.data
    assert site2_result.data["TestMandatoryPrefixCreate"]["ok"]
    site2_prefix = site2_result.data["TestMandatoryPrefixCreate"]["object"]["prefix"]["node"]["prefix"]["value"]

    assert not site3_result.errors
    assert site3_result.data
    assert site3_result.data["TestMandatoryPrefixCreate"]["ok"]
    site3_prefix = site3_result.data["TestMandatoryPrefixCreate"]["object"]["prefix"]["node"]["prefix"]["value"]

    allocated_result = await graphql(
        schema=gql_params.schema,
        source=ALLOCATED,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "pool_id": ipv6_prefix_pool.id,
            "resource_id": ipv6_prefix_resource.id,
        },
    )

    assert not allocated_result.errors
    assert allocated_result.data
    # The count is the three allocated within this test along and one created in the fixture
    assert allocated_result.data["InfrahubResourcePoolAllocated"]["count"] == 4

    nodes = allocated_result.data["InfrahubResourcePoolAllocated"]["edges"]

    prefixes = [node["node"]["display_label"] for node in nodes]
    assert site1_prefix in prefixes
    assert site2_prefix in prefixes
    assert site3_prefix in prefixes

    # ------------------------------------------------------------
    # Validate the utilization query in the main Branch
    # ------------------------------------------------------------
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    utilization_result = await graphql(
        schema=gql_params.schema,
        source=POOL_UTILIZATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"pool_id": ipv6_prefix_pool.id},
    )

    assert not utilization_result.errors
    assert utilization_result.data
    assert utilization_result.data["InfrahubResourcePoolUtilization"] == {
        "edges": [
            {
                "node": {
                    "display_label": "2001:db8::/48",
                    "id": ipv6_prefix_resource.id,
                    "kind": "IpamIPPrefix",
                    "utilization": 0.0,
                    "utilization_branches": 0.0,
                    "utilization_default_branch": 0.0,
                    "weight": 1208925819614629174706176,
                },
            },
        ],
        "count": 1,
        "utilization": 0.0,
        "utilization_branches": 0.0,
        "utilization_default_branch": 0.0,
    }


@pytest.mark.neo4j
async def test_create_ipv4_prefix_and_read_allocations(
    db: InfrahubDatabase, default_branch: Branch, prefix_pools_02: dict[str, Any]
) -> None:
    ipv4_prefix_resource = prefix_pools_02["ipv4_prefix_resource"]
    ipv4_prefix_pool = prefix_pools_02["ipv4_prefix_pool"]

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    site1_result = await graphql(
        schema=gql_params.schema,
        source=PREFIX_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"name": "site1", "pool": ipv4_prefix_pool.id, "identifier": "site1"},
    )

    site2_result = await graphql(
        schema=gql_params.schema,
        source=PREFIX_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"name": "site2", "pool": ipv4_prefix_pool.id, "identifier": "site2"},
    )

    site3_result = await graphql(
        schema=gql_params.schema,
        source=PREFIX_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "name": "site3",
            "pool": ipv4_prefix_pool.id,
        },
    )

    assert not site1_result.errors
    assert site1_result.data
    assert site1_result.data["TestMandatoryPrefixCreate"]["ok"]
    site1_prefix = site1_result.data["TestMandatoryPrefixCreate"]["object"]["prefix"]["node"]["prefix"]["value"]

    assert not site2_result.errors
    assert site2_result.data
    assert site2_result.data["TestMandatoryPrefixCreate"]["ok"]
    site2_prefix = site2_result.data["TestMandatoryPrefixCreate"]["object"]["prefix"]["node"]["prefix"]["value"]

    assert not site3_result.errors
    assert site3_result.data
    assert site3_result.data["TestMandatoryPrefixCreate"]["ok"]
    site3_prefix = site3_result.data["TestMandatoryPrefixCreate"]["object"]["prefix"]["node"]["prefix"]["value"]

    allocated_result = await graphql(
        schema=gql_params.schema,
        source=ALLOCATED,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "pool_id": ipv4_prefix_pool.id,
            "resource_id": ipv4_prefix_resource.id,
        },
    )

    assert not allocated_result.errors
    assert allocated_result.data
    assert allocated_result.data["InfrahubResourcePoolAllocated"]["count"] == 3

    nodes = allocated_result.data["InfrahubResourcePoolAllocated"]["edges"]

    prefixes = [node["node"]["display_label"] for node in nodes]
    assert site1_prefix in prefixes
    assert site2_prefix in prefixes
    assert site3_prefix in prefixes


@pytest.mark.neo4j
async def test_create_ipv4_address_and_read_allocations(
    db: InfrahubDatabase, default_branch: Branch, prefix_pools_02: dict[str, Any]
) -> None:
    ipv4_address_resource = prefix_pools_02["ipv4_address_resource"]
    ipv4_address_pool = prefix_pools_02["ipv4_address_pool"]

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    device1_result = await graphql(
        schema=gql_params.schema,
        source=ADDRESS_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"name": "device1", "pool": ipv4_address_pool.id, "identifier": "site1"},
    )

    device2_result = await graphql(
        schema=gql_params.schema,
        source=ADDRESS_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"name": "device1", "pool": ipv4_address_pool.id, "identifier": "site2"},
    )

    device3_result = await graphql(
        schema=gql_params.schema,
        source=ADDRESS_MUTATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"name": "device3", "pool": ipv4_address_pool.id, "identifier": "site3"},
    )

    assert not device1_result.errors
    assert device1_result.data
    assert device1_result.data["TestMandatoryAddressCreate"]["ok"]
    device1_address = device1_result.data["TestMandatoryAddressCreate"]["object"]["address"]["node"]["address"]["value"]

    assert not device2_result.errors
    assert device2_result.data
    assert device2_result.data["TestMandatoryAddressCreate"]["ok"]
    device2_address = device2_result.data["TestMandatoryAddressCreate"]["object"]["address"]["node"]["address"]["value"]

    assert not device3_result.errors
    assert device3_result.data
    assert device3_result.data["TestMandatoryAddressCreate"]["ok"]
    device3_address = device3_result.data["TestMandatoryAddressCreate"]["object"]["address"]["node"]["address"]["value"]

    allocated_result = await graphql(
        schema=gql_params.schema,
        source=ALLOCATED,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "pool_id": ipv4_address_pool.id,
            "resource_id": ipv4_address_resource.id,
        },
    )

    assert not allocated_result.errors
    assert allocated_result.data
    assert allocated_result.data["InfrahubResourcePoolAllocated"]["count"] == 3

    nodes = allocated_result.data["InfrahubResourcePoolAllocated"]["edges"]

    addresses = [node["node"]["display_label"] for node in nodes]
    assert device1_address in addresses
    assert device2_address in addresses
    assert device3_address in addresses
    assert [node["node"]["provenance"] for node in nodes] == [None, None, None], (
        "only a number pool says whether it allocated the value"
    )


async def test_read_resources_in_pool_with_branch(
    db: InfrahubDatabase, default_branch: Branch, prefix_pools_02: dict[str, Any]
) -> None:
    ns1 = prefix_pools_02["ns1"]
    ipv4_address_pool = prefix_pools_02["ipv4_address_pool"]
    peers = await ipv4_address_pool.resources.get_peers(db=db)

    # At first there should be 1 resource
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    resources_result = await graphql(
        schema=gql_params.schema,
        source=RESOURCES,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"pool_id": ipv4_address_pool.id},
    )

    assert not resources_result.errors
    assert resources_result.data
    assert resources_result.data["CoreIPAddressPool"]["edges"][0]["node"]["resources"]["count"] == 1

    # Create a branch
    branch = await create_branch(branch_name="issue-3579", db=db)

    # Create a prefix and add it to resource pool in branch
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=branch)
    rfc5735 = await Node.init(db=db, schema=prefix_schema, branch=branch)
    await rfc5735.new(db=db, prefix="192.0.2.0/24", ip_namespace=ns1)
    await rfc5735.save(db=db)

    # Resource manager in the branch
    branched_ipv4_address_pool = await NodeManager.get_one(db=db, id=ipv4_address_pool.id, branch=branch)
    await branched_ipv4_address_pool.resources.update(db=db, data=list(peers.values()) + [rfc5735])
    await branched_ipv4_address_pool.save(db=db)
    branched_peers = await branched_ipv4_address_pool.resources.get_peers(db=db)
    branched_peer_ids = [peer.id for peer in branched_peers.values()]

    # In main there should be 1 resource
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    resources_result = await graphql(
        schema=gql_params.schema,
        source=RESOURCES,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"pool_ids": [ipv4_address_pool.id]},
    )

    assert not resources_result.errors
    assert resources_result.data
    assert resources_result.data["CoreIPAddressPool"]["count"] == 1
    assert resources_result.data["CoreIPAddressPool"]["edges"][0]["node"]["resources"]["count"] == 2
    assert {
        edge["node"]["id"]
        for edge in resources_result.data["CoreIPAddressPool"]["edges"][0]["node"]["resources"]["edges"]
    } == set(branched_peer_ids)

    # In branch there should be 2 resources
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch.name)
    resources_result = await graphql(
        schema=gql_params.schema,
        source=RESOURCES,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"pool_ids": [branched_ipv4_address_pool.id]},
    )

    assert not resources_result.errors
    assert resources_result.data
    assert resources_result.data["CoreIPAddressPool"]["count"] == 1
    assert resources_result.data["CoreIPAddressPool"]["edges"][0]["node"]["resources"]["count"] == 2
    assert {
        edge["node"]["id"]
        for edge in resources_result.data["CoreIPAddressPool"]["edges"][0]["node"]["resources"]["edges"]
    } == set(branched_peer_ids)


async def test_read_resources_in_pool_new_schema_in_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    init_nodes_registry: None,
    default_ipnamespace: Node,
    ipam_schema: SchemaRoot,
) -> None:
    branch2 = await create_branch(db=db, branch_name="branch2")

    schema_branch2 = registry.schema.get_schema_branch(name=branch2.name)
    schema_branch2.load_schema(schema=ipam_schema)
    schema_branch2.process()

    registry.schema.set_schema_branch(name=branch2.name, schema=schema_branch2)
    branch2.update_schema_hash()

    prefix_schema = schema_branch2.get_node(name="IpamIPPrefix")

    # -----------------------
    # Create some objects in BRANCH2
    # -----------------------
    ns1 = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await ns1.new(db=db, name="ns1")
    await ns1.save(db=db)

    net146 = await Node.init(db=db, schema=prefix_schema, branch=branch2)
    await net146.new(db=db, prefix="10.0.0.0/8", ip_namespace=ns1, member_type=PrefixMemberType.PREFIX.value)
    await net146.save(db=db)

    net140 = await Node.init(db=db, schema=prefix_schema, branch=branch2)
    await net140.new(db=db, prefix="10.10.0.0/16", ip_namespace=ns1, parent=net146)
    await net140.save(db=db)

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=branch2)
    ipv4_prefix_pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db, branch=branch2)
    await ipv4_prefix_pool.new(
        db=db,
        name="ipv4_prefix",
        default_prefix_length=16,
        default_prefix_type="IpamIPPrefix",
        resources=[net146],
        ip_namespace=ns1,
    )
    await ipv4_prefix_pool.save(db=db)

    IP_PREFIX_RESOURCES = """
        query Resources($pool_ids: [ID]) {
            CoreIPPrefixPool(ids: $pool_ids) {
                count
                edges {
                    node {
                        id
                        resources {
                            count
                            edges {
                                node {
                                    id
                                }
                            }
                        }
                    }
                }
            }
        }
        """
    # At first there should be 1 resource
    branch2.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch2)
    resources_result = await graphql(
        schema=gql_params.schema,
        source=IP_PREFIX_RESOURCES,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"pool_ids": [ipv4_prefix_pool.id]},
    )

    assert not resources_result.errors
    assert resources_result.data
    assert resources_result.data["CoreIPPrefixPool"]["edges"][0]["node"]["resources"]["count"] == 1

    POOL_UTILIZATION = """
    query GET_RESOURCE_POOL_UTILIZATION($pool_id: String!) {
        InfrahubResourcePoolUtilization(pool_id: $pool_id) {
            edges {
                node {
                    display_label
                    kind
                    weight
                    utilization
                    utilization_branches
                    utilization_default_branch
                    __typename
                }
                __typename
            }
            count
            utilization
            utilization_branches
            utilization_default_branch
            __typename
        }
    }

    """
    # ------------------------------------------------------------
    # Validate the utilization query in the main Branch
    # ------------------------------------------------------------
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    utilization_result = await graphql(
        schema=gql_params.schema,
        source=POOL_UTILIZATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"pool_id": ipv4_prefix_pool.id},
    )

    assert not utilization_result.errors
    assert utilization_result.data
    assert utilization_result.data["InfrahubResourcePoolUtilization"] == {
        "edges": [],
        "count": 0,
        "utilization": 0.0,
        "utilization_branches": 0.0,
        "utilization_default_branch": 0.0,
        "__typename": "PoolUtilization",
    }

    # ------------------------------------------------------------
    # Validate the utilization query in Branch2
    # ------------------------------------------------------------
    branch2.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch2)
    utilization_result = await graphql(
        schema=gql_params.schema,
        source=POOL_UTILIZATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"pool_id": ipv4_prefix_pool.id},
    )

    assert not utilization_result.errors
    assert utilization_result.data
    assert utilization_result.data["InfrahubResourcePoolUtilization"] == {
        "edges": [
            {
                "__typename": "IPPrefixUtilizationEdge",
                "node": {
                    "__typename": "IPPoolUtilizationResource",
                    "display_label": "10.0.0.0/8",
                    "kind": "IpamIPPrefix",
                    "utilization": 0.390625,
                    "utilization_branches": 0.390625,
                    "utilization_default_branch": 0.0,
                    "weight": 16777216,
                },
            },
        ],
        "count": 1,
        "utilization": 0.390625,
        "utilization_branches": 0.390625,
        "utilization_default_branch": 0.0,
        "__typename": "PoolUtilization",
    }


async def test_read_resources_in_pool_with_branch_with_mutations(
    db: InfrahubDatabase, default_branch: Branch, prefix_pools_02: dict[str, Any]
) -> None:
    ns1 = prefix_pools_02["ns1"]
    ipv4_address_pool = prefix_pools_02["ipv4_address_pool"]
    peers = await ipv4_address_pool.resources.get_peers(db=db)
    peer_ids = [peer.id for peer in peers.values()]
    assert len(peer_ids) == 1
    peer_id = peer_ids[0]

    # At first there should be 1 resource
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    resources_result = await graphql(
        schema=gql_params.schema,
        source=RESOURCES,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"pool_id": ipv4_address_pool.id},
    )

    assert not resources_result.errors
    assert resources_result.data
    assert resources_result.data["CoreIPAddressPool"]["edges"][0]["node"]["resources"]["count"] == 1

    # Create a branch
    branch = await create_branch(branch_name="issue-3579", db=db)

    # Create a prefix
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch)
    prefix_result = await graphql(
        schema=gql_params.schema,
        source="""
        mutation {
            IpamIPPrefixCreate(data: {prefix: {value: "192.0.2.0/24"}, ip_namespace: {peer: {id: "%s"}}}) {
                ok
                object {
                    id
                }
            }
        }
        """
        % ns1.id,
        context_value=gql_params.context,
        root_value=None,
    )
    prefix_id = prefix_result.data["IpamIPPrefixCreate"]["object"]["id"]

    # Add it to resource pool in branch
    await graphql(
        schema=gql_params.schema,
        source="""
        mutation {
            CoreIPAddressPoolUpdate(data: {
                id: "%s", resources: {peers: [{id: "%s"}, {id: "%s"}]}
            }) {
                ok
            }
        }
        """
        % (ipv4_address_pool.id, peer_id, prefix_id),
        context_value=gql_params.context,
        root_value=None,
    )

    # In main there should be 1 resource
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    resources_result = await graphql(
        schema=gql_params.schema,
        source=RESOURCES,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"pool_ids": [ipv4_address_pool.id]},
    )

    assert not resources_result.errors
    assert resources_result.data
    assert resources_result.data["CoreIPAddressPool"]["count"] == 1
    assert resources_result.data["CoreIPAddressPool"]["edges"][0]["node"]["resources"]["count"] == 2
    assert {
        edge["node"]["id"]
        for edge in resources_result.data["CoreIPAddressPool"]["edges"][0]["node"]["resources"]["edges"]
    } == {peer_id, prefix_id}

    # In branch there should be 2 resources
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch.name)
    resources_result = await graphql(
        schema=gql_params.schema,
        source=RESOURCES,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"pool_ids": [ipv4_address_pool.id]},
    )

    assert not resources_result.errors
    assert resources_result.data
    assert resources_result.data["CoreIPAddressPool"]["count"] == 1
    assert resources_result.data["CoreIPAddressPool"]["edges"][0]["node"]["resources"]["count"] == 2
    assert {
        edge["node"]["id"]
        for edge in resources_result.data["CoreIPAddressPool"]["edges"][0]["node"]["resources"]["edges"]
    } == {peer_id, prefix_id}


async def test_address_pool_utilization_counts_every_address_of_a_pool_prefix(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    init_nodes_registry: None,
) -> None:
    namespace = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await namespace.new(db=db, name="ns-pool-prefix")
    await namespace.save(db=db)

    prefix = await Node.init(db=db, schema="IpamIPPrefix")
    await prefix.new(db=db, prefix="192.0.2.0/29", member_type="address", is_pool=True, ip_namespace=namespace)
    await prefix.save(db=db)
    for host in range(6):
        address = await Node.init(db=db, schema="IpamIPAddress")
        await address.new(db=db, address=f"192.0.2.{host}/29", ip_prefix=prefix, ip_namespace=namespace)
        await address.save(db=db)

    address_pool = await CoreIPAddressPool.init(schema=InfrahubKind.IPADDRESSPOOL, db=db, branch=default_branch)
    await address_pool.new(
        db=db,
        name="pool-prefix",
        default_address_type="IpamIPAddress",
        resources=[prefix],
        ip_namespace=namespace,
    )
    await address_pool.save(db=db)

    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    result = await graphql(
        schema=gql_params.schema,
        source=POOL_UTILIZATION,
        context_value=gql_params.context,
        variable_values={"pool_id": address_pool.id},
    )

    assert result.errors is None
    assert result.data
    assert result.data["InfrahubResourcePoolUtilization"] == {
        "count": 1,
        "edges": [
            {
                "node": {
                    "display_label": "192.0.2.0/29",
                    "id": prefix.id,
                    "kind": "IpamIPPrefix",
                    "utilization": 75.0,
                    "utilization_branches": 0.0,
                    "utilization_default_branch": 75.0,
                    "weight": 8,
                }
            }
        ],
        "utilization": 75.0,
        "utilization_branches": 0.0,
        "utilization_default_branch": 75.0,
    }


async def test_number_pool_utilization(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    await load_schema(db=db, schema=SchemaRoot(nodes=[TICKET]))
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    await initialization(db=db)
    create_ok = await graphql(
        schema=gql_params.schema,
        source=CREATE_NUMBER_POOL,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "name": "pool1",
            "node": "TestingTicket",
            "node_attribute": "ticket_id",
            "start_range": 1,
            "end_range": 10,
        },
    )

    assert create_ok.data
    assert not create_ok.errors

    pool_id = create_ok.data["CoreNumberPoolCreate"]["object"]["id"]

    (pool_range,) = await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)
    range_id = pool_range.get_id()

    first = await graphql(
        schema=gql_params.schema,
        source=CREATE_TICKET,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "title": "first",
            "pool": pool_id,
        },
    )

    second = await graphql(
        schema=gql_params.schema,
        source=CREATE_TICKET,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "title": "second",
            "pool": pool_id,
        },
    )

    third = await graphql(
        schema=gql_params.schema,
        source=CREATE_TICKET,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "title": "second",
            "pool": pool_id,
        },
    )

    assert not first.errors
    assert not second.errors
    assert not third.errors

    assert first.data
    assert second.data
    assert third.data
    first_id = first.data["TestingTicketCreate"]["object"]["id"]
    second_id = second.data["TestingTicketCreate"]["object"]["id"]
    third_id = third.data["TestingTicketCreate"]["object"]["id"]

    utilization = await graphql(
        schema=gql_params.schema,
        source=POOL_UTILIZATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "pool_id": pool_id,
        },
    )

    assert not utilization.errors
    assert utilization.data

    # The pool reports its totals, and the one range it holds reports its own underneath
    assert utilization.data["InfrahubResourcePoolUtilization"]["count"] == 1
    assert utilization.data["InfrahubResourcePoolUtilization"]["utilization"] == pytest.approx(30.0)
    range_edge = utilization.data["InfrahubResourcePoolUtilization"]["edges"][0]["node"]
    assert range_edge["id"] == range_id
    assert range_edge["kind"] == InfrahubKind.NUMBERPOOLRANGE
    assert range_edge["utilization"] == pytest.approx(30.0)

    allocation = await graphql(
        schema=gql_params.schema,
        source=POOL_ALLOCATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "pool_id": pool_id,
            "resource_id": pool_id,
        },
    )

    assert not allocation.errors
    assert allocation.data
    assert allocation.data["InfrahubResourcePoolAllocated"]["count"] == 3
    numbers = [entry["node"]["display_label"] for entry in allocation.data["InfrahubResourcePoolAllocated"]["edges"]]
    assert sorted(numbers) == ["1", "2", "3"]

    # Validate that each allocation has the node UUID as identifier
    allocations_by_value = {
        str(entry["node"]["display_label"]): entry["node"]
        for entry in allocation.data["InfrahubResourcePoolAllocated"]["edges"]
    }
    assert allocations_by_value["1"]["identifier"] == first_id
    assert allocations_by_value["2"]["identifier"] == second_id
    assert allocations_by_value["3"]["identifier"] == third_id

    remove_two = await graphql(
        schema=gql_params.schema,
        source=DELETE_TICKET,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"id": second_id},
    )
    assert not remove_two.errors

    allocation = await graphql(
        schema=gql_params.schema,
        source=POOL_ALLOCATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "pool_id": pool_id,
            "resource_id": pool_id,
        },
    )

    assert not allocation.errors
    assert allocation.data
    assert allocation.data["InfrahubResourcePoolAllocated"]["count"] == 2
    numbers = [entry["node"]["display_label"] for entry in allocation.data["InfrahubResourcePoolAllocated"]["edges"]]
    assert sorted(numbers) == ["1", "3"]


async def _ticket_graphql_params(db: InfrahubDatabase, default_branch: Branch, schema: NodeSchema) -> GraphqlParams:
    await load_schema(db=db, schema=SchemaRoot(nodes=[schema]))
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    await initialization(db=db)
    return gql_params


async def _create_ticket(db: InfrahubDatabase, kind: str, pool: CoreNumberPool, title: str) -> Node:
    ticket = await Node.init(db=db, schema=kind)
    await ticket.new(db=db, title=title, ticket_id={"from_pool": {"id": pool.id}})
    await ticket.save(db=db)
    return ticket


async def _query_allocation(gql_params: GraphqlParams, pool_id: str, resource_id: str | None = None) -> dict[str, Any]:
    allocation = await graphql(
        schema=gql_params.schema,
        source=POOL_ALLOCATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"pool_id": pool_id, "resource_id": resource_id or pool_id},
    )
    assert not allocation.errors
    assert allocation.data
    return allocation.data["InfrahubResourcePoolAllocated"]


async def test_number_pool_allocation_of_a_pool_without_range_is_empty(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    gql_params = await _ticket_graphql_params(db=db, default_branch=default_branch, schema=TICKET)
    pool = await create_range_only_pool(db=db, kind=TICKET.kind)

    assert await _query_allocation(gql_params=gql_params, pool_id=pool.get_id()) == {"count": 0, "edges": []}


async def test_number_pool_allocation_is_empty_once_the_attribute_bounds_clip_every_range_to_nothing(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    """Numbers the pool handed out from a range it no longer holds are not listed when nothing is allocatable."""
    schema = ticket_schema_with_parameters(NumberAttributeParameters(min_value=15, max_value=50))
    gql_params = await _ticket_graphql_params(db=db, default_branch=default_branch, schema=schema)
    pool = await create_range_only_pool(db=db, kind=schema.kind)
    within_bounds = await add_pool_range(db=db, pool=pool, start=20, end=30)
    for title in ("first", "second"):
        await _create_ticket(db=db, kind=schema.kind, pool=pool, title=title)
    assert (await _query_allocation(gql_params=gql_params, pool_id=pool.get_id()))["count"] == 2

    await within_bounds.delete(db=db)
    await add_pool_range(db=db, pool=pool, start=60, end=80)

    assert await _query_allocation(gql_params=gql_params, pool_id=pool.get_id()) == {"count": 0, "edges": []}


async def test_number_pool_allocation_lists_only_the_numbers_inside_the_current_ranges(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    """Numbers handed out from a range the pool no longer holds drop out of the count and the edges alike."""
    gql_params = await _ticket_graphql_params(db=db, default_branch=default_branch, schema=TICKET)
    pool = await create_range_only_pool(db=db, kind=TICKET.kind)
    initial = await add_pool_range(db=db, pool=pool, start=1, end=10)
    first, _, _, fourth = [
        await _create_ticket(db=db, kind=TICKET.kind, pool=pool, title=title)
        for title in ("first", "second", "third", "fourth")
    ]
    assert (await _query_allocation(gql_params=gql_params, pool_id=pool.get_id()))["count"] == 4

    await initial.delete(db=db)
    await add_pool_range(db=db, pool=pool, start=1, end=1)
    await add_pool_range(db=db, pool=pool, start=4, end=10)

    allocation = await _query_allocation(gql_params=gql_params, pool_id=pool.get_id())
    assert allocation["count"] == 2
    assert allocation["edges"] == [
        {
            "node": {
                "branch": default_branch.name,
                "display_label": str(number),
                "id": ticket.get_id(),
                "identifier": ticket.get_id(),
                "kind": TICKET.kind,
            }
        }
        for number, ticket in ((1, first), (4, fourth))
    ]


async def test_number_pool_allocation_of_one_range_lists_only_the_numbers_inside_it(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    gql_params = await _ticket_graphql_params(db=db, default_branch=default_branch, schema=TICKET)
    pool = await create_range_only_pool(db=db, kind=TICKET.kind)
    low = await add_pool_range(db=db, pool=pool, start=1, end=2)
    high = await add_pool_range(db=db, pool=pool, start=10, end=20)
    first, second, third = [
        await _create_ticket(db=db, kind=TICKET.kind, pool=pool, title=title) for title in ("first", "second", "third")
    ]

    def edges(*allocated: tuple[int, Node]) -> list[dict[str, Any]]:
        return [
            {
                "node": {
                    "branch": default_branch.name,
                    "display_label": str(number),
                    "id": ticket.get_id(),
                    "identifier": ticket.get_id(),
                    "kind": TICKET.kind,
                }
            }
            for number, ticket in allocated
        ]

    assert await _query_allocation(gql_params=gql_params, pool_id=pool.get_id(), resource_id=low.get_id()) == {
        "count": 2,
        "edges": edges((1, first), (2, second)),
    }
    assert await _query_allocation(gql_params=gql_params, pool_id=pool.get_id(), resource_id=high.get_id()) == {
        "count": 1,
        "edges": edges((10, third)),
    }
    assert (await _query_allocation(gql_params=gql_params, pool_id=pool.get_id()))["count"] == 3


async def test_number_pool_allocation_rejects_a_range_of_another_pool(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    gql_params = await _ticket_graphql_params(db=db, default_branch=default_branch, schema=TICKET)
    pool = await create_range_only_pool(db=db, kind=TICKET.kind)
    await add_pool_range(db=db, pool=pool, start=1, end=10)
    other_pool = await CoreNumberPool.init(db=db, schema=InfrahubKind.NUMBERPOOL)
    await other_pool.new(db=db, name="other", node=TICKET.kind, node_attribute="ticket_id")
    await other_pool.save(db=db)
    foreign_range = await add_pool_range(db=db, pool=other_pool, start=1, end=10)

    allocation = await graphql(
        schema=gql_params.schema,
        source=POOL_ALLOCATION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"pool_id": pool.get_id(), "resource_id": foreign_range.get_id()},
    )

    assert allocation.errors
    assert [error.message for error in allocation.errors] == [
        f"The selected pool_id={pool.get_id()} doesn't contain the requested resource_id={foreign_range.get_id()}"
    ]


CREATE_NUMBER_POOL = """
mutation CreateNumberPool(
    $name: String!,
    $node: String!,
    $node_attribute: String!,
    $start_range: BigInt!,
    $end_range: BigInt!
  ) {
  CoreNumberPoolCreate(
    data: {
      name: {value: $name},
      node:{value: $node},
      node_attribute: {value: $node_attribute},
      start_range: {value: $start_range},
      end_range: {value: $end_range}
    }
  ) {
    object {
      display_label
      id
    }
  }
}
"""


CREATE_TICKET = """
mutation CreateTestingTicket(
    $pool: String!,
    $title: String!
	) {
  TestingTicketCreate(
    data: {
        ticket_id: {
            from_pool: {
                id: $pool
            }
        },
        title: {value: $title}
      }) {
    object {
      id
      title { value }
      ticket_id { value }
    }
  }
}
"""

DELETE_TICKET = """
mutation DeleteTicket($id: String!) {
  TestingTicketDelete(data: {id: $id}) {
    ok
  }
}
"""

POOL_UTILIZATION = """
query PoolUtilization($pool_id: String!) {
  InfrahubResourcePoolUtilization(pool_id: $pool_id) {
    count
    edges {
      node {
        display_label
        id
        kind
        utilization
        utilization_branches
        utilization_default_branch
        weight
      }
    }
    utilization
    utilization_branches
    utilization_default_branch
  }
}
"""

POOL_ALLOCATION = """
query PoolUtilization($pool_id: String!, $resource_id: String!) {
  InfrahubResourcePoolAllocated(pool_id: $pool_id, resource_id: $resource_id) {
    count
    edges {
      node {
        branch
        display_label
        id
        identifier
        kind
      }
    }
  }
}
"""
