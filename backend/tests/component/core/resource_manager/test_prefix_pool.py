import re
from dataclasses import dataclass

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.branch.data_deleter import BranchDataDeleter
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.node.resource_manager.ip_prefix_pool import CoreIPPrefixPool
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import PoolExhaustedError, ValidationError


async def test_get_next(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_ipam_schema: SchemaBranch,
    ip_dataset_prefix_v4: dict,
) -> None:
    ns1 = ip_dataset_prefix_v4["ns1"]
    net140 = ip_dataset_prefix_v4["net140"]
    net141 = ip_dataset_prefix_v4["net141"]

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool1", resources=[net140, net141], ip_namespace=ns1)
    await pool.save(db=db)

    assert pool

    next_subnet = await pool.get_next(db=db, prefixlen=17)
    assert str(next_subnet) == "10.10.128.0/17"

    next_prefix = await pool.get_resource(
        db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", identifier="item1", branch=default_branch
    )
    assert next_prefix

    next_prefix2 = await pool.get_resource(
        db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", identifier="item1", branch=default_branch
    )
    assert next_prefix.id == next_prefix2.id


@dataclass
class UnreadableReservationCase:
    name: str
    delete_first_branch: bool


UNREADABLE_RESERVATION_CASES: list[UnreadableReservationCase] = [
    UnreadableReservationCase(name="first-reservation-on-sibling-branch", delete_first_branch=False),
    UnreadableReservationCase(name="first-reservation-on-deleted-branch", delete_first_branch=True),
]


class TestGetResourceWithUnreadableReservation:
    @pytest.fixture(scope="class")
    async def namespace(
        self,
        db: InfrahubDatabase,
        register_core_models_schema_scope_class: SchemaBranch,
        register_ipam_schema_scope_class: SchemaBranch,
        default_ipnamespace_scope_class: Node | None,
    ) -> Node:
        namespace = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
        await namespace.new(db=db, name="ns1")
        await namespace.save(db=db)
        return namespace

    @pytest.fixture(scope="class")
    async def pool_prefixes(self, db: InfrahubDatabase, namespace: Node) -> list[Node]:
        prefixes = []
        for value in ("10.10.0.0/16", "10.11.0.0/16"):
            prefix = await Node.init(db=db, schema="IpamIPPrefix")
            await prefix.new(db=db, prefix=value, ip_namespace=namespace)
            await prefix.save(db=db)
            prefixes.append(prefix)
        return prefixes

    @pytest.mark.parametrize("case", UNREADABLE_RESERVATION_CASES, ids=lambda case: case.name)
    async def test_branch_keeps_its_own_prefix(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        namespace: Node,
        pool_prefixes: list[Node],
        case: UnreadableReservationCase,
    ) -> None:
        """A branch that cannot read an identifier's first reservation keeps returning its own prefix."""
        prefix_pool_schema = registry.schema.get_node_schema(
            name=InfrahubKind.IPPREFIXPOOL, branch=default_branch_scope_class
        )
        pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
        await pool.new(db=db, name=f"pool-{case.name}", resources=pool_prefixes, ip_namespace=namespace)
        await pool.save(db=db)

        branch_a = await create_branch(branch_name=f"{case.name}-a", db=db)
        branch_b = await create_branch(branch_name=f"{case.name}-b", db=db)

        async def reserve(branch: Branch) -> Node:
            return await pool.get_resource(
                db=db,
                prefixlen=17,
                prefix_type="IpamIPPrefix",
                member_type="prefix",
                identifier=case.name,
                branch=branch,
            )

        prefix_a = await reserve(branch=branch_a)
        if case.delete_first_branch:
            await BranchDataDeleter(
                db=db, batch_size=5, schema_change_records=build_schema_change_repository(db=db)
            ).delete(branch=branch_a)

        first = await reserve(branch=branch_b)
        second = await reserve(branch=branch_b)
        third = await reserve(branch=branch_b)

        assert first.id != prefix_a.id
        assert [second.id, third.id] == [first.id, first.id]


async def test_get_resource_conflicting_prefixlen_raises(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_ipam_schema: SchemaBranch,
    ip_dataset_prefix_v4: dict,
) -> None:
    ns1 = ip_dataset_prefix_v4["ns1"]
    net140 = ip_dataset_prefix_v4["net140"]
    net141 = ip_dataset_prefix_v4["net141"]

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool1", resources=[net140, net141], ip_namespace=ns1)
    await pool.save(db=db)

    first = await pool.get_resource(
        db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", identifier="item1", branch=default_branch
    )

    # An explicit prefixlen that conflicts with the existing reservation is rejected
    # rather than silently ignored.
    expected_error = (
        f"IPPrefixPool: pool1 | This resource is already allocated as {first.get_attribute('prefix').value}; "
        "its prefix length cannot be changed, only /17 can be used."
    )
    with pytest.raises(ValidationError, match=rf"^{re.escape(expected_error)}$"):
        await pool.get_resource(
            db=db,
            prefixlen=18,
            prefix_type="IpamIPPrefix",
            member_type="prefix",
            identifier="item1",
            branch=default_branch,
        )

    # The same prefixlen, or none at all, stays idempotent.
    same = await pool.get_resource(
        db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", identifier="item1", branch=default_branch
    )
    assert same.id == first.id

    same_no_prefixlen = await pool.get_resource(
        db=db, prefix_type="IpamIPPrefix", member_type="prefix", identifier="item1", branch=default_branch
    )
    assert same_no_prefixlen.id == first.id


async def test_get_resource_accepts_size_alias(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_ipam_schema: SchemaBranch,
    ip_dataset_prefix_v4: dict,
) -> None:
    ns1 = ip_dataset_prefix_v4["ns1"]
    net140 = ip_dataset_prefix_v4["net140"]
    net141 = ip_dataset_prefix_v4["net141"]

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool1", resources=[net140, net141], ip_namespace=ns1)
    await pool.save(db=db)

    # `size` is the inline from_pool field name for the carved prefix's length.
    first = await pool.get_resource(
        db=db, size=17, prefix_type="IpamIPPrefix", member_type="prefix", identifier="item1", branch=default_branch
    )
    assert str(first.get_attribute("prefix").value).endswith("/17")

    # Idempotent reuse with the same size, and via the prefixlen spelling.
    same_size = await pool.get_resource(
        db=db, size=17, prefix_type="IpamIPPrefix", member_type="prefix", identifier="item1", branch=default_branch
    )
    assert same_size.id == first.id
    same_prefixlen = await pool.get_resource(
        db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", identifier="item1", branch=default_branch
    )
    assert same_prefixlen.id == first.id

    # A conflicting size hits the reservation guard, same as a conflicting prefixlen.
    expected_error = (
        f"IPPrefixPool: pool1 | This resource is already allocated as {first.get_attribute('prefix').value}; "
        "its prefix length cannot be changed, only /17 can be used."
    )
    with pytest.raises(ValidationError, match=rf"^{re.escape(expected_error)}$"):
        await pool.get_resource(
            db=db,
            size=18,
            prefix_type="IpamIPPrefix",
            member_type="prefix",
            identifier="item1",
            branch=default_branch,
        )

    # An explicit prefixlen wins over a divergent size.
    same_both = await pool.get_resource(
        db=db,
        prefixlen=17,
        size=18,
        prefix_type="IpamIPPrefix",
        member_type="prefix",
        identifier="item1",
        branch=default_branch,
    )
    assert same_both.id == first.id


async def test_get_resource_prefix_type_overrides_pool_default(
    db: InfrahubDatabase, default_branch: Branch, kind_override_prefix_pool: CoreIPPrefixPool
) -> None:
    """An explicit prefix_type wins over the pool's default_prefix_type."""
    node = await kind_override_prefix_pool.get_resource(
        db=db, branch=default_branch, prefix_type="TestIPPrefix", peer_kind=InfrahubKind.IPPREFIX
    )

    assert node.get_kind() == "TestIPPrefix"


async def test_get_resource_prefix_type_falls_back_to_pool_default(
    db: InfrahubDatabase, default_branch: Branch, kind_override_prefix_pool: CoreIPPrefixPool
) -> None:
    """Without an explicit kind the pool's default kind is allocated."""
    node = await kind_override_prefix_pool.get_resource(db=db, branch=default_branch, peer_kind=InfrahubKind.IPPREFIX)

    assert node.get_kind() == "IpamIPPrefix"


async def test_get_resource_prefix_type_not_allowed_for_peer_raises(
    db: InfrahubDatabase, default_branch: Branch, kind_override_prefix_pool: CoreIPPrefixPool
) -> None:
    """A kind outside the peer generic's used_by is rejected."""
    with pytest.raises(ValidationError, match=re.escape("'TestMandatoryPrefix' is not a valid kind")):
        await kind_override_prefix_pool.get_resource(
            db=db, branch=default_branch, prefix_type="TestMandatoryPrefix", peer_kind=InfrahubKind.IPPREFIX
        )


async def test_get_resource_prefix_type_from_data_dict_is_validated(
    db: InfrahubDatabase, default_branch: Branch, kind_override_prefix_pool: CoreIPPrefixPool
) -> None:
    """The untyped `data` dict is the second door into prefix_type and must be validated too."""
    with pytest.raises(ValidationError, match=re.escape("'TestMandatoryPrefix' is not a valid kind")):
        await kind_override_prefix_pool.get_resource(
            db=db,
            branch=default_branch,
            data={"prefix_type": "TestMandatoryPrefix"},
            peer_kind=InfrahubKind.IPPREFIX,
        )


async def test_get_resource_prefix_type_rejected_for_concrete_peer(
    db: InfrahubDatabase, default_branch: Branch, kind_override_prefix_pool: CoreIPPrefixPool
) -> None:
    """A sibling kind is not allocatable when the relationship peer is a concrete kind."""
    with pytest.raises(ValidationError, match=re.escape("'TestIPPrefix' is not a valid kind")):
        await kind_override_prefix_pool.get_resource(
            db=db, branch=default_branch, prefix_type="TestIPPrefix", peer_kind="IpamIPPrefix"
        )

    node = await kind_override_prefix_pool.get_resource(
        db=db, branch=default_branch, prefix_type="IpamIPPrefix", peer_kind="IpamIPPrefix"
    )
    assert node.get_kind() == "IpamIPPrefix"


async def test_get_resource_without_peer_kind_is_unconstrained(
    db: InfrahubDatabase, default_branch: Branch, kind_override_prefix_pool: CoreIPPrefixPool
) -> None:
    """With no peer kind given, the requested prefix_type is allocated without validation."""
    node = await kind_override_prefix_pool.get_resource(db=db, branch=default_branch, prefix_type="TestIPPrefix")

    assert node.get_kind() == "TestIPPrefix"


async def test_get_resource_conflicting_prefix_type_raises(
    db: InfrahubDatabase,
    default_branch: Branch,
    kind_override_prefix_pool: CoreIPPrefixPool,
) -> None:
    """Re-allocating the same reservation identifier with a different explicit kind errors."""
    first = await kind_override_prefix_pool.get_resource(db=db, identifier="item1", branch=default_branch)
    assert first.get_kind() == "IpamIPPrefix"

    expected_error = (
        f"IPPrefixPool: pool1 | This resource is already allocated as "
        f"{first.get_attribute('prefix').value} of kind IpamIPPrefix; its kind cannot be "
        "changed, only IpamIPPrefix can be used."
    )
    with pytest.raises(ValidationError, match=rf"^{re.escape(expected_error)}$"):
        await kind_override_prefix_pool.get_resource(
            db=db, identifier="item1", branch=default_branch, prefix_type="TestIPPrefix"
        )

    with pytest.raises(ValidationError, match=rf"^{re.escape(expected_error)}$"):
        await kind_override_prefix_pool.get_resource(
            db=db, identifier="item1", branch=default_branch, data={"prefix_type": "TestIPPrefix"}
        )

    same = await kind_override_prefix_pool.get_resource(
        db=db, identifier="item1", branch=default_branch, prefix_type="IpamIPPrefix"
    )
    assert same.id == first.id

    same_no_kind = await kind_override_prefix_pool.get_resource(db=db, identifier="item1", branch=default_branch)
    assert same_no_kind.id == first.id


async def test_get_next_weighted(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_ipam_schema: SchemaBranch,
    ip_dataset_prefix_v4: dict,
) -> None:
    ns1 = ip_dataset_prefix_v4["ns1"]
    net140 = ip_dataset_prefix_v4["net140"]
    net141 = ip_dataset_prefix_v4["net141"]

    net140.allocation_weight.value = 100
    await net140.save(db=db)
    net141.allocation_weight.value = 200
    await net141.save(db=db)

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool1", resources=[net140, net141], ip_namespace=ns1)
    await pool.save(db=db)

    assert pool

    next_subnet = await pool.get_next(db=db, prefixlen=17)
    assert str(next_subnet) == "10.11.0.0/17"

    next_prefix = await pool.get_resource(
        db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", identifier="item1", branch=default_branch
    )
    assert next_prefix

    next_prefix2 = await pool.get_resource(
        db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", identifier="item1", branch=default_branch
    )
    assert next_prefix.id == next_prefix2.id


async def test_get_one(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_ipam_schema: SchemaBranch,
    ip_dataset_prefix_v4: dict,
) -> None:
    ns1 = ip_dataset_prefix_v4["ns1"]
    net140 = ip_dataset_prefix_v4["net140"]
    net141 = ip_dataset_prefix_v4["net141"]

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool1", resources=[net140, net141], ip_namespace=ns1)
    await pool.save(db=db)

    assert pool

    next_prefix = await pool.get_resource(
        db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", identifier="item1", branch=default_branch
    )
    assert next_prefix

    next_prefix2 = await pool.get_resource(
        db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", identifier="item1", branch=default_branch
    )
    assert next_prefix.id == next_prefix2.id

    next_prefix3 = await pool.get_resource(
        db=db,
        prefixlen=24,
        prefix_type="IpamIPPrefix",
        member_type="address",
        identifier="item2",
        branch=default_branch,
    )
    assert next_prefix3.member_type.value == "address"

    with pytest.raises(ValueError):
        await pool.get_resource(db=db, prefix_type="IpamIPPrefix", member_type="prefix", branch=default_branch)

    with pytest.raises(ValueError):
        await pool.get_resource(db=db, prefixlen=17, member_type="prefix", branch=default_branch)


async def test_get_all_resources(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_ipam_schema: SchemaBranch,
    ip_dataset_prefix_v4: dict,
) -> None:
    ns1 = ip_dataset_prefix_v4["ns1"]
    net140 = ip_dataset_prefix_v4["net140"]
    net141 = ip_dataset_prefix_v4["net141"]

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool1", resources=[net140, net141], ip_namespace=ns1)
    await pool.save(db=db)

    assert pool

    prefix1 = await pool.get_resource(
        db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", branch=default_branch
    )
    prefix2 = await pool.get_resource(
        db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", branch=default_branch
    )
    another_branch = await create_branch(branch_name="another_branch", db=db)
    prefix3 = await pool.get_resource(
        db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", branch=another_branch
    )
    with pytest.raises(PoolExhaustedError, match=r"^No more resources available in the pool$"):
        await pool.get_resource(
            db=db, prefixlen=17, prefix_type="IpamIPPrefix", member_type="prefix", branch=default_branch
        )

    prefix4 = await pool.get_resource(
        db=db, prefixlen=24, prefix_type="IpamIPPrefix", member_type="prefix", branch=default_branch
    )
    prefix5 = await pool.get_resource(
        db=db, prefixlen=24, prefix_type="IpamIPPrefix", member_type="prefix", branch=default_branch
    )

    all_prefixes = [
        prefix1.prefix.value,
        prefix2.prefix.value,
        prefix3.prefix.value,
        prefix4.prefix.value,
        prefix5.prefix.value,
    ]
    assert sorted(all_prefixes) == ["10.10.0.0/24", "10.10.128.0/17", "10.10.4.0/24", "10.11.0.0/17", "10.11.128.0/17"]


async def test_ipv4_large_prefix_pool_allocation(
    db: InfrahubDatabase, default_branch: Branch, default_ipnamespace: Node, register_ipam_schema: SchemaBranch
) -> None:
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)

    ns_v4 = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await ns_v4.new(db=db, name="ns_v4_large")
    await ns_v4.save(db=db)

    parent_v4 = await Node.init(db=db, schema=prefix_schema)
    await parent_v4.new(db=db, prefix="10.0.0.0/16", ip_namespace=ns_v4)
    await parent_v4.save(db=db)

    prefixes: list[Node] = []
    for i in range(100):
        existing = await Node.init(db=db, schema=prefix_schema)
        await existing.new(db=db, prefix=f"10.0.0.{i * 2}/31", ip_namespace=ns_v4, parent=parent_v4)
        await existing.save(db=db)
        prefixes.append(existing)

    # Create fragmentation by deleting prefixes at positions 10, 50, and 90
    deleted_values = [prefixes[10].prefix.value, prefixes[50].prefix.value, prefixes[90].prefix.value]
    await prefixes[10].delete(db=db)
    await prefixes[50].delete(db=db)
    await prefixes[90].delete(db=db)

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool_v4_large", resources=[parent_v4], ip_namespace=ns_v4)
    await pool.save(db=db)

    new_prefixes: list[Node] = []
    for i in range(3):
        new_prefix = await pool.get_resource(
            db=db,
            prefixlen=31,
            prefix_type="IpamIPPrefix",
            member_type="prefix",
            identifier=f"v4_large_new_{i}",
            branch=default_branch,
        )
        new_prefixes.append(new_prefix)

    # Verify gaps are reused in order
    assert new_prefixes[0].prefix.value == deleted_values[0]
    assert new_prefixes[1].prefix.value == deleted_values[1]
    assert new_prefixes[2].prefix.value == deleted_values[2]

    next_prefix = await pool.get_resource(
        db=db,
        prefixlen=31,
        prefix_type="IpamIPPrefix",
        member_type="prefix",
        identifier="v4_large_next",
        branch=default_branch,
    )
    assert next_prefix.prefix.value == "10.0.0.200/31"


async def test_ipv6_large_prefix_pool_allocation(
    db: InfrahubDatabase, default_branch: Branch, default_ipnamespace: Node, register_ipam_schema: SchemaBranch
) -> None:
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)

    ns_v6 = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await ns_v6.new(db=db, name="ns_v6_large")
    await ns_v6.save(db=db)

    parent_v6 = await Node.init(db=db, schema=prefix_schema)
    await parent_v6.new(db=db, prefix="2001:db8:abcd::/48", ip_namespace=ns_v6)
    await parent_v6.save(db=db)

    prefixes: list[Node] = []
    for i in range(100):
        existing = await Node.init(db=db, schema=prefix_schema)
        await existing.new(db=db, prefix=f"2001:db8:abcd::{i * 2:x}/127", ip_namespace=ns_v6, parent=parent_v6)
        await existing.save(db=db)
        prefixes.append(existing)

    # Create fragmentation by deleting prefixes at positions 10, 50, and 90
    deleted_values = [prefixes[10].prefix.value, prefixes[50].prefix.value, prefixes[90].prefix.value]
    await prefixes[10].delete(db=db)
    await prefixes[50].delete(db=db)
    await prefixes[90].delete(db=db)

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool_v6_large", resources=[parent_v6], ip_namespace=ns_v6)
    await pool.save(db=db)

    new_prefixes: list[Node] = []
    for i in range(3):
        new_prefix = await pool.get_resource(
            db=db,
            prefixlen=127,
            prefix_type="IpamIPPrefix",
            member_type="prefix",
            identifier=f"v6_large_new_{i}",
            branch=default_branch,
        )
        new_prefixes.append(new_prefix)

    # Verify gaps are reused in order
    assert new_prefixes[0].prefix.value == deleted_values[0]
    assert new_prefixes[1].prefix.value == deleted_values[1]
    assert new_prefixes[2].prefix.value == deleted_values[2]

    next_prefix = await pool.get_resource(
        db=db,
        prefixlen=127,
        prefix_type="IpamIPPrefix",
        member_type="prefix",
        identifier="v6_large_next",
        branch=default_branch,
    )
    assert next_prefix.prefix.value == "2001:db8:abcd::c8/127"


async def test_ipv4_small_prefix_pool_full_allocation(
    db: InfrahubDatabase, default_branch: Branch, default_ipnamespace: Node, register_ipam_schema: SchemaBranch
) -> None:
    """Test allocating /31 prefixes from a small /28 IPv4 prefix pool until exhausted.

    The prefix 255.255.255.240/28 contains 16 addresses.
    Allocating 8 x /31 prefixes (2 addresses each) should fill the pool completely.
    The 9th allocation should fail with PoolExhaustedError.
    """
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)

    ns_v4 = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await ns_v4.new(db=db, name="ns_v4_small")
    await ns_v4.save(db=db)

    parent_v4 = await Node.init(db=db, schema=prefix_schema)
    await parent_v4.new(db=db, prefix="255.255.255.240/28", ip_namespace=ns_v4)
    await parent_v4.save(db=db)

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool_v4_small", resources=[parent_v4], ip_namespace=ns_v4)
    await pool.save(db=db)

    allocated_prefixes: list[Node] = []
    expected_prefixes = [
        "255.255.255.240/31",
        "255.255.255.242/31",
        "255.255.255.244/31",
        "255.255.255.246/31",
        "255.255.255.248/31",
        "255.255.255.250/31",
        "255.255.255.252/31",
        "255.255.255.254/31",
    ]

    for i in range(8):
        new_prefix = await pool.get_resource(
            db=db,
            prefixlen=31,
            prefix_type="IpamIPPrefix",
            member_type="prefix",
            identifier=f"v4_small_{i}",
            branch=default_branch,
        )
        allocated_prefixes.append(new_prefix)

    for i, prefix in enumerate(allocated_prefixes):
        assert prefix.prefix.value == expected_prefixes[i]

    with pytest.raises(PoolExhaustedError, match=r"^No more resources available in the pool$"):
        await pool.get_resource(
            db=db,
            prefixlen=31,
            prefix_type="IpamIPPrefix",
            member_type="prefix",
            identifier="v4_small_overflow",
            branch=default_branch,
        )


async def test_ipv6_small_prefix_pool_full_allocation(
    db: InfrahubDatabase, default_branch: Branch, default_ipnamespace: Node, register_ipam_schema: SchemaBranch
) -> None:
    """Test allocating /127 prefixes from a small /124 IPv6 prefix pool until exhausted.

    The prefix ffff:ffff:ffff:ffff:ffff:ffff:ffff:fff0/124 contains 16 addresses.
    Allocating 8 x /127 prefixes (2 addresses each) should fill the pool completely.
    The 9th allocation should fail with PoolExhaustedError.
    """
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)

    ns_v6 = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await ns_v6.new(db=db, name="ns_v6_small")
    await ns_v6.save(db=db)

    parent_v6 = await Node.init(db=db, schema=prefix_schema)
    await parent_v6.new(db=db, prefix="ffff:ffff:ffff:ffff:ffff:ffff:ffff:fff0/124", ip_namespace=ns_v6)
    await parent_v6.save(db=db)

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool_v6_small", resources=[parent_v6], ip_namespace=ns_v6)
    await pool.save(db=db)

    allocated_prefixes: list[Node] = []
    expected_prefixes = [
        "ffff:ffff:ffff:ffff:ffff:ffff:ffff:fff0/127",
        "ffff:ffff:ffff:ffff:ffff:ffff:ffff:fff2/127",
        "ffff:ffff:ffff:ffff:ffff:ffff:ffff:fff4/127",
        "ffff:ffff:ffff:ffff:ffff:ffff:ffff:fff6/127",
        "ffff:ffff:ffff:ffff:ffff:ffff:ffff:fff8/127",
        "ffff:ffff:ffff:ffff:ffff:ffff:ffff:fffa/127",
        "ffff:ffff:ffff:ffff:ffff:ffff:ffff:fffc/127",
        "ffff:ffff:ffff:ffff:ffff:ffff:ffff:fffe/127",
    ]

    for i in range(8):
        new_prefix = await pool.get_resource(
            db=db,
            prefixlen=127,
            prefix_type="IpamIPPrefix",
            member_type="prefix",
            identifier=f"v6_small_{i}",
            branch=default_branch,
        )
        allocated_prefixes.append(new_prefix)

    for i, prefix in enumerate(allocated_prefixes):
        assert prefix.prefix.value == expected_prefixes[i]

    with pytest.raises(PoolExhaustedError, match=r"^No more resources available in the pool$"):
        await pool.get_resource(
            db=db,
            prefixlen=127,
            prefix_type="IpamIPPrefix",
            member_type="prefix",
            identifier="v6_small_overflow",
            branch=default_branch,
        )


async def test_ipv4_same_prefixlen_pool_exhaustion(
    db: InfrahubDatabase, default_branch: Branch, default_ipnamespace: Node, register_ipam_schema: SchemaBranch
) -> None:
    """Test that a pool whose resource prefix length equals the requested allocation length.

    Allocates exactly one prefix and then signals exhaustion rather than returning duplicates.
    A /30 parent has room for exactly one /30 allocation. The second request must raise PoolExhaustedError.
    """
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)

    ns = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await ns.new(db=db, name="ns_ipv4_same_prefixlen")
    await ns.save(db=db)

    parent = await Node.init(db=db, schema=prefix_schema)
    await parent.new(db=db, prefix="172.16.0.0/30", ip_namespace=ns)
    await parent.save(db=db)

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool_ipv4_same_prefixlen", resources=[parent], ip_namespace=ns)
    await pool.save(db=db)

    first = await pool.get_resource(
        db=db,
        prefixlen=30,
        prefix_type="IpamIPPrefix",
        member_type="prefix",
        identifier="v4_same_0",
        branch=default_branch,
    )
    assert first.prefix.value == "172.16.0.0/30"

    with pytest.raises(PoolExhaustedError, match=r"^No more resources available in the pool$"):
        await pool.get_resource(
            db=db,
            prefixlen=30,
            prefix_type="IpamIPPrefix",
            member_type="prefix",
            identifier="v4_same_1",
            branch=default_branch,
        )


async def test_mixed_prefixlen_allocation_two_resources(
    db: InfrahubDatabase, default_branch: Branch, default_ipnamespace: Node, register_ipam_schema: SchemaBranch
) -> None:
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)

    ns = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await ns.new(db=db, name="ns_mixed_prefixlen")
    await ns.save(db=db)

    resource_a = await Node.init(db=db, schema=prefix_schema)
    await resource_a.new(db=db, prefix="192.168.0.0/30", ip_namespace=ns)
    await resource_a.save(db=db)

    resource_b = await Node.init(db=db, schema=prefix_schema)
    await resource_b.new(db=db, prefix="192.168.0.4/30", ip_namespace=ns)
    await resource_b.save(db=db)

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool_mixed", resources=[resource_a, resource_b], ip_namespace=ns)
    await pool.save(db=db)

    # /31 from first /30 succeeds
    first_31 = await pool.get_resource(
        db=db,
        prefixlen=31,
        prefix_type="IpamIPPrefix",
        member_type="prefix",
        identifier="first_31",
        branch=default_branch,
    )
    assert first_31.prefix.value == "192.168.0.0/31"

    # /30 succeeds — first /30 is partially used so the allocator moves to the second /30
    first_30 = await pool.get_resource(
        db=db,
        prefixlen=30,
        prefix_type="IpamIPPrefix",
        member_type="prefix",
        identifier="first_30",
        branch=default_branch,
    )
    assert first_30.prefix.value == "192.168.0.4/30"

    # second /30 is exhausted, first /30 can't fit another /30 — fails
    with pytest.raises(PoolExhaustedError, match=r"^No more resources available in the pool$"):
        await pool.get_resource(
            db=db,
            prefixlen=30,
            prefix_type="IpamIPPrefix",
            member_type="prefix",
            identifier="second_30",
            branch=default_branch,
        )

    # /31 still fits in the remaining space of the first /30
    second_31 = await pool.get_resource(
        db=db,
        prefixlen=31,
        prefix_type="IpamIPPrefix",
        member_type="prefix",
        identifier="second_31",
        branch=default_branch,
    )
    assert second_31.prefix.value == "192.168.0.2/31"


async def test_ipv6_same_prefixlen_pool_exhaustion(
    db: InfrahubDatabase, default_branch: Branch, default_ipnamespace: Node, register_ipam_schema: SchemaBranch
) -> None:
    """Test that a pool whose resource prefix length equals the requested allocation length.

    Allocates exactly one prefix and then signals exhaustion rather than returning duplicates.
    A /127 parent has room for exactly one /127 allocation. The second request must raise PoolExhaustedError.
    """
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)

    ns = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await ns.new(db=db, name="ns_ipv6_same_prefixlen")
    await ns.save(db=db)

    parent = await Node.init(db=db, schema=prefix_schema)
    await parent.new(db=db, prefix="2001:db8::/127", ip_namespace=ns)
    await parent.save(db=db)

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool_ipv6_same_prefixlen", resources=[parent], ip_namespace=ns)
    await pool.save(db=db)

    first = await pool.get_resource(
        db=db,
        prefixlen=127,
        prefix_type="IpamIPPrefix",
        member_type="prefix",
        identifier="v6_same_0",
        branch=default_branch,
    )
    assert first.prefix.value == "2001:db8::/127"

    with pytest.raises(PoolExhaustedError, match=r"^No more resources available in the pool$"):
        await pool.get_resource(
            db=db,
            prefixlen=127,
            prefix_type="IpamIPPrefix",
            member_type="prefix",
            identifier="v6_same_1",
            branch=default_branch,
        )


async def test_ipv6_pool_full_at_end_of_address_space_with_nested_prefix(
    db: InfrahubDatabase, default_branch: Branch, default_ipnamespace: Node, register_ipam_schema: SchemaBranch
) -> None:
    """A pool filled up to the last IPv6 address must stay exhausted when a prefix is nested in the last allocation.

    Allocating ffff:8000::/17 moves the search past ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff, so the pool is full.
    The nested ffff:a000::/19 comes after it in the sorted allocations and must not restart the search,
    which would return ffff:c000::/20, a block inside ffff:8000::/17.
    """
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)

    ns = await Node.init(db=db, schema=InfrahubKind.NAMESPACE)
    await ns.new(db=db, name="ns_ipv6_end_nested")
    await ns.save(db=db)

    parent = await Node.init(db=db, schema=prefix_schema)
    await parent.new(db=db, prefix="ffff::/16", ip_namespace=ns)
    await parent.save(db=db)

    for prefix in ("ffff::/17", "ffff:8000::/17", "ffff:a000::/19"):
        allocated = await Node.init(db=db, schema=prefix_schema)
        await allocated.new(db=db, prefix=prefix, ip_namespace=ns)
        await allocated.save(db=db)

    prefix_pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPPREFIXPOOL, branch=default_branch)

    pool = await CoreIPPrefixPool.init(schema=prefix_pool_schema, db=db)
    await pool.new(db=db, name="pool_ipv6_end_nested", resources=[parent], ip_namespace=ns)
    await pool.save(db=db)

    with pytest.raises(PoolExhaustedError, match=r"^No more resources available in the pool$"):
        await pool.get_resource(
            db=db,
            prefixlen=20,
            prefix_type="IpamIPPrefix",
            member_type="prefix",
            identifier="v6_end_nested",
            branch=default_branch,
        )
