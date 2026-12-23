# ruff: noqa: INP001, PLR2004, S101
"""Tests for collect.py. CI does not run them.

Run them after a change to the script:
  uv run pytest -n 0 .agents/skills/analyzing-slow-tests/scripts/test_collect.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import collect

XDIST_LOG = """\
2026-12-22T17:20:00.0000000Z \x1b[1m===== test session starts =====\x1b[0m
2026-12-22T17:20:01.0000000Z created: 2/2 workers\x1b[0m\x1b[1m
2026-12-22T17:20:30.0000000Z [gw0]\x1b[36m [  0%] \x1b[0m\x1b[32mPASSED\x1b[0m backend/tests/component/a.py::TestA::test_1\x20
2026-12-22T17:20:40.0000000Z [gw1]\x1b[36m [  0%] \x1b[0m\x1b[32mPASSED\x1b[0m backend/tests/component/b.py::test_1[main - x]\x20
2026-12-22T17:20:32.0000000Z [gw0]\x1b[36m [  1%] \x1b[0m\x1b[32mPASSED\x1b[0m backend/tests/component/a.py::TestA::test_2\x20
2026-12-22T17:20:52.0000000Z [gw0]\x1b[36m [  1%] \x1b[0m\x1b[33mSKIPPED\x1b[0m backend/tests/component/a.py::TestB::test_1\x20
2026-12-22T17:20:56.0000000Z [gw0]\x1b[36m [  1%] \x1b[0m\x1b[32mPASSED\x1b[0m backend/tests/component/a.py::TestB::test_2\x20
2026-12-22T17:20:46.0000000Z [gw1]\x1b[36m [  1%] \x1b[0m\x1b[32mPASSED\x1b[0m backend/tests/component/b.py::test_2\x20
"""

SINGLE_PROCESS_LOG = """\
2026-12-22T17:21:00.0000000Z ===== test session starts =====
2026-12-22T17:22:00.0000000Z backend/tests/integration_docker/c.py::TestC::test_1 PASSED [  1%]
2026-12-22T17:22:08.0000000Z backend/tests/integration_docker/c.py::TestC::test_2 PASSED [  3%]
"""


COMPONENT = "backend-tests-component (other)"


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
) -> collect.Report:
    return collect.build_report(
        current=collect.Period(jobs=current, newest_run=newest_run or {}),
        previous=collect.Period(jobs=previous, newest_run=previous_newest_run or {}),
        top=10,
    )


def test_parallel_log_divides_each_gap_by_the_number_of_workers() -> None:
    parsed = collect.parse_log("backend-tests-component (other)", 1, XDIST_LOG)

    assert parsed.workers == 2
    assert {r.test.split("component/")[1]: r.machine_seconds for r in parsed.results} == {
        "a.py::TestA::test_2": 1.0,
        "a.py::TestB::test_1": 10.0,
        "a.py::TestB::test_2": 2.0,
        "b.py::test_2": 3.0,
    }


def test_first_result_of_each_worker_counts_as_start_time() -> None:
    parsed = collect.parse_log("backend-tests-component (other)", 1, XDIST_LOG)

    assert parsed.start_seconds == pytest.approx((30 + 40) / 2)


def test_first_test_of_a_class_is_marked() -> None:
    parsed = collect.parse_log("backend-tests-component (other)", 1, XDIST_LOG)

    assert [r.test.split("component/")[1] for r in parsed.results if r.first_in_scope] == ["a.py::TestB::test_1"]


def test_single_process_log_uses_one_worker() -> None:
    parsed = collect.parse_log("backend-docker-integration (a)", 1, SINGLE_PROCESS_LOG)

    assert parsed.workers == 1
    assert [(r.test.rsplit("::", 1)[1], r.machine_seconds) for r in parsed.results] == [("test_2", 8.0)]


def test_log_without_a_test_session_is_refused() -> None:
    with pytest.raises(ValueError, match="no test results"):
        collect.parse_log("backend-tests-component (other)", 7, "2026-12-22T17:21:00.0000000Z nothing here")


def test_file_time_is_the_median_of_the_runs() -> None:
    current = [job("backend-tests-component (other)", {"a.py::test_1": s}, run=i) for i, s in enumerate((10, 90, 12))]

    report = report_of(current=current, previous=[])

    assert report["slowest_files"] == [
        {
            "file": "a.py",
            "job": "backend-tests-component (other)",
            "workers": 2,
            "machine_seconds": 12,
            "previous_machine_seconds": None,
            "first_test_seconds": None,
            "tests": 1,
            "slowest_tests": [{"test": "test_1", "machine_seconds": 12}],
        }
    ]


def test_first_test_time_is_unknown_when_it_counts_as_start_time() -> None:
    parsed = collect.parse_log("backend-tests-component (other)", 1, XDIST_LOG)

    report = report_of(current=[parsed], previous=[])

    assert {f["file"].rsplit("/", 1)[1]: f["first_test_seconds"] for f in report["slowest_files"]} == {
        "a.py": 10.0,
        "b.py": None,
    }


def test_slower_file_needs_every_run_above_the_slowest_earlier_run() -> None:
    name = "backend-tests-component (other)"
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
    name = "backend-tests-component (other)"
    previous = [job(name, {"a.py::test_1": 10, "a.py::test_removed": 50, "b.py::test_1": 10}, run=i) for i in (1, 2)]
    current = [job(name, {"a.py::test_1": 30, "b.py::test_1": 10, "b.py::test_added": 90}, run=i) for i in (3, 4)]

    report = report_of(current=current, previous=previous)

    assert report["slower_files"] == [
        {
            "file": "a.py",
            "job": name,
            "machine_seconds": 30,
            "previous_machine_seconds": 10,
            "slower_tests": [{"test": "test_1", "machine_seconds": 30, "previous_machine_seconds": 10}],
        }
    ]


def test_new_tests_are_grouped_by_file() -> None:
    name = "backend-tests-component (other)"
    previous = [job(name, {"a.py::test_1": 5})]
    current = [job(name, {"a.py::test_1": 5, "a.py::test_2": 7, "b.py::test_1[x]": 3, "b.py::test_1[y]": 9})]

    report = report_of(current=current, previous=previous)

    assert report["new_tests"] is not None
    assert [(f["file"], f["tests"], f["machine_seconds"]) for f in report["new_tests"]] == [
        ("b.py", 2, 12),
        ("a.py", 1, 7),
    ]


def test_time_of_new_tests_is_the_median_of_the_runs() -> None:
    name = "backend-tests-component (other)"
    previous = [job(name, {"a.py::test_1": 5})]
    current = [
        job(name, {"b.py::test_1": 60, "b.py::test_2": 120}, run=2),
        job(name, {"b.py::test_1": 120, "b.py::test_2": 60}, run=3),
        job(name, {"b.py::test_1": 120, "b.py::test_2": 60}, run=4),
    ]

    report = report_of(current=current, previous=previous)

    assert report["new_tests"] == [{"file": "b.py", "tests": 2, "machine_seconds": 180}]
    assert report["suites"]["backend-tests-component"]["new_test_minutes"] == pytest.approx(3)


def test_file_is_not_slower_when_there_is_only_one_run_to_compare() -> None:
    report = report_of(
        current=[job(COMPONENT, {"a.py::test_1": 110}, run=i) for i in (3, 4)],
        previous=[job(COMPONENT, {"a.py::test_1": 80}, run=1)],
    )

    assert report["slower_files"] == []


def test_a_test_without_a_time_in_one_run_does_not_make_its_file_slower() -> None:
    previous = [
        job(COMPONENT, {"a.py::test_2": 5}, run=1, first_tests=("a.py::test_1",)),
        job(COMPONENT, {"a.py::test_2": 5}, run=2, first_tests=("a.py::test_1",)),
    ]
    current = [job(COMPONENT, {"a.py::test_1": 40, "a.py::test_2": 5}, run=i) for i in (3, 4)]

    report = report_of(current=current, previous=previous)

    assert report["slower_files"] == []
    assert report["new_tests"] == []


def test_runs_that_timed_different_tests_do_not_make_a_file_slower() -> None:
    previous = [
        job(COMPONENT, {"a.py::test_2": 5}, run=1, first_tests=("a.py::test_1",)),
        job(COMPONENT, {"a.py::test_1": 40}, run=2, first_tests=("a.py::test_2",)),
    ]
    current = [job(COMPONENT, {"a.py::test_1": 40, "a.py::test_2": 5}, run=i) for i in (3, 4)]

    assert report_of(current=current, previous=previous)["slower_files"] == []


def test_tests_that_the_newest_run_no_longer_has_are_left_out() -> None:
    current = [
        job(COMPONENT, {"deleted.py::test_1": 600, "a.py::test_1": 60}, run=1),
        job(COMPONENT, {"a.py::test_1": 60}, run=2),
    ]

    report = report_of(current=current, previous=[])

    assert [f["file"] for f in report["slowest_files"]] == ["a.py"]
    assert report["suites"]["backend-tests-component"]["machine_minutes"] == pytest.approx(1)


def test_tests_that_only_the_newest_run_has_count_in_the_suite_total() -> None:
    previous = [job(COMPONENT, {"a.py::test_1": 60}, run=1)]
    current = [
        job(COMPONENT, {"a.py::test_1": 60}, run=2),
        job(COMPONENT, {"a.py::test_1": 60}, run=3),
        job(COMPONENT, {"a.py::test_1": 60, "b.py::test_1": 600}, run=4),
    ]

    report = report_of(current=current, previous=previous)

    assert report["suites"]["backend-tests-component"] == {
        "machine_minutes": 11,
        "previous_machine_minutes": 1,
        "new_test_minutes": 10,
        "removed_test_minutes": 0,
    }


def test_splitting_a_job_does_not_change_the_suite_total() -> None:
    whole = {"a.py::test_1": 600.0, "b.py::test_1": 600.0}
    current = [
        job(COMPONENT, whole, run=2),
        job(COMPONENT, whole, run=3),
        job(COMPONENT, {"a.py::test_1": 600}, run=4),
        job("backend-tests-component (split)", {"b.py::test_1": 600}, run=4),
    ]

    report = report_of(current=current, previous=[job(COMPONENT, whole, run=1)])

    assert report["suites"]["backend-tests-component"] == {
        "machine_minutes": 20,
        "previous_machine_minutes": 20,
        "new_test_minutes": 0,
        "removed_test_minutes": 0,
    }


def test_suite_with_a_job_that_never_passed_is_not_compared() -> None:
    integration = "backend-tests-integration (a)"
    graphql = "backend-tests-component (graphql)"
    previous = [job(COMPONENT, {"a.py::test_1": 60}, run=1), job(integration, {"c.py::test_1": 60}, run=1)]
    current = [
        job(COMPONENT, {"a.py::test_1": 60}, run=2),
        job(graphql, {"b.py::test_1": 60}, run=2),
        job(integration, {"c.py::test_1": 60, "c.py::test_2": 60}, run=2),
    ]

    report = report_of(
        current=current, previous=previous, previous_newest_run={COMPONENT: 1, graphql: 1, integration: 1}
    )

    assert f"{graphql} passed in no run before the window, so its suite is not compared" in report["warnings"]
    assert report["suites"] == {
        "backend-tests-component": {
            "machine_minutes": 2,
            "previous_machine_minutes": None,
            "new_test_minutes": None,
            "removed_test_minutes": None,
        },
        "backend-tests-integration": {
            "machine_minutes": 2,
            "previous_machine_minutes": 1,
            "new_test_minutes": 1,
            "removed_test_minutes": 0,
        },
    }
    assert report["new_tests"] == [{"file": "c.py", "tests": 1, "machine_seconds": 60}]


def test_job_that_failed_in_the_newest_run_is_named() -> None:
    current = [job(COMPONENT, {"a.py::test_1": 60}, run=2)]

    report = report_of(current=current, previous=[], newest_run={COMPONENT: 3})

    assert report["warnings"] == [
        f"{COMPONENT} did not pass in run 3 in the window, so tests added or moved since run 2 are missing"
    ]


def test_file_with_too_few_runs_to_compare_is_named() -> None:
    report = report_of(
        current=[job(COMPONENT, {"a.py::test_1": 600}, run=3)],
        previous=[job(COMPONENT, {"a.py::test_1": 10}, run=i) for i in (1, 2)],
    )

    assert report["slower_files"] == []
    assert report["warnings"] == ["slower_files leaves out a.py: too few runs to compare"]


def test_file_without_a_test_that_every_run_timed_is_named() -> None:
    previous = [
        job(COMPONENT, {"b.py::test_1": 5}, run=1, first_tests=("a.py::test_1",)),
        job(COMPONENT, {"a.py::test_1": 30, "b.py::test_1": 5}, run=2),
    ]
    current = [job(COMPONENT, {"a.py::test_1": 300, "b.py::test_1": 5}, run=i) for i in (3, 4)]

    report = report_of(current=current, previous=previous)

    assert report["warnings"] == ["slower_files leaves out a.py: too few runs to compare"]


def test_removing_the_first_test_of_a_class_does_not_make_its_file_slower() -> None:
    def class_job(run: int, times: list[tuple[str, float]]) -> collect.JobTimes:
        return collect.JobTimes(
            job=COMPONENT,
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


def test_test_renamed_between_two_current_runs_counts_as_removed() -> None:
    report = report_of(
        current=[job(COMPONENT, {"old.py::test_1": 600}, run=2), job(COMPONENT, {"new.py::test_1": 600}, run=3)],
        previous=[job(COMPONENT, {"old.py::test_1": 600}, run=1)],
    )

    assert report["suites"]["backend-tests-component"] == {
        "machine_minutes": 10,
        "previous_machine_minutes": 10,
        "new_test_minutes": 10,
        "removed_test_minutes": 10,
    }


def test_renamed_file_counts_as_new_and_as_removed() -> None:
    report = report_of(
        current=[job(COMPONENT, {"new_name.py::test_1": 600}, run=2)],
        previous=[job(COMPONENT, {"old_name.py::test_1": 600}, run=1)],
    )

    assert report["suites"]["backend-tests-component"] == {
        "machine_minutes": 10,
        "previous_machine_minutes": 10,
        "new_test_minutes": 10,
        "removed_test_minutes": 10,
    }


def test_no_new_or_slower_tests_are_reported_without_earlier_runs() -> None:
    report = report_of(current=[job("backend-tests-component (other)", {"a.py::test_1": 5})], previous=[])

    assert report["new_tests"] is None
    assert report["slower_files"] is None


def test_suite_total_adds_the_median_of_each_job() -> None:
    current = [
        job("backend-tests-component (other)", {"a.py::test_1": 60}, run=1),
        job("backend-tests-component (other)", {"a.py::test_1": 120}, run=2),
        job("backend-tests-component (other)", {"a.py::test_1": 180}, run=3),
        job("backend-tests-component (graphql)", {"b.py::test_1": 60}, run=1),
    ]

    report = report_of(current=current, previous=[])

    assert report["suites"] == {
        "backend-tests-component": {
            "machine_minutes": 3.0,
            "previous_machine_minutes": None,
            "new_test_minutes": None,
            "removed_test_minutes": None,
        }
    }


def test_jobs_are_picked_from_the_newest_runs_that_passed() -> None:
    jobs_by_run = {
        3: [{"id": 31, "name": "backend-tests-component (other)", "conclusion": "failure"}],
        2: [
            {"id": 21, "name": "backend-tests-component (other)", "conclusion": "success"},
            {"id": 22, "name": "frontend-tests", "conclusion": "success"},
        ],
        1: [{"id": 11, "name": "backend-tests-component (other)", "conclusion": "success"}],
    }

    picked = collect.pick_jobs(jobs_by_run, runs_per_job=1)

    assert picked.jobs == [collect.PickedJob(run=2, job_id=21, name="backend-tests-component (other)")]


def test_newest_run_is_found_for_each_suite() -> None:
    jobs_by_run = {
        3: [{"id": 31, "name": "backend-docker-integration (a)", "conclusion": "success"}],
        2: [
            {"id": 21, "name": COMPONENT, "conclusion": "failure"},
            {"id": 22, "name": "backend-docker-integration", "conclusion": "skipped"},
        ],
        1: [{"id": 11, "name": "backend-tests-component (removed)", "conclusion": "success"}],
    }

    picked = collect.pick_jobs(jobs_by_run, runs_per_job=1)

    assert picked.newest_run == {"backend-docker-integration (a)": 3, COMPONENT: 2}
    assert [picked_job.job_id for picked_job in picked.jobs] == [31]


@pytest.mark.parametrize("status", [404, 410])
def test_log_that_github_deleted_is_left_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    def download(repo: str, job_id: int) -> str:  # noqa: ARG001
        raise RuntimeError(f"gh api repos... failed: gh: Gone (HTTP {status})")

    monkeypatch.setattr(collect, "download_log", download)

    assert collect.read_log("owner/name", collect.PickedJob(run=1, job_id=5, name=COMPONENT), tmp_path) is None


def test_other_download_errors_stop_the_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def download(repo: str, job_id: int) -> str:  # noqa: ARG001
        raise RuntimeError("gh api repos... failed: gh: rate limit exceeded (HTTP 403)")

    monkeypatch.setattr(collect, "download_log", download)

    with pytest.raises(RuntimeError, match="rate limit"):
        collect.read_log("owner/name", collect.PickedJob(run=1, job_id=5, name=COMPONENT), tmp_path)


def test_empty_log_is_not_saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    picked = collect.PickedJob(run=1, job_id=5, name=COMPONENT)
    monkeypatch.setattr(collect, "download_log", lambda repo, job_id: "")  # noqa: ARG005

    with pytest.raises(RuntimeError, match="empty log"):
        collect.read_log("owner/name", picked, tmp_path)

    assert not list(tmp_path.rglob("*.log"))


def test_downloaded_log_is_read_from_disk_the_next_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    picked = collect.PickedJob(run=1, job_id=5, name=COMPONENT)
    downloads: list[int] = []

    def download(repo: str, job_id: int) -> str:  # noqa: ARG001
        downloads.append(job_id)
        return "log"

    monkeypatch.setattr(collect, "download_log", download)

    assert [collect.read_log("owner/name", picked, tmp_path) for _ in range(2)] == ["log", "log"]
    assert downloads == [5]
    assert [path.name for path in (tmp_path / "joblogs").iterdir()] == ["5.log"]
