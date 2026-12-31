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


def test_reports_a_list_however_the_clause_is_laid_out() -> None:
    before = "WITH n, collect(a) AS attrs\n"
    for clause in (
        "WITH DISTINCT\n    n,\n    attrs",
        "WITH DISTINCT n\n    , attrs",
        "WITH DISTINCT n, // the node\n    attrs",
        "WITH DISTINCT n, coalesce(attrs, []) AS attrs",
        "WITH DISTINCT n, CASE\n    WHEN n.kind = 'x' THEN attrs\n    ELSE []\nEND AS kept",
        "WITH DISTINCT *",
    ):
        assert reported(f"{before}{clause}\nRETURN n") == [("attrs",)], clause


def test_reports_a_list_from_a_collect_subquery() -> None:
    subquery = "COLLECT { MATCH (n)--(a) WHERE a.x = 1 RETURN a } AS attrs"
    assert reported(f"WITH n, {subquery}\nWITH DISTINCT n, attrs") == [("attrs",)]
    assert reported(f"WITH DISTINCT n, {subquery}\nRETURN n") == [("COLLECT { }",)]


def test_ignores_a_list_after_the_end_of_the_clause() -> None:
    before = "WITH n, collect(a) AS attrs\n"
    for clause in (
        "WITH DISTINCT n\nMATCH (n)--(b) WHERE b IN attrs",
        "WITH DISTINCT n WHERE n IN attrs",
        "CALL (n) { RETURN DISTINCT n.x AS x }\nUNWIND attrs AS attr",
        'WITH DISTINCT n"""\nquery = build(attrs)',
        'WITH DISTINCT n", attrs)',
    ):
        assert reported(f"{before}{clause}") == [], clause


def test_ignores_a_list_that_only_a_condition_reads() -> None:
    before = "WITH n, collect(a) AS attrs\n"
    assert reported(f"{before}WITH DISTINCT n, CASE WHEN n IN attrs THEN 1 ELSE 0 END AS found") == []


def test_ignores_all_variables_when_none_is_a_list() -> None:
    assert reported("WITH n\nWITH DISTINCT *") == []


def test_reports_a_placeholder() -> None:
    assert reported("WITH DISTINCT pool, attr%(branch_variables)s") == [("%(branch_variables)s",)]
    assert reported("WITH DISTINCT {field_vertices}") == [("{field_vertices}",)]


def test_ignores_a_placeholder_for_the_next_part_of_the_query() -> None:
    assert reported("WITH DISTINCT n, peer\n    %(peer_match)s\nRETURN n") == []
    assert reported("WITH DISTINCT\n    %(columns)s\nRETURN n") == [("%(columns)s",)]
    assert reported("WITH DISTINCT n,\n    {columns}\nRETURN n") == [("{columns}",)]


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
