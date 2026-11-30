import ipaddress

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import (
    create_branch,
    get_default_ipnamespace,
)
from infrahub.core.ipam.reconciler import IpamReconciler
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.query.node import NodeLockQuery
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import NodeNotFoundError


async def test_missing_value_raises_error(
    db: InfrahubDatabase, default_branch: Branch, default_ipnamespace: Node
) -> None:
    reconciler = IpamReconciler(db=db, branch=default_branch)
    with pytest.raises(NodeNotFoundError) as exc_info:
        await reconciler.reconcile(ip_value=ipaddress.ip_network("10.10.0.0/24"), namespace=default_ipnamespace)

    assert exc_info.value.node_type == InfrahubKind.IPPREFIX
    assert exc_info.value.identifier == "10.10.0.0/24"


async def test_first_prefix(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    default_ipnamespace: Node,
) -> None:
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)
    net161 = await Node.init(db=db, schema=prefix_schema)
    await net161.new(db=db, prefix="2001:db8::/48", ip_namespace=default_ipnamespace)
    await net161.save(db=db)

    reconciler = IpamReconciler(db=db, branch=default_branch)
    await reconciler.reconcile(ip_value=ipaddress.ip_network(net161.prefix.value), namespace=default_ipnamespace)

    all_prefixes = await NodeManager.query(db=db, schema="BuiltinIPPrefix")
    assert len(all_prefixes) == 1
    assert all_prefixes[0].id == net161.id
    assert all_prefixes[0].is_top_level.value is True


async def test_invalid_ip_node_raises_error(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    default_ipnamespace = await get_default_ipnamespace(db=db)

    reconciler = IpamReconciler(db=db, branch=default_branch)
    with pytest.raises(NodeNotFoundError):
        await reconciler.reconcile(ip_value=ipaddress.ip_interface("192.168.1.1"), namespace=default_ipnamespace)


async def test_ipprefix_reconciler_no_change(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    default_ipnamespace = await get_default_ipnamespace(db=db)
    registry.default_ipnamespace = default_ipnamespace.id
    prefix_140 = ip_dataset_01["net140"]
    namespace = ip_dataset_01["ns1"]
    ip_network = ipaddress.ip_network(prefix_140.prefix.value)

    reconciler = IpamReconciler(db=db, branch=default_branch)
    await reconciler.reconcile(ip_value=ip_network, namespace=namespace)

    updated_prefix_140 = await NodeManager.get_one(db=db, branch=default_branch, id=prefix_140.id)
    assert updated_prefix_140.is_top_level.value is False
    prefix_140_parent_rels = await updated_prefix_140.parent.get_relationships(db=db)
    assert len(prefix_140_parent_rels) == 1
    assert prefix_140_parent_rels[0].peer_id == ip_dataset_01["net146"].id
    updated_prefix_146 = await NodeManager.get_one(db=db, branch=default_branch, id=ip_dataset_01["net146"].id)
    prefix_146_children_rels = await updated_prefix_146.children.get_relationships(db=db)
    assert len(prefix_146_children_rels) == 1
    assert prefix_146_children_rels[0].peer_id == updated_prefix_140.id


async def test_ipprefix_reconciler_new_prefix_update(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    default_ipnamespace = await get_default_ipnamespace(db=db)
    registry.default_ipnamespace = default_ipnamespace.id
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)
    namespace = ip_dataset_01["ns1"]
    new_prefix = await Node.init(db=db, schema=prefix_schema)
    await new_prefix.new(db=db, prefix="10.10.0.0/18", ip_namespace=namespace, parent=ip_dataset_01["net146"])
    await new_prefix.save(db=db)
    ip_network = ipaddress.ip_network(new_prefix.prefix.value)

    reconciler = IpamReconciler(db=db, branch=default_branch)
    await reconciler.reconcile(ip_value=ip_network, namespace=namespace)

    # check new prefix parent
    updated_prefix = await NodeManager.get_one(db=db, branch=default_branch, id=new_prefix.id)
    assert updated_prefix.is_top_level.value is False
    updated_prefix_parent_rels = await updated_prefix.parent.get_relationships(db=db)
    assert len(updated_prefix_parent_rels) == 1
    assert updated_prefix_parent_rels[0].peer_id == ip_dataset_01["net140"].id
    # check new prefix children
    expected_child_prefix_ids = [ip_dataset_01["net142"].id, ip_dataset_01["net144"].id, ip_dataset_01["net145"].id]
    expected_child_address_ids = [ip_dataset_01["address10"].id]
    updated_prefix_child_rels = await updated_prefix.children.get_relationships(db=db)
    assert len(updated_prefix_child_rels) == 3
    assert {rel.peer_id for rel in updated_prefix_child_rels} == set(expected_child_prefix_ids)
    updated_address_child_rels = await updated_prefix.ip_addresses.get_relationships(db=db)
    assert len(updated_address_child_rels) == 1
    assert {rel.peer_id for rel in updated_address_child_rels} == set(expected_child_address_ids)
    # check new parent children
    updated_prefix_140 = await NodeManager.get_one(db=db, branch=default_branch, id=ip_dataset_01["net140"].id)
    prefix_140_children_rels = await updated_prefix_140.children.get_relationships(db=db)
    assert len(prefix_140_children_rels) == 1
    assert prefix_140_children_rels[0].peer_id == updated_prefix.id
    prefix_140_address_rels = await updated_prefix_140.ip_addresses.get_relationships(db=db)
    assert len(prefix_140_address_rels) == 0
    # check new child prefixes parents
    updated_children = await NodeManager.get_many(db=db, branch=default_branch, ids=expected_child_prefix_ids)
    for child in updated_children.values():
        child_parent_rels = await child.parent.get_relationships(db=db)
        assert len(child_parent_rels) == 1
        assert child_parent_rels[0].peer_id == updated_prefix.id
        assert child.is_top_level.value is False
    # check new child address parents
    updated_children = await NodeManager.get_many(db=db, branch=default_branch, ids=expected_child_address_ids)
    for child in updated_children.values():
        child_parent_rels = await child.ip_prefix.get_relationships(db=db)
        assert len(child_parent_rels) == 1
        assert child_parent_rels[0].peer_id == updated_prefix.id


async def test_ipprefix_reconciler_new_address_update(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    default_ipnamespace = await get_default_ipnamespace(db=db)
    registry.default_ipnamespace = default_ipnamespace.id
    address_schema = registry.schema.get_node_schema(name="IpamIPAddress", branch=default_branch)
    namespace = ip_dataset_01["ns1"]
    new_address = await Node.init(db=db, schema=address_schema)
    await new_address.new(db=db, address="10.10.3.1", ip_namespace=namespace)
    await new_address.save(db=db)
    ip_interface = ipaddress.ip_interface(new_address.address.value)

    reconciler = IpamReconciler(db=db, branch=default_branch)
    await reconciler.reconcile(ip_value=ip_interface, namespace=namespace)

    # check address parent
    updated_address = await NodeManager.get_one(db=db, branch=default_branch, id=new_address.id)
    prefix_rels = await updated_address.ip_prefix.get_relationships(db=db)
    assert len(prefix_rels) == 1
    assert prefix_rels[0].peer_id == ip_dataset_01["net145"].id
    # check prefix ip addresses
    updated_prefix = await NodeManager.get_one(db=db, branch=default_branch, id=ip_dataset_01["net145"].id)
    ip_address_rels = await updated_prefix.ip_addresses.get_relationships(db=db)
    assert len(ip_address_rels) == 1
    assert ip_address_rels[0].peer_id == new_address.id


async def test_ip_prefix_reconciler_delete_prefix(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    default_ipnamespace = await get_default_ipnamespace(db=db)
    registry.default_ipnamespace = default_ipnamespace.id
    namespace = ip_dataset_01["ns1"]
    net_140_prefix = ip_dataset_01["net140"]
    ip_network = ipaddress.ip_network(net_140_prefix.prefix.value)

    reconciler = IpamReconciler(db=db, branch=default_branch)
    await reconciler.reconcile(ip_value=ip_network, node_uuid=net_140_prefix.id, namespace=namespace, is_delete=True)

    # check prefix is deleted
    deleted = await NodeManager.get_one(db=db, branch=default_branch, id=net_140_prefix.id)
    assert deleted is None
    # check children of former parent
    expected_child_prefix_ids = [ip_dataset_01["net142"].id, ip_dataset_01["net144"].id, ip_dataset_01["net145"].id]
    expected_child_address_ids = [ip_dataset_01["address10"].id]
    updated_parent = await NodeManager.get_one(db=db, branch=default_branch, id=ip_dataset_01["net146"].id)
    updated_prefix_child_rels = await updated_parent.children.get_relationships(db=db)
    assert len(updated_prefix_child_rels) == 3
    assert {rel.peer_id for rel in updated_prefix_child_rels} == set(expected_child_prefix_ids)
    updated_address_child_rels = await updated_parent.ip_addresses.get_relationships(db=db)
    assert len(updated_address_child_rels) == 1
    assert {rel.peer_id for rel in updated_address_child_rels} == set(expected_child_address_ids)
    # check parent of former child prefixes
    updated_children = await NodeManager.get_many(db=db, branch=default_branch, ids=expected_child_prefix_ids)
    for child in updated_children.values():
        child_parent_rels = await child.parent.get_relationships(db=db)
        assert len(child_parent_rels) == 1
        assert child_parent_rels[0].peer_id == updated_parent.id
        assert child.is_top_level.value is False
    # check parent of former child addresses
    updated_children = await NodeManager.get_many(db=db, branch=default_branch, ids=expected_child_address_ids)
    for child in updated_children.values():
        child_parent_rels = await child.ip_prefix.get_relationships(db=db)
        assert len(child_parent_rels) == 1
        assert child_parent_rels[0].peer_id == updated_parent.id


async def test_ip_prefix_reconciler_delete_address(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    default_ipnamespace = await get_default_ipnamespace(db=db)
    registry.default_ipnamespace = default_ipnamespace.id
    namespace = ip_dataset_01["ns1"]
    address10 = ip_dataset_01["address10"]
    ip_network = ipaddress.ip_interface(address10.address.value)

    reconciler = IpamReconciler(db=db, branch=default_branch)
    await reconciler.reconcile(ip_value=ip_network, node_uuid=address10.id, namespace=namespace, is_delete=True)

    # check prefix is deleted
    deleted = await NodeManager.get_one(db=db, branch=default_branch, id=address10.id)
    assert deleted is None
    # check children of former parent
    expected_child_prefix_ids = [ip_dataset_01["net142"].id, ip_dataset_01["net144"].id, ip_dataset_01["net145"].id]
    updated_parent = await NodeManager.get_one(db=db, branch=default_branch, id=ip_dataset_01["net140"].id)
    updated_prefix_child_rels = await updated_parent.children.get_relationships(db=db)
    assert len(updated_prefix_child_rels) == 3
    assert {rel.peer_id for rel in updated_prefix_child_rels} == set(expected_child_prefix_ids)
    updated_address_child_rels = await updated_parent.ip_addresses.get_relationships(db=db)
    assert len(updated_address_child_rels) == 0


async def test_ipprefix_reconciler_prefix_value_update(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    default_ipnamespace = await get_default_ipnamespace(db=db)
    registry.default_ipnamespace = default_ipnamespace.id
    namespace = ip_dataset_01["ns1"]
    net_146 = ip_dataset_01["net146"]
    net_146.prefix.value = "10.10.0.0/18"
    await net_146.save(db=db)
    ip_network = ipaddress.ip_network(net_146.prefix.value)

    reconciler = IpamReconciler(db=db, branch=default_branch)
    await reconciler.reconcile(ip_value=ip_network, namespace=namespace)

    # check new prefix parent
    new_parent = await NodeManager.get_one(db=db, branch=default_branch, id=ip_dataset_01["net140"].id)
    assert new_parent.is_top_level.value is True
    new_parent_parent_rels = await new_parent.parent.get_relationships(db=db)
    assert len(new_parent_parent_rels) == 0
    new_parent_child_rels = await new_parent.children.get_relationships(db=db)
    assert len(new_parent_child_rels) == 1
    assert new_parent_child_rels[0].peer_id == net_146.id
    # check updated prefix parent relationship
    updated_prefix = await NodeManager.get_one(db=db, branch=default_branch, id=net_146.id)
    assert updated_prefix.is_top_level.value is False
    updated_prefix_parent_rels = await updated_prefix.parent.get_relationships(db=db)
    assert len(updated_prefix_parent_rels) == 1
    assert updated_prefix_parent_rels[0].peer_id == ip_dataset_01["net140"].id
    # check updated prefix child relationships
    expected_child_prefix_ids = [ip_dataset_01["net142"].id, ip_dataset_01["net144"].id, ip_dataset_01["net145"].id]
    expected_child_address_ids = [ip_dataset_01["address10"].id]
    updated_prefix_child_rels = await updated_prefix.children.get_relationships(db=db)
    assert len(updated_prefix_child_rels) == 3
    assert {rel.peer_id for rel in updated_prefix_child_rels} == set(expected_child_prefix_ids)
    updated_address_child_rels = await updated_prefix.ip_addresses.get_relationships(db=db)
    assert len(updated_address_child_rels) == 1
    assert {rel.peer_id for rel in updated_address_child_rels} == set(expected_child_address_ids)
    # check new child prefixes parents
    updated_children = await NodeManager.get_many(db=db, branch=default_branch, ids=expected_child_prefix_ids)
    for child in updated_children.values():
        child_parent_rels = await child.parent.get_relationships(db=db)
        assert len(child_parent_rels) == 1
        assert child_parent_rels[0].peer_id == updated_prefix.id
        assert child.is_top_level.value is False
    # check new child address parents
    updated_children = await NodeManager.get_many(db=db, branch=default_branch, ids=expected_child_address_ids)
    for child in updated_children.values():
        child_parent_rels = await child.ip_prefix.get_relationships(db=db)
        assert len(child_parent_rels) == 1
        assert child_parent_rels[0].peer_id == updated_prefix.id


async def test_ipprefix_reconciler_increment_prefix_length_on_branch(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    default_ipnamespace = await get_default_ipnamespace(db=db)
    registry.default_ipnamespace = default_ipnamespace.id
    namespace = ip_dataset_01["ns1"]
    net_143 = ip_dataset_01["net143"]

    branch = await create_branch(db=db, branch_name="branch-prefix-update")
    net_143_branch = await NodeManager.get_one(db=db, branch=branch, id=net_143.id)
    # update from 10.10.1.0/27 to 10.10.1.0/28
    net_143_branch.prefix.value = "10.10.1.0/28"
    await net_143_branch.save(db=db)

    ip_network = ipaddress.ip_network(net_143_branch.prefix.value)
    reconciler = IpamReconciler(db=db, branch=branch)
    await reconciler.reconcile(ip_value=ip_network, namespace=namespace)

    # check prefix is updated
    updated_prefix = await NodeManager.get_one(db=db, branch=branch, id=net_143.id)
    assert updated_prefix.prefix.value == "10.10.1.0/28"
    # check children are correct
    updated_prefix_child_rels = await updated_prefix.children.get_relationships(db=db)
    assert len(updated_prefix_child_rels) == 0
    # check addresses are correct
    updated_address_rels = await updated_prefix.ip_addresses.get_relationships(db=db)
    assert len(updated_address_rels) == 1
    assert updated_address_rels[0].peer_id == ip_dataset_01["address11"].id
    # check parent is correct
    updated_parent_rel = await updated_prefix.parent.get_relationships(db=db)
    assert len(updated_parent_rel) == 1
    assert updated_parent_rel[0].peer_id == ip_dataset_01["net142"].id


async def test_ipprefix_reconciler_decrement_prefix_length_on_branch(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    default_ipnamespace = await get_default_ipnamespace(db=db)
    registry.default_ipnamespace = default_ipnamespace.id
    namespace = ip_dataset_01["ns1"]
    net_142 = ip_dataset_01["net142"]
    net_143 = ip_dataset_01["net143"]

    branch = await create_branch(db=db, branch_name="branch-prefix-update")
    # update from 10.10.1.0/27 to 10.10.0.0/23
    net_143_branch = await NodeManager.get_one(db=db, branch=branch, id=net_143.id)
    net_143_branch.prefix.value = "10.10.0.0/23"
    await net_143_branch.save(db=db)
    # update from 10.10.1.0/24 to 10.10.1.0/26
    net_142_branch = await NodeManager.get_one(db=db, branch=branch, id=net_142.id)
    net_142_branch.prefix.value = "10.10.1.0/26"
    await net_142_branch.save(db=db)
    # so net142 should not be a parent of net143 on this branch

    ip_network = ipaddress.ip_network(net_142_branch.prefix.value)
    reconciler = IpamReconciler(db=db, branch=branch)
    await reconciler.reconcile(ip_value=ip_network, namespace=namespace)

    # check prefix is updated
    updated_prefix = await NodeManager.get_one(db=db, branch=branch, id=net_142.id)
    assert updated_prefix.prefix.value == "10.10.1.0/26"
    # check children are correct
    updated_prefix_child_rels = await updated_prefix.children.get_relationships(db=db)
    assert len(updated_prefix_child_rels) == 0
    # check addresses are correct
    updated_address_rels = await updated_prefix.ip_addresses.get_relationships(db=db)
    assert len(updated_address_rels) == 1
    assert updated_address_rels[0].peer_id == ip_dataset_01["address11"].id
    # check parent is correct
    updated_parent_rel = await updated_prefix.parent.get_relationships(db=db)
    assert len(updated_parent_rel) == 1
    assert updated_parent_rel[0].peer_id == net_143_branch.id


async def test_namespace_change_on_branch(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    default_ipnamespace = await get_default_ipnamespace(db=db)
    registry.default_ipnamespace = default_ipnamespace.id
    namespace = ip_dataset_01["ns1"]
    namespace_2 = ip_dataset_01["ns2"]
    net_140 = ip_dataset_01["net140"]
    net_142 = ip_dataset_01["net142"]
    net_143 = ip_dataset_01["net143"]

    branch = await create_branch(db=db, branch_name="branch-prefix-update")
    # update namespaces for parent and child on branch
    net_140_branch = await NodeManager.get_one(db=db, branch=branch, id=net_140.id)
    await net_140_branch.ip_namespace.update(db=db, data=namespace_2)
    await net_140_branch.save(db=db)
    net_143_branch = await NodeManager.get_one(db=db, branch=branch, id=net_143.id)
    await net_143_branch.ip_namespace.update(db=db, data=namespace_2)
    await net_143_branch.save(db=db)

    ip_network = ipaddress.ip_network(net_142.prefix.value)
    reconciler = IpamReconciler(db=db, branch=branch)
    await reconciler.reconcile(ip_value=ip_network, namespace=namespace)

    # check prefix is updated
    updated_prefix = await NodeManager.get_one(db=db, branch=branch, id=net_142.id)
    assert updated_prefix.prefix.value == "10.10.1.0/24"
    # check children are correct
    updated_prefix_child_rels = await updated_prefix.children.get_relationships(db=db)
    assert len(updated_prefix_child_rels) == 0
    # check addresses are correct
    updated_address_rels = await updated_prefix.ip_addresses.get_relationships(db=db)
    assert len(updated_address_rels) == 1
    assert updated_address_rels[0].peer_id == ip_dataset_01["address11"].id
    # check parent is correct
    updated_parent_rel = await updated_prefix.parent.get_relationships(db=db)
    assert len(updated_parent_rel) == 1
    assert updated_parent_rel[0].peer_id == ip_dataset_01["net146"].id


async def test_ipprefix_swap_values_on_branch(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    default_ipnamespace = await get_default_ipnamespace(db=db)
    registry.default_ipnamespace = default_ipnamespace.id
    namespace = ip_dataset_01["ns1"]
    net_140 = ip_dataset_01["net140"]
    net_143 = ip_dataset_01["net143"]

    branch = await create_branch(db=db, branch_name="branch-prefix-update")
    # update from 10.10.0.0/16 to 8.8.0.0/16 and delete parent and children relationships
    net_140_branch = await NodeManager.get_one(db=db, branch=branch, id=net_140.id)
    net_140_branch.prefix.value = "8.8.0.0/16"
    await net_140_branch.parent.update(db=db, data=[None])
    await net_140_branch.children.update(db=db, data=[None])
    await net_140_branch.save(db=db)
    # update from 10.10.1.0/27 to 10.10.0.0/16
    net_143_branch = await NodeManager.get_one(db=db, branch=branch, id=net_143.id)
    net_143_branch.prefix.value = "10.10.0.0/16"
    await net_143_branch.save(db=db)

    reconciler = IpamReconciler(db=db, branch=branch)

    ip_network = ipaddress.ip_network(net_143_branch.prefix.value)
    await reconciler.reconcile(ip_value=ip_network, namespace=namespace)

    # check new 10.10.0.0/16 prefix is updated
    updated_prefix = await NodeManager.get_one(db=db, branch=branch, id=net_143.id)
    assert updated_prefix.prefix.value == "10.10.0.0/16"
    # check children are correct
    updated_prefix_child_rels = await updated_prefix.children.get_relationships(db=db)
    assert len(updated_prefix_child_rels) == 3
    child_peer_ids = {rel.peer_id for rel in updated_prefix_child_rels}
    assert child_peer_ids == {ip_dataset_01["net142"].id, ip_dataset_01["net144"].id, ip_dataset_01["net145"].id}
    # check addresses are correct
    updated_address_rels = await updated_prefix.ip_addresses.get_relationships(db=db)
    assert len(updated_address_rels) == 1
    assert updated_address_rels[0].peer_id == ip_dataset_01["address10"].id
    # check parent is correct
    updated_parent_rel = await updated_prefix.parent.get_relationships(db=db)
    assert len(updated_parent_rel) == 1
    assert updated_parent_rel[0].peer_id == ip_dataset_01["net146"].id

    # check new 8.8.0.0/16 is unchanged
    updated_prefix = await NodeManager.get_one(db=db, branch=branch, id=net_140.id)
    assert updated_prefix.prefix.value == "8.8.0.0/16"
    # check children are correct
    updated_prefix_child_rels = await updated_prefix.children.get_relationships(db=db)
    assert len(updated_prefix_child_rels) == 0
    # check addresses are correct
    updated_address_rels = await updated_prefix.ip_addresses.get_relationships(db=db)
    assert len(updated_address_rels) == 0
    # check parent is correct
    updated_parent_rel = await updated_prefix.parent.get_relationships(db=db)
    assert len(updated_parent_rel) == 0


async def test_ipaddress_mask_less_specific_than_parent_prefix(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    """IP addresses with a mask less specific than their parent prefix should remain children of that prefix based on host address containment."""
    default_ipnamespace = await get_default_ipnamespace(db=db)
    registry.default_ipnamespace = default_ipnamespace.id
    address_schema = registry.schema.get_node_schema(name="IpamIPAddress", branch=default_branch)
    namespace = ip_dataset_01["ns1"]
    net143 = ip_dataset_01["net143"]

    # Create an IP address 10.10.1.5/32 within net143
    new_address = await Node.init(db=db, schema=address_schema)
    await new_address.new(db=db, address="10.10.1.5/32", ip_namespace=namespace)
    await new_address.save(db=db)

    reconciler = IpamReconciler(db=db, branch=default_branch)
    ip_interface = ipaddress.ip_interface(new_address.address.value)
    await reconciler.reconcile(ip_value=ip_interface, namespace=namespace)

    updated_address = await NodeManager.get_one(db=db, branch=default_branch, id=new_address.id)
    prefix_rels = await updated_address.ip_prefix.get_relationships(db=db)
    assert len(prefix_rels) == 1
    assert prefix_rels[0].peer_id == net143.id

    # Now change the IP mask to /24 (less specific than the parent prefix /27)
    # Host 10.10.1.5 is still within 10.10.1.0/27
    updated_address.address.value = "10.10.1.5/24"
    await updated_address.save(db=db)

    ip_interface_updated = ipaddress.ip_interface(updated_address.address.value)
    await reconciler.reconcile(ip_value=ip_interface_updated, namespace=namespace, node_uuid=updated_address.get_id())

    # The host address 10.10.1.5 is still within net143, so the IP should remain a child of net143 regardless of its mask
    re_updated_address = await NodeManager.get_one(db=db, branch=default_branch, id=new_address.id)
    prefix_rels = await re_updated_address.ip_prefix.get_relationships(db=db)
    assert len(prefix_rels) == 1
    assert prefix_rels[0].peer_id == net143.id


async def test_prefix_reconcile_finds_address_with_less_specific_mask(
    db: InfrahubDatabase, default_branch: Branch, ip_dataset_01: dict[str, Node]
) -> None:
    """Reconciling a prefix should find child IP addresses even when their mask is less specific than the prefix."""
    default_ipnamespace = await get_default_ipnamespace(db=db)
    registry.default_ipnamespace = default_ipnamespace.id
    address_schema = registry.schema.get_node_schema(name="IpamIPAddress", branch=default_branch)
    namespace = ip_dataset_01["ns1"]
    net143 = ip_dataset_01["net143"]

    # Create an IP address 10.10.1.5/24 (mask less specific than the /27 prefix)
    new_address = await Node.init(db=db, schema=address_schema)
    await new_address.new(db=db, address="10.10.1.5/24", ip_namespace=namespace)
    await new_address.save(db=db)

    # Reconcile the prefix, it should find the address as a child
    reconciler = IpamReconciler(db=db, branch=default_branch)
    ip_network = ipaddress.ip_network(net143.prefix.value)
    await reconciler.reconcile(ip_value=ip_network, namespace=namespace)

    # Verify the prefix should list the new address as a child
    updated_prefix = await NodeManager.get_one(db=db, branch=default_branch, id=net143.id)
    address_rels = await updated_prefix.ip_addresses.get_relationships(db=db)
    address_peer_ids = {rel.peer_id for rel in address_rels}
    assert new_address.id in address_peer_ids

    # Verify the address should have net143 as its parent
    updated_address = await NodeManager.get_one(db=db, branch=default_branch, id=new_address.id)
    prefix_rels = await updated_address.ip_prefix.get_relationships(db=db)
    assert len(prefix_rels) == 1
    assert prefix_rels[0].peer_id == net143.id


async def test_reconcile_saves_its_nodes_sorted_by_id(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    default_ipnamespace: Node,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)
    for prefix in [f"10.0.{index}.0/24" for index in range(8)] + ["10.0.0.0/16"]:
        node = await Node.init(db=db, schema=prefix_schema)
        await node.new(db=db, prefix=prefix, ip_namespace=default_ipnamespace)
        await node.save(db=db)
    saved_ids: list[str] = []
    original_save = Node.save

    async def recording_save(self: Node, *args: object, **kwargs: object) -> Node:
        saved_ids.append(self.get_id())
        return await original_save(self, *args, **kwargs)

    monkeypatch.setattr(Node, "save", recording_save)

    # Two writers that lock their shared nodes in one order cannot deadlock.
    await IpamReconciler(db=db, branch=default_branch).reconcile(
        ip_value=ipaddress.ip_network("10.0.0.0/16"), namespace=default_ipnamespace
    )

    assert len(saved_ids) == 9
    assert saved_ids == sorted(saved_ids)


async def test_reconcile_locks_its_nodes_sorted_by_id_before_the_first_link_write(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    default_ipnamespace: Node,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)
    for prefix in [f"10.0.{index}.0/24" for index in range(8)] + ["10.0.0.0/16"]:
        node = await Node.init(db=db, schema=prefix_schema)
        await node.new(db=db, prefix=prefix, ip_namespace=default_ipnamespace)
        await node.save(db=db)
    events: list[tuple[str, str]] = []
    in_transaction: list[bool] = []
    original_execute = NodeLockQuery.execute
    original_update_parent = IpamReconciler._update_node_parent

    async def recording_execute(self: NodeLockQuery, *args: object, **kwargs: object) -> NodeLockQuery:
        events.append(("lock", self.node_id))
        return await original_execute(self, *args, **kwargs)

    async def recording_update_parent(self: IpamReconciler, node: Node, new_parent_uuid: str | None) -> None:
        events.append(("write", node.get_id()))
        in_transaction.append(self.db.is_transaction)
        await original_update_parent(self, node=node, new_parent_uuid=new_parent_uuid)

    monkeypatch.setattr(NodeLockQuery, "execute", recording_execute)
    monkeypatch.setattr(IpamReconciler, "_update_node_parent", recording_update_parent)
    assert not db.is_transaction

    await IpamReconciler(db=db, branch=default_branch).reconcile(
        ip_value=ipaddress.ip_network("10.0.0.0/16"), namespace=default_ipnamespace
    )

    first_write = next(index for index, (kind, _) in enumerate(events) if kind == "write")
    locked_first = [node_id for kind, node_id in events[:first_write] if kind == "lock"]
    assert locked_first == sorted(locked_first)
    assert {node_id for kind, node_id in events if kind == "write"} <= set(locked_first)
    # The locks last until the commit only in a transaction.
    assert in_transaction
    assert all(in_transaction)


async def test_reconcile_writes_no_link_when_a_node_is_deleted_before_its_lock(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    default_ipnamespace: Node,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prefix_schema = registry.schema.get_node_schema(name="IpamIPPrefix", branch=default_branch)
    for prefix in ["10.0.0.0/24", "10.0.0.0/16"]:
        node = await Node.init(db=db, schema=prefix_schema)
        await node.new(db=db, prefix=prefix, ip_namespace=default_ipnamespace)
        await node.save(db=db)
    writes: list[str] = []

    async def recording_update_parent(self: IpamReconciler, node: Node, new_parent_uuid: str | None) -> None:
        writes.append(node.get_id())

    # A delete that commits between the read of the nodes and their lock leaves the node not active.
    def not_active(self: NodeLockQuery) -> bool:
        return False

    monkeypatch.setattr(NodeLockQuery, "is_active", not_active)
    monkeypatch.setattr(IpamReconciler, "_update_node_parent", recording_update_parent)

    with pytest.raises(NodeNotFoundError):
        await IpamReconciler(db=db, branch=default_branch).reconcile(
            ip_value=ipaddress.ip_network("10.0.0.0/16"), namespace=default_ipnamespace
        )

    assert writes == []
