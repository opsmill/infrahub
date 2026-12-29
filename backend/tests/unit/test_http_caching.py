from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.http_caching import matches_entity_tag


@dataclass
class EntityTagTestCase:
    name: str
    if_none_match: str | None
    expected: bool


ENTITY_TAG_TEST_CASES: list[EntityTagTestCase] = [
    EntityTagTestCase(name="no_header", if_none_match=None, expected=False),
    EntityTagTestCase(name="empty_header", if_none_match="", expected=False),
    EntityTagTestCase(name="wildcard", if_none_match=" * ", expected=True),
    EntityTagTestCase(name="quoted_asterisk_is_a_tag", if_none_match='"*"', expected=False),
    EntityTagTestCase(name="wildcard_must_stand_alone", if_none_match='"old", *', expected=False),
    EntityTagTestCase(name="same_tag", if_none_match='W/"abc"', expected=True),
    EntityTagTestCase(name="same_tag_in_strong_form", if_none_match='"abc"', expected=True),
    EntityTagTestCase(name="one_of_several_tags", if_none_match='W/"old", W/"abc"', expected=True),
    EntityTagTestCase(name="other_tag", if_none_match='W/"old"', expected=False),
    EntityTagTestCase(name="tag_that_starts_the_same", if_none_match='W/"abcd"', expected=False),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in ENTITY_TAG_TEST_CASES])
def test_matches_entity_tag(test_case: EntityTagTestCase) -> None:
    assert matches_entity_tag(if_none_match=test_case.if_none_match, entity_tag='W/"abc"') is test_case.expected
