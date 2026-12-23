#!/usr/bin/env python3
"""Rank the backend tests by the CI time they take and compare them with earlier runs.

Reads the logs of the backend test jobs that passed on the newest pushes to a branch, and of the
same jobs before the window. The time of a test is the time since the previous result line of the
same pytest-xdist worker, so it covers the teardown of the previous test and the setup and call of
this one. All times are machine time: the time of a worker divided by the workers of the job.

Only stdlib + the ``gh`` CLI (must be authenticated). Logs already on disk are not downloaded again.

Usage:
  collect.py [--repo OWNER/NAME] [--branch NAME] [--days N] [--runs N] [--top N] [--cache DIR]

Prints the report as JSON. Outputs (under <cache>/<owner>-<name>/test-times/):
  <date>.json        the report
  <date>-tests.json  the time of every test, slowest first
  joblogs/           the downloaded logs
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import statistics
import subprocess  # noqa: S404
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

TEST_JOB = re.compile(r"^(?:backend-tests-(?:component|functional|integration)|backend-docker-integration)\b")

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
OUTCOME = r"(?:PASSED|FAILED|SKIPPED|XFAIL|XPASS|ERROR)"
XDIST_RESULT = re.compile(rf"^\[(?P<worker>gw\d+)\]\s*\[\s*\d+%\]\s+{OUTCOME}\s+(?P<test>\S+::.*?)\s*$")
SINGLE_PROCESS_RESULT = re.compile(rf"^(?P<test>\S+::.*?)\s+{OUTCOME}\s*\[\s*\d+%\]\s*$")
SINGLE_PROCESS = "single"

# How many windows before the current one are searched for runs to compare with.
EARLIER_WINDOWS = 4

# A smaller difference between two sets of runs is not reported, even when every run agrees.
MIN_SLOWER_SECONDS = 5.0

# One run cannot show whether a file is slower or the machine was.
MIN_RUNS_TO_COMPARE = 2

# Most runs to search on each side of the comparison for jobs that passed.
MAX_RUNS_SEARCHED = 20

SLOWEST_TESTS_PER_FILE = 3

DOWNLOAD_THREADS = 8


@dataclass(frozen=True)
class PickedJob:
    run: int
    job_id: int
    name: str


@dataclass(frozen=True)
class PickedJobs:
    jobs: list[PickedJob]
    never_passed: list[str]


@dataclass(frozen=True)
class TestTime:
    __test__ = False

    test: str
    machine_seconds: float
    first_in_scope: bool

    @property
    def file(self) -> str:
        return _file(self.test)


@dataclass(frozen=True)
class JobTimes:
    job: str
    run: int
    workers: int
    start_seconds: float
    first_tests: frozenset[str]
    results: list[TestTime]

    @property
    def tests(self) -> set[str]:
        return {r.test for r in self.results} | self.first_tests

    @property
    def files(self) -> set[str]:
        return {_file(test) for test in self.tests}


class SlowTest(TypedDict):
    test: str
    machine_seconds: float


class FileTime(TypedDict):
    file: str
    job: str
    workers: int
    machine_seconds: float
    previous_machine_seconds: float | None
    first_test_seconds: float | None
    tests: int
    slowest_tests: list[SlowTest]


class NewTests(TypedDict):
    file: str
    tests: int
    machine_seconds: float


class SlowerTest(TypedDict):
    test: str
    machine_seconds: float
    previous_machine_seconds: float


class SlowerFile(TypedDict):
    file: str
    job: str
    machine_seconds: float
    previous_machine_seconds: float
    slower_tests: list[SlowerTest]


class SuiteTime(TypedDict):
    machine_minutes: float
    previous_machine_minutes: float | None
    new_test_minutes: float | None


class Report(TypedDict):
    never_passed: list[str]
    suites: dict[str, SuiteTime]
    new_tests: list[NewTests] | None
    slower_files: list[SlowerFile] | None
    slowest_files: list[FileTime]


def gh(args: list[str]) -> str:
    """Run a ``gh`` command and return its output.

    Raises:
        RuntimeError: If the command fails.

    """
    res = subprocess.run(["gh", *args], capture_output=True, text=True, errors="replace", check=False)  # noqa: S603, S607
    if res.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}... failed: {res.stderr.strip()[:300]}")
    return res.stdout


def list_runs(repo: str, branch: str, since: dt.date, until: dt.date) -> list[int]:
    """List the newest finished CI runs of the pushes to a branch, newest first."""
    query = (
        f"repos/{repo}/actions/workflows/ci.yml/runs?branch={branch}&event=push&status=completed"
        f"&created={since.isoformat()}..{until.isoformat()}&per_page={MAX_RUNS_SEARCHED}"
    )
    out = gh(["api", query, "--jq", ".workflow_runs[].id"])
    return sorted((int(line) for line in out.split()), reverse=True)


def list_jobs(repo: str, run: int) -> list[dict]:
    query = f"repos/{repo}/actions/runs/{run}/jobs?per_page=100"
    out = gh(["api", "--paginate", query, "--jq", ".jobs[] | {id, name, conclusion}"])
    return [json.loads(line) for line in out.splitlines()]


def pick_jobs(jobs_by_run: dict[int, list[dict]], runs_per_job: int) -> PickedJobs:
    """Take the newest passed runs of each test job, because a failed job can stop before its last test.

    The jobs of the newest run that passed in no run are named, because their tests are missing.
    """
    picked: dict[str, list[PickedJob]] = defaultdict(list)
    names_of_newest_run: set[str] = set()
    for run in sorted(jobs_by_run, reverse=True):
        test_jobs = [job for job in jobs_by_run[run] if TEST_JOB.match(job["name"]) and job["conclusion"] != "skipped"]
        names_of_newest_run = names_of_newest_run or {job["name"] for job in test_jobs}
        for job in test_jobs:
            name = job["name"]
            if job["conclusion"] == "success" and len(picked[name]) < runs_per_job:
                picked[name].append(PickedJob(run=run, job_id=job["id"], name=name))
    return PickedJobs(
        jobs=[job for jobs in picked.values() for job in jobs],
        never_passed=sorted(name for name in names_of_newest_run if not picked[name]),
    )


def download_log(repo: str, job_id: int) -> str:
    command = ["api", f"repos/{repo}/actions/jobs/{job_id}/logs"]
    try:
        return gh([*command, "--allow-escape-sequences"])
    except RuntimeError as exc:
        # An older gh returns the raw log without the flag and refuses the flag.
        if "unknown flag" not in str(exc):
            raise
        return gh(command)


def read_log(repo: str, job: PickedJob, cache: Path) -> str:
    path = cache / "joblogs" / f"{job.job_id}.log"
    if not path.exists():
        text = download_log(repo, job.job_id)
        if not text:
            raise RuntimeError(f"GitHub returned an empty log for {job.name} in run {job.run}; run the script again")
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".partial")
        partial.write_text(text, encoding="utf-8")
        partial.replace(path)
    return path.read_text(encoding="utf-8", errors="replace")


def _timestamp(stamp: str) -> float:
    return dt.datetime.fromisoformat(stamp).timestamp()


def _file(test: str) -> str:
    return test.split("::", maxsplit=1)[0]


def _scope(test: str) -> str:
    """Return the class of a test, or the file of a test outside a class."""
    return test.split("[", maxsplit=1)[0].rsplit("::", maxsplit=1)[0]


def parse_log(job: str, run: int, text: str) -> JobTimes:
    """Read the time of each test from the result lines of a job log.

    The first result of a worker also contains the start of the containers, so it counts as start time.

    Raises:
        ValueError: If the log has no test results.

    """
    session_start: float | None = None
    last_result: dict[str, tuple[float, str]] = {}
    start_seconds = 0.0
    first_tests: set[str] = set()
    gaps: list[tuple[str, float, bool]] = []

    for line in text.splitlines():
        stamp, _, message = ANSI.sub("", line).lstrip("\ufeff").partition(" ")
        if session_start is None:
            if "test session starts" in message:
                session_start = _timestamp(stamp)
            continue
        match = XDIST_RESULT.match(message) or SINGLE_PROCESS_RESULT.match(message)
        if match is None:
            continue
        now = _timestamp(stamp)
        test = match["test"]
        worker = match.groupdict().get("worker") or SINGLE_PROCESS
        if worker in last_result:
            previous, previous_test = last_result[worker]
            gaps.append((test, now - previous, _scope(test) != _scope(previous_test)))
        else:
            start_seconds += now - session_start
            first_tests.add(test)
        last_result[worker] = (now, test)

    if not last_result:
        raise ValueError(f"no test results in the log of {job} in run {run}")
    workers = len(last_result)
    return JobTimes(
        job=job,
        run=run,
        workers=workers,
        start_seconds=start_seconds / workers,
        first_tests=frozenset(first_tests),
        results=[
            TestTime(test=test, machine_seconds=seconds / workers, first_in_scope=first)
            for test, seconds, first in gaps
        ],
    )


def _sum_per_job(jobs: Iterable[JobTimes], key: Callable[[TestTime], str | None]) -> dict[str, list[float]]:
    """Add up the times that share a key in each job, and return one total per job."""
    totals: dict[str, list[float]] = defaultdict(list)
    for job in jobs:
        in_job: dict[str, float] = defaultdict(float)
        for result in job.results:
            name = key(result)
            if name is not None:
                in_job[name] += result.machine_seconds
        for name, seconds in in_job.items():
            totals[name].append(seconds)
    return totals


def _suite(job: str) -> str:
    return job.split(" (", maxsplit=1)[0]


def _newest_jobs(jobs: Iterable[JobTimes]) -> list[JobTimes]:
    newest: dict[str, JobTimes] = {}
    for job in jobs:
        if job.job not in newest or job.run > newest[job.job].run:
            newest[job.job] = job
    return list(newest.values())


def median_test_times(jobs: Sequence[JobTimes]) -> dict[str, float]:
    """Return the median time of each test that the newest run of a job still has, slowest first."""
    in_newest_run = {test for job in _newest_jobs(jobs) for test in job.tests}
    seconds: dict[str, list[float]] = defaultdict(list)
    for job in jobs:
        for result in job.results:
            if result.test in in_newest_run:
                seconds[result.test].append(result.machine_seconds)
    times = {test: statistics.median(values) for test, values in seconds.items()}
    return dict(sorted(times.items(), key=lambda item: -item[1]))


def _sum_per_file(times: dict[str, float]) -> dict[str, float]:
    files: dict[str, float] = defaultdict(float)
    for test, seconds in times.items():
        files[_file(test)] += seconds
    return files


def _suite_of_file(jobs: Iterable[JobTimes]) -> dict[str, str]:
    return {file: _suite(job.job) for job in jobs for file in job.files}


def _suite_minutes(jobs: Sequence[JobTimes]) -> dict[str, float]:
    suites: dict[str, float] = defaultdict(float)
    for newest in _newest_jobs(jobs):
        starts = [job.start_seconds for job in jobs if job.job == newest.job]
        suites[_suite(newest.job)] += statistics.median(starts) / 60
    suite_of_file = _suite_of_file(jobs)
    for file, seconds in _sum_per_file(median_test_times(jobs)).items():
        suites[suite_of_file[file]] += seconds / 60
    return suites


def slowest_files(current: Sequence[JobTimes], previous: Sequence[JobTimes]) -> list[FileTime]:
    times = median_test_times(current)
    earlier = _sum_per_file(median_test_times(previous))
    first_tests = _sum_per_job(current, lambda r: r.file if r.first_in_scope else None)
    job_of_file = {file: job for job in sorted(current, key=lambda job: job.run) for file in job.files}
    tests_of_file: dict[str, list[SlowTest]] = defaultdict(list)
    for test, seconds in times.items():
        file, name = test.split("::", maxsplit=1)
        tests_of_file[file].append({"test": name, "machine_seconds": round(seconds, 1)})

    rows: list[FileTime] = [
        {
            "file": file,
            "job": job_of_file[file].job,
            "workers": job_of_file[file].workers,
            "machine_seconds": round(seconds, 1),
            "previous_machine_seconds": round(earlier[file], 1) if file in earlier else None,
            "first_test_seconds": round(statistics.median(first_tests[file]), 1) if file in first_tests else None,
            "tests": len(tests_of_file[file]),
            "slowest_tests": tests_of_file[file][:SLOWEST_TESTS_PER_FILE],
        }
        for file, seconds in _sum_per_file(times).items()
    ]
    return sorted(rows, key=lambda row: -row["machine_seconds"])


def _timed_in_every_run(jobs: Iterable[JobTimes]) -> set[str]:
    """Return the tests that have a time in every run of their file, so that the runs add up the same tests."""
    runs_of_file = Counter(file for job in jobs for file in job.files)
    runs_of_test = Counter(r.test for job in jobs for r in job.results)
    return {test for test, runs in runs_of_test.items() if runs == runs_of_file[_file(test)]}


def _slower_tests(times: dict[str, float], earlier: dict[str, float]) -> dict[str, list[SlowerTest]]:
    """Return the tests of each file that take more time than before, largest increase first."""
    slower: dict[str, list[SlowerTest]] = defaultdict(list)
    for test in sorted(times.keys() & earlier.keys(), key=lambda test: earlier[test] - times[test]):
        if times[test] > earlier[test]:
            file, name = test.split("::", maxsplit=1)
            slower[file].append(
                {
                    "test": name,
                    "machine_seconds": round(times[test], 1),
                    "previous_machine_seconds": round(earlier[test], 1),
                }
            )
    return slower


def slower_files(current: Sequence[JobTimes], previous: Sequence[JobTimes]) -> list[SlowerFile]:
    """Find the files whose fastest run is slower than their slowest earlier run, over the tests that both ran."""
    common = _timed_in_every_run(current) & _timed_in_every_run(previous)
    job_of_file = {file: job.job for job in sorted(current, key=lambda job: job.run) for file in job.files}
    earlier = _sum_per_job(previous, lambda r: r.file if r.test in common else None)
    slower_tests = _slower_tests(median_test_times(current), median_test_times(previous))
    rows: list[SlowerFile] = [
        {
            "file": file,
            "job": job_of_file[file],
            "machine_seconds": round(statistics.median(seconds), 1),
            "previous_machine_seconds": round(statistics.median(earlier[file]), 1),
            "slower_tests": slower_tests[file][:SLOWEST_TESTS_PER_FILE],
        }
        for file, seconds in _sum_per_job(current, lambda r: r.file if r.test in common else None).items()
        if min(len(seconds), len(earlier[file])) >= MIN_RUNS_TO_COMPARE
        and min(seconds) - max(earlier[file]) >= MIN_SLOWER_SECONDS
    ]
    return sorted(rows, key=lambda row: row["previous_machine_seconds"] - row["machine_seconds"])


def new_tests(current: Sequence[JobTimes], previous: Sequence[JobTimes]) -> list[NewTests]:
    earlier = {test for job in previous for test in job.tests}
    new = {test: seconds for test, seconds in median_test_times(current).items() if test not in earlier}
    tests_of_file = Counter(_file(test) for test in new)
    rows: list[NewTests] = [
        {"file": file, "tests": tests_of_file[file], "machine_seconds": round(seconds, 1)}
        for file, seconds in _sum_per_file(new).items()
    ]
    return sorted(rows, key=lambda row: -row["machine_seconds"])


def _suite_times(
    current: Sequence[JobTimes], previous: Sequence[JobTimes], new: list[NewTests]
) -> dict[str, SuiteTime]:
    earlier = _suite_minutes(previous)
    suite_of_file = _suite_of_file(current)
    new_minutes: dict[str, float] = defaultdict(float)
    for row in new:
        new_minutes[suite_of_file[row["file"]]] += row["machine_seconds"] / 60
    return {
        suite: {
            "machine_minutes": round(minutes, 1),
            "previous_machine_minutes": round(earlier[suite], 1) if suite in earlier else None,
            "new_test_minutes": round(new_minutes[suite], 1) if suite in earlier else None,
        }
        for suite, minutes in sorted(_suite_minutes(current).items())
    }


def build_report(
    current: Sequence[JobTimes], previous: Sequence[JobTimes], top: int, never_passed: Iterable[str] = ()
) -> Report:
    """Build the report. A suite with a job that never passed is not compared, because its tests are missing."""
    never_passed = sorted(set(never_passed))
    incomplete = {_suite(job) for job in never_passed}
    comparable_now = [job for job in current if _suite(job.job) not in incomplete]
    comparable_before = [job for job in previous if _suite(job.job) not in incomplete]
    new = new_tests(comparable_now, comparable_before)
    return {
        "never_passed": never_passed,
        "suites": _suite_times(current, comparable_before, new),
        "new_tests": new[:top] if previous else None,
        "slower_files": slower_files(comparable_now, comparable_before)[:top] if previous else None,
        "slowest_files": slowest_files(current, previous)[:top],
    }


def times_of_all_tests(current: Sequence[JobTimes], previous: Sequence[JobTimes]) -> dict[str, dict[str, float | None]]:
    earlier = median_test_times(previous)
    return {
        test: {
            "machine_seconds": round(seconds, 1),
            "previous_machine_seconds": round(earlier[test], 1) if test in earlier else None,
        }
        for test, seconds in median_test_times(current).items()
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default="opsmill/infrahub")
    ap.add_argument("--branch", default="develop")
    ap.add_argument("--days", type=int, default=7, help="length of the window in days")
    ap.add_argument("--runs", type=int, default=3, help="passed runs to read per job, on each side of the comparison")
    ap.add_argument("--top", type=int, default=20, help="longest list in the report")
    ap.add_argument("--cache", type=Path, default=Path.home() / "ci-cache")
    args = ap.parse_args()

    today = dt.datetime.now(tz=dt.UTC).date()
    window_start = today - dt.timedelta(days=args.days)
    cache = args.cache / args.repo.replace("/", "-") / "test-times"

    def times(since: dt.date, until: dt.date) -> tuple[list[JobTimes], list[str]]:
        runs = list_runs(args.repo, args.branch, since, until)
        with ThreadPoolExecutor(DOWNLOAD_THREADS) as pool:
            jobs_by_run = dict(zip(runs, pool.map(lambda run: list_jobs(args.repo, run), runs), strict=True))
            picked = pick_jobs(jobs_by_run, runs_per_job=args.runs)
            print(f"[collect] {len(picked.jobs)} jobs from {len(runs)} runs in {since}..{until}", file=sys.stderr)
            parsed = pool.map(lambda job: parse_log(job.name, job.run, read_log(args.repo, job, cache)), picked.jobs)
            return list(parsed), picked.never_passed

    earlier_start = window_start - dt.timedelta(days=EARLIER_WINDOWS * args.days)
    with ThreadPoolExecutor(2) as pool:
        current_times = pool.submit(times, window_start, today)
        previous_times = pool.submit(times, earlier_start, window_start - dt.timedelta(days=1))
        current, never_passed = current_times.result()
        previous, never_passed_before = previous_times.result()
    if not current:
        print(f"[collect] no passed test job on {args.branch} since {window_start}", file=sys.stderr)
        return 1

    report = {
        "branch": args.branch,
        "window": {"since": window_start.isoformat(), "until": today.isoformat()},
        "runs": sorted({job.run for job in current}, reverse=True),
        "previous_runs": sorted({job.run for job in previous}, reverse=True),
        **build_report(
            current=current, previous=previous, top=args.top, never_passed=[*never_passed, *never_passed_before]
        ),
    }
    text = json.dumps(report, indent=1)
    (cache / f"{today.isoformat()}.json").write_text(text + "\n", encoding="utf-8")
    all_tests = times_of_all_tests(current, previous)
    (cache / f"{today.isoformat()}-tests.json").write_text(json.dumps(all_tests, indent=1) + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
