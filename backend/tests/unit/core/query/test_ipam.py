import ipaddress
from dataclasses import dataclass

import pytest

from infrahub.core.query.ipam import IPChildCandidate, select_direct_children
from infrahub.core.utils import convert_ip_to_binary_str


def prefix_candidate(uuid: str, value: str) -> IPChildCandidate:
    network = ipaddress.ip_network(value)
    return IPChildCandidate(
        uuid=uuid, is_prefix=True, binary_address=convert_ip_to_binary_str(network), prefixlen=network.prefixlen
    )


def address_candidate(uuid: str, value: str) -> IPChildCandidate:
    interface = ipaddress.ip_interface(value)
    return IPChildCandidate(
        uuid=uuid,
        is_prefix=False,
        binary_address=convert_ip_to_binary_str(interface),
        prefixlen=interface.network.prefixlen,
    )


@dataclass
class DirectChildrenCase:
    name: str
    reconciled_prefix: str
    candidates: list[IPChildCandidate]
    expected: set[str]


DIRECT_CHILDREN_CASES: list[DirectChildrenCase] = [
    DirectChildrenCase(
        name="nested_prefixes_keep_the_outermost",
        reconciled_prefix="10.0.0.0/8",
        candidates=[
            prefix_candidate(uuid="p16-a", value="10.1.0.0/16"),
            prefix_candidate(uuid="p24", value="10.1.1.0/24"),
            prefix_candidate(uuid="p28", value="10.1.1.16/28"),
            prefix_candidate(uuid="p16-b", value="10.2.0.0/16"),
        ],
        expected={"p16-a", "p16-b"},
    ),
    DirectChildrenCase(
        name="address_inside_a_candidate_prefix_is_not_a_direct_child",
        reconciled_prefix="10.0.0.0/8",
        candidates=[
            prefix_candidate(uuid="p16", value="10.1.0.0/16"),
            address_candidate(uuid="a-inside", value="10.1.2.3/24"),
            address_candidate(uuid="a-outside", value="10.3.0.1/32"),
        ],
        expected={"p16", "a-outside"},
    ),
    DirectChildrenCase(
        name="longer_prefix_contains_address_with_shorter_mask",
        reconciled_prefix="10.0.0.0/8",
        candidates=[
            prefix_candidate(uuid="p30", value="10.0.0.0/30"),
            address_candidate(uuid="a24", value="10.0.0.1/24"),
        ],
        expected={"p30"},
    ),
    DirectChildrenCase(
        name="host_route_prefix_does_not_contain_address_with_shorter_mask",
        reconciled_prefix="10.0.0.0/8",
        candidates=[
            prefix_candidate(uuid="p32", value="10.0.0.1/32"),
            address_candidate(uuid="a24", value="10.0.0.1/24"),
        ],
        expected={"p32", "a24"},
    ),
    DirectChildrenCase(
        name="host_route_prefix_contains_address_with_full_mask",
        reconciled_prefix="10.0.0.0/8",
        candidates=[
            prefix_candidate(uuid="p32", value="10.0.0.1/32"),
            address_candidate(uuid="a32", value="10.0.0.1/32"),
        ],
        expected={"p32"},
    ),
    DirectChildrenCase(
        name="prefixes_with_the_same_value_do_not_contain_each_other",
        reconciled_prefix="10.0.0.0/8",
        candidates=[
            prefix_candidate(uuid="p24-a", value="10.1.1.0/24"),
            prefix_candidate(uuid="p24-b", value="10.1.1.0/24"),
        ],
        expected={"p24-a", "p24-b"},
    ),
    DirectChildrenCase(
        name="ipv6_prefixes_and_addresses",
        reconciled_prefix="2001:db8::/32",
        candidates=[
            prefix_candidate(uuid="p48", value="2001:db8:1::/48"),
            prefix_candidate(uuid="p64", value="2001:db8:1:1::/64"),
            address_candidate(uuid="a-inside", value="2001:db8:1:1::1/64"),
            address_candidate(uuid="a-outside", value="2001:db8:2::1/128"),
        ],
        expected={"p48", "a-outside"},
    ),
    DirectChildrenCase(
        name="no_candidates",
        reconciled_prefix="10.0.0.0/8",
        candidates=[],
        expected=set(),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in DIRECT_CHILDREN_CASES])
def test_select_direct_children(test_case: DirectChildrenCase) -> None:
    reconciled = ipaddress.ip_network(test_case.reconciled_prefix)

    direct_children = select_direct_children(
        candidates=test_case.candidates, prefixlen=reconciled.prefixlen, max_prefixlen=reconciled.max_prefixlen
    )

    assert set(direct_children) == test_case.expected
