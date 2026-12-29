from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.core.query.index_start import IndexStart, PeerAttributeIndexStart, build_index_start
from infrahub.core.schema import AttributeSchema, RelationshipSchema
from tests.constants import TestKind
from tests.helpers.schema import CAR, PERSON

NAME = CAR.get_attribute(name="name")
PREVIOUS_OWNER = CAR.get_relationship(name="previous_owner")
PARENT = RelationshipSchema(
    name="parent", peer=TestKind.PERSON, identifier="parent__child", hierarchical=TestKind.PERSON
)


@dataclass
class IndexStartTestCase:
    name: str
    field: AttributeSchema | RelationshipSchema
    filter_name: str
    filter_value: Any
    expected: type[IndexStart]


INDEX_START_TEST_CASES: list[IndexStartTestCase] = [
    IndexStartTestCase(name="value", field=NAME, filter_name="value", filter_value="car-0", expected=IndexStart),
    IndexStartTestCase(
        name="peer_ids", field=PREVIOUS_OWNER, filter_name="ids", filter_value=["abc"], expected=IndexStart
    ),
    IndexStartTestCase(
        name="peer_attribute",
        field=PREVIOUS_OWNER,
        filter_name="name__value",
        filter_value="john",
        expected=PeerAttributeIndexStart,
    ),
    IndexStartTestCase(
        name="peer_ids_in_a_hierarchy", field=PARENT, filter_name="ids", filter_value=["abc"], expected=IndexStart
    ),
]


@dataclass
class NoIndexStartTestCase:
    name: str
    field: AttributeSchema | RelationshipSchema
    filter_name: str
    filter_value: Any
    partial_match: bool = False


NO_INDEX_START_TEST_CASES: list[NoIndexStartTestCase] = [
    NoIndexStartTestCase(name="partial_match", field=NAME, filter_name="value", filter_value="car", partial_match=True),
    NoIndexStartTestCase(name="null_check", field=NAME, filter_name="isnull", filter_value=True),
    NoIndexStartTestCase(name="no_value", field=NAME, filter_name="value", filter_value=None),
    NoIndexStartTestCase(name="protected_flag", field=NAME, filter_name="is_protected", filter_value=True),
    NoIndexStartTestCase(name="source_of_value", field=NAME, filter_name="source__id", filter_value="abc"),
    NoIndexStartTestCase(
        name="values_with_one_that_is_not_a_scalar", field=NAME, filter_name="values", filter_value=["car-0", None]
    ),
    NoIndexStartTestCase(
        name="list_attribute",
        field=AttributeSchema(name="tags", kind="List"),
        filter_name="value",
        filter_value="blue",
    ),
    NoIndexStartTestCase(
        name="attribute_without_value_index",
        field=AttributeSchema(name="notes", kind="TextArea"),
        filter_name="value",
        filter_value="blue",
    ),
    NoIndexStartTestCase(name="peer_null_check", field=PREVIOUS_OWNER, filter_name="isnull", filter_value=False),
    NoIndexStartTestCase(name="peer_ids_without_value", field=PREVIOUS_OWNER, filter_name="ids", filter_value=None),
    NoIndexStartTestCase(
        name="peer_attribute_with_partial_match",
        field=PREVIOUS_OWNER,
        filter_name="name__value",
        filter_value="john",
        partial_match=True,
    ),
    NoIndexStartTestCase(
        name="peer_attribute_without_value", field=PREVIOUS_OWNER, filter_name="name__value", filter_value=None
    ),
    NoIndexStartTestCase(
        name="peer_attribute_protected_flag",
        field=PREVIOUS_OWNER,
        filter_name="name__is_protected",
        filter_value=True,
    ),
    NoIndexStartTestCase(
        name="relationship_of_peer", field=PREVIOUS_OWNER, filter_name="cars__name__value", filter_value="car-0"
    ),
    NoIndexStartTestCase(
        name="attribute_of_peer_in_a_hierarchy", field=PARENT, filter_name="name__value", filter_value="john"
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INDEX_START_TEST_CASES])
def test_filter_with_index_start(test_case: IndexStartTestCase) -> None:
    index_start = build_index_start(
        field=test_case.field,
        filter_name=test_case.filter_name,
        filter_value=test_case.filter_value,
        partial_match=False,
        position=1,
        peer_schema=PERSON,
    )

    assert type(index_start) is test_case.expected


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in NO_INDEX_START_TEST_CASES])
def test_filter_without_index_start(test_case: NoIndexStartTestCase) -> None:
    index_start = build_index_start(
        field=test_case.field,
        filter_name=test_case.filter_name,
        filter_value=test_case.filter_value,
        partial_match=test_case.partial_match,
        position=1,
        peer_schema=PERSON,
    )

    assert index_start is None
