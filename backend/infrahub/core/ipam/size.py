from infrahub.core.node import Node

from .constants import PrefixMemberType

PREFIX_SPACE_ATTRIBUTES = ("prefix", "member_type", "is_pool")
"""Attributes of an IP prefix that its number of usable addresses depends on."""


def get_prefix_space(ip_prefix: Node) -> int:
    prefix_space = ip_prefix.prefix.num_addresses

    # Non-RFC3021 subnet
    if (
        ip_prefix.member_type.value == PrefixMemberType.ADDRESS.value
        and ip_prefix.prefix.version == 4
        and ip_prefix.prefix.prefixlen < 31
        and not ip_prefix.is_pool.value
    ):
        prefix_space -= 2

    return prefix_space
