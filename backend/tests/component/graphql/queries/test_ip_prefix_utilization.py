from collections.abc import Generator
from copy import deepcopy
from dataclasses import dataclass

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.node import Node
from infrahub.core.node.ipam import BuiltinIPPrefix
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.graphql.initialization import prepare_graphql_params
from tests.component.conftest import do_register_ipam_schema
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.graphql import graphql

UTILIZATION_ONLY_QUERY = """
query($prefix: String!) {
    IpamIPPrefix(prefix__value: $prefix) {
        edges { node { utilization { value } } }
    }
}
"""

UTILIZATION_WITH_PREFIX_QUERY = """
query($prefix: String!) {
    IpamIPPrefix(prefix__value: $prefix) {
        edges { node { prefix { value } utilization { value } } }
    }
}
"""

UTILIZATION_WITH_PREFIX_AND_IS_POOL_QUERY = """
query($prefix: String!) {
    IpamIPPrefix(prefix__value: $prefix) {
        edges { node { prefix { value } is_pool { value } utilization { value } } }
    }
}
"""

QUERY_PARAMS = [
    pytest.param(UTILIZATION_ONLY_QUERY, id="utilization_only"),
    pytest.param(UTILIZATION_WITH_PREFIX_QUERY, id="with_prefix"),
    pytest.param(UTILIZATION_WITH_PREFIX_AND_IS_POOL_QUERY, id="with_prefix_and_is_pool"),
]


@dataclass
class UsableAddressesTestCase:
    name: str
    prefix: str
    expected_utilization: int


USABLE_ADDRESSES_TEST_CASES: list[UsableAddressesTestCase] = [
    UsableAddressesTestCase(
        name="pool_prefix_counts_network_and_broadcast_addresses",
        prefix="192.0.2.0/29",
        expected_utilization=75,
    ),
    UsableAddressesTestCase(
        name="ipv4_prefix_excludes_network_and_broadcast_addresses",
        prefix="192.0.2.8/29",
        expected_utilization=50,
    ),
    UsableAddressesTestCase(
        name="ipv4_31_counts_both_addresses",
        prefix="192.0.2.16/31",
        expected_utilization=50,
    ),
    UsableAddressesTestCase(
        name="ipv4_32_counts_its_single_address",
        prefix="192.0.2.18/32",
        expected_utilization=100,
    ),
]


class TestIPPrefixUtilization:
    async def _create_prefix(
        self, db: InfrahubDatabase, namespace: Node, prefix: str, is_pool: bool, addresses: list[str]
    ) -> Node:
        prefix_node = await Node.init(db=db, schema="IpamIPPrefix")
        await prefix_node.new(db=db, prefix=prefix, member_type="address", is_pool=is_pool, ip_namespace=namespace)
        await prefix_node.save(db=db)
        for address in addresses:
            address_node = await Node.init(db=db, schema="IpamIPAddress")
            await address_node.new(db=db, address=address, ip_prefix=prefix_node, ip_namespace=namespace)
            await address_node.save(db=db)
        return prefix_node

    @pytest.fixture(scope="class")
    def ip_prefix_node_class(self, default_branch_scope_class: Branch) -> Generator[None]:
        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setitem(registry.node, InfrahubKind.IPPREFIX, BuiltinIPPrefix)
            yield

    @pytest.fixture(scope="class")
    async def ip_prefixes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        register_ipam_schema_scope_class: SchemaBranch,
        ip_prefix_node_class: None,
    ) -> None:
        namespace = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
        await namespace.new(db=db, name="ns-utilization")
        await namespace.save(db=db)

        await self._create_prefix(
            db=db,
            namespace=namespace,
            prefix="192.0.2.0/29",
            is_pool=True,
            addresses=[f"192.0.2.{host}/29" for host in range(6)],
        )
        await self._create_prefix(
            db=db,
            namespace=namespace,
            prefix="192.0.2.8/29",
            is_pool=False,
            addresses=["192.0.2.9/29", "192.0.2.10/29", "192.0.2.11/29"],
        )
        await self._create_prefix(
            db=db, namespace=namespace, prefix="192.0.2.16/31", is_pool=False, addresses=["192.0.2.16/31"]
        )
        await self._create_prefix(
            db=db, namespace=namespace, prefix="192.0.2.18/32", is_pool=False, addresses=["192.0.2.18/32"]
        )

    @pytest.fixture(scope="class")
    async def time_before_pool_prefix_unmarked(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        register_ipam_schema_scope_class: SchemaBranch,
        ip_prefix_node_class: None,
    ) -> Timestamp:
        namespace = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
        await namespace.new(db=db, name="ns-utilization-history")
        await namespace.save(db=db)

        prefix_node = await self._create_prefix(
            db=db,
            namespace=namespace,
            prefix="192.0.2.32/29",
            is_pool=True,
            addresses=["192.0.2.33/29", "192.0.2.34/29", "192.0.2.35/29"],
        )
        before_change = Timestamp()
        prefix_node.get_attribute(name="is_pool").value = False
        await prefix_node.save(db=db)
        return before_change

    @pytest.fixture(scope="class")
    async def time_before_addresses_added(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        register_ipam_schema_scope_class: SchemaBranch,
        ip_prefix_node_class: None,
    ) -> Timestamp:
        namespace = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
        await namespace.new(db=db, name="ns-utilization-growth")
        await namespace.save(db=db)

        prefix_node = await self._create_prefix(
            db=db,
            namespace=namespace,
            prefix="192.0.2.40/29",
            is_pool=False,
            addresses=["192.0.2.41/29", "192.0.2.42/29", "192.0.2.43/29"],
        )
        before_change = Timestamp()
        for address in ["192.0.2.44/29", "192.0.2.45/29", "192.0.2.46/29"]:
            address_node = await Node.init(db=db, schema="IpamIPAddress")
            await address_node.new(db=db, address=address, ip_prefix=prefix_node, ip_namespace=namespace)
            await address_node.save(db=db)
        return before_change

    @pytest.mark.parametrize("query", QUERY_PARAMS)
    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in USABLE_ADDRESSES_TEST_CASES])
    async def test_utilization_counts_usable_addresses_whatever_fields_are_requested(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        ip_prefixes: None,
        test_case: UsableAddressesTestCase,
        query: str,
    ) -> None:
        gql_params = await prepare_graphql_params(db=db, branch=default_branch_scope_class)

        result = await graphql(
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            variable_values={"prefix": test_case.prefix},
        )

        assert result.errors is None
        assert result.data
        assert [edge["node"]["utilization"]["value"] for edge in result.data["IpamIPPrefix"]["edges"]] == [
            test_case.expected_utilization
        ]

    @pytest.mark.parametrize("query", QUERY_PARAMS)
    async def test_utilization_at_a_past_time_uses_is_pool_at_that_time(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        time_before_pool_prefix_unmarked: Timestamp,
        query: str,
    ) -> None:
        gql_params = await prepare_graphql_params(
            db=db, branch=default_branch_scope_class, at=time_before_pool_prefix_unmarked
        )

        result = await graphql(
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            variable_values={"prefix": "192.0.2.32/29"},
        )

        assert result.errors is None
        assert result.data
        assert [edge["node"]["utilization"]["value"] for edge in result.data["IpamIPPrefix"]["edges"]] == [37]

    async def test_utilization_at_a_past_time_counts_the_addresses_of_that_time(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        time_before_addresses_added: Timestamp,
    ) -> None:
        gql_params = await prepare_graphql_params(
            db=db, branch=default_branch_scope_class, at=time_before_addresses_added
        )

        result = await graphql(
            schema=gql_params.schema,
            source=UTILIZATION_ONLY_QUERY,
            context_value=gql_params.context,
            variable_values={"prefix": "192.0.2.40/29"},
        )

        assert result.errors is None
        assert result.data
        assert [edge["node"]["utilization"]["value"] for edge in result.data["IpamIPPrefix"]["edges"]] == [50]


HIERARCHY_QUERY = """
query($prefix: String!) {
    IpamIPPrefix(prefix__value: $prefix) {
        edges {
            node {
                utilization { value }
                descendants { edges { node { hfid prefix { value } utilization { value } } } }
                children { edges { node { hfid prefix { value } utilization { value } } } }
            }
        }
    }
}
"""

ADDRESS_PREFIX_QUERY = """
query {
    IpamIPAddress {
        edges { node { address { value } ip_prefix { node { utilization { value } } } } }
    }
}
"""

AVAILABLE_PREFIXES_QUERY = """
query($parent: ID!) {
    BuiltinIPPrefix(parent__ids: [$parent], include_available: true) {
        edges { node { __typename display_label utilization { value } } }
    }
}
"""

CREATE_ADDRESS_MUTATION = """
mutation($address: String!, $namespace: String!) {
    IpamIPAddressCreate(data: { address: { value: $address }, ip_namespace: { peer: { id: $namespace } } }) {
        object { ip_prefix { node { prefix { value } utilization { value } } } }
    }
}
"""

CREATE_TWO_ADDRESSES_MUTATION = """
mutation($first: String!, $second: String!, $namespace: String!) {
    first: IpamIPAddressCreate(data: { address: { value: $first }, ip_namespace: { peer: { id: $namespace } } }) {
        object { ip_prefix { node { utilization { value } } } }
    }
    second: IpamIPAddressCreate(data: { address: { value: $second }, ip_namespace: { peer: { id: $namespace } } }) {
        object { ip_prefix { node { utilization { value } } } }
    }
}
"""

CREATE_PREFIX_MUTATION = """
mutation($prefix: String!, $namespace: String!) {
    IpamIPPrefixCreate(
        data: { prefix: { value: $prefix }, member_type: { value: "prefix" }, ip_namespace: { peer: { id: $namespace } } }
    ) {
        object { utilization { value } }
    }
}
"""

# A child prefix with its addresses and the utilization those addresses give it.
CHILD_PREFIXES = [
    ("10.0.0.0/29", ["10.0.0.1/29", "10.0.0.2/29", "10.0.0.3/29"], 50),
    ("10.0.0.8/29", [f"10.0.0.{host}/29" for host in range(9, 15)], 100),
    ("10.0.0.16/30", ["10.0.0.17/30"], 50),
]


class TestIPPrefixFieldsOfManyPrefixes:
    @pytest.fixture(scope="class")
    def ip_prefix_node_class(self, default_branch_scope_class: Branch) -> Generator[None]:
        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setitem(registry.node, InfrahubKind.IPPREFIX, BuiltinIPPrefix)
            yield

    @pytest.fixture(scope="class")
    async def ipam_schema_with_namespace_hfid(
        self,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        ipam_schema: SchemaRoot,
    ) -> SchemaBranch:
        schema = deepcopy(ipam_schema)
        prefix_schema = next(node for node in schema.nodes if node.kind == "IpamIPPrefix")
        prefix_schema.human_friendly_id = ["prefix__value", "ip_namespace__name__value"]
        return do_register_ipam_schema(branch=default_branch_scope_class, ipam_schema=schema)

    @pytest.fixture(scope="class")
    async def parent_prefix(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        ipam_schema_with_namespace_hfid: SchemaBranch,
        ip_prefix_node_class: None,
    ) -> Node:
        namespace = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
        await namespace.new(db=db, name="ns-hierarchy")
        await namespace.save(db=db)

        parent = await Node.init(db=db, schema="IpamIPPrefix")
        await parent.new(db=db, prefix="10.0.0.0/24", member_type="prefix", ip_namespace=namespace)
        await parent.save(db=db)
        for prefix, addresses, _ in CHILD_PREFIXES:
            child = await Node.init(db=db, schema="IpamIPPrefix")
            await child.new(db=db, prefix=prefix, member_type="address", ip_namespace=namespace, parent=parent)
            await child.save(db=db)
            for address in addresses:
                address_node = await Node.init(db=db, schema="IpamIPAddress")
                await address_node.new(db=db, address=address, ip_prefix=child, ip_namespace=namespace)
                await address_node.save(db=db)
        return parent

    async def test_hierarchy_fields_read_utilization_and_hfid_once_per_list(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, parent_prefix: Node
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        gql_params = await prepare_graphql_params(db=counting_db, branch=default_branch_scope_class)

        result = await graphql(
            schema=gql_params.schema,
            source=HIERARCHY_QUERY,
            context_value=gql_params.context,
            variable_values={"prefix": "10.0.0.0/24"},
        )

        assert result.errors is None
        assert result.data
        [parent] = [edge["node"] for edge in result.data["IpamIPPrefix"]["edges"]]
        expected_children = [
            {"hfid": [prefix, "ns-hierarchy"], "prefix": {"value": prefix}, "utilization": {"value": utilization}}
            for prefix, _, utilization in sorted(CHILD_PREFIXES)
        ]
        assert parent["utilization"] == {"value": 7}
        for field_name in ("descendants", "children"):
            nodes = sorted(
                (edge["node"] for edge in parent[field_name]["edges"]), key=lambda node: node["prefix"]["value"]
            )
            assert nodes == expected_children
        # One read for the listed prefix and one for its descendants and children, which are the same prefixes.
        assert counting_db.count_for("ipprefix_utilization_prefix") == 2
        # One read for the children; the stored HFID is returned, so the namespace of each prefix is not read.
        assert counting_db.count_for("relationship_get_peer") == 1

    async def test_prefixes_of_listed_addresses_read_their_utilization_once(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, parent_prefix: Node
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        gql_params = await prepare_graphql_params(db=counting_db, branch=default_branch_scope_class)

        result = await graphql(
            schema=gql_params.schema,
            source=ADDRESS_PREFIX_QUERY,
            context_value=gql_params.context,
        )

        assert result.errors is None
        assert result.data
        utilization_by_address = {
            edge["node"]["address"]["value"]: edge["node"]["ip_prefix"]["node"]["utilization"]["value"]
            for edge in result.data["IpamIPAddress"]["edges"]
        }
        assert utilization_by_address == {
            address: utilization for _, addresses, utilization in CHILD_PREFIXES for address in addresses
        }
        assert counting_db.count_for("ipprefix_utilization_prefix") == 1

    async def test_available_prefixes_keep_an_empty_utilization(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, parent_prefix: Node
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        gql_params = await prepare_graphql_params(db=counting_db, branch=default_branch_scope_class)

        result = await graphql(
            schema=gql_params.schema,
            source=AVAILABLE_PREFIXES_QUERY,
            context_value=gql_params.context,
            variable_values={"parent": parent_prefix.id},
        )

        assert result.errors is None
        assert result.data
        assert [
            (edge["node"]["__typename"], edge["node"]["display_label"], edge["node"]["utilization"])
            for edge in result.data["BuiltinIPPrefix"]["edges"]
        ] == [
            ("IpamIPPrefix", "10.0.0.0/29", {"value": 50}),
            ("IpamIPPrefix", "10.0.0.8/29", {"value": 100}),
            ("IpamIPPrefix", "10.0.0.16/30", {"value": 50}),
            ("InternalIPPrefixAvailable", "10.0.0.20/30", {"value": None}),
            ("InternalIPPrefixAvailable", "10.0.0.24/29", {"value": None}),
            ("InternalIPPrefixAvailable", "10.0.0.32/27", {"value": None}),
            ("InternalIPPrefixAvailable", "10.0.0.64/26", {"value": None}),
            ("InternalIPPrefixAvailable", "10.0.0.128/25", {"value": None}),
        ]
        assert counting_db.count_for("ipprefix_utilization_prefix") == 1

    async def test_mutation_response_reads_utilization_after_the_change(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, parent_prefix: Node
    ) -> None:
        namespace = await parent_prefix.get_relationship(name="ip_namespace").get_peer(
            db=db, peer_type=Node, raise_on_error=True
        )
        gql_params = await prepare_graphql_params(db=db, branch=default_branch_scope_class)

        result = await graphql(
            schema=gql_params.schema,
            source=CREATE_ADDRESS_MUTATION,
            context_value=gql_params.context,
            variable_values={"address": "10.0.0.18/30", "namespace": namespace.id},
        )

        assert result.errors is None
        assert result.data
        assert result.data["IpamIPAddressCreate"]["object"]["ip_prefix"]["node"] == {
            "prefix": {"value": "10.0.0.16/30"},
            "utilization": {"value": 100},
        }

    async def test_each_mutation_of_a_request_reads_utilization_after_its_change(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, parent_prefix: Node
    ) -> None:
        namespace = await parent_prefix.get_relationship(name="ip_namespace").get_peer(
            db=db, peer_type=Node, raise_on_error=True
        )
        gql_params = await prepare_graphql_params(db=db, branch=default_branch_scope_class)

        result = await graphql(
            schema=gql_params.schema,
            source=CREATE_TWO_ADDRESSES_MUTATION,
            context_value=gql_params.context,
            variable_values={"first": "10.0.0.4/29", "second": "10.0.0.5/29", "namespace": namespace.id},
        )

        assert result.errors is None
        assert result.data
        # 10.0.0.0/29 has 6 usable addresses: 4 are used after the first mutation and 5 after the second.
        assert [
            result.data[field_name]["object"]["ip_prefix"]["node"]["utilization"] for field_name in ("first", "second")
        ] == [{"value": 66}, {"value": 83}]

    async def test_mutation_response_of_a_prefix_reads_its_utilization(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, parent_prefix: Node
    ) -> None:
        namespace = await parent_prefix.get_relationship(name="ip_namespace").get_peer(
            db=db, peer_type=Node, raise_on_error=True
        )
        gql_params = await prepare_graphql_params(db=db, branch=default_branch_scope_class)

        result = await graphql(
            schema=gql_params.schema,
            source=CREATE_PREFIX_MUTATION,
            context_value=gql_params.context,
            variable_values={"prefix": "10.0.0.0/28", "namespace": namespace.id},
        )

        assert result.errors is None
        assert result.data
        # The new prefix holds 10.0.0.0/29 and 10.0.0.8/29.
        assert result.data["IpamIPPrefixCreate"]["object"] == {"utilization": {"value": 100}}
