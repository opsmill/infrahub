import asyncio
import ipaddress
from copy import deepcopy
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import pytest
from graphql import ExecutionResult

from infrahub.auth.session import AccountSession
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import DEFAULT_IP_NAMESPACE, InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.ownership.fields import NODE_OWNERS_FIELD
from infrahub.core.ownership.models import NODE_TARGET_HOLDER
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from infrahub.events.node_action import NodeCreatedEvent
from infrahub.graphql.error_formatter import catalogue_error_formatter
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from tests.adapters.event import MemoryInfrahubEvent
from tests.helpers.graphql import graphql
from tests.helpers.ownership import add_node, read_owners, set_owners

CREATE_IPPREFIX = """
mutation CreatePrefix($prefix: String!) {
    IpamIPPrefixCreate(
        data: {
            prefix: {
                value: $prefix
            }
        }
    ) {
        ok
        object {
            id
        }
    }
}
"""

UPDATE_IPPREFIX = """
mutation UpdatePrefix($id: String!, $prefix: String!, $description: String!) {
    IpamIPPrefixUpdate(
        data: {
            id: $id
            prefix: {
                value: $prefix
            }
            description: {
                value: $description
            }
        }
    ) {
        ok
        object {
            id
        }
    }
}
"""


UPSERT_IPPREFIX_NO_ID = """
mutation UpsertPrefix($prefix: String!, $description: String!) {
    IpamIPPrefixUpsert(
        data: {
            prefix: {
                value: $prefix
            }
            description: {
                value: $description
            }
        }
    ) {
        ok
        object {
            id
            description {
                value
            }
        }
    }
}
"""

UPSERT_IPPREFIX = """
mutation UpsertPrefix($id: String!, $prefix: String!, $description: String!) {
    IpamIPPrefixUpsert(
        data: {
            id: $id
            prefix: {
                value: $prefix
            }
            description: {
                value: $description
            }
        }
    ) {
        ok
        object {
            id
            description {
                value
            }
        }
    }
}
"""

DELETE_IPPREFIX = """
mutation DeletePrefix($id: String!) {
    IpamIPPrefixDelete(
        data: {
            id: $id
        }
    ) {
        ok
    }
}
"""

GET_IPPREFIX = """
query GetPrefix($prefix: String!) {
    IpamIPPrefix(prefix__value: $prefix) {
        edges {
            node {
                id
                prefix {
                    value
                }
                is_top_level {
                    value
                }
                parent {
                    node {
                        id
                        prefix {
                            value
                        }
                    }
                }
                children {
                    edges {
                        node {
                            id
                            prefix {
                                value
                            }
                        }
                    }
                }
                ip_addresses {
                    edges {
                        node {
                            id
                            address {
                                value
                            }
                        }
                    }
                }
            }
        }
    }
}
"""

CREATE_IPADDRESS = """
mutation CreateAddress($address: String!) {
    IpamIPAddressCreate(
        data: {
            address: {
                value: $address
            }
        }
    ) {
        ok
        object {
            id
        }
    }
}
"""

UPDATE_IPADDRESS = """
mutation UpdateAddress($id: String!, $address: String!, $description: String!) {
    IpamIPAddressUpdate(
        data: {
            id: $id
            address: {
                value: $address
            }
            description: {
                value: $description
            }
        }
    ) {
        ok
        object {
            id
        }
    }
}
"""

UPSERT_IPADDRESS_NO_ID = """
mutation UpsertAddress($address: String!, $description: String!) {
    IpamIPAddressUpsert(
        data: {
            address: {
                value: $address
            }
            description: {
                value: $description
            }
        }
    ) {
        ok
        object {
            id
            description {
                value
            }
        }
    }
}
"""

UPSERT_IPADDRESS = """
mutation UpsertAddress($id: String!, $address: String!, $description: String!) {
    IpamIPAddressUpsert(
        data: {
            id: $id
            address: {
                value: $address
            }
            description: {
                value: $description
            }
        }
    ) {
        ok
        object {
            id
            description {
                value
            }
        }
    }
}
"""

GET_IPADDRESS = """
query GetAddress($address: String!) {
    IpamIPAddress(address__value: $address) {
        edges {
            node {
                id
                address {
                    value
                }
                ip_prefix {
                    node {
                        id
                        prefix {
                            value
                        }
                    }
                }
            }
        }
    }
}
"""

DELETE_IPNAMESPACE_BY_ID = """
mutation NamespaceDelete($namespace_id: String!) {
    IpamNamespaceDelete(data: {id: $namespace_id}) {
        ok
    }
}
"""

DELETE_IPNAMESPACE_BY_HFID = """
mutation NamespaceDelete($namespace_name: String!) {
    IpamNamespaceDelete(data: {hfid: [$namespace_name]}) {
        ok
    }
}
"""


class NamespaceLookup(StrEnum):
    ID = "id"
    HFID = "hfid"
    NAME_AS_ID = "name-as-id"


@dataclass(frozen=True)
class NamespaceDeleteCase:
    name: str
    lookup: NamespaceLookup
    on_user_branch: bool


NAMESPACE_DELETE_CASES: list[NamespaceDeleteCase] = [
    NamespaceDeleteCase(name="by-id", lookup=NamespaceLookup.ID, on_user_branch=False),
    NamespaceDeleteCase(name="by-hfid", lookup=NamespaceLookup.HFID, on_user_branch=False),
    NamespaceDeleteCase(name="by-name-as-id", lookup=NamespaceLookup.NAME_AS_ID, on_user_branch=False),
    NamespaceDeleteCase(name="by-id-user-branch", lookup=NamespaceLookup.ID, on_user_branch=True),
    NamespaceDeleteCase(name="by-hfid-user-branch", lookup=NamespaceLookup.HFID, on_user_branch=True),
    NamespaceDeleteCase(name="by-name-as-id-user-branch", lookup=NamespaceLookup.NAME_AS_ID, on_user_branch=True),
]


async def _delete_ipnamespace(
    db: InfrahubDatabase, branch: Branch, namespace_id: str, namespace_name: str, lookup: NamespaceLookup
) -> ExecutionResult:
    gql_params = await prepare_graphql_params(db=db, branch=branch)
    if lookup == NamespaceLookup.HFID:
        return await graphql(
            schema=gql_params.schema,
            source=DELETE_IPNAMESPACE_BY_HFID,
            context_value=gql_params.context,
            variable_values={"namespace_name": namespace_name},
        )
    return await graphql(
        schema=gql_params.schema,
        source=DELETE_IPNAMESPACE_BY_ID,
        context_value=gql_params.context,
        variable_values={"namespace_id": namespace_name if lookup == NamespaceLookup.NAME_AS_ID else namespace_id},
    )


@pytest.mark.parametrize("case", NAMESPACE_DELETE_CASES, ids=lambda case: case.name)
async def test_protected_default_ipnamespace(
    db: InfrahubDatabase, default_branch: Branch, default_ipnamespace: Node, case: NamespaceDeleteCase
) -> None:
    branch = (
        await create_branch(branch_name=f"protected-ns-{case.name}", db=db) if case.on_user_branch else default_branch
    )
    branch.update_schema_hash()
    result = await _delete_ipnamespace(
        db=db,
        branch=branch,
        namespace_id=registry.default_ipnamespace,
        namespace_name=DEFAULT_IP_NAMESPACE,
        lookup=case.lookup,
    )

    assert result.errors
    assert [error.message for error in result.errors] == ["Cannot delete default IPAM namespace"]
    assert catalogue_error_formatter(result.errors[0])["extensions"]["http_status"] == 422
    assert await NodeManager.get_one(db=db, id=registry.default_ipnamespace, branch=branch)
    assert await NodeManager.get_one(db=db, id=registry.default_ipnamespace, branch=default_branch)


@pytest.mark.parametrize("case", NAMESPACE_DELETE_CASES, ids=lambda case: case.name)
async def test_delete_regular_ipnamespace(
    db: InfrahubDatabase, default_branch: Branch, default_ipnamespace: Node, case: NamespaceDeleteCase
) -> None:
    ns1 = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await ns1.new(db=db, name="ns1")
    await ns1.save(db=db)

    branch = await create_branch(branch_name=f"delete-ns-{case.name}", db=db) if case.on_user_branch else default_branch
    branch.update_schema_hash()
    result = await _delete_ipnamespace(
        db=db, branch=branch, namespace_id=ns1.id, namespace_name="ns1", lookup=case.lookup
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamNamespaceDelete"]["ok"]
    assert await NodeManager.get_one(db=db, id=ns1.id, branch=branch) is None
    if case.on_user_branch:
        assert await NodeManager.get_one(db=db, id=ns1.id, branch=default_branch)


async def test_ipprefix_create(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
) -> None:
    """Make sure prefix can be created and parent/children relationships are set."""
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    supernet = ipaddress.ip_network("2001:db8::/32")
    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(supernet)},
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamIPPrefixCreate"]["ok"]
    assert result.data["IpamIPPrefixCreate"]["object"]["id"]

    ip_prefix = await registry.manager.get_one(id=result.data["IpamIPPrefixCreate"]["object"]["id"], db=db)
    ip_namespace = await ip_prefix.ip_namespace.get_peer(db=db)
    assert ip_namespace.id == registry.default_ipnamespace

    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(supernet)},
    )

    assert not result.errors
    assert len(result.data["IpamIPPrefix"]["edges"]) == 1
    assert not result.data["IpamIPPrefix"]["edges"][0]["node"]["parent"]["node"]
    assert result.data["IpamIPPrefix"]["edges"][0]["node"]["prefix"]["value"] == str(supernet)
    assert result.data["IpamIPPrefix"]["edges"][0]["node"]["is_top_level"]["value"]

    networks = list(supernet.subnets(new_prefix=36))
    for n in networks:
        result = await graphql(
            schema=gql_params.schema,
            source=CREATE_IPPREFIX,
            context_value=gql_params.context,
            variable_values={"prefix": str(n)},
        )

        assert not result.errors
        assert result.data["IpamIPPrefixCreate"]["ok"]

    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(networks[0])},
    )

    assert not result.errors
    assert len(result.data["IpamIPPrefix"]["edges"]) == 1
    assert result.data["IpamIPPrefix"]["edges"][0]["node"]["parent"]["node"]["prefix"]["value"] == str(supernet)
    assert not result.data["IpamIPPrefix"]["edges"][0]["node"]["is_top_level"]["value"]


async def test_ipprefix_create_with_ipnamespace(
    db: InfrahubDatabase,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    branch: Branch,
) -> None:
    ns = await Node.init(db=db, schema=InfrahubKind.NAMESPACE, branch=branch)
    await ns.new(db=db, name="ns1")
    await ns.save(db=db)

    ns_hfid = await ns.get_hfid_as_string(db=db)
    # Test with namespace by ID
    query_id = """
    mutation CreatePrefix($prefix: String!, $namespace: String!) {
        IpamIPPrefixCreate(
            data: {
                prefix: {
                    value: $prefix
                }
                ip_namespace: {
                    peer: {id: $namespace}
                }
            }
        ) {
            ok
            object {
                id
            }
        }
    }
    """

    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch)

    supernet = ipaddress.ip_network("2001:db8::/32")
    result = await graphql(
        schema=gql_params.schema,
        source=query_id,
        context_value=gql_params.context,
        variable_values={"prefix": str(supernet), "namespace": ns.id},
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamIPPrefixCreate"]["ok"]
    assert result.data["IpamIPPrefixCreate"]["object"]["id"]

    ip_prefix = await registry.manager.get_one(
        id=result.data["IpamIPPrefixCreate"]["object"]["id"], db=db, branch=branch
    )
    ip_namespace = await ip_prefix.ip_namespace.get_peer(db=db)
    assert ip_namespace.id == ns.id

    # Test with namespace by HFID
    query_hfid = """
    mutation CreatePrefixHFID($prefix: String!, $namespace_hfid: String!) {
        IpamIPPrefixCreate(
            data: {
                prefix: {
                    value: $prefix
                }
                ip_namespace: {
                    peer: {hfid: [$namespace_hfid]}
                }
            }
        ) {
            ok
            object {
                id
            }
        }
    }
    """

    result = await graphql(
        schema=gql_params.schema,
        source=query_hfid,
        context_value=gql_params.context,
        variable_values={"prefix": str(supernet), "namespace_hfid": ns_hfid},
    )

    assert not result.errors
    assert result.data["IpamIPPrefixCreate"]["ok"]
    assert result.data["IpamIPPrefixCreate"]["object"]["id"]

    ip_prefix = await registry.manager.get_one(
        id=result.data["IpamIPPrefixCreate"]["object"]["id"], db=db, branch=branch
    )
    ip_namespace = await ip_prefix.ip_namespace.get_peer(db=db)
    assert ip_namespace.id == ns.id


async def test_ipprefix_create_reverse(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
) -> None:
    """Make sure parent/children relationship are set when creating a parent after a child."""
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    subnet = ipaddress.ip_network("2001:db8::/48")
    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(subnet)},
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamIPPrefixCreate"]["ok"]

    supernet = ipaddress.ip_network("2001:db8::/32")
    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(supernet)},
    )

    assert not result.errors
    assert result.data["IpamIPPrefixCreate"]["ok"]

    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(subnet)},
    )

    assert not result.errors
    assert len(result.data["IpamIPPrefix"]["edges"]) == 1
    assert result.data["IpamIPPrefix"]["edges"][0]["node"]["parent"]["node"]["prefix"]["value"] == str(supernet)
    assert not result.data["IpamIPPrefix"]["edges"][0]["node"]["is_top_level"]["value"]


async def test_ipprefix_update(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
) -> None:
    """Make sure a prefix can be updated."""
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    subnet = ipaddress.ip_network("2001:db8::/48")
    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(subnet)},
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamIPPrefixCreate"]["ok"]

    subnet_id = result.data["IpamIPPrefixCreate"]["object"]["id"]
    result = await graphql(
        schema=gql_params.schema,
        source=UPDATE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"id": subnet_id, "prefix": str(subnet), "description": "RFC 3849"},
    )

    assert not result.errors
    assert result.data["IpamIPPrefixUpdate"]["ok"]


async def test_ipprefix_update_within_namespace(
    db: InfrahubDatabase,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    branch: Branch,
) -> None:
    """Make sure a prefix can be updated within a namespace."""
    test_ns = await Node.init(db=db, branch=branch, schema=InfrahubKind.NAMESPACE)
    await test_ns.new(db=db, name="test")
    await test_ns.save(db=db)

    ns_hfid = await test_ns.get_hfid_as_string(db=db)
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch)

    subnet = ipaddress.ip_network("2001:db8::/48")
    # Test with namespace by ID
    result = await graphql(
        schema=gql_params.schema,
        source="""
        mutation CreatePrefixInNamespace($prefix: String!, $namespace: String!) {
            IpamIPPrefixCreate(
                data: {
                    prefix: {
                        value: $prefix
                    }
                    ip_namespace: {
                        peer: {id: $namespace}
                    }
                }
            ) {
                ok
                object {
                    id
                    ip_namespace {
                        node {
                            name {
                                value
                            }
                        }
                    }
                }
            }
        }
        """,
        context_value=gql_params.context,
        variable_values={"prefix": str(subnet), "namespace": test_ns.id},
    )

    assert not result.errors
    assert result.data["IpamIPPrefixCreate"]["ok"]
    assert result.data["IpamIPPrefixCreate"]["object"]["ip_namespace"]["node"]["name"]["value"] == test_ns.name.value

    subnet_id = result.data["IpamIPPrefixCreate"]["object"]["id"]
    result = await graphql(
        schema=gql_params.schema,
        source="""
        mutation UpdatePrefixInNamespace($id: String!) {
            IpamIPPrefixUpdate(
                data: {
                    id: $id
                    description: {
                        value: "Do not change namespace"
                    }
                }
            ) {
                ok
                object {
                    id
                    ip_namespace {
                        node {
                            name {
                                value
                            }
                        }
                    }
                }
            }
        }
        """,
        context_value=gql_params.context,
        variable_values={"id": subnet_id, "namespace": test_ns.name.value},
    )

    assert not result.errors
    assert result.data["IpamIPPrefixUpdate"]["ok"]
    assert result.data["IpamIPPrefixUpdate"]["object"]["ip_namespace"]["node"]["name"]["value"] == test_ns.name.value

    # Test with namespace by HFID
    result = await graphql(
        schema=gql_params.schema,
        source="""
        mutation CreatePrefixInNamespaceHFID($prefix: String!, $namespace_hfid: String!) {
            IpamIPPrefixCreate(
                data: {
                    prefix: {
                        value: $prefix
                    }
                    ip_namespace: {
                        peer: {hfid: [$namespace_hfid]}
                    }
                }
            ) {
                ok
                object {
                    id
                    ip_namespace {
                        node {
                            name {
                                value
                            }
                        }
                    }
                }
            }
        }
        """,
        context_value=gql_params.context,
        variable_values={"prefix": str(subnet), "namespace_hfid": ns_hfid},
    )

    assert not result.errors
    assert result.data["IpamIPPrefixCreate"]["ok"]
    assert result.data["IpamIPPrefixCreate"]["object"]["ip_namespace"]["node"]["name"]["value"] == test_ns.name.value

    subnet_id = result.data["IpamIPPrefixCreate"]["object"]["id"]
    result = await graphql(
        schema=gql_params.schema,
        source="""
        mutation UpdatePrefixInNamespaceHFID($id: String!, $namespace_hfid: String!) {
            IpamIPPrefixUpdate(
                data: {
                    id: $id
                    description: {
                        value: "Do not change namespace"
                    }
                    ip_namespace: {
                        peer: {hfid: [$namespace_hfid]}
                    }
                }
            ) {
                ok
                object {
                    id
                    ip_namespace {
                        node {
                            name {
                                value
                            }
                        }
                    }
                }
            }
        }
        """,
        context_value=gql_params.context,
        variable_values={"id": subnet_id, "namespace_hfid": ns_hfid},
    )

    assert not result.errors
    assert result.data["IpamIPPrefixUpdate"]["ok"]
    assert result.data["IpamIPPrefixUpdate"]["object"]["ip_namespace"]["node"]["name"]["value"] == test_ns.name.value


async def test_ipprefix_upsert(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
) -> None:
    """Make sure a prefix can be upserted."""
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    subnet = ipaddress.ip_network("2001:db8::/48")
    result = await graphql(
        schema=gql_params.schema,
        source=UPSERT_IPPREFIX_NO_ID,
        context_value=gql_params.context,
        variable_values={"prefix": str(subnet), "description": ""},
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamIPPrefixUpsert"]["ok"]
    assert not result.data["IpamIPPrefixUpsert"]["object"]["description"]["value"]

    subnet_id = result.data["IpamIPPrefixUpsert"]["object"]["id"]
    result = await graphql(
        schema=gql_params.schema,
        source=UPSERT_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"id": subnet_id, "prefix": str(subnet), "description": "RFC 3849"},
    )

    assert not result.errors
    assert result.data["IpamIPPrefixUpsert"]["ok"]
    assert result.data["IpamIPPrefixUpsert"]["object"]["description"]["value"] == "RFC 3849"


async def test_ipprefix_delete(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
) -> None:
    """Make sure deleting a prefix relocates its children."""
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    networks = [
        ipaddress.ip_network("2001:db8::/32"),
        ipaddress.ip_network("2001:db8::/48"),
        ipaddress.ip_network("2001:db8::/56"),
        ipaddress.ip_network("2001:db8::/64"),
    ]
    network_nodes = []
    for n in networks:
        result = await graphql(
            schema=gql_params.schema,
            source=CREATE_IPPREFIX,
            context_value=gql_params.context,
            variable_values={"prefix": str(n)},
        )

        assert not result.errors
        assert result.data["IpamIPPrefixCreate"]["ok"]
        network_nodes.append(result.data["IpamIPPrefixCreate"]["object"]["id"])

    result = await graphql(
        schema=gql_params.schema,
        source=DELETE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"id": network_nodes[0]},
    )

    assert not result.errors
    assert result.data["IpamIPPrefixDelete"]["ok"]

    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(networks[1])},
    )

    # Removing the parent prefix means this prefix' parent should now be null
    assert not result.errors
    assert len(result.data["IpamIPPrefix"]["edges"]) == 1
    assert not result.data["IpamIPPrefix"]["edges"][0]["node"]["parent"]["node"]
    assert result.data["IpamIPPrefix"]["edges"][0]["node"]["is_top_level"]["value"] is True

    result = await graphql(
        schema=gql_params.schema,
        source=DELETE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"id": network_nodes[2]},
    )

    assert not result.errors
    assert result.data["IpamIPPrefixDelete"]["ok"]

    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(networks[3])},
    )

    # Removing a node in the middle should relocate children prefixes to a new parent prefix
    assert not result.errors
    assert len(result.data["IpamIPPrefix"]["edges"]) == 1
    assert result.data["IpamIPPrefix"]["edges"][0]["node"]["parent"]["node"]["id"] == network_nodes[1]


async def test_ipaddress_create(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
) -> None:
    """Make sure IP address is properly created and nested under a subnet."""
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    # Single IP address, no IP prefix
    address = ipaddress.ip_interface("192.0.2.1/24")
    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_IPADDRESS,
        context_value=gql_params.context,
        variable_values={"address": str(address)},
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamIPAddressCreate"]["ok"]
    assert result.data["IpamIPAddressCreate"]["object"]["id"]

    ip = await registry.manager.get_one(id=result.data["IpamIPAddressCreate"]["object"]["id"], db=db)
    ip_namespace = await ip.ip_namespace.get_peer(db=db)
    assert ip_namespace.id == registry.default_ipnamespace

    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPADDRESS,
        context_value=gql_params.context,
        variable_values={"address": str(address)},
    )

    assert not result.errors
    assert len(result.data["IpamIPAddress"]["edges"]) == 1
    assert not result.data["IpamIPAddress"]["edges"][0]["node"]["ip_prefix"]["node"]
    assert result.data["IpamIPAddress"]["edges"][0]["node"]["address"]["value"] == str(address)

    # Single IP address under an IP prefix
    supernet = ipaddress.ip_network("2001:db8::/48")
    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(supernet)},
    )

    assert not result.errors
    assert result.data["IpamIPPrefixCreate"]["ok"]

    address = ipaddress.ip_interface("2001:db8::1/64")
    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_IPADDRESS,
        context_value=gql_params.context,
        variable_values={"address": str(address)},
    )

    assert not result.errors
    assert result.data["IpamIPAddressCreate"]["ok"]

    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPADDRESS,
        context_value=gql_params.context,
        variable_values={"address": str(address)},
    )

    assert not result.errors
    assert len(result.data["IpamIPAddress"]["edges"]) == 1
    assert result.data["IpamIPAddress"]["edges"][0]["node"]["address"]["value"] == str(address)
    assert result.data["IpamIPAddress"]["edges"][0]["node"]["ip_prefix"]["node"]["prefix"]["value"] == str(supernet)


async def test_ipaddress_update(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
) -> None:
    """Make sure an IP address can be updated."""
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    address = ipaddress.ip_interface("192.0.2.1/24")
    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_IPADDRESS,
        context_value=gql_params.context,
        variable_values={"address": str(address)},
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamIPAddressCreate"]["ok"]

    address_id = result.data["IpamIPAddressCreate"]["object"]["id"]
    result = await graphql(
        schema=gql_params.schema,
        source=UPDATE_IPADDRESS,
        context_value=gql_params.context,
        variable_values={"id": address_id, "address": str(address), "description": "RFC 5735"},
    )

    assert not result.errors
    assert result.data["IpamIPAddressUpdate"]["ok"]


async def test_ipaddress_update_within_namespace(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
) -> None:
    """Make sure an IP address can be updated within a namespace."""
    test_ns = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await test_ns.new(db=db, name="test")
    await test_ns.save(db=db)

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    address = ipaddress.ip_interface("192.0.2.1/24")
    result = await graphql(
        schema=gql_params.schema,
        source="""
        mutation CreateAddressInNamespace($address: String!, $namespace: String!) {
            IpamIPAddressCreate(
                data: {
                    address: {
                        value: $address
                    }
                    ip_namespace: {
                        peer: {id: $namespace}
                    }
                }
            ) {
                ok
                object {
                    id
                    ip_namespace {
                        node {
                            name {
                                value
                            }
                        }
                    }
                }
            }
        }
        """,
        context_value=gql_params.context,
        variable_values={"address": str(address), "namespace": test_ns.id},
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamIPAddressCreate"]["ok"]
    assert result.data["IpamIPAddressCreate"]["object"]["ip_namespace"]["node"]["name"]["value"] == test_ns.name.value

    address_id = result.data["IpamIPAddressCreate"]["object"]["id"]
    result = await graphql(
        schema=gql_params.schema,
        source="""
        mutation UpdateAddressInNamespace($id: String!) {
            IpamIPAddressUpdate(
                data: {
                    id: $id
                    description: {
                        value: "Do not change namespace"
                    }
                }
            ) {
                ok
                object {
                    id
                    ip_namespace {
                        node {
                            name {
                                value
                            }
                        }
                    }
                }
            }
        }
        """,
        context_value=gql_params.context,
        variable_values={"id": address_id, "namespace": test_ns.name.value},
    )

    assert not result.errors
    assert result.data["IpamIPAddressUpdate"]["ok"]
    assert result.data["IpamIPAddressUpdate"]["object"]["ip_namespace"]["node"]["name"]["value"] == test_ns.name.value


async def test_ipaddress_upsert(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
) -> None:
    """Make sure an IP address can be upsert."""
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    address = ipaddress.ip_interface("192.0.2.1/24")
    result = await graphql(
        schema=gql_params.schema,
        source=UPSERT_IPADDRESS_NO_ID,
        context_value=gql_params.context,
        variable_values={"address": str(address), "description": ""},
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamIPAddressUpsert"]["ok"]
    assert not result.data["IpamIPAddressUpsert"]["object"]["description"]["value"]

    address_id = result.data["IpamIPAddressUpsert"]["object"]["id"]
    result = await graphql(
        schema=gql_params.schema,
        source=UPSERT_IPADDRESS,
        context_value=gql_params.context,
        variable_values={"id": address_id, "address": str(address), "description": "RFC 5735"},
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamIPAddressUpsert"]["ok"]
    assert result.data["IpamIPAddressUpsert"]["object"]["description"]["value"] == "RFC 5735"


async def test_ipaddress_change_ipprefix(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
) -> None:
    """Make sure relationship between an address and its prefix is properly managed."""
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    address = ipaddress.ip_interface("2001:db8::1/64")
    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_IPADDRESS,
        context_value=gql_params.context,
        variable_values={"address": str(address)},
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamIPAddressCreate"]["ok"]

    # Create subnet which contains the previously created IP should set relationships
    supernet = ipaddress.ip_network("2001:db8::/48")
    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(supernet)},
    )

    assert not result.errors
    assert result.data
    assert result.data["IpamIPPrefixCreate"]["ok"]

    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPADDRESS,
        context_value=gql_params.context,
        variable_values={"address": str(address)},
    )

    assert not result.errors
    assert len(result.data["IpamIPAddress"]["edges"]) == 1
    assert result.data["IpamIPAddress"]["edges"][0]["node"]["ip_prefix"]["node"]["prefix"]["value"] == str(supernet)

    # Check that the prefix now has an IP address
    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(supernet)},
    )

    assert not result.errors
    assert len(result.data["IpamIPPrefix"]["edges"]) == 1
    assert len(result.data["IpamIPPrefix"]["edges"][0]["node"]["ip_addresses"]["edges"]) == 1
    assert result.data["IpamIPPrefix"]["edges"][0]["node"]["ip_addresses"]["edges"][0]["node"]["address"][
        "value"
    ] == str(address)

    # Create subnet of the original one which contains the address, it should relocate it
    subnet = ipaddress.ip_network("2001:db8::/64")
    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(subnet)},
    )

    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPADDRESS,
        context_value=gql_params.context,
        variable_values={"address": str(address)},
    )

    assert not result.errors
    assert len(result.data["IpamIPAddress"]["edges"]) == 1
    assert result.data["IpamIPAddress"]["edges"][0]["node"]["ip_prefix"]["node"]["prefix"]["value"] == str(subnet)

    # Check that the subnet has the IP address now
    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(subnet)},
    )

    assert not result.errors
    assert len(result.data["IpamIPPrefix"]["edges"]) == 1
    assert result.data["IpamIPPrefix"]["edges"][0]["node"]["ip_addresses"]["edges"][0]["node"]["address"][
        "value"
    ] == str(address)

    # Check that the supernet does not have an IP address anymore
    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(supernet)},
    )

    assert not result.errors
    assert len(result.data["IpamIPPrefix"]["edges"]) == 1
    assert not result.data["IpamIPPrefix"]["edges"][0]["node"]["ip_addresses"]["edges"]

    # Create a less specific subnet, IP address should not be relocated
    middle = ipaddress.ip_network("2001:db8::/56")
    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"prefix": str(middle)},
    )

    result = await graphql(
        schema=gql_params.schema,
        source=GET_IPADDRESS,
        context_value=gql_params.context,
        variable_values={"address": str(address)},
    )

    assert not result.errors
    assert len(result.data["IpamIPAddress"]["edges"]) == 1
    assert result.data["IpamIPAddress"]["edges"][0]["node"]["ip_prefix"]["node"]["prefix"]["value"] == str(subnet)


GET_PREFIX_HIERARCHY = """
query GetPrefixHierarchy($prefix: String!) {
    IpamIPPrefix(prefix__value: $prefix) {
        edges {
            node {
                id
                prefix { value }
                ancestors { edges { node { id } } }
                parent { node { id } }
                children { edges { node { id } } }
                descendants { edges { node { id } } }
            }
        }
    }
}
"""


async def test_prefix_ancestors_descendants(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
) -> None:
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)

    ns1 = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await ns1.new(db=db, name="ns1")
    await ns1.save(db=db)
    net8 = await Node.init(db=db, schema=prefix_schema)
    await net8.new(db=db, prefix="10.0.0.0/8", ip_namespace=ns1)
    await net8.save(db=db)
    net10 = await Node.init(db=db, schema=prefix_schema)
    await net10.new(db=db, prefix="10.0.0.0/10", parent=net8, ip_namespace=ns1)
    await net10.save(db=db)
    net12 = await Node.init(db=db, schema=prefix_schema)
    await net12.new(db=db, prefix="10.0.0.0/12", parent=net10, ip_namespace=ns1)
    await net12.save(db=db)
    net14 = await Node.init(db=db, schema=prefix_schema)
    await net14.new(db=db, prefix="10.0.0.0/14", parent=net12, ip_namespace=ns1)
    await net14.save(db=db)
    net16 = await Node.init(db=db, schema=prefix_schema)
    await net16.new(db=db, prefix="10.0.0.0/16", parent=net14, ip_namespace=ns1)
    await net16.save(db=db)

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    check_before = await graphql(
        schema=gql_params.schema,
        source=GET_PREFIX_HIERARCHY,
        context_value=gql_params.context,
        variable_values={"prefix": str(net12.prefix.value)},
    )
    assert not check_before.errors
    assert check_before.data
    assert len(check_before.data["IpamIPPrefix"]["edges"]) == 1
    prefix_details = check_before.data["IpamIPPrefix"]["edges"][0]["node"]
    assert prefix_details["id"] == net12.id
    assert prefix_details["prefix"]["value"] == net12.prefix.value
    ancestors = prefix_details["ancestors"]["edges"]
    assert len(ancestors) == 2
    assert {"node": {"id": net8.id}} in ancestors
    assert {"node": {"id": net10.id}} in ancestors
    parent = prefix_details["parent"]
    assert parent == {"node": {"id": net10.id}}
    children = prefix_details["children"]["edges"]
    assert len(children) == 1
    assert {"node": {"id": net14.id}} in children
    descendants = prefix_details["descendants"]["edges"]
    assert len(descendants) == 2
    assert {"node": {"id": net14.id}} in descendants
    assert {"node": {"id": net16.id}} in descendants

    delete_middle = await graphql(
        schema=gql_params.schema,
        source=DELETE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"id": str(net12.id)},
    )
    assert not delete_middle.errors
    assert delete_middle.data["IpamIPPrefixDelete"]["ok"] is True

    check_previous_parent = await graphql(
        schema=gql_params.schema,
        source=GET_PREFIX_HIERARCHY,
        context_value=gql_params.context,
        variable_values={"prefix": str(net10.prefix.value)},
    )

    assert not check_previous_parent.errors
    assert len(check_previous_parent.data["IpamIPPrefix"]["edges"]) == 1
    prefix_details = check_previous_parent.data["IpamIPPrefix"]["edges"][0]["node"]
    assert prefix_details["id"] == net10.id
    assert prefix_details["prefix"]["value"] == net10.prefix.value
    ancestors = prefix_details["ancestors"]["edges"]
    assert ancestors == [{"node": {"id": net8.id}}]
    parent = prefix_details["parent"]
    assert parent == {"node": {"id": net8.id}}
    children = prefix_details["children"]["edges"]
    assert children == [{"node": {"id": net14.id}}]
    descendants = prefix_details["descendants"]["edges"]
    assert len(descendants) == 2
    assert {"node": {"id": net14.id}} in descendants
    assert {"node": {"id": net16.id}} in descendants

    check_previous_child = await graphql(
        schema=gql_params.schema,
        source=GET_PREFIX_HIERARCHY,
        context_value=gql_params.context,
        variable_values={"prefix": str(net14.prefix.value)},
    )

    assert not check_previous_child.errors
    assert len(check_previous_child.data["IpamIPPrefix"]["edges"]) == 1
    prefix_details = check_previous_child.data["IpamIPPrefix"]["edges"][0]["node"]
    assert prefix_details["id"] == net14.id
    assert prefix_details["prefix"]["value"] == net14.prefix.value
    ancestors = prefix_details["ancestors"]["edges"]
    assert len(ancestors) == 2
    assert {"node": {"id": net8.id}} in ancestors
    assert {"node": {"id": net10.id}} in ancestors
    parent = prefix_details["parent"]
    assert parent == {"node": {"id": net10.id}}
    children = prefix_details["children"]["edges"]
    assert children == [{"node": {"id": net16.id}}]
    descendants = prefix_details["descendants"]["edges"]
    assert descendants == [{"node": {"id": net16.id}}]


async def test_delete_top_level_prefix(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
) -> None:
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)

    ns1 = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await ns1.new(db=db, name="ns1")
    await ns1.save(db=db)
    net8 = await Node.init(db=db, schema=prefix_schema)
    await net8.new(db=db, prefix="10.0.0.0/8", ip_namespace=ns1)
    await net8.save(db=db)
    net10 = await Node.init(db=db, schema=prefix_schema)
    await net10.new(db=db, prefix="10.0.0.0/10", parent=net8, ip_namespace=ns1)
    await net10.save(db=db)

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    delete_top = await graphql(
        schema=gql_params.schema,
        source=DELETE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"id": str(net10.id)},
    )
    assert not delete_top.errors
    assert delete_top.data
    assert delete_top.data["IpamIPPrefixDelete"]["ok"] is True

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)
    delete_last_prefix = await graphql(
        schema=gql_params.schema,
        source=DELETE_IPPREFIX,
        context_value=gql_params.context,
        variable_values={"id": str(net8.id)},
    )
    assert not delete_last_prefix.errors
    assert delete_last_prefix.data
    assert delete_last_prefix.data["IpamIPPrefixDelete"]["ok"] is True

    ip_prefixes = await NodeManager.query(db=db, branch=default_branch, schema="IpamIPPrefix")
    assert len(ip_prefixes) == 0


@pytest.fixture
async def schema_with_ip_address_hfid(
    default_branch: Branch,
    register_ipam_schema: SchemaBranch,
) -> SchemaBranch:
    """Extend the base IPAM schema with human_friendly_id on IpamIPAddress and a TestDevice with an IP address relationship."""
    schema: dict[str, Any] = {
        "nodes": [
            {
                "name": "IPAddress",
                "namespace": "Ipam",
                "default_filter": "address__value",
                "order_by": ["address__value"],
                "display_label": "address__value",
                "human_friendly_id": ["address__value"],
                "branch": "aware",
                "inherit_from": [InfrahubKind.IPADDRESS],
            },
            {
                "name": "Device",
                "namespace": "Test",
                "display_label": "name__value",
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                ],
                "relationships": [
                    {
                        "name": "primary_ip",
                        "peer": "IpamIPAddress",
                        "identifier": "device__primary_ip",
                        "cardinality": "one",
                        "optional": True,
                        "kind": "Attribute",
                    },
                ],
            },
        ],
    }
    schema_branch = registry.schema.register_schema(schema=SchemaRoot(**schema), branch=default_branch.name)
    default_branch.update_schema_hash()
    return schema_branch


async def test_ipaddress_relationship_with_hfid(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    schema_with_ip_address_hfid: SchemaBranch,
) -> None:
    """Verify that a relationship targeting IpamIPAddress can be referenced by hfid."""
    address_schema = registry.schema.get_node_schema(name="IpamIPAddress", branch=default_branch)
    addr = await Node.init(db=db, schema=address_schema)
    await addr.new(db=db, address="10.0.0.1/32")
    await addr.save(db=db)

    addr_hfid = await addr.get_hfid(db=db)
    assert addr_hfid

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    result = await graphql(
        schema=gql_params.schema,
        source="""
        mutation CreateDevice($name: String!, $ip_hfid: [String!]!) {
            TestDeviceCreate(
                data: {
                    name: { value: $name }
                    primary_ip: { peer: { hfid: $ip_hfid } }
                }
            ) {
                ok
                object {
                    id
                    primary_ip {
                        node {
                            address {
                                value
                            }
                        }
                    }
                }
            }
        }
        """,
        context_value=gql_params.context,
        variable_values={"name": "device01", "ip_hfid": addr_hfid},
    )

    assert not result.errors
    assert result.data
    assert result.data["TestDeviceCreate"]["ok"]
    assert result.data["TestDeviceCreate"]["object"]["primary_ip"]["node"]["address"]["value"] == "10.0.0.1/32"

    # Verify the relationship is persisted in the database
    device_id = result.data["TestDeviceCreate"]["object"]["id"]
    devices = await NodeManager.query(db=db, branch=default_branch, schema="TestDevice", filters={"ids": [device_id]})
    assert len(devices) == 1
    device = devices[0]
    primary_ip = await device.primary_ip.get_peer(db=db)
    assert primary_ip
    address_value = primary_ip.address.value
    assert str(address_value) == "10.0.0.1/32"


@pytest.fixture
async def register_ipam_schema_unique_address(default_branch: Branch, ipam_schema: SchemaRoot) -> SchemaBranch:
    schema = ipam_schema.model_copy(deep=True)
    ip_address = next(node for node in schema.nodes if node.name == "IPAddress")
    ip_address.uniqueness_constraints = [["address__value", "ip_namespace"]]
    ip_address.human_friendly_id = ["address__value", "ip_namespace__name__value"]
    schema_branch = registry.schema.register_schema(schema=schema, branch=default_branch.name)
    default_branch.update_schema_hash()
    return schema_branch


@dataclass
class ConcurrentCreateCase:
    name: str
    branch_name: str | None
    address: str


@pytest.mark.parametrize(
    "case",
    [
        ConcurrentCreateCase(name="default-branch", branch_name=None, address="192.0.2.10/24"),
        ConcurrentCreateCase(name="other-branch", branch_name="concurrent-ipaddress", address="192.0.2.11/24"),
    ],
    ids=lambda case: case.name,
)
async def test_concurrent_ipaddress_creates_keep_address_unique(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema_unique_address: SchemaBranch,
    case: ConcurrentCreateCase,
) -> None:
    """Concurrent creates of one address in one namespace leave a single IP address on the branch."""
    branch = default_branch if case.branch_name is None else await create_branch(branch_name=case.branch_name, db=db)
    branch.update_schema_hash()
    address = case.address

    async def create_in_own_session() -> ExecutionResult:
        async with db.start_session() as session_db:
            gql_params = await prepare_graphql_params(db=session_db, branch=branch)
            return await graphql(
                schema=gql_params.schema,
                source=CREATE_IPADDRESS,
                context_value=gql_params.context,
                variable_values={"address": address},
            )

    results = await asyncio.gather(*(create_in_own_session() for _ in range(2)))

    addresses = await NodeManager.query(
        db=db, schema="IpamIPAddress", branch=branch, filters={"address__value": address}
    )
    assert len(addresses) == 1
    assert [error.message for result in results for error in result.errors or []] == [
        "Violates uniqueness constraint 'address-ip_namespace'"
    ]


async def test_ipaddress_create_writes_its_owners_as_the_account_of_the_request(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    session_admin: AccountSession,
) -> None:
    default_branch.update_schema_hash()
    group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
    await group.new(db=db, name="network-team")
    await group.save(db=db)
    gql_params = await prepare_graphql_params(db=db, branch=default_branch, account_session=session_admin)

    result = await graphql(
        schema=gql_params.schema,
        source="""
        mutation($address: String!, $owners: [MetadataNodeInput!]) {
            IpamIPAddressCreate(data: {address: {value: $address}, node_metadata: {owners: $owners}}) {
                object { id }
            }
        }
        """,
        context_value=gql_params.context,
        variable_values={"address": "192.0.2.1/24", "owners": [{"id": group.id}]},
    )
    assert result.errors is None, result.errors
    assert result.data
    address_id = result.data["IpamIPAddressCreate"]["object"]["id"]

    result = await graphql(
        schema=gql_params.schema,
        source="""
        query($ids: [ID]) {
            IpamIPAddress(ids: $ids) { edges { node_metadata { updated_by { id } ownership { owners { id } } } } }
        }
        """,
        context_value=gql_params.context,
        variable_values={"ids": [address_id]},
    )

    assert result.errors is None, result.errors
    assert result.data
    assert result.data["IpamIPAddress"]["edges"] == [
        {
            "node_metadata": {
                "updated_by": {"id": session_admin.account_id},
                "ownership": {"owners": [{"id": group.id}]},
            }
        }
    ]


async def test_ipprefix_and_ipaddress_creates_send_their_owners_and_sources_in_their_events(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    session_admin: AccountSession,
) -> None:
    default_branch.update_schema_hash()
    group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
    await group.new(db=db, name="network-team")
    await group.save(db=db)
    event_service = MemoryInfrahubEvent()
    service = await InfrahubServices.new(event=event_service, workflow=WorkflowLocalExecution())
    created: dict[str, str] = {}
    for kind, attribute, value in (
        ("IpamIPPrefix", "prefix", "192.0.2.0/24"),
        ("IpamIPAddress", "address", "192.0.2.1/24"),
    ):
        gql_params = await prepare_graphql_params(
            db=db, branch=default_branch, service=service, account_session=session_admin
        )
        result = await graphql(
            schema=gql_params.schema,
            source="""
            mutation($value: String!, $owners: [MetadataNodeInput!], $source: String!) {
                %(kind)sCreate(
                    data: {%(attribute)s: {value: $value, source: $source}, node_metadata: {owners: $owners}}
                ) {
                    object { id }
                }
            }
            """
            % {"kind": kind, "attribute": attribute},
            context_value=gql_params.context,
            variable_values={"value": value, "owners": [{"id": group.id}], "source": group.id},
        )
        assert result.errors is None, result.errors
        assert result.data
        assert gql_params.context.background
        await gql_params.context.background()
        created[kind] = result.data[f"{kind}Create"]["object"]["id"]

    owners_in_created_events = {
        event.node_id: attribute.value if (attribute := event.changelog.attributes.get(NODE_OWNERS_FIELD)) else None
        for event in event_service.events
        if isinstance(event, NodeCreatedEvent)
    }
    assert owners_in_created_events == {
        created["IpamIPPrefix"]: f'["{group.id}"]',
        created["IpamIPAddress"]: f'["{group.id}"]',
    }
    sourced_attributes_in_created_events = {
        event.node_id: (attribute.value, attribute.value_previous, attribute.properties["source"].value)
        for event in event_service.events
        if isinstance(event, NodeCreatedEvent)
        for attribute in event.changelog.attributes.values()
        if "source" in attribute.properties
    }
    assert sourced_attributes_in_created_events == {
        created["IpamIPPrefix"]: ("192.0.2.0/24", None, group.id),
        created["IpamIPAddress"]: ("192.0.2.1/24", None, group.id),
    }


@dataclass
class TemplateOwnerInputTestCase:
    name: str
    owners: list[str] | None
    """The names of the groups that the input gives, or None for `owners: null`."""

    expected: tuple[str, ...]
    """The names of the groups that the prefix stores as its own owners."""


TEMPLATE_OWNER_INPUT_TEST_CASES = [
    TemplateOwnerInputTestCase(
        name="inherit_keeps_the_owners_of_the_template", owners=None, expected=("template-team",)
    ),
    TemplateOwnerInputTestCase(
        name="owners_replace_the_owners_of_the_template", owners=["network-team"], expected=("network-team",)
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in TEMPLATE_OWNER_INPUT_TEST_CASES])
async def test_ipprefix_create_from_a_template_stores_the_owner_input_as_other_creates_do(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    ipam_schema: SchemaRoot,
    session_admin: AccountSession,
    test_case: TemplateOwnerInputTestCase,
) -> None:
    schema = deepcopy(ipam_schema)
    for node_schema in schema.nodes:
        node_schema.generate_template = node_schema.name == "IPPrefix"
    registry.schema.register_schema(schema=schema, branch=default_branch.name)
    default_branch.update_schema_hash()
    groups = {
        name: (await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name=name)).id
        for name in ("template-team", "network-team")
    }
    template = await add_node(db=db, kind="TemplateIpamIPPrefix", template_name="prefix-template")
    await set_owners(
        db=db,
        branch=default_branch,
        node_id=template.id,
        owner_ids=(groups["template-team"],),
        holder=NODE_TARGET_HOLDER,
    )
    service = await InfrahubServices.new(event=MemoryInfrahubEvent(), workflow=WorkflowLocalExecution())
    gql_params = await prepare_graphql_params(
        db=db, branch=default_branch, service=service, account_session=session_admin
    )

    result = await graphql(
        schema=gql_params.schema,
        source="""
        mutation($template: String!, $owners: [MetadataNodeInput!]) {
            IpamIPPrefixCreate(data: {
                prefix: {value: "192.0.2.0/24"}, object_template: {peer: {id: $template}}, node_metadata: {owners: $owners}
            }) {
                object { id }
            }
        }
        """,
        context_value=gql_params.context,
        variable_values={
            "template": template.id,
            "owners": None if test_case.owners is None else [{"id": groups[name]} for name in test_case.owners],
        },
    )

    assert result.errors is None, result.errors
    assert result.data
    prefix_id = result.data["IpamIPPrefixCreate"]["object"]["id"]
    names = {group_id: name for name, group_id in groups.items()}
    stored = await read_owners(db=db, branch=default_branch, node_id=prefix_id)
    assert stored is not None
    assert sorted(names[group_id] for group_id in stored) == sorted(test_case.expected)
