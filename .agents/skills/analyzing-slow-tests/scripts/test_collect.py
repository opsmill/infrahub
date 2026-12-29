# ruff: noqa: INP001, PLR2004, S101
"""Tests for collect.py. CI does not run them.

Run them after a change to the script:
  uv run pytest -n 0 .agents/skills/analyzing-slow-tests/scripts
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import collect
from codecov_results import CodecovError, junit_name

XDIST_LOG = """\
2026-12-22T17:20:00.0000000Z \x1b[1m===== test session starts =====\x1b[0m
2026-12-22T17:20:01.0000000Z created: 2/2 workers\x1b[0m\x1b[1m
2026-12-22T17:20:30.0000000Z [gw0]\x1b[36m [  0%] \x1b[0m\x1b[32mPASSED\x1b[0m tests/integration/a.py::TestA::test_1\x20
2026-12-22T17:20:40.0000000Z [gw1]\x1b[36m [  0%] \x1b[0m\x1b[32mPASSED\x1b[0m tests/integration/b.py::test_1[main - x]\x20
2026-12-22T17:20:32.0000000Z [gw0]\x1b[36m [  1%] \x1b[0m\x1b[32mPASSED\x1b[0m tests/integration/a.py::TestA::test_2\x20
2026-12-22T17:20:52.0000000Z [gw0]\x1b[36m [  1%] \x1b[0m\x1b[33mSKIPPED\x1b[0m tests/integration/a.py::TestB::test_1\x20
2026-12-22T17:20:56.0000000Z [gw0]\x1b[36m [  1%] \x1b[0m\x1b[32mPASSED\x1b[0m tests/integration/a.py::TestB::test_2\x20
2026-12-22T17:20:46.0000000Z [gw1]\x1b[36m [  1%] \x1b[0m\x1b[32mPASSED\x1b[0m tests/integration/b.py::test_2\x20
"""

SINGLE_PROCESS_LOG = """\
2026-12-22T17:21:00.0000000Z ===== test session starts =====
2026-12-22T17:22:00.0000000Z tests/stack/c.py::TestC::test_1 PASSED [  1%]
2026-12-22T17:22:08.0000000Z tests/stack/c.py::TestC::test_2 PASSED [  3%]
"""


INTEGRATION = "integration-tests (other)"
TEST_JOBS = re.compile(r"^(integration|stack)-tests")


def job(name: str, results: dict[str, float], run: int = 1, first_tests: tuple[str, ...] = ()) -> collect.JobTimes:
    return collect.JobTimes(
        job=name,
        run=run,
        workers=2,
        start_seconds=0.0,
        first_tests=frozenset(first_tests),
        results=[
            collect.TestTime(test=test, machine_seconds=seconds, first_in_scope=False)
            for test, seconds in results.items()
        ],
    )


def report_of(
    current: list[collect.JobTimes],
    previous: list[collect.JobTimes],
    newest_run: dict[str, int] | None = None,
    previous_newest_run: dict[str, int] | None = None,
    codecov: collect.CodecovTimes = collect.NO_CODECOV_TIMES,
) -> collect.Report:
    return collect.build_report(
        current=collect.Period(jobs=current, newest_run=newest_run or {}),
        previous=collect.Period(jobs=previous, newest_run=previous_newest_run or {}),
        top=10,
        codecov=codecov,
    )


def codecov_seconds(tests: dict[str, float]) -> dict[tuple[str, str], float]:
    return {junit_name(test): seconds for test, seconds in tests.items()}


def test_parallel_log_divides_each_gap_by_the_number_of_workers() -> None:
    parsed = collect.parse_log("integration-tests (other)", 1, XDIST_LOG)

    assert parsed.workers == 2
    assert {r.test.split("integration/")[1]: r.machine_seconds for r in parsed.results} == {
        "a.py::TestA::test_2": 1.0,
        "a.py::TestB::test_1": 10.0,
        "a.py::TestB::test_2": 2.0,
        "b.py::test_2": 3.0,
    }


def test_first_result_of_each_worker_counts_as_start_time() -> None:
    parsed = collect.parse_log("integration-tests (other)", 1, XDIST_LOG)

    assert parsed.start_seconds == pytest.approx((30 + 40) / 2)


def test_first_test_of_a_class_is_marked() -> None:
    parsed = collect.parse_log("integration-tests (other)", 1, XDIST_LOG)

    assert [r.test.split("integration/")[1] for r in parsed.results if r.first_in_scope] == ["a.py::TestB::test_1"]


def test_single_process_log_uses_one_worker() -> None:
    parsed = collect.parse_log("stack-tests (a)", 1, SINGLE_PROCESS_LOG)

    assert parsed.workers == 1
    assert [(r.test.rsplit("::", 1)[1], r.machine_seconds) for r in parsed.results] == [("test_2", 8.0)]


@pytest.mark.parametrize(
    "result",
    [
        pytest.param("a.py::test_2 PASSED", id="no progress column"),
        pytest.param("a.py::test_2 PASSED [  3%]", id="percentage"),
        pytest.param("a.py::test_2 PASSED [ 2/90]", id="count"),
        pytest.param("a.py::test_2 SKIPPED (needs a license) [  3%]", id="skip reason"),
        pytest.param("[gw0] PASSED a.py::test_2", id="parallel without progress column"),
        pytest.param("[gw0] [ 2/90] PASSED a.py::test_2", id="parallel with count"),
        pytest.param("[gw0] [  3%] PASSED a.py::test_2 /lib/warnings.py:67: Warning: x", id="parallel with a warning"),
    ],
)
def test_result_lines_of_other_pytest_settings_are_read(result: str) -> None:
    first = result.replace("test_2", "test_1")
    log = (
        "2026-12-22T17:21:00.0000000Z ===== test session starts =====\n"
        f"2026-12-22T17:22:00.0000000Z {first}\n"
        f"2026-12-22T17:22:08.0000000Z {result}\n"
    )

    parsed = collect.parse_log(INTEGRATION, 1, log)

    assert [(r.test, r.machine_seconds) for r in parsed.results] == [("a.py::test_2", 8.0)]


def test_result_after_the_output_of_a_test_is_read() -> None:
    log = (
        f"{SINGLE_PROCESS_LOG}"
        "2026-12-22T17:22:09.0000000Z tests/stack/c.py::TestC::test_3[a b] starting the server\n"
        "2026-12-22T17:22:10.0000000Z server is ready\n"
        "2026-12-22T17:22:20.0000000Z PASSED [  5%]\n"
    )

    parsed = collect.parse_log(INTEGRATION, 1, log)

    assert [(r.test.rsplit("::", 1)[1], r.machine_seconds) for r in parsed.results] == [
        ("test_2", 8.0),
        ("test_3[a b]", 12.0),
    ]


@pytest.mark.parametrize("line", ["FAILED a.py::test_1 - ValueError", "worker::pool ERROR", "a.py::test_1 "])
def test_lines_that_are_not_a_result_are_ignored(line: str) -> None:
    log = f"{SINGLE_PROCESS_LOG}2026-12-22T17:30:00.0000000Z {line}\n"

    assert collect.parse_log(INTEGRATION, 1, log) == collect.parse_log(INTEGRATION, 1, SINGLE_PROCESS_LOG)


def test_log_without_a_test_session_is_refused() -> None:
    with pytest.raises(ValueError, match="no test results"):
        collect.parse_log("integration-tests (other)", 7, "2026-12-22T17:21:00.0000000Z nothing here")


def test_file_time_is_the_median_of_the_runs() -> None:
    current = [job("integration-tests (other)", {"a.py::test_1": s}, run=i) for i, s in enumerate((10, 90, 12))]

    report = report_of(current=current, previous=[])

    assert report["slowest_files"] == [
        {
            "file": "a.py",
            "job": "integration-tests (other)",
            "workers": 2,
            "machine_seconds": 12,
            "previous_machine_seconds": None,
            "codecov_machine_seconds": None,
            "first_test_seconds": None,
            "tests": 1,
            "slowest_tests": [{"test": "test_1", "machine_seconds": 12}],
        }
    ]


def test_first_test_time_is_unknown_when_it_counts_as_start_time() -> None:
    parsed = collect.parse_log("integration-tests (other)", 1, XDIST_LOG)

    report = report_of(current=[parsed], previous=[])

    assert {f["file"].rsplit("/", 1)[1]: f["first_test_seconds"] for f in report["slowest_files"]} == {
        "a.py": 10.0,
        "b.py": None,
    }


def test_slower_file_needs_every_run_above_the_slowest_earlier_run() -> None:
    name = "integration-tests (other)"
    previous = [
        job(name, {"steady.py::test_1": 40, "slower.py::test_1": 40}, run=1),
        job(name, {"steady.py::test_1": 70, "slower.py::test_1": 45}, run=2),
    ]
    current = [
        job(name, {"steady.py::test_1": 80, "slower.py::test_1": 80}, run=3),
        job(name, {"steady.py::test_1": 60, "slower.py::test_1": 75}, run=4),
    ]

    report = report_of(current=current, previous=previous)

    assert report["slower_files"] is not None
    assert [f["file"] for f in report["slower_files"]] == ["slower.py"]


def test_slower_file_compares_only_the_tests_that_ran_before() -> None:
    name = "integration-tests (other)"
    previous = [job(name, {"a.py::test_1": 10, "a.py::test_removed": 50, "b.py::test_1": 10}, run=i) for i in (1, 2)]
    current = [job(name, {"a.py::test_1": 30, "b.py::test_1": 10, "b.py::test_added": 90}, run=i) for i in (3, 4)]

    report = report_of(current=current, previous=previous)

    assert report["slower_files"] == [
        {
            "file": "a.py",
            "job": name,
            "machine_seconds": 30,
            "previous_machine_seconds": 10,
            "codecov_machine_seconds": None,
            "previous_codecov_machine_seconds": None,
            "became_slower_in": None,
            "slower_tests": [{"test": "test_1", "machine_seconds": 30, "previous_machine_seconds": 10}],
        }
    ]


def test_new_tests_are_grouped_by_file() -> None:
    name = "integration-tests (other)"
    previous = [job(name, {"a.py::test_1": 5})]
    current = [job(name, {"a.py::test_1": 5, "a.py::test_2": 7, "b.py::test_1[x]": 3, "b.py::test_1[y]": 9})]

    report = report_of(current=current, previous=previous)

    assert report["new_tests"] is not None
    assert [(f["file"], f["tests"], f["machine_seconds"]) for f in report["new_tests"]] == [
        ("b.py", 2, 12),
        ("a.py", 1, 7),
    ]


def test_time_of_new_tests_is_the_median_of_the_runs() -> None:
    name = "integration-tests (other)"
    previous = [job(name, {"a.py::test_1": 5})]
    current = [
        job(name, {"b.py::test_1": 60, "b.py::test_2": 120}, run=2),
        job(name, {"b.py::test_1": 120, "b.py::test_2": 60}, run=3),
        job(name, {"b.py::test_1": 120, "b.py::test_2": 60}, run=4),
    ]

    report = report_of(current=current, previous=previous)

    assert report["new_tests"] == [
        {"file": "b.py", "tests": 2, "machine_seconds": 180, "codecov_machine_seconds": None}
    ]
    assert report["suites"]["integration-tests"]["new_test_minutes"] == pytest.approx(3)


def test_file_is_not_slower_when_there_is_only_one_run_to_compare() -> None:
    report = report_of(
        current=[job(INTEGRATION, {"a.py::test_1": 110}, run=i) for i in (3, 4)],
        previous=[job(INTEGRATION, {"a.py::test_1": 80}, run=1)],
    )

    assert report["slower_files"] == []


def test_a_test_without_a_time_in_one_run_does_not_make_its_file_slower() -> None:
    previous = [
        job(INTEGRATION, {"a.py::test_2": 5}, run=1, first_tests=("a.py::test_1",)),
        job(INTEGRATION, {"a.py::test_2": 5}, run=2, first_tests=("a.py::test_1",)),
    ]
    current = [job(INTEGRATION, {"a.py::test_1": 40, "a.py::test_2": 5}, run=i) for i in (3, 4)]

    report = report_of(current=current, previous=previous)

    assert report["slower_files"] == []
    assert report["new_tests"] == []


def test_runs_that_timed_different_tests_do_not_make_a_file_slower() -> None:
    previous = [
        job(INTEGRATION, {"a.py::test_2": 5}, run=1, first_tests=("a.py::test_1",)),
        job(INTEGRATION, {"a.py::test_1": 40}, run=2, first_tests=("a.py::test_2",)),
    ]
    current = [job(INTEGRATION, {"a.py::test_1": 40, "a.py::test_2": 5}, run=i) for i in (3, 4)]

    assert report_of(current=current, previous=previous)["slower_files"] == []


def test_tests_that_the_newest_run_no_longer_has_are_left_out() -> None:
    current = [
        job(INTEGRATION, {"deleted.py::test_1": 600, "a.py::test_1": 60}, run=1),
        job(INTEGRATION, {"a.py::test_1": 60}, run=2),
    ]

    report = report_of(current=current, previous=[])

    assert [f["file"] for f in report["slowest_files"]] == ["a.py"]
    assert report["suites"]["integration-tests"]["machine_minutes"] == pytest.approx(1)


def test_tests_that_only_the_newest_run_has_count_in_the_suite_total() -> None:
    previous = [job(INTEGRATION, {"a.py::test_1": 60}, run=1)]
    current = [
        job(INTEGRATION, {"a.py::test_1": 60}, run=2),
        job(INTEGRATION, {"a.py::test_1": 60}, run=3),
        job(INTEGRATION, {"a.py::test_1": 60, "b.py::test_1": 600}, run=4),
    ]

    report = report_of(current=current, previous=previous)

    assert report["suites"]["integration-tests"] == {
        "machine_minutes": 11,
        "previous_machine_minutes": 1,
        "new_test_minutes": 10,
        "removed_test_minutes": 0,
    }


def test_splitting_a_job_does_not_change_the_suite_total() -> None:
    whole = {"a.py::test_1": 600.0, "b.py::test_1": 600.0}
    current = [
        job(INTEGRATION, whole, run=2),
        job(INTEGRATION, whole, run=3),
        job(INTEGRATION, {"a.py::test_1": 600}, run=4),
        job("integration-tests (split)", {"b.py::test_1": 600}, run=4),
    ]

    report = report_of(current=current, previous=[job(INTEGRATION, whole, run=1)])

    assert report["suites"]["integration-tests"] == {
        "machine_minutes": 20,
        "previous_machine_minutes": 20,
        "new_test_minutes": 0,
        "removed_test_minutes": 0,
    }


def test_suite_with_a_job_that_never_passed_is_not_compared() -> None:
    api = "api-tests (a)"
    search = "integration-tests (search)"
    previous = [job(INTEGRATION, {"a.py::test_1": 60}, run=1), job(api, {"c.py::test_1": 60}, run=1)]
    current = [
        job(INTEGRATION, {"a.py::test_1": 60}, run=2),
        job(search, {"b.py::test_1": 60}, run=2),
        job(api, {"c.py::test_1": 60, "c.py::test_2": 60}, run=2),
    ]

    report = report_of(current=current, previous=previous, previous_newest_run={INTEGRATION: 1, search: 1, api: 1})

    assert f"{search} passed in no run before the window, so its suite is not compared" in report["warnings"]
    assert report["suites"] == {
        "integration-tests": {
            "machine_minutes": 2,
            "previous_machine_minutes": None,
            "new_test_minutes": None,
            "removed_test_minutes": None,
        },
        "api-tests": {
            "machine_minutes": 2,
            "previous_machine_minutes": 1,
            "new_test_minutes": 1,
            "removed_test_minutes": 0,
        },
    }
    assert report["new_tests"] == [{"file": "c.py", "tests": 1, "machine_seconds": 60, "codecov_machine_seconds": None}]


def test_job_that_starts_pytest_more_than_once_is_named() -> None:
    second_session = SINGLE_PROCESS_LOG.replace("17:2", "17:4").replace("c.py", "d.py")

    parsed = [collect.parse_log("stack-tests", run, SINGLE_PROCESS_LOG + second_session) for run in (1, 2)]

    assert report_of(current=parsed, previous=[])["warnings"] == [
        "stack-tests starts pytest more than once, and the time around each start counts for one test"
    ]


def test_jobs_of_one_run_that_repeat_the_same_tests_are_named() -> None:
    repeated = {"a.py::test_1": 60.0, "a.py::test_2": 60.0}
    current = [
        job("unit-tests (3.13)", repeated, run=2),
        job("unit-tests (3.14)", repeated, run=2),
        job(INTEGRATION, {"b.py::test_1": 60}, run=2),
    ]

    report = report_of(current=current, previous=[])

    assert report["warnings"] == [
        "unit-tests (3.13), unit-tests (3.14) run the same 2 tests, and each time counts for one of these jobs only"
    ]


def test_a_test_that_moved_to_another_job_is_not_a_repeated_test() -> None:
    current = [
        job("unit-tests (a)", {"a.py::test_1": 60}, run=1),
        job("unit-tests (b)", {"a.py::test_1": 60}, run=2),
    ]

    assert report_of(current=current, previous=[])["warnings"] == []


def test_job_that_failed_in_the_newest_run_is_named() -> None:
    current = [job(INTEGRATION, {"a.py::test_1": 60}, run=2)]

    report = report_of(current=current, previous=[], newest_run={INTEGRATION: 3})

    assert report["warnings"] == [
        f"{INTEGRATION} did not pass in run 3 in the window, so tests added since run 2 can be missing"
    ]


def test_file_with_too_few_runs_to_compare_is_named() -> None:
    report = report_of(
        current=[job(INTEGRATION, {"a.py::test_1": 600}, run=3)],
        previous=[job(INTEGRATION, {"a.py::test_1": 10}, run=i) for i in (1, 2)],
    )

    assert report["slower_files"] == []
    assert report["warnings"] == ["slower_files leaves out a.py: too few runs to compare"]


def test_file_without_a_test_that_every_run_timed_is_named() -> None:
    previous = [
        job(INTEGRATION, {"b.py::test_1": 5}, run=1, first_tests=("a.py::test_1",)),
        job(INTEGRATION, {"a.py::test_1": 30, "b.py::test_1": 5}, run=2),
    ]
    current = [job(INTEGRATION, {"a.py::test_1": 300, "b.py::test_1": 5}, run=i) for i in (3, 4)]

    report = report_of(current=current, previous=previous)

    assert report["warnings"] == ["slower_files leaves out a.py: too few runs to compare"]


def test_file_whose_classes_run_in_different_jobs_can_be_slower() -> None:
    def run_jobs(run: int, seconds: float) -> list[collect.JobTimes]:
        return [
            job("tests (1)", {"a.py::TestA::test_1": seconds}, run=run),
            job("tests (2)", {"a.py::TestB::test_1": seconds}, run=run),
        ]

    report = report_of(
        current=[*run_jobs(3, 50), *run_jobs(4, 50)],
        previous=[*run_jobs(1, 10), *run_jobs(2, 10)],
    )

    assert report["warnings"] == []
    assert report["slower_files"] is not None
    assert [(f["file"], f["machine_seconds"], f["previous_machine_seconds"]) for f in report["slower_files"]] == [
        ("a.py", 100, 20)
    ]


def test_class_that_moves_to_another_job_between_runs_is_compared() -> None:
    def run_jobs(run: int, seconds: float) -> list[collect.JobTimes]:
        moved, other = ("tests (1)", "tests (2)") if run % 2 else ("tests (2)", "tests (1)")
        return [
            job(moved, {"a.py::TestA::test_1": seconds, "a.py::TestB::test_1": seconds}, run=run),
            job(other, {"b.py::TestC::test_1": 10}, run=run),
        ]

    report = report_of(
        current=[*run_jobs(3, 50), *run_jobs(4, 50)],
        previous=[*run_jobs(1, 10), *run_jobs(2, 10)],
    )

    assert report["slower_files"] is not None
    assert [(f["file"], f["machine_seconds"]) for f in report["slower_files"]] == [("a.py", 100)]
    assert report["warnings"] == []


def test_first_test_time_adds_up_the_jobs_of_a_run() -> None:
    def class_job(name: str, test: str, run: int) -> collect.JobTimes:
        return collect.JobTimes(
            job=name,
            run=run,
            workers=2,
            start_seconds=0.0,
            first_tests=frozenset(),
            results=[collect.TestTime(test=test, machine_seconds=20, first_in_scope=True)],
        )

    current = [
        class_job(name, test, run)
        for run in (1, 2)
        for name, test in (("tests (1)", "a.py::TestA::test_1"), ("tests (2)", "a.py::TestB::test_1"))
    ]

    assert report_of(current=current, previous=[])["slowest_files"][0]["first_test_seconds"] == 40


def test_tests_that_moved_to_a_failed_job_still_count() -> None:
    everything = {"a.py::test_1": 600.0, "b.py::test_1": 600.0, "c.py::test_1": 600.0}
    current = [
        job("tests (1)", {"a.py::test_1": 600, "b.py::test_1": 600}, run=2),
        job("tests (2)", {"c.py::test_1": 600}, run=2),
        job("tests (1)", {"a.py::test_1": 600, "c.py::test_1": 600}, run=3),
    ]

    report = report_of(
        current=current,
        previous=[job("tests (1)", everything, run=1)],
        newest_run={"tests (1)": 3, "tests (2)": 3},
    )

    assert report["suites"]["tests"] == {
        "machine_minutes": 30,
        "previous_machine_minutes": 30,
        "new_test_minutes": 0,
        "removed_test_minutes": 0,
    }


def test_jobs_that_repeat_the_same_tests_count_once_in_a_slower_file() -> None:
    def run_jobs(run: int, seconds: float) -> list[collect.JobTimes]:
        return [job(f"tests ({version})", {"a.py::test_1": seconds}, run=run) for version in ("3.13", "3.14")]

    report = report_of(
        current=[*run_jobs(3, 50), *run_jobs(4, 50)],
        previous=[*run_jobs(1, 10), *run_jobs(2, 10)],
    )

    assert report["slower_files"] is not None
    assert [f["machine_seconds"] for f in report["slower_files"]] == [50]


def test_removing_the_first_test_of_a_class_does_not_make_its_file_slower() -> None:
    def class_job(run: int, times: list[tuple[str, float]]) -> collect.JobTimes:
        return collect.JobTimes(
            job=INTEGRATION,
            run=run,
            workers=2,
            start_seconds=0.0,
            first_tests=frozenset(),
            results=[
                collect.TestTime(test=f"a.py::TestA::{name}", machine_seconds=seconds, first_in_scope=position == 0)
                for position, (name, seconds) in enumerate(times)
            ],
        )

    previous = [class_job(run, [("test_1", 40), ("test_2", 1), ("test_3", 1)]) for run in (1, 2)]
    current = [class_job(run, [("test_2", 40), ("test_3", 1)]) for run in (3, 4)]

    report = report_of(current=current, previous=previous)

    assert report["slower_files"] == []
    assert report["warnings"] == []


def test_job_without_a_readable_log_is_named_and_its_suite_is_not_compared() -> None:
    search = "integration-tests (search)"
    current = collect.Period(
        jobs=[job(INTEGRATION, {"a.py::test_1": 600}, run=run) for run in (3, 4)],
        newest_run={INTEGRATION: 4, search: 4},
        unreadable=[collect.PickedJob(run=run, job_id=run, name=search) for run in (4, 3)],
    )
    previous = collect.Period(
        jobs=[job(INTEGRATION, {"a.py::test_1": 60}, run=run) for run in (1, 2)], newest_run={INTEGRATION: 2}
    )

    report = collect.build_report(current, previous, top=10)

    assert report["warnings"] == [
        f"{search} is left out for runs 3, 4 in the window, because the script cannot read test results from its log, "
        "so its suite is not compared"
    ]
    assert report["slower_files"] == []
    assert report["suites"]["integration-tests"]["previous_machine_minutes"] is None
    assert [f["file"] for f in report["slowest_files"]] == ["a.py"]


def test_run_without_a_readable_log_is_named_when_other_runs_of_the_job_are_read() -> None:
    current = collect.Period(
        jobs=[job(INTEGRATION, {"a.py::test_1": 30}, run=run) for run in (3, 4)],
        newest_run={INTEGRATION: 5},
        unreadable=[collect.PickedJob(run=5, job_id=5, name=INTEGRATION)],
    )
    previous = collect.Period(jobs=[job(INTEGRATION, {"a.py::test_1": 10}, run=run) for run in (1, 2)], newest_run={})

    report = collect.build_report(current, previous, top=10)

    assert report["warnings"] == [
        f"{INTEGRATION} is left out for run 5 in the window, because the script cannot read test results from its log, "
        "so tests that ran only there are missing"
    ]
    assert report["slower_files"] is not None
    assert [f["file"] for f in report["slower_files"]] == ["a.py"]


def test_test_renamed_between_two_current_runs_counts_as_removed() -> None:
    report = report_of(
        current=[job(INTEGRATION, {"old.py::test_1": 600}, run=2), job(INTEGRATION, {"new.py::test_1": 600}, run=3)],
        previous=[job(INTEGRATION, {"old.py::test_1": 600}, run=1)],
    )

    assert report["suites"]["integration-tests"] == {
        "machine_minutes": 10,
        "previous_machine_minutes": 10,
        "new_test_minutes": 10,
        "removed_test_minutes": 10,
    }


def test_renamed_file_counts_as_new_and_as_removed() -> None:
    report = report_of(
        current=[job(INTEGRATION, {"new_name.py::test_1": 600}, run=2)],
        previous=[job(INTEGRATION, {"old_name.py::test_1": 600}, run=1)],
    )

    assert report["suites"]["integration-tests"] == {
        "machine_minutes": 10,
        "previous_machine_minutes": 10,
        "new_test_minutes": 10,
        "removed_test_minutes": 10,
    }


def test_no_new_or_slower_tests_are_reported_without_earlier_runs() -> None:
    report = report_of(current=[job("integration-tests (other)", {"a.py::test_1": 5})], previous=[])

    assert report["new_tests"] is None
    assert report["slower_files"] is None


def test_suite_total_adds_the_median_of_each_job() -> None:
    current = [
        job("integration-tests (other)", {"a.py::test_1": 60}, run=1),
        job("integration-tests (other)", {"a.py::test_1": 120}, run=2),
        job("integration-tests (other)", {"a.py::test_1": 180}, run=3),
        job("integration-tests (search)", {"b.py::test_1": 60}, run=1),
    ]

    report = report_of(current=current, previous=[])

    assert report["suites"] == {
        "integration-tests": {
            "machine_minutes": 3.0,
            "previous_machine_minutes": None,
            "new_test_minutes": None,
            "removed_test_minutes": None,
        }
    }


def test_jobs_are_picked_from_the_newest_runs_that_passed() -> None:
    jobs_by_run = {
        3: [{"id": 31, "name": "integration-tests (other)", "conclusion": "failure"}],
        2: [
            {"id": 21, "name": "integration-tests (other)", "conclusion": "success"},
            {"id": 22, "name": "lint", "conclusion": "success"},
        ],
        1: [{"id": 11, "name": "integration-tests (other)", "conclusion": "success"}],
    }

    picked = collect.pick_jobs(jobs_by_run, runs_per_job=1, test_jobs=TEST_JOBS)

    assert picked.jobs == [collect.PickedJob(run=2, job_id=21, name="integration-tests (other)")]


def test_newest_run_is_found_for_each_suite() -> None:
    jobs_by_run = {
        3: [{"id": 31, "name": "stack-tests (a)", "conclusion": "success"}],
        2: [
            {"id": 21, "name": INTEGRATION, "conclusion": "failure"},
            {"id": 22, "name": "stack-tests", "conclusion": "skipped"},
        ],
        1: [{"id": 11, "name": "integration-tests (removed)", "conclusion": "success"}],
    }

    picked = collect.pick_jobs(jobs_by_run, runs_per_job=1, test_jobs=TEST_JOBS)

    assert picked.newest_run == {"stack-tests (a)": 3, INTEGRATION: 2}
    assert [picked_job.job_id for picked_job in picked.jobs] == [31]


@pytest.mark.parametrize("status", [404, 410])
def test_log_that_github_deleted_is_left_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    def download(repo: str, job_id: int) -> str:  # noqa: ARG001
        raise RuntimeError(f"gh api repos... failed: gh: Gone (HTTP {status})")

    monkeypatch.setattr(collect, "download_log", download)

    assert collect.read_log("owner/name", collect.PickedJob(run=1, job_id=5, name=INTEGRATION), tmp_path) is None


def test_other_download_errors_stop_the_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def download(repo: str, job_id: int) -> str:  # noqa: ARG001
        raise RuntimeError("gh api repos... failed: gh: rate limit exceeded (HTTP 403)")

    monkeypatch.setattr(collect, "download_log", download)

    with pytest.raises(RuntimeError, match="rate limit"):
        collect.read_log("owner/name", collect.PickedJob(run=1, job_id=5, name=INTEGRATION), tmp_path)


def test_empty_log_is_not_saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    picked = collect.PickedJob(run=1, job_id=5, name=INTEGRATION)
    monkeypatch.setattr(collect, "download_log", lambda repo, job_id: "")  # noqa: ARG005

    with pytest.raises(RuntimeError, match="empty log"):
        collect.read_log("owner/name", picked, tmp_path)

    assert not list(tmp_path.rglob("*.log"))


def test_downloaded_log_is_read_from_disk_the_next_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    picked = collect.PickedJob(run=1, job_id=5, name=INTEGRATION)
    downloads: list[int] = []

    def download(repo: str, job_id: int) -> str:  # noqa: ARG001
        downloads.append(job_id)
        return "log"

    monkeypatch.setattr(collect, "download_log", download)

    assert [collect.read_log("owner/name", picked, tmp_path) for _ in range(2)] == ["log", "log"]
    assert downloads == [5]
    assert [path.name for path in (tmp_path / "joblogs").iterdir()] == ["5.log"]


UNREADABLE_LOG = "2026-12-22T17:21:00.0000000Z 17:21:00 tests/e2e/a.spec.py::test_1 PASSED\n"


def run_script(directory: Path, monkeypatch: pytest.MonkeyPatch, logs: dict[str, str]) -> int:
    """Run the script on a project with one CI run in each period, which have the same jobs and logs."""
    names = list(logs)

    def gh(args: list[str]) -> str:
        query = args[1] if args[1] != "--paginate" else args[2]
        if "/workflows/" in query:
            return "2 commit2\n" if f"..{dt.datetime.now(tz=dt.UTC).date()}&" in query else "1 commit1\n"
        if "/runs/" in query:
            run = int(query.split("/runs/")[1].split("/")[0])
            jobs = [{"id": 10 * run + i, "name": name, "conclusion": "success"} for i, name in enumerate(names)]
            return "\n".join(json.dumps(job_of_run) for job_of_run in jobs)
        return logs[names[int(query.split("/")[-2]) % 10]]

    source = ["--repo", "acme/shop", "--branch", "main", "--workflow", "ci.yml", "--jobs", "^integration-tests"]
    monkeypatch.setattr(collect, "gh", gh)
    monkeypatch.setattr(collect, "read_seconds", lambda repo, commit: {})  # noqa: ARG005
    monkeypatch.setattr(sys, "argv", ["collect.py", *source, "--cache", str(directory)])
    return collect.main()


def test_script_leaves_out_a_job_without_a_readable_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    logs = {"integration-tests (a)": SINGLE_PROCESS_LOG, "integration-tests (b)": UNREADABLE_LOG}

    assert run_script(tmp_path, monkeypatch, logs) == 0

    report = json.loads(capsys.readouterr().out)
    assert [f["file"] for f in report["slowest_files"]] == ["tests/stack/c.py"]
    assert [warning.split(",")[0] for warning in report["warnings"][:2]] == [
        "integration-tests (b) is left out for run 2 in the window",
        "integration-tests (b) is left out for run 1 before the window",
    ]


def test_script_stops_when_it_can_read_no_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_script(tmp_path, monkeypatch, {"integration-tests (b)": UNREADABLE_LOG}) == 1

    output = capsys.readouterr()
    assert not output.out
    assert "cannot read test results from the log of integration-tests (b)" in output.err
    assert "has no passed job" not in output.err


def test_codecov_times_are_machine_time_of_the_tests_that_the_logs_timed() -> None:
    period = collect.Period(jobs=[job(INTEGRATION, {"a.py::test_1": 10, "b.py::test_1": 20})], newest_run={})
    seconds = codecov_seconds({"a.py::test_1": 19, "b.py::test_1": 41, "unit.py::test_1": 500})

    times, warnings = collect.read_codecov(period, lambda run: seconds)  # noqa: ARG005

    assert [{r.test: r.machine_seconds for r in times_of_job.results} for times_of_job in times] == [
        {"a.py::test_1": 9.5, "b.py::test_1": 20.5}
    ]
    assert warnings == []


def test_runs_without_codecov_results_are_named() -> None:
    period = collect.Period(jobs=[job(INTEGRATION, {"a.py::test_1": 10}, run=run) for run in (1, 2)], newest_run={})

    times, warnings = collect.read_codecov(period, {1: {}, 2: codecov_seconds({"a.py::test_1": 20})}.__getitem__)

    assert [times_of_job.run for times_of_job in times] == [2]
    assert warnings == ["Codecov has no results for the tests of run 1"]


def test_files_are_sorted_by_the_codecov_time_when_there_is_one() -> None:
    tests = {"paused.py::test_1": 40.0, "same.py::test_1": 30.0, "logs_only.py::test_1": 20.0}
    current = [job(INTEGRATION, {"old.py::test_1": 1, **tests}, run=run) for run in (3, 4)]
    times = [job(INTEGRATION, {"paused.py::test_1": 5, "same.py::test_1": 29}, run=run) for run in (3, 4)]

    report = report_of(
        current=current,
        previous=[job(INTEGRATION, {"old.py::test_1": 1})],
        codecov=collect.CodecovTimes(current=times, previous=[]),
    )

    expected = [("same.py", 30, 29), ("logs_only.py", 20, None), ("paused.py", 40, 5)]
    assert report["new_tests"] is not None
    assert [
        (f["file"], f["machine_seconds"], f["codecov_machine_seconds"]) for f in report["slowest_files"][:3]
    ] == expected
    assert [(f["file"], f["machine_seconds"], f["codecov_machine_seconds"]) for f in report["new_tests"]] == expected


def test_times_of_single_tests_come_from_codecov_when_it_has_the_file() -> None:
    def timed(paused: float) -> collect.JobTimes:
        times = {"a.py::TestA::test_1": paused, "a.py::TestA::test_2": 7.0}
        results = [
            collect.TestTime(test=test, machine_seconds=seconds, first_in_scope=test.endswith("test_1"))
            for test, seconds in times.items()
        ]
        return collect.replace(job(INTEGRATION, {}), results=results)

    report = report_of([timed(40)], previous=[], codecov=collect.CodecovTimes(current=[timed(5)], previous=[]))

    row = report["slowest_files"][0]
    assert [(test["test"], test["machine_seconds"]) for test in row["slowest_tests"]] == [
        ("TestA::test_2", 7),
        ("TestA::test_1", 5),
    ]
    assert row["first_test_seconds"] == 5


def test_file_has_no_codecov_time_when_codecov_misses_one_of_its_tests() -> None:
    current = [job(INTEGRATION, {"a.py::test_1": 10, "a.py::test_2": 50})]
    times = [job(INTEGRATION, {"a.py::test_1": 10})]

    report = report_of(current=current, previous=[], codecov=collect.CodecovTimes(current=times, previous=[]))

    assert [f["codecov_machine_seconds"] for f in report["slowest_files"]] == [None]


def test_slower_file_shows_the_change_that_codecov_has() -> None:
    previous = [job(INTEGRATION, {"a.py::test_1": 10}, run=run) for run in (1, 2)]
    current = [job(INTEGRATION, {"a.py::test_1": 30, "a.py::test_added": 9}, run=run) for run in (3, 4)]
    codecov = collect.CodecovTimes(
        current=[job(INTEGRATION, {"a.py::test_1": 29, "a.py::test_added": 9}, run=run) for run in (3, 4)],
        previous=[job(INTEGRATION, {"a.py::test_1": 11}, run=run) for run in (1, 2)],
    )

    report = report_of(current=current, previous=previous, codecov=codecov)

    assert report["slower_files"] is not None
    assert [
        (f["file"], f["codecov_machine_seconds"], f["previous_codecov_machine_seconds"]) for f in report["slower_files"]
    ] == [("a.py", 29, 11)]


def test_file_that_only_the_logs_show_as_slower_is_left_out() -> None:
    previous = [job(INTEGRATION, {"a.py::test_1": 4}, run=run) for run in (1, 2)]
    current = [job(INTEGRATION, {"a.py::test_1": 21}, run=run) for run in (3, 4)]
    codecov = collect.CodecovTimes(
        current=[job(INTEGRATION, {"a.py::test_1": 4}, run=run) for run in (3, 4)], previous=previous
    )

    report = report_of(current=current, previous=previous, codecov=codecov)

    assert report["slower_files"] == []
    assert report["warnings"] == [
        "slower_files leaves out a.py: it went from 4 to 21 seconds in the logs, but Codecov does not show an increase"
    ]


def slower_since(times_of_run: dict[int, dict[str, float]]) -> tuple[int, int] | None:
    """Search the runs between two earlier runs (1, 2) and two current runs (20, 21) of a file with two tests."""
    codecov = collect.CodecovTimes(
        previous=[job(INTEGRATION, {"a.py::test_1": 5, "a.py::test_2": 5}, run=run) for run in (1, 2)],
        current=[job(INTEGRATION, {"a.py::test_1": 5, "a.py::test_2": 15}, run=run) for run in (20, 21)],
    )
    return collect.slower_since(
        "a.py", codecov, runs=[1, 2, *times_of_run, 20, 21], read=lambda run: codecov_seconds(times_of_run[run])
    )


FAST = {"a.py::test_1": 10.0, "a.py::test_2": 10.0}
SLOW = {"a.py::test_1": 10.0, "a.py::test_2": 30.0}


@pytest.mark.parametrize(
    ("times_of_run", "expected"),
    [
        pytest.param({}, (2, 20), id="no run between"),
        pytest.param({5: FAST, 6: FAST, 7: SLOW, 8: SLOW, 9: SLOW}, (6, 7), id="in the middle"),
        pytest.param({5: SLOW, 6: SLOW, 7: SLOW}, (2, 5), id="in the first run"),
        pytest.param({5: FAST, 6: FAST, 7: FAST}, (7, 20), id="after the last run"),
        pytest.param({5: FAST, 6: {}, 7: SLOW}, (5, 7), id="run without results"),
        pytest.param({5: FAST, 6: {"a.py::test_1": 10.0}, 7: SLOW}, (5, 7), id="run without the slower test"),
        pytest.param({5: {"a.py::test_2": 10.0}, 6: {"a.py::test_2": 30.0}}, (5, 6), id="runs without the other test"),
    ],
)
def test_runs_between_which_a_file_became_slower_are_found(
    times_of_run: dict[int, dict[str, float]], expected: tuple[int, int]
) -> None:
    assert slower_since(times_of_run) == expected


def test_no_runs_are_named_when_codecov_does_not_show_that_the_file_is_slower() -> None:
    times = [job(INTEGRATION, {"a.py::test_1": 10}, run=run) for run in (1, 2)]
    codecov = collect.CodecovTimes(current=times, previous=times)

    assert collect.slower_since("a.py", codecov, runs=[1, 2], read=lambda run: {}) is None  # noqa: ARG005


def slower_period_jobs() -> tuple[collect.Period, collect.Period]:
    commits = {run: f"commit{run}" for run in range(1, 6)}
    return (
        collect.Period([job(INTEGRATION, {"a.py::test_1": 30}, run=run) for run in (4, 5)], {}, commits),
        collect.Period([job(INTEGRATION, {"a.py::test_1": 10}, run=run) for run in (1, 2)], {}, commits),
    )


def test_report_names_the_commits_in_which_a_file_became_slower() -> None:
    current, previous = slower_period_jobs()
    seconds = {1: 20, 2: 20, 3: 60, 4: 60, 5: 60}

    report = collect.build_report_with_codecov(
        current, previous, top=10, read=lambda run: codecov_seconds({"a.py::test_1": seconds[run]})
    )

    assert report["slower_files"] is not None
    assert [f["became_slower_in"] for f in report["slower_files"]] == ["commit2..commit3"]
    assert report["warnings"] == []


@pytest.mark.parametrize("readable_runs", [(), (1, 2, 4, 5)])
def test_report_uses_the_logs_when_codecov_cannot_be_read(readable_runs: tuple[int, ...]) -> None:
    current, previous = slower_period_jobs()

    def read(run: int) -> dict[tuple[str, str], float]:
        if run not in readable_runs:
            raise CodecovError("timed out")
        return codecov_seconds({"a.py::test_1": 60 if run > 3 else 20})

    report = collect.build_report_with_codecov(current, previous, top=10, read=read)

    assert report["slower_files"] is not None
    assert [(f["machine_seconds"], f["became_slower_in"]) for f in report["slower_files"]] == [(30, None)]
    assert report["warnings"] == ["Codecov could not be read (timed out), so its data is missing or not complete"]
