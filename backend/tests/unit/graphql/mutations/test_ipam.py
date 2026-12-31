from dataclasses import dataclass
from ipaddress import IPv4Interface, IPv6Interface, ip_interface
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from infrahub.core.changelog.models import (
    AttributeChangelog,
    ChangelogRelatedNode,
    NodeChangelog,
    RelationshipCardinalityOneChangelog,
)
from infrahub.core.mutation_context import NodeMutationContext
from infrahub.graphql.mutations.ipam import (
    InfrahubIPAddressMutation,
    InfrahubIPPrefixMutation,
    get_ip_address_lock_names,
    get_locked_addresses_on_ip_address_update,
)


@dataclass
class LockNamesCase:
    name: str
    addresses: list[tuple[str, IPv4Interface | IPv6Interface]]
    expected: list[str]


@pytest.mark.parametrize(
    "case",
    [
        LockNamesCase(
            name="different-addresses-in-one-namespace",
            addresses=[("ns1", ip_interface("10.0.0.2/24")), ("ns1", ip_interface("10.0.0.1/24"))],
            expected=[
                "global.object.BuiltinIPAddress_ns1_10.0.0.1",
                "global.object.BuiltinIPAddress_ns1_10.0.0.2",
            ],
        ),
        LockNamesCase(
            name="one-host-with-two-prefix-lengths",
            addresses=[("ns1", ip_interface("10.0.0.1/24")), ("ns1", ip_interface("10.0.0.1/32"))],
            expected=["global.object.BuiltinIPAddress_ns1_10.0.0.1"],
        ),
        LockNamesCase(
            name="one-address-in-two-namespaces",
            addresses=[("ns2", ip_interface("10.0.0.1/24")), ("ns1", ip_interface("10.0.0.1/24"))],
            expected=[
                "global.object.BuiltinIPAddress_ns1_10.0.0.1",
                "global.object.BuiltinIPAddress_ns2_10.0.0.1",
            ],
        ),
        LockNamesCase(
            name="ipv6-address",
            addresses=[("ns1", ip_interface("2001:0db8:0000::0001/64"))],
            expected=["global.object.BuiltinIPAddress_ns1_2001:db8::1"],
        ),
    ],
    ids=lambda case: case.name,
)
def test_ip_address_lock_names_cover_one_address_value(case: LockNamesCase) -> None:
    assert get_ip_address_lock_names(case.addresses) == case.expected


@dataclass
class UpdateLockNamesCase:
    name: str
    namespace_id: str
    requested_address: str | None
    expected: list[str]


@pytest.mark.parametrize(
    "case",
    [
        UpdateLockNamesCase(
            name="no-address-or-namespace-change",
            namespace_id="ns1",
            requested_address=None,
            expected=["global.object.BuiltinIPAddress_ns1_10.0.0.1"],
        ),
        UpdateLockNamesCase(
            name="new-address-in-the-same-namespace",
            namespace_id="ns1",
            requested_address="10.0.0.2/24",
            expected=[
                "global.object.BuiltinIPAddress_ns1_10.0.0.1",
                "global.object.BuiltinIPAddress_ns1_10.0.0.2",
            ],
        ),
        UpdateLockNamesCase(
            name="move-to-another-namespace-only",
            namespace_id="ns2",
            requested_address=None,
            expected=[
                "global.object.BuiltinIPAddress_ns1_10.0.0.1",
                "global.object.BuiltinIPAddress_ns2_10.0.0.1",
            ],
        ),
        UpdateLockNamesCase(
            name="new-address-in-another-namespace",
            namespace_id="ns2",
            requested_address="10.0.0.2/24",
            expected=[
                "global.object.BuiltinIPAddress_ns1_10.0.0.1",
                "global.object.BuiltinIPAddress_ns2_10.0.0.2",
            ],
        ),
    ],
    ids=lambda case: case.name,
)
def test_ip_address_update_locks_the_stored_address_and_the_address_after_the_update(
    case: UpdateLockNamesCase,
) -> None:
    locked_addresses = get_locked_addresses_on_ip_address_update(
        stored_namespace_id="ns1",
        stored_address="10.0.0.1/24",
        namespace_id=case.namespace_id,
        requested_address=case.requested_address,
    )

    assert get_ip_address_lock_names(locked_addresses) == case.expected


def _make_node(
    node_id: str,
    node_kind: str,
    changelog: NodeChangelog | None,
    mutation_context: NodeMutationContext | None = None,
) -> MagicMock:
    node = MagicMock()
    node.get_id.return_value = node_id
    node.get_kind.return_value = node_kind
    node._node_changelog = changelog
    node._mutation_context = mutation_context
    type(node).has_changelog = property(lambda self: self._node_changelog is not None)
    type(node).node_changelog = property(lambda self: self._node_changelog)
    return node


async def test_ip_address_create_preserves_changelog_and_context_without_parent() -> None:
    created_changelog = NodeChangelog(
        node_id="addr-1",
        node_kind="IpamIPAddress",
        display_label="192.0.2.1/24",
    )
    created_changelog.add_attribute(
        AttributeChangelog(name="address", value="192.0.2.1/24", value_previous=None, kind="IPHost")
    )
    created_changelog.add_attribute(
        AttributeChangelog(name="description", value="probe", value_previous=None, kind="Text")
    )
    created_changelog.add_relationship(
        RelationshipCardinalityOneChangelog(name="ip_namespace", peer_id="ns-1", peer_kind="IpamNamespace")
    )
    mutation_context = NodeMutationContext()
    created_node = _make_node("addr-1", "IpamIPAddress", created_changelog, mutation_context=mutation_context)

    empty_reconciled_changelog = NodeChangelog(
        node_id="addr-1",
        node_kind="IpamIPAddress",
        display_label="192.0.2.1/24",
    )
    reconciled_node = _make_node("addr-1", "IpamIPAddress", empty_reconciled_changelog)

    with (
        patch.object(InfrahubIPAddressMutation, "_meta", MagicMock(active_schema=MagicMock()), create=True),
        patch("infrahub.graphql.mutations.ipam.create_node", new=AsyncMock(return_value=created_node)),
        patch("infrahub.graphql.mutations.ipam.IpamReconciler") as mock_reconciler_cls,
    ):
        mock_reconciler_cls.return_value.reconcile = AsyncMock(return_value=reconciled_node)
        result = await InfrahubIPAddressMutation._mutate_create_object_and_reconcile(
            data={"address": {"value": "192.0.2.1/24"}, "description": {"value": "probe"}},
            branch=MagicMock(),
            db=MagicMock(),
            ip_address=ip_interface("192.0.2.1/24"),
            namespace_id="ns-1",
        )

    assert result is reconciled_node
    assert result._mutation_context is mutation_context
    assert result.node_changelog.has_changes
    assert set(result.node_changelog.attributes.keys()) == {"address", "description"}
    assert set(result.node_changelog.relationships.keys()) == {"ip_namespace"}


async def test_ip_address_create_merges_reconciled_ip_prefix_into_changelog() -> None:
    created_changelog = NodeChangelog(
        node_id="addr-2",
        node_kind="IpamIPAddress",
        display_label="192.0.2.2/24",
    )
    created_changelog.add_attribute(
        AttributeChangelog(name="address", value="192.0.2.2/24", value_previous=None, kind="IPHost")
    )
    created_changelog.add_attribute(
        AttributeChangelog(name="description", value="probe", value_previous=None, kind="Text")
    )
    created_changelog.add_relationship(
        RelationshipCardinalityOneChangelog(name="ip_namespace", peer_id="ns-1", peer_kind="IpamNamespace")
    )
    created_node = _make_node("addr-2", "IpamIPAddress", created_changelog)

    reconciled_changelog = NodeChangelog(
        node_id="addr-2",
        node_kind="IpamIPAddress",
        display_label="192.0.2.2/24",
    )
    reconciled_changelog.add_relationship(
        RelationshipCardinalityOneChangelog(name="ip_prefix", peer_id="pfx-1", peer_kind="IpamIPPrefix")
    )
    reconciled_node = _make_node("addr-2", "IpamIPAddress", reconciled_changelog)

    with (
        patch.object(InfrahubIPAddressMutation, "_meta", MagicMock(active_schema=MagicMock()), create=True),
        patch("infrahub.graphql.mutations.ipam.create_node", new=AsyncMock(return_value=created_node)),
        patch("infrahub.graphql.mutations.ipam.IpamReconciler") as mock_reconciler_cls,
    ):
        mock_reconciler_cls.return_value.reconcile = AsyncMock(return_value=reconciled_node)
        result = await InfrahubIPAddressMutation._mutate_create_object_and_reconcile(
            data={"address": {"value": "192.0.2.2/24"}, "description": {"value": "probe"}},
            branch=MagicMock(),
            db=MagicMock(),
            ip_address=ip_interface("192.0.2.2/24"),
            namespace_id="ns-1",
        )

    assert result is reconciled_node
    assert set(result.node_changelog.attributes.keys()) == {"address", "description"}
    assert set(result.node_changelog.relationships.keys()) == {"ip_namespace", "ip_prefix"}
    assert result.node_changelog.relationships["ip_prefix"].peer_id == "pfx-1"


async def test_ip_prefix_create_merges_is_top_level_and_preserves_context() -> None:
    created_changelog = NodeChangelog(
        node_id="pfx-1",
        node_kind="IpamIPPrefix",
        display_label="2001:db8::/48",
    )
    created_changelog.add_attribute(
        AttributeChangelog(name="prefix", value="2001:db8::/48", value_previous=None, kind="IPNetwork")
    )
    created_changelog.add_attribute(
        AttributeChangelog(name="description", value="probe", value_previous=None, kind="Text")
    )
    created_changelog.add_attribute(
        AttributeChangelog(name="is_top_level", value=False, value_previous=None, kind="Boolean")
    )
    created_changelog.add_relationship(
        RelationshipCardinalityOneChangelog(name="ip_namespace", peer_id="ns-1", peer_kind="IpamNamespace")
    )
    mutation_context = NodeMutationContext()
    created_node = _make_node("pfx-1", "IpamIPPrefix", created_changelog, mutation_context=mutation_context)
    created_node.prefix.value = "2001:db8::/48"

    reconciled_changelog = NodeChangelog(
        node_id="pfx-1",
        node_kind="IpamIPPrefix",
        display_label="2001:db8::/48",
    )
    reconciled_changelog.add_attribute(
        AttributeChangelog(name="is_top_level", value=True, value_previous=False, kind="Boolean")
    )
    reconciled_node = _make_node("pfx-1", "IpamIPPrefix", reconciled_changelog)

    with (
        patch.object(InfrahubIPPrefixMutation, "_meta", MagicMock(active_schema=MagicMock()), create=True),
        patch("infrahub.graphql.mutations.ipam.create_node", new=AsyncMock(return_value=created_node)),
        patch("infrahub.graphql.mutations.ipam.IpamReconciler") as mock_reconciler_cls,
    ):
        mock_reconciler_cls.return_value.reconcile = AsyncMock(return_value=reconciled_node)
        result = await InfrahubIPPrefixMutation._mutate_create_object_and_reconcile(
            data={"prefix": {"value": "2001:db8::/48"}, "description": {"value": "probe"}},
            branch=MagicMock(),
            db=MagicMock(),
            namespace_id="ns-1",
        )

    assert result is reconciled_node
    assert result._mutation_context is mutation_context
    assert set(result.node_changelog.attributes.keys()) == {"prefix", "description", "is_top_level"}
    assert result.node_changelog.attributes["is_top_level"].value is True
    assert result.node_changelog.attributes["is_top_level"].value_previous is None
    assert set(result.node_changelog.relationships.keys()) == {"ip_namespace"}


async def test_ip_prefix_create_merges_parent_into_changelog() -> None:
    created_changelog = NodeChangelog(
        node_id="pfx-child",
        node_kind="IpamIPPrefix",
        display_label="2001:db8:1::/64",
    )
    created_changelog.add_attribute(
        AttributeChangelog(name="prefix", value="2001:db8:1::/64", value_previous=None, kind="IPNetwork")
    )
    created_changelog.add_relationship(
        RelationshipCardinalityOneChangelog(name="ip_namespace", peer_id="ns-1", peer_kind="IpamNamespace")
    )
    created_node = _make_node("pfx-child", "IpamIPPrefix", created_changelog)
    created_node.prefix.value = "2001:db8:1::/64"

    reconciled_changelog = NodeChangelog(
        node_id="pfx-child",
        node_kind="IpamIPPrefix",
        display_label="2001:db8:1::/64",
    )
    parent_rel = RelationshipCardinalityOneChangelog(name="parent", peer_id="pfx-parent", peer_kind="IpamIPPrefix")
    parent_rel.set_parent(parent_id="pfx-parent", parent_kind="IpamIPPrefix")
    reconciled_changelog.add_relationship(parent_rel)
    reconciled_node = _make_node("pfx-child", "IpamIPPrefix", reconciled_changelog)

    with (
        patch.object(InfrahubIPPrefixMutation, "_meta", MagicMock(active_schema=MagicMock()), create=True),
        patch("infrahub.graphql.mutations.ipam.create_node", new=AsyncMock(return_value=created_node)),
        patch("infrahub.graphql.mutations.ipam.IpamReconciler") as mock_reconciler_cls,
    ):
        mock_reconciler_cls.return_value.reconcile = AsyncMock(return_value=reconciled_node)
        result = await InfrahubIPPrefixMutation._mutate_create_object_and_reconcile(
            data={"prefix": {"value": "2001:db8:1::/64"}},
            branch=MagicMock(),
            db=MagicMock(),
            namespace_id="ns-1",
        )

    assert result is reconciled_node
    assert set(result.node_changelog.attributes.keys()) == {"prefix"}
    assert set(result.node_changelog.relationships.keys()) == {"ip_namespace", "parent"}
    assert result.node_changelog.parent == ChangelogRelatedNode(node_id="pfx-parent", node_kind="IpamIPPrefix")
