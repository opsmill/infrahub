from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.node.page import get_proven_total


@dataclass(frozen=True)
class ProvenTotalCase:
    name: str
    offset: int | None
    limit: int | None
    row_count: int
    expected: int | None
    max_total: int | None = None


PROVEN_TOTAL_CASES = [
    ProvenTotalCase(name="no_limit", offset=None, limit=None, row_count=7, expected=7),
    ProvenTotalCase(name="no_limit_and_no_match", offset=None, limit=None, row_count=0, expected=0),
    ProvenTotalCase(name="no_limit_after_skipped_nodes", offset=3, limit=None, row_count=4, expected=7),
    ProvenTotalCase(name="zero_limit_is_no_limit", offset=0, limit=0, row_count=7, expected=7),
    ProvenTotalCase(name="first_page_not_full", offset=0, limit=10, row_count=7, expected=7),
    ProvenTotalCase(name="first_page_empty", offset=0, limit=10, row_count=0, expected=0),
    ProvenTotalCase(name="last_page_not_full", offset=20, limit=10, row_count=7, expected=27),
    ProvenTotalCase(name="not_when_the_first_page_is_full", offset=0, limit=10, row_count=10, expected=None),
    ProvenTotalCase(name="not_when_a_later_page_is_full", offset=20, limit=10, row_count=10, expected=None),
    ProvenTotalCase(name="not_when_a_page_past_the_end_is_empty", offset=20, limit=10, row_count=0, expected=None),
    ProvenTotalCase(name="not_when_no_limit_starts_past_the_end", offset=20, limit=None, row_count=0, expected=None),
    ProvenTotalCase(name="full_page_with_every_possible_node", offset=0, limit=3, row_count=3, max_total=3, expected=3),
    ProvenTotalCase(
        name="full_page_reaches_the_largest_total", offset=3, limit=3, row_count=3, max_total=6, expected=6
    ),
    ProvenTotalCase(
        name="not_when_a_full_page_can_be_followed", offset=0, limit=3, row_count=3, max_total=4, expected=None
    ),
    ProvenTotalCase(
        name="not_when_an_empty_page_starts_at_the_largest_total",
        offset=4,
        limit=3,
        row_count=0,
        max_total=4,
        expected=None,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in PROVEN_TOTAL_CASES])
def test_a_page_proves_the_total_only_when_no_node_can_follow_it(case: ProvenTotalCase) -> None:
    total = get_proven_total(offset=case.offset, limit=case.limit, row_count=case.row_count, max_total=case.max_total)

    assert total == case.expected
