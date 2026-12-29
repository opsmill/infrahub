import re
from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.core.attribute import Integer, IPAddress, IPAddressOptional, IPHost, PayloadPresence
from infrahub.core.branch import Branch
from infrahub.core.constants import NULL_VALUE, PoolRecordProvenance
from infrahub.core.node import Node
from infrahub.core.query.node import AttributeFromDB
from infrahub.core.query.resource_manager import TrackingPool
from infrahub.core.schema import AttributeSchema, NodeSchema
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import ValidationError


@pytest.fixture
def branch() -> Branch:
    return Branch(name="main")


@pytest.fixture
def ipaddress_schema() -> AttributeSchema:
    return AttributeSchema(name="addr", kind="IPAddress")


def build_attribute(
    schema: AttributeSchema,
    branch: Branch,
    data: str | None,
    attribute_class: type[IPAddress] = IPAddress,
) -> IPAddress:
    at = Timestamp()
    node_schema = NodeSchema(name="DnsRecord", namespace="Test", attributes=[schema])
    node = Node(schema=node_schema, branch=branch, at=at)

    return attribute_class(name=schema.name, schema=schema, branch=branch, at=at, node=node, data=data)


@pytest.mark.parametrize(
    "input_value",
    [
        "10.0.0.1",
        "255.255.255.255",
        "0.0.0.0",  # noqa: S104
        "2001:db8::1",
        "::1",
        "::ffff:10.0.0.1",
    ],
)
def test_validate_format_ipaddress_accepts_bare_address(
    branch: Branch, ipaddress_schema: AttributeSchema, input_value: str
) -> None:
    build_attribute(schema=ipaddress_schema, branch=branch, data=input_value)


@pytest.mark.parametrize(
    "input_value",
    [
        "10.0.0.1/32",
        "10.0.0.1/24",
        "10.0.0.0/255.255.255.0",
        "2001:db8::1/128",
        "2001:db8::/64",
        "010.0.0.1",
        "10.0.0.256",
        "10.0.1",
        "not-an-ip",
        "",
    ],
)
def test_validate_format_ipaddress_rejects_prefix_and_garbage(
    branch: Branch, ipaddress_schema: AttributeSchema, input_value: str
) -> None:
    with pytest.raises(ValidationError, match=rf"^{re.escape(input_value)} is not a valid IPAddress at addr$"):
        build_attribute(schema=ipaddress_schema, branch=branch, data=input_value)


def test_validate_ipaddress_returns(branch: Branch, ipaddress_schema: AttributeSchema) -> None:
    test_ipv4 = build_attribute(schema=ipaddress_schema, branch=branch, data="10.0.2.1")
    test_ipv6 = build_attribute(schema=ipaddress_schema, branch=branch, data="2001:db8::1")

    assert test_ipv4.value == "10.0.2.1"
    assert test_ipv4.version == 4
    assert test_ipv4.ip_integer == 167772673
    assert test_ipv4.ip_binary == "00001010000000000000001000000001"
    assert len(test_ipv4.ip_binary) == 32
    assert test_ipv4.to_db() == {
        "binary_address": "00001010000000000000001000000001",
        "is_default": False,
        "prefixlen": 32,
        "value": "10.0.2.1",
        "version": 4,
    }

    assert test_ipv6.value == "2001:db8::1"
    assert test_ipv6.version == 6
    assert test_ipv6.ip_integer == 42540766411282592856903984951653826561
    assert test_ipv6.ip_binary == f"00100000000000010000110110111000{'0' * 95}1"
    assert len(test_ipv6.ip_binary) == 128
    assert test_ipv6.to_db() == {
        "binary_address": f"00100000000000010000110110111000{'0' * 95}1",
        "is_default": False,
        "prefixlen": 128,
        "value": "2001:db8::1",
        "version": 6,
    }


def test_validate_ipaddress_returns_without_value(branch: Branch) -> None:
    schema = AttributeSchema(name="addr", kind="IPAddress", optional=True)

    attr = build_attribute(schema=schema, branch=branch, data=None, attribute_class=IPAddressOptional)

    assert attr.value is None
    assert attr.version is None
    with pytest.raises(ValueError, match=r"^value for IPAddress must be defined$"):
        _ = attr.obj


@pytest.mark.parametrize(
    ("input_value", "normalized_value"),
    [
        ("10.0.0.1", "10.0.0.1"),
        ("2001:db8::1", "2001:db8::1"),
        ("2001:0db8:0000:0000:0000:0000:0000:0001", "2001:db8::1"),
        ("2001:DB8::1", "2001:db8::1"),
        # an IPv4-mapped address keeps its family rather than collapsing to the IPv4 form
        ("::ffff:10.0.0.1", "::ffff:10.0.0.1"),
    ],
)
def test_ipaddress_normalizes_value(input_value: str, normalized_value: str) -> None:
    assert IPAddress._normalize_value(input_value) == normalized_value


def build_iphost_attribute(branch: Branch, data: str) -> IPHost:
    schema = AttributeSchema(name="address", kind="IPHost")
    at = Timestamp()
    node_schema = NodeSchema(name="Host", namespace="Test", attributes=[schema])
    node = Node(schema=node_schema, branch=branch, at=at)
    return IPHost(name=schema.name, schema=schema, branch=branch, at=at, node=node, data=data)


async def test_from_graphql_stores_canonical_iphost_value(branch: Branch) -> None:
    attr = build_iphost_attribute(branch=branch, data="192.0.2.10/32")

    changed = await attr.from_graphql(data={"value": "192.0.2.20"})

    assert changed is True
    assert attr.value == "192.0.2.20/32"


async def test_from_graphql_reports_no_change_for_equivalent_iphost_value(branch: Branch) -> None:
    attr = build_iphost_attribute(branch=branch, data="192.0.2.10/32")

    changed = await attr.from_graphql(data={"value": "192.0.2.10"})

    assert changed is False
    assert attr.value == "192.0.2.10/32"


async def test_from_graphql_rejects_invalid_iphost_value(branch: Branch) -> None:
    attr = build_iphost_attribute(branch=branch, data="192.0.2.10/32")

    with pytest.raises(ValidationError, match=r"^not-an-ip is not a valid IPHost at address$"):
        await attr.from_graphql(data={"value": "not-an-ip"})
    assert attr.value == "192.0.2.10/32"


@dataclass(frozen=True)
class PayloadPresenceTestCase:
    name: str
    payload: dict[str, Any]
    value_presence: PayloadPresence
    from_pool_presence: PayloadPresence


PAYLOAD_PRESENCE_TEST_CASES = [
    PayloadPresenceTestCase(
        name="both_omitted",
        payload={"is_protected": True},
        value_presence=PayloadPresence.ABSENT,
        from_pool_presence=PayloadPresence.ABSENT,
    ),
    PayloadPresenceTestCase(
        name="value_only",
        payload={"value": 5},
        value_presence=PayloadPresence.SET,
        from_pool_presence=PayloadPresence.ABSENT,
    ),
    PayloadPresenceTestCase(
        name="explicit_nulls",
        payload={"value": None, "from_pool": None},
        value_presence=PayloadPresence.NULL,
        from_pool_presence=PayloadPresence.NULL,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PAYLOAD_PRESENCE_TEST_CASES])
async def test_from_graphql_records_whether_value_and_from_pool_were_sent(
    branch: Branch, test_case: PayloadPresenceTestCase
) -> None:
    schema = AttributeSchema(name="ticket_id", kind="Number", optional=True)
    at = Timestamp()
    node = Node(schema=NodeSchema(name="Ticket", namespace="Test", attributes=[schema]), branch=branch, at=at)
    attr = Integer(name=schema.name, schema=schema, branch=branch, at=at, node=node, data={"value": 3})

    await attr.from_graphql(data=test_case.payload)

    assert attr.value_presence is test_case.value_presence
    assert attr.from_pool_presence is test_case.from_pool_presence


@dataclass
class TrackingPoolKnownTestCase:
    name: str
    assigned: list[TrackingPool | None]
    known: bool


TRACKING_POOL_KNOWN_TEST_CASES = [
    TrackingPoolKnownTestCase(name="never_assigned", assigned=[], known=False),
    TrackingPoolKnownTestCase(
        name="assigned_a_pool",
        assigned=[TrackingPool(pool_id="pool-1", provenance=PoolRecordProvenance.PROVIDED)],
        known=True,
    ),
    TrackingPoolKnownTestCase(
        name="pool_assigned_then_cleared",
        assigned=[TrackingPool(pool_id="pool-1", provenance=PoolRecordProvenance.ALLOCATED), None],
        known=True,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in TRACKING_POOL_KNOWN_TEST_CASES])
def test_assigning_the_tracking_pool_makes_it_known(branch: Branch, test_case: TrackingPoolKnownTestCase) -> None:
    schema = AttributeSchema(name="ticket_id", kind="Number", optional=True)
    at = Timestamp()
    node = Node(schema=NodeSchema(name="Ticket", namespace="Test", attributes=[schema]), branch=branch, at=at)
    attr = Integer(name=schema.name, schema=schema, branch=branch, at=at, node=node, data={"value": 3})

    for tracking_pool in test_case.assigned:
        attr.tracking_pool = tracking_pool

    assert attr.tracking_pool_known is test_case.known
    assert attr.tracking_pool == (test_case.assigned[-1] if test_case.assigned else None)


@pytest.fixture
def number_schema() -> AttributeSchema:
    return AttributeSchema(name="vlan_id", kind="Number")


@pytest.mark.parametrize("value", [-9223372036854775807, 0, 9223372036854775807])
def test_validate_number_accepts_a_value_within_the_supported_range(number_schema: AttributeSchema, value: int) -> None:
    assert Integer.validate(value=value, name=number_schema.name, schema=number_schema)


@pytest.mark.parametrize("value", [-9223372036854775808, 9223372036854775808, 9223372036854776000])
def test_validate_number_refuses_a_value_outside_the_supported_range(
    number_schema: AttributeSchema, value: int
) -> None:
    with pytest.raises(
        ValidationError,
        match=(
            rf"^{value} is outside the supported range of numbers "
            r"\(-9223372036854775807 to 9223372036854775807\) at vlan_id$"
        ),
    ):
        Integer.validate(value=value, name=number_schema.name, schema=number_schema)


@dataclass
class StoredAttributeTestCase:
    name: str
    schema: AttributeSchema
    content: dict[str, Any]
    data: dict[str, Any] | None
    expected: bool


STORED_ADDRESS: dict[str, Any] = {
    "value": "10.0.0.1",
    "is_default": False,
    "binary_address": "00001010000000000000000000000001",
    "version": 4,
    "prefixlen": 32,
}

STORED_ATTRIBUTE_TEST_CASES: list[StoredAttributeTestCase] = [
    StoredAttributeTestCase(
        name="same_value",
        schema=AttributeSchema(name="units", kind="Number", default_value=2),
        content={"value": 4, "is_default": False},
        data={"value": 4},
        expected=True,
    ),
    StoredAttributeTestCase(
        name="value_equal_to_the_stored_default",
        schema=AttributeSchema(name="units", kind="Number", default_value=2),
        content={"value": 2, "is_default": True},
        data={"value": 2},
        expected=True,
    ),
    StoredAttributeTestCase(
        name="stored_default_that_the_schema_replaced",
        schema=AttributeSchema(name="units", kind="Number", default_value=2),
        content={"value": 1, "is_default": True},
        data={"value": 1},
        expected=False,
    ),
    StoredAttributeTestCase(
        name="empty_value_that_loads_as_the_default",
        schema=AttributeSchema(name="units", kind="Number", default_value=2, optional=True),
        content={"value": NULL_VALUE, "is_default": True},
        data={"value": 2},
        expected=False,
    ),
    StoredAttributeTestCase(
        name="null_payload_on_an_empty_value_that_loads_as_the_default",
        schema=AttributeSchema(name="units", kind="Number", default_value=2, optional=True),
        content={"value": NULL_VALUE, "is_default": True},
        data=None,
        expected=False,
    ),
    StoredAttributeTestCase(
        name="address_with_its_derived_properties",
        schema=AttributeSchema(name="addr", kind="IPAddress"),
        content=STORED_ADDRESS,
        data={"value": "10.0.0.1"},
        expected=True,
    ),
    StoredAttributeTestCase(
        name="address_without_its_derived_properties",
        schema=AttributeSchema(name="addr", kind="IPAddress"),
        content={"value": "10.0.0.1", "is_default": False},
        data={"value": "10.0.0.1"},
        expected=False,
    ),
    StoredAttributeTestCase(
        name="password_stored_as_a_hash",
        schema=AttributeSchema(name="password", kind="HashedPassword"),
        content={"value": "$2b$12$stored", "is_default": False},
        data={"value": "secret"},
        expected=False,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in STORED_ATTRIBUTE_TEST_CASES])
async def test_attribute_is_unchanged_by_a_payload_only_when_its_stored_form_stays(
    branch: Branch, test_case: StoredAttributeTestCase
) -> None:
    schema = test_case.schema
    at = Timestamp()
    node = Node(schema=NodeSchema(name="Host", namespace="Test", attributes=[schema]), branch=branch, at=at)
    stored = AttributeFromDB(
        name=schema.name,
        attr_labels=["Attribute"],
        attr_id="4:1",
        attr_uuid="3b0f2a52-0f4e-4f4c-9d53-0c6d5a0d0001",
        attr_value_id="4:2",
        attr_value_uuid=None,
        value=test_case.content["value"],
        content=test_case.content,
        branch=branch.name,
        is_default=test_case.content["is_default"],
        flag_properties={"is_protected": False},
    )
    attribute = schema.get_class()(name=schema.name, schema=schema, branch=branch, at=at, node=node, data=stored)

    assert await attribute.is_unchanged_by(data=test_case.data) is test_case.expected


async def test_attribute_that_was_not_read_from_the_database_is_never_unchanged(
    branch: Branch, ipaddress_schema: AttributeSchema
) -> None:
    attribute = build_attribute(schema=ipaddress_schema, branch=branch, data="10.0.0.1")

    assert await attribute.is_unchanged_by(data={"value": "10.0.0.1"}) is False
