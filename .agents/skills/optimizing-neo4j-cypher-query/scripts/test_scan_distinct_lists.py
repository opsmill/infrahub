"""Check which `DISTINCT` clauses the scan reports.

Run with `python test_scan_distinct_lists.py` or with pytest.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from scan_distinct_lists import scan


def reported(query: str) -> list[tuple[str, ...]]:
    return [candidate.lists for candidate in scan(f"MATCH (n)\n{query}")]


def test_reports_a_collected_list_in_a_distinct_row() -> None:
    assert reported("WITH n, collect(n.uuid) AS uuids\nWITH DISTINCT n, uuids") == [("uuids",)]


def test_reports_a_list_from_a_shared_fragment() -> None:
    assert reported("WITH DISTINCT field, branch_windows") == [("branch_windows",)]


def test_reports_a_list_built_from_a_collected_list() -> None:
    assert reported("WITH collect(b) AS first\nWITH first + $extra AS every\nRETURN DISTINCT every") == []
    assert reported("WITH collect(b) AS first\nWITH first + other AS every\nRETURN DISTINCT every") == [("every",)]


def test_reports_a_wrapped_list_and_a_clause_over_several_lines() -> None:
    query = "WITH n, COALESCE(collect(a), []) AS attrs\nWITH DISTINCT n,\n    n.kind AS kind,\n    attrs"
    assert reported(query) == [("attrs",)]


def test_reports_a_placeholder() -> None:
    assert reported("WITH DISTINCT pool, attr%(branch_variables)s") == [("%(branch_variables)s",)]
    assert reported("WITH DISTINCT {field_vertices}") == [("{field_vertices}",)]


def test_ignores_a_placeholder_for_the_name_of_a_function() -> None:
    assert reported("WITH DISTINCT n, %(id_func)s(n) AS node_id") == []


def test_ignores_a_list_that_the_same_clause_collects() -> None:
    assert reported("WITH DISTINCT n, collect(DISTINCT a.name) AS names") == []


def test_ignores_the_size_or_one_item_of_a_list() -> None:
    assert reported("WITH collect(n) AS nodes\nWITH DISTINCT size(nodes) AS total") == []
    assert reported("WITH collect(n) AS nodes\nWITH DISTINCT nodes[0] AS first") == []


def test_ignores_a_clause_without_distinct() -> None:
    assert reported("WITH collect(n) AS nodes\nWITH nodes, 1 AS one") == []


def test_ignores_python_text_without_a_query() -> None:
    assert scan("WITH DISTINCT field, branch_windows") == []


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
