"""Pin the layout of the Neo4j query log that `profile_slow_query.py` reads.

Run with `python test_profile_slow_query.py` or with pytest. It needs no container.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import profile_slow_query as log

SESSION = "bolt-session\tbolt\tneo4j-python/6.4.1\t\tclient/172.19.0.8:39270\tserver/172.19.0.2:7687>\tneo4j - neo4j - "
STARTED = (
    "2026-12-21 04:41:48.002+0000 INFO  Query started: id:30457 - transaction id:25548 - 0 ms: "
    f"(planning: 0, waiting: 0) - 0 B - 0 page hits, 0 page faults - {SESSION}MATCH (n) RETURN n"
)


def entry(
    level: str = "INFO ",
    bolt_id: int = 7187,
    metadata: str = "{name: 'node_get_list', infrahub_id: 'ABCDEF01'}",
    error: str = "",
    parameters: str = "{names: ['a', 'b']}",
) -> str:
    return (
        f"2026-12-21 04:41:48.002+0000 {level} id:{bolt_id} - transaction id:25548 - 42 ms: "
        f"(planning: 3, waiting: 0) - 2490368 B - 109 page hits, 0 page faults - {SESSION}"
        f"MATCH (n)\nWHERE n.name IN $names\nRETURN n - {parameters} - runtime=pipelined - {metadata}{error}"
    )


def test_reads_the_cost_and_the_text_of_a_finished_query() -> None:
    parsed = log.parse_entry(entry())
    assert parsed is not None
    assert (parsed.ms, parsed.planning_ms, parsed.memory, parsed.page_hits) == (42, 3, 2_490_368, 109)
    assert parsed.query == "MATCH (n)\nWHERE n.name IN $names\nRETURN n"
    assert (parsed.time, parsed.database) == ("2026-12-21 04:41:48.002", "neo4j")
    assert (parsed.runtime, parsed.name, parsed.span, parsed.error) == ("pipelined", "node_get_list", "abcdef01", None)


def test_keeps_a_failed_query_apart_from_the_query_before_it() -> None:
    message = " - The allocation of an extra 2.0 MiB would use more than the limit 20.0 MiB."
    failed = entry(level="ERROR", bolt_id=12, metadata="{name: 'pool_list', infrahub_id: '0'}", error=message)
    entries, unknown = log.parse_log(f"{entry()}\n{failed}\n")
    assert unknown == 0
    assert [(item.name, item.bolt_id, item.error is None) for item in entries] == [
        ("node_get_list", 7187, True),
        ("pool_list", 12, False),
    ]
    assert log.cost_by_name(entries)["pool_list"].failed == 1


def test_shows_a_failure_of_a_query_that_only_one_run_has() -> None:
    failed = entry(level="ERROR", metadata="{name: 'pool_list', infrahub_id: '0'}", error=" - out of memory")
    finished = entry(metadata="{name: 'branch_list', infrahub_id: '0'}")
    small, _ = log.parse_log(entry())
    failed_again = failed.replace("id:7187", "id:7188", 1)
    large, _ = log.parse_log(f"{entry()}\n{finished}\n{failed}\n{failed_again}")
    assert log.only_in(log.cost_by_name(large), log.cost_by_name(small)) == ["pool_list (2 of 2 FAILED)", "branch_list"]
    assert log.only_in(log.cost_by_name(small), log.cost_by_name(large)) == []


def test_counts_a_failure_that_neo4j_logs_twice_once() -> None:
    failed = entry(level="ERROR", error=" - The transaction has been terminated.")
    entries, _ = log.parse_log(f"{failed}\n{failed.replace('48.002+0000', '48.003+0000').replace(' 42 ms', ' 43 ms')}")
    assert len(entries) == 1


def test_leaves_out_the_queries_that_the_script_profiled() -> None:
    profiled = entry(metadata=f"{{{log.MARK}: 'ab12'}}")
    entries, unknown = log.parse_log(f"{entry()}\n{profiled}")
    assert (len(entries), unknown) == (1, 0)


def test_lists_the_queries_that_did_not_end() -> None:
    def started(bolt_id: int, second: int) -> str:
        return STARTED.replace("id:30457", f"id:{bolt_id}").replace("04:41:48", f"04:41:{second}")

    ended = entry(bolt_id=1)
    newer_file = f"{started(bolt_id=3, second=59)}\n"
    older_file = f"{started(bolt_id=1, second=40)}\n{started(bolt_id=2, second=41)}\n{ended}\n"
    assert log.unfinished(newer_file + older_file) == [
        "2026-12-21 04:41:41.002  MATCH (n) RETURN n",
        "2026-12-21 04:41:59.002  MATCH (n) RETURN n",
    ]


def test_keeps_an_unfinished_query_when_its_id_is_used_again() -> None:
    after_restart = STARTED.replace("04:41:48", "05:00:00")
    ended = entry(bolt_id=30457).replace("04:41:48", "05:00:01")
    assert log.unfinished(f"{STARTED}\n{after_restart}\n{ended}") == ["2026-12-21 04:41:48.002  MATCH (n) RETURN n"]


def test_ranks_the_growth_by_what_the_large_run_needs_more() -> None:
    def cost(memory: int, failed: int = 0) -> log.NameCost:
        return log.NameCost(runs=1, failed=failed, ms=1, memory=memory, page_hits=1, total_ms=1)

    small = {"large list": cost(500_000_000), "small list": cost(1), "failed": cost(1), "only small": cost(1)}
    large = {"large list": cost(4_000_000_000), "small list": cost(20_000), "failed": cost(1, failed=1)}
    assert log.by_growth(small, large, sort="memory") == ["failed", "large list", "small list"]


def test_keeps_a_query_without_a_name() -> None:
    entries, unknown = log.parse_log(entry(metadata="{}"))
    assert unknown == 0
    assert entries[0].label.startswith("unnamed ")
    assert entries[0].label.endswith(": MATCH (n) WHERE n.name IN $names RETURN n")


def test_reads_undefined_as_no_name() -> None:
    entries, _ = log.parse_log(entry(metadata="{name: 'undefined', infrahub_id: '0'}"))
    assert entries[0].name is None


def test_reads_an_entry_without_parameters() -> None:
    entries, unknown = log.parse_log(entry().replace(" - {names: ['a', 'b']}", ""))
    assert unknown == 0
    assert entries[0].query == "MATCH (n)\nWHERE n.name IN $names\nRETURN n"


def test_keeps_unnamed_queries_with_the_same_start_apart() -> None:
    start = "MATCH (pool:Node {uuid: $uuid})-[r:IS_RELATED]-(rel:Relationship)-[s:IS_RELATED]-(n)"
    read, write = (
        entry(metadata="{}").replace("MATCH (n)\nWHERE n.name IN $names\nRETURN n", f"{start} {end}")
        for end in ("RETURN n", "DETACH DELETE n")
    )
    entries, _ = log.parse_log(f"{read}\n{write}")
    assert len(log.cost_by_name(entries)) == len(entries)


def test_writes_the_parameters_as_cypher() -> None:
    logged = (
        "{a: <null>, b: 'it's', c: '{{ a__value }} - {{ b__value }}', d: [1, 2.5, <null>, 'x, 'y''], "
        "e: {m: {z: []}, k: 'v'}, f: true, g: 'line\\nbreak', h: 'ends with '', i: '', j: 'C:\\\\new\\\\'}"
    )
    parsed = log.parse_entry(entry(parameters=logged))
    assert parsed is not None
    assert log.split_parameters(parsed.text) == (
        "MATCH (n)\nWHERE n.name IN $names\nRETURN n",
        "{`a`: null, `b`: 'it\\'s', `c`: '{{ a__value }} - {{ b__value }}', `d`: [1, 2.5, null, 'x, \\'y\\''], "
        "`e`: {`m`: {`z`: []}, `k`: 'v'}, `f`: true, `g`: 'line\\nbreak', `h`: 'ends with \\'', `i`: '', `j`: 'C:\\\\new\\\\'}",
    )


def test_tells_when_an_apostrophe_can_hide_the_end_of_a_value() -> None:
    def is_uncertain(parameters: str) -> bool:
        return log.has_apostrophe(log.split_parameters(f"RETURN $a - {parameters}")[1])

    assert is_uncertain("{a: ['choose 'x', 'y'']}")
    assert is_uncertain("{a: 'Rack 'A', b: 'B''}")
    assert not is_uncertain("{a: ['b', 'c'], d: 'e'}")
    assert not is_uncertain(r"{a: 'C:\\\\', b: 'x'}")


def test_refuses_parameters_that_cannot_be_read() -> None:
    parsed = log.parse_entry(entry(parameters="{names: 'a'} b"))
    assert parsed is not None
    try:
        log.split_parameters(parsed.text)
    except ValueError:
        return
    raise AssertionError("a value that is not closed must be refused")


def test_reads_an_entry_without_an_id() -> None:
    entries, unknown = log.parse_log(entry().replace("id:7187 - ", ""))
    assert unknown == 0
    assert entries[0].bolt_id is None


def test_reads_the_name_in_any_position() -> None:
    parsed = log.parse_entry(entry(metadata="{infrahub_id: '0', name: 'node_get_list'}"))
    assert parsed is not None
    assert (parsed.name, parsed.span) == ("node_get_list", None)


def test_leaves_out_the_line_that_announces_a_query() -> None:
    entries, unknown = log.parse_log(f"{STARTED}\n{entry()}")
    assert (len(entries), unknown) == (1, 0)


def test_reads_an_empty_log() -> None:
    assert log.parse_log("") == ([], 0)


def test_counts_an_entry_with_an_unknown_layout() -> None:
    entries, unknown = log.parse_log("2026-12-21 04:41:48.002+0000 INFO  id:9 - MATCH (n) RETURN n")
    assert (entries, unknown) == ([], 1)


def test_finds_a_span_id_that_holds_digits_only() -> None:
    entries, _ = log.parse_log(entry(metadata="{name: 'node_get_list', infrahub_id: '1234'}"))
    assert log.find_entries(entries, "1234") == entries
    assert log.find_entries(entries, "7187") == entries
    assert log.find_entries(entries, "99") == []


def test_finds_a_span_id_with_a_leading_zero() -> None:
    entries, _ = log.parse_log(entry(metadata="{name: 'node_get_list', infrahub_id: 'ab12'}"))
    assert log.find_entries(entries, "00AB12") == entries


def test_selects_one_of_two_queries_with_the_same_id_by_time() -> None:
    entries, _ = log.parse_log(f"{entry()}\n{entry().replace('04:41:48', '05:00:00')}")
    assert log.find_entries(entries, "7187") == entries
    assert log.find_entries(entries, "7187", time="2026-12-21 05:") == [entries[1]]
    assert log.find_entries(entries, None, time="2026-12-21 05:") == [entries[1]]


def test_removes_only_a_runtime_option() -> None:
    assert log.without_runtime_option("CYPHER runtime = parallel\nMATCH (n) RETURN n") == "MATCH (n) RETURN n"
    assert log.without_runtime_option("CYPHER runtime = slotted MATCH (n) RETURN n") == "MATCH (n) RETURN n"
    assert log.without_runtime_option("MATCH (n)\nRETURN n") == "MATCH (n)\nRETURN n"


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
