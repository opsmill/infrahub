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
from collections import defaultdict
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
class TestTime:
    __test__ = False

    test: str
    machine_seconds: float
    first_in_scope: bool

    @property
    def file(self) -> str:
        return self.test.split("::", maxsplit=1)[0]


@dataclass(frozen=True)
class JobTimes:
    job: str
    run: int
    workers: int
    start_seconds: float
    results: list[TestTime]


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


class SlowerFile(TypedDict):
    file: str
    job: str
    machine_seconds: float
    previous_machine_seconds: float


class SuiteTime(TypedDict):
    machine_minutes: float
    previous_machine_minutes: float | None
    new_test_minutes: float | None


class Report(TypedDict):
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


def pick_jobs(jobs_by_run: dict[int, list[dict]], runs_per_job: int) -> list[PickedJob]:
    """Take the newest passed runs of each test job, because a failed job can stop before its last test."""
    picked: dict[str, list[PickedJob]] = defaultdict(list)
    for run in sorted(jobs_by_run, reverse=True):
        for job in jobs_by_run[run]:
            name = job["name"]
            if TEST_JOB.match(name) and job["conclusion"] == "success" and len(picked[name]) < runs_per_job:
                picked[name].append(PickedJob(run=run, job_id=job["id"], name=name))
    return [job for jobs in picked.values() for job in jobs]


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
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return path.read_text(encoding="utf-8", errors="replace")


def _timestamp(stamp: str) -> float:
    return dt.datetime.fromisoformat(stamp).timestamp()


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
    gaps: list[tuple[str, float, bool]] = []

    for line in text.splitlines():
        stamp, _, raw = line.lstrip("\ufeff").partition(" ")
        message = ANSI.sub("", raw)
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
        last_result[worker] = (now, test)

    if not last_result:
        raise ValueError(f"no test results in the log of {job} in run {run}")
    workers = len(last_result)
    return JobTimes(
        job=job,
        run=run,
        workers=workers,
        start_seconds=start_seconds / workers,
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


def _suite_minutes(jobs: Iterable[JobTimes]) -> dict[str, float]:
    by_job: dict[str, list[float]] = defaultdict(list)
    for job in jobs:
        by_job[job.job].append(job.start_seconds + sum(r.machine_seconds for r in job.results))
    suites: dict[str, float] = defaultdict(float)
    for name, seconds in by_job.items():
        suites[_suite(name)] += statistics.median(seconds) / 60
    return dict(suites)


def median_test_times(jobs: Iterable[JobTimes]) -> dict[str, float]:
    """Return the median time of each test, slowest first."""
    times = {test: statistics.median(seconds) for test, seconds in _sum_per_job(jobs, lambda r: r.test).items()}
    return dict(sorted(times.items(), key=lambda item: -item[1]))


def slowest_files(current: Sequence[JobTimes], previous: Sequence[JobTimes]) -> list[FileTime]:
    earlier = _sum_per_job(previous, lambda r: r.file)
    first_tests = _sum_per_job(current, lambda r: r.file if r.first_in_scope else None)
    job_of_file = {r.file: job for job in current for r in job.results}
    tests_of_file: dict[str, list[SlowTest]] = defaultdict(list)
    for test, seconds in median_test_times(current).items():
        file, name = test.split("::", maxsplit=1)
        tests_of_file[file].append({"test": name, "machine_seconds": round(seconds, 1)})

    rows: list[FileTime] = [
        {
            "file": file,
            "job": job_of_file[file].job,
            "workers": job_of_file[file].workers,
            "machine_seconds": round(statistics.median(seconds), 1),
            "previous_machine_seconds": round(statistics.median(earlier[file]), 1) if file in earlier else None,
            "first_test_seconds": round(statistics.median(first_tests[file]), 1) if file in first_tests else None,
            "tests": len(tests_of_file[file]),
            "slowest_tests": tests_of_file[file][:SLOWEST_TESTS_PER_FILE],
        }
        for file, seconds in _sum_per_job(current, lambda r: r.file).items()
    ]
    return sorted(rows, key=lambda row: -row["machine_seconds"])


def slower_files(current: Sequence[JobTimes], previous: Sequence[JobTimes]) -> list[SlowerFile]:
    """Find the files whose fastest run is slower than their slowest earlier run, over the tests that both ran."""
    common = {r.test for job in current for r in job.results} & {r.test for job in previous for r in job.results}
    job_of_file = {r.file: job.job for job in current for r in job.results}
    earlier = _sum_per_job(previous, lambda r: r.file if r.test in common else None)
    rows: list[SlowerFile] = [
        {
            "file": file,
            "job": job_of_file[file],
            "machine_seconds": round(statistics.median(seconds), 1),
            "previous_machine_seconds": round(statistics.median(earlier[file]), 1),
        }
        for file, seconds in _sum_per_job(current, lambda r: r.file if r.test in common else None).items()
        if min(seconds) - max(earlier[file]) >= MIN_SLOWER_SECONDS
    ]
    return sorted(rows, key=lambda row: row["previous_machine_seconds"] - row["machine_seconds"])


def new_tests(current: Sequence[JobTimes], previous: Sequence[JobTimes]) -> list[NewTests]:
    earlier = {r.test for job in previous for r in job.results}
    names: dict[str, set[str]] = defaultdict(set)
    for job in current:
        for result in job.results:
            if result.test not in earlier:
                names[result.file].add(result.test)
    totals = _sum_per_job(current, lambda r: r.file if r.test not in earlier else None)
    rows: list[NewTests] = [
        {"file": file, "tests": len(names[file]), "machine_seconds": round(statistics.median(seconds), 1)}
        for file, seconds in totals.items()
    ]
    return sorted(rows, key=lambda row: -row["machine_seconds"])


def build_report(current: Sequence[JobTimes], previous: Sequence[JobTimes], top: int) -> Report:
    earlier_minutes = _suite_minutes(previous)
    new = new_tests(current, previous) if previous else None
    new_minutes: dict[str, float] = defaultdict(float)
    suite_of_file = {r.file: _suite(job.job) for job in current for r in job.results}
    for row in new or []:
        new_minutes[suite_of_file[row["file"]]] += row["machine_seconds"] / 60
    return {
        "suites": {
            suite: {
                "machine_minutes": round(minutes, 1),
                "previous_machine_minutes": round(earlier_minutes[suite], 1) if suite in earlier_minutes else None,
                "new_test_minutes": round(new_minutes[suite], 1) if previous else None,
            }
            for suite, minutes in sorted(_suite_minutes(current).items())
        },
        "new_tests": new[:top] if new is not None else None,
        "slower_files": slower_files(current, previous)[:top] if previous else None,
        "slowest_files": slowest_files(current, previous)[:top],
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

    def times(since: dt.date, until: dt.date) -> list[JobTimes]:
        runs = list_runs(args.repo, args.branch, since, until)
        with ThreadPoolExecutor(DOWNLOAD_THREADS) as pool:
            jobs_by_run = dict(zip(runs, pool.map(lambda run: list_jobs(args.repo, run), runs), strict=True))
            picked = pick_jobs(jobs_by_run, runs_per_job=args.runs)
            print(f"[collect] {len(picked)} jobs from {len(runs)} runs in {since}..{until}", file=sys.stderr)
            return list(pool.map(lambda job: parse_log(job.name, job.run, read_log(args.repo, job, cache)), picked))

    earlier_start = window_start - dt.timedelta(days=EARLIER_WINDOWS * args.days)
    with ThreadPoolExecutor(2) as pool:
        current_times = pool.submit(times, window_start, today)
        previous_times = pool.submit(times, earlier_start, window_start - dt.timedelta(days=1))
        current, previous = current_times.result(), previous_times.result()
    if not current:
        print(f"[collect] no passed test job on {args.branch} since {window_start}", file=sys.stderr)
        return 1

    report = {
        "branch": args.branch,
        "window": {"since": window_start.isoformat(), "until": today.isoformat()},
        "runs": sorted({job.run for job in current}, reverse=True),
        "previous_runs": sorted({job.run for job in previous}, reverse=True),
        **build_report(current=current, previous=previous, top=args.top),
    }
    text = json.dumps(report, indent=1)
    (cache / f"{today.isoformat()}.json").write_text(text + "\n", encoding="utf-8")
    all_tests = {test: round(seconds, 1) for test, seconds in median_test_times(current).items()}
    (cache / f"{today.isoformat()}-tests.json").write_text(json.dumps(all_tests, indent=1) + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
