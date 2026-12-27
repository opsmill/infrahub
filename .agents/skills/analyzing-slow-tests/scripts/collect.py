#!/usr/bin/env python3
"""Rank the tests of a project by the CI time they take and compare them with earlier runs.

Reads GitHub Actions logs in which pytest prints one result line per test, with or without
pytest-xdist. The frame says which logs: it is a TOML file that names the repository, the branch, the
workflow and the test jobs, and the question that the numbers must answer. Without a complete frame
the script reads nothing.

The time of a test is the time since the previous result line of the same worker, so it covers the
teardown of the previous test and the setup and call of this one. All times are machine time: the
time of a worker divided by the workers of the job.

When the frame says that CI uploads its test results to Codecov, Codecov is the second source: the
report shows its time next to the time from the logs, and the commits in which a file became slower.

Only stdlib + the ``gh`` CLI (must be authenticated). Logs already on disk are not downloaded again.

Usage:
  collect.py [--frame FILE] [--days N] [--runs N] [--top N] [--cache DIR]

Prints the report as JSON. Outputs (under <cache>/<owner>-<name>/test-times/):
  <date>.json        the report
  <date>-tests.json  the time of every test, slowest first
  joblogs/           the downloaded logs
"""

from __future__ import annotations

import argparse
import datetime as dt
import functools
import json
import re
import statistics
import subprocess  # noqa: S404
import sys
import tomllib
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

from codecov_results import CodecovError, junit_name, read_seconds

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence

DEFAULT_FRAME = Path(".agents/slow-tests.toml")

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
OUTCOME = r"(?:PASSED|FAILED|SKIPPED|XFAIL|XPASS|ERROR)"
TEST = r"(?P<test>\S+\.py::.*?)"
PROGRESS = r"(?:\[\s*\d+(?:%|/\d+)\])?"
# A warning can stand behind the test. Only the parameters of a test can contain a space.
XDIST_RESULT = re.compile(
    rf"^\[(?P<worker>gw\d+)\]\s*{PROGRESS}\s*{OUTCOME}\s+(?P<test>\S+\.py::[^\s\[]+(?:\[.*\])?)(?:\s.*)?$"
)
SINGLE_PROCESS_RESULT = re.compile(rf"^{TEST}\s+{OUTCOME}(?:\s+\(.*\))?\s*{PROGRESS}\s*$")
# With ``pytest -s``, the output of a test stands between its name and its result.
SINGLE_PROCESS_TEST = re.compile(r"^(?P<test>\S+\.py::[^\s\[]+(?:\[.*?\])?)(?:\s|$)")
RESULT_AFTER_OUTPUT = re.compile(rf"^{OUTCOME}(?:\s+\(.*\))?\s*{PROGRESS}\s*$")
SINGLE_PROCESS = "single"

# How many windows before the current one are searched for runs to compare with.
EARLIER_WINDOWS = 4

# A smaller difference between two sets of runs is not reported, even when every run agrees.
MIN_SLOWER_SECONDS = 5.0

# One run cannot show whether a file is slower or the machine was.
MIN_RUNS_TO_COMPARE = 2

# Most runs to search on each side of the comparison for jobs that passed.
MAX_RUNS_SEARCHED = 30

# Codecov times are not used below this share of the time from the logs. With the setup and the teardown in
# them, they have about 98%.
MIN_CODECOV_SHARE = 0.9

SLOWEST_TESTS_PER_FILE = 3

DOWNLOAD_THREADS = 8
CODECOV_THREADS = 4


class FrameError(ValueError):
    """The frame is missing, incomplete or not usable."""


@dataclass(frozen=True)
class Frame:
    """The question that the numbers must answer, and where they come from."""

    question: str
    repo: str
    branch: str
    workflow: str
    event: str
    jobs: str
    codecov: bool
    days: int
    minimum_saving_minutes: float
    guides: list[str]
    deliver_to: str


@dataclass(frozen=True)
class PickedJob:
    run: int
    job_id: int
    name: str


@dataclass(frozen=True)
class PickedJobs:
    jobs: list[PickedJob]
    newest_run: dict[str, int]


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
    sessions: int = 1

    @property
    def tests(self) -> set[str]:
        return {r.test for r in self.results} | self.first_tests

    @property
    def files(self) -> set[str]:
        return {_file(test) for test in self.tests}


@dataclass(frozen=True)
class Period:
    """The passed jobs of a period, the newest run that has each job, passed or failed, and the commit of each run."""

    jobs: list[JobTimes]
    newest_run: dict[str, int]
    commits: dict[int, str] = field(default_factory=dict)

    @property
    def never_passed(self) -> list[str]:
        return sorted(self.newest_run.keys() - {job.job for job in self.jobs})

    def without_suites(self, suites: set[str]) -> list[JobTimes]:
        return [job for job in self.jobs if _suite(job.job) not in suites]


@dataclass(frozen=True)
class CodecovTimes:
    """The times that Codecov has for the tests that the logs timed."""

    current: list[JobTimes]
    previous: list[JobTimes]


NO_CODECOV_TIMES = CodecovTimes(current=[], previous=[])


class SlowTest(TypedDict):
    test: str
    machine_seconds: float


class FileTime(TypedDict):
    file: str
    job: str
    workers: int
    machine_seconds: float
    previous_machine_seconds: float | None
    codecov_machine_seconds: float | None
    first_test_seconds: float | None
    tests: int
    slowest_tests: list[SlowTest]


class NewTests(TypedDict):
    file: str
    tests: int
    machine_seconds: float
    codecov_machine_seconds: float | None


class SlowerTest(TypedDict):
    test: str
    machine_seconds: float
    previous_machine_seconds: float


class SlowerFile(TypedDict):
    file: str
    job: str
    machine_seconds: float
    previous_machine_seconds: float
    codecov_machine_seconds: float | None
    previous_codecov_machine_seconds: float | None
    became_slower_in: str | None
    slower_tests: list[SlowerTest]


class SuiteTime(TypedDict):
    machine_minutes: float
    previous_machine_minutes: float | None
    new_test_minutes: float | None
    removed_test_minutes: float | None


class Report(TypedDict):
    warnings: list[str]
    suites: dict[str, SuiteTime]
    new_tests: list[NewTests] | None
    slower_files: list[SlowerFile] | None
    slowest_files: list[FileTime]


def load_frame(path: Path) -> Frame:
    """Read the frame of the analysis.

    Raises:
        FrameError: If the file does not exist or is not TOML, or a field is missing, empty, unknown or not usable.

    """
    try:
        values = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FrameError(f"{path} does not exist") from exc
    except tomllib.TOMLDecodeError as exc:
        raise FrameError(f"{path} is not valid TOML: {exc}") from exc

    names = [field.name for field in fields(Frame)]
    missing = [name for name in names if name not in values or not str(values[name]).strip()]
    unknown = sorted(values.keys() - set(names))
    if missing:
        raise FrameError(f"{path} is missing: {', '.join(missing)}")
    if unknown:
        raise FrameError(f"{path} has fields that are unknown: {', '.join(unknown)}")

    frame = Frame(**values)
    for name in ("question", "repo", "branch", "workflow", "event", "jobs", "deliver_to"):
        if not isinstance(values[name], str):
            raise FrameError(f"{path}: {name} must be text")
    if not isinstance(frame.codecov, bool):
        raise FrameError(f"{path}: codecov must be true or false")
    if type(frame.days) is not int or frame.days < 1:
        raise FrameError(f"{path}: days must be a whole number of at least 1")
    if type(frame.minimum_saving_minutes) not in {int, float}:
        raise FrameError(f"{path}: minimum_saving_minutes must be a number")
    if not isinstance(frame.guides, list):
        raise FrameError(f"{path}: guides must be a list of paths, or [] when the project has none")
    try:
        re.compile(frame.jobs)
    except re.error as exc:
        raise FrameError(f"{path}: jobs is not a valid regular expression: {exc}") from exc
    return frame


def gh(args: list[str]) -> str:
    """Run a ``gh`` command and return its output.

    Raises:
        RuntimeError: If the command fails.

    """
    res = subprocess.run(["gh", *args], capture_output=True, text=True, errors="replace", check=False)  # noqa: S603, S607
    if res.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}... failed: {res.stderr.strip()[:300]}")
    return res.stdout


def list_runs(frame: Frame, since: dt.date, until: dt.date) -> dict[int, str]:
    """Return the newest finished CI runs of a branch with their commits, without the cancelled runs."""
    query = (
        f"repos/{frame.repo}/actions/workflows/{frame.workflow}/runs"
        f"?branch={frame.branch}&event={frame.event}&status=completed"
        f"&created={since.isoformat()}..{until.isoformat()}&per_page={MAX_RUNS_SEARCHED}"
    )
    out = gh(["api", query, "--jq", r'.workflow_runs[] | select(.conclusion != "cancelled") | "\(.id) \(.head_sha)"'])
    return {int(run): commit for run, commit in (line.split() for line in out.splitlines())}


def list_jobs(repo: str, run: int) -> list[dict]:
    query = f"repos/{repo}/actions/runs/{run}/jobs?per_page=100"
    out = gh(["api", "--paginate", query, "--jq", ".jobs[] | {id, name, conclusion}"])
    return [json.loads(line) for line in out.splitlines()]


def pick_jobs(jobs_by_run: dict[int, list[dict]], runs_per_job: int, test_jobs: re.Pattern[str]) -> PickedJobs:
    """Take the newest passed runs of each test job, because a failed job can stop before its last test.

    The newest run of a suite says which jobs the suite has. A push can start the jobs of one suite only.
    """
    newest_run: dict[str, int] = {}
    picked: dict[str, list[PickedJob]] = defaultdict(list)
    for run in sorted(jobs_by_run, reverse=True):
        started = [job for job in jobs_by_run[run] if test_jobs.search(job["name"]) and job["conclusion"] != "skipped"]
        known_suites = {_suite(name) for name in newest_run}
        newest_run |= {job["name"]: run for job in started if _suite(job["name"]) not in known_suites}
        for job in started:
            name = job["name"]
            if name in newest_run and job["conclusion"] == "success" and len(picked[name]) < runs_per_job:
                picked[name].append(PickedJob(run=run, job_id=job["id"], name=name))
    return PickedJobs(jobs=[job for jobs in picked.values() for job in jobs], newest_run=newest_run)


def download_log(repo: str, job_id: int) -> str:
    command = ["api", f"repos/{repo}/actions/jobs/{job_id}/logs"]
    try:
        return gh([*command, "--allow-escape-sequences"])
    except RuntimeError as exc:
        # An older gh returns the raw log without the flag and refuses the flag.
        if "unknown flag" not in str(exc):
            raise
        return gh(command)


def read_log(repo: str, job: PickedJob, cache: Path) -> str | None:
    """Return the log of a job, or nothing when GitHub has deleted it.

    Raises:
        RuntimeError: If the download fails for another reason, or the log is empty.

    """
    path = cache / "joblogs" / f"{job.job_id}.log"
    if not path.exists():
        try:
            text = download_log(repo, job.job_id)
        except RuntimeError as exc:
            if "HTTP 404" in str(exc) or "HTTP 410" in str(exc):
                return None
            raise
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


def _result_lines(lines: Iterable[tuple[str, str]]) -> Iterator[tuple[float, str, str]]:
    """Yield the time, the worker and the test of each result in the log lines of a job."""
    unfinished_test: str | None = None
    for stamp, message in lines:
        match = XDIST_RESULT.match(message) or SINGLE_PROCESS_RESULT.match(message)
        if match is not None:
            yield _timestamp(stamp), match.groupdict().get("worker") or SINGLE_PROCESS, match["test"]
            unfinished_test = None
        elif unfinished_test is not None and RESULT_AFTER_OUTPUT.match(message):
            yield _timestamp(stamp), SINGLE_PROCESS, unfinished_test
            unfinished_test = None
        elif (started := SINGLE_PROCESS_TEST.match(message)) is not None:
            unfinished_test = started["test"]


def parse_log(job: str, run: int, text: str) -> JobTimes:
    """Read the time of each test from the result lines of a job log.

    The first result of a worker also contains what the worker starts once, such as containers, so it counts as
    start time.

    Raises:
        ValueError: If the log has no test results.

    """
    lines: list[tuple[str, str]] = []
    for line in text.splitlines():
        stamp, _, message = ANSI.sub("", line).lstrip("\ufeff").partition(" ")
        lines.append((stamp, message))
    sessions = [index for index, (_, message) in enumerate(lines) if "test session starts" in message]

    last_result: dict[str, tuple[float, str]] = {}
    start_seconds = 0.0
    first_tests: set[str] = set()
    gaps: list[tuple[str, float, bool]] = []
    for now, worker, test in _result_lines(lines[sessions[0] :] if sessions else []):
        if worker in last_result:
            previous, previous_test = last_result[worker]
            gaps.append((test, now - previous, _scope(test) != _scope(previous_test)))
        else:
            start_seconds += now - _timestamp(lines[sessions[0]][0])
            first_tests.add(test)
        last_result[worker] = (now, test)

    if not last_result:
        raise ValueError(f"no test results in the log of {job} in run {run}; check the jobs that the frame names")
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
        sessions=len(sessions),
    )


def _sum_per_run(jobs: Iterable[JobTimes], key: Callable[[TestTime], str | None]) -> dict[str, list[float]]:
    """Add up the times that share a key in each run, and return one total per run.

    A test that several jobs of a run repeat counts once.
    """
    times: dict[tuple[str, int], dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for job in jobs:
        for result in job.results:
            name = key(result)
            if name is not None:
                times[name, job.run][result.test].append(result.machine_seconds)
    totals: dict[str, list[float]] = defaultdict(list)
    for (name, _), tests in times.items():
        totals[name].append(sum(statistics.median(seconds) for seconds in tests.values()))
    return totals


def _suite(job: str) -> str:
    return job.split(" (", maxsplit=1)[0]


def _newest_jobs(jobs: Iterable[JobTimes]) -> list[JobTimes]:
    newest: dict[str, JobTimes] = {}
    for job in jobs:
        if job.job not in newest or job.run > newest[job.job].run:
            newest[job.job] = job
    return list(newest.values())


def _current_tests(jobs: Sequence[JobTimes]) -> set[str]:
    """Return the tests that the newest run of each job has.

    When a job is missing from the newest run of its suite, the tests of the newest complete run count too, because
    CI can have moved them to the missing job.
    """
    jobs_of_suite: dict[str, set[str]] = defaultdict(set)
    jobs_of_run: dict[tuple[str, int], set[str]] = defaultdict(set)
    for job in jobs:
        jobs_of_suite[_suite(job.job)].add(job.job)
        jobs_of_run[_suite(job.job), job.run].add(job.job)
    newest_complete_run: dict[str, int] = {}
    for (suite, run), names in jobs_of_run.items():
        if names == jobs_of_suite[suite]:
            newest_complete_run[suite] = max(run, newest_complete_run.get(suite, run))
    complete = [job for job in jobs if newest_complete_run.get(_suite(job.job)) == job.run]
    return {test for job in [*_newest_jobs(jobs), *complete] for test in job.tests}


def _median_times(jobs: Iterable[JobTimes]) -> dict[str, float]:
    seconds: dict[str, list[float]] = defaultdict(list)
    for job in jobs:
        for result in job.results:
            seconds[result.test].append(result.machine_seconds)
    return {test: statistics.median(values) for test, values in seconds.items()}


def median_test_times(jobs: Sequence[JobTimes]) -> dict[str, float]:
    """Return the median time of each current test, slowest first."""
    current = _current_tests(jobs)
    times = {test: seconds for test, seconds in _median_times(jobs).items() if test in current}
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


def _codecov_per_test(tests: Iterable[str], codecov: Iterable[JobTimes]) -> dict[str, float]:
    """Return the Codecov time of each test, for the files of which Codecov has every test."""
    tests = list(tests)
    seconds = _median_times(codecov)
    incomplete = {_file(test) for test in tests if test not in seconds}
    return {test: seconds[test] for test in tests if _file(test) not in incomplete}


def _seconds_to_rank(row: FileTime | NewTests) -> float:
    """Return the Codecov time when there is one, because the logs charge a pause of the worker to a test."""
    codecov = row["codecov_machine_seconds"]
    return row["machine_seconds"] if codecov is None else codecov


def slowest_files(
    current: Sequence[JobTimes], previous: Sequence[JobTimes], codecov: CodecovTimes = NO_CODECOV_TIMES
) -> list[FileTime]:
    times = median_test_times(current)
    earlier = _sum_per_file(median_test_times(previous))
    codecov_times = _codecov_per_test(times, codecov.current)
    codecov_files = _sum_per_file(codecov_times)
    first_tests = _sum_per_run(current, lambda r: r.file if r.first_in_scope else None)
    first_tests |= _sum_per_run(
        codecov.current, lambda r: r.file if r.first_in_scope and r.file in codecov_files else None
    )
    job_of_file = _job_of_file(current)
    tests_of_file: dict[str, list[SlowTest]] = defaultdict(list)
    for test, seconds in sorted((times | codecov_times).items(), key=lambda item: -item[1]):
        file, name = test.split("::", maxsplit=1)
        tests_of_file[file].append({"test": name, "machine_seconds": round(seconds, 1)})

    rows: list[FileTime] = [
        {
            "file": file,
            "job": job_of_file[file].job,
            "workers": job_of_file[file].workers,
            "machine_seconds": round(seconds, 1),
            "previous_machine_seconds": round(earlier[file], 1) if file in earlier else None,
            "codecov_machine_seconds": round(codecov_files[file], 1) if file in codecov_files else None,
            "first_test_seconds": round(statistics.median(first_tests[file]), 1) if file in first_tests else None,
            "tests": len(tests_of_file[file]),
            "slowest_tests": tests_of_file[file][:SLOWEST_TESTS_PER_FILE],
        }
        for file, seconds in _sum_per_file(times).items()
    ]
    return sorted(rows, key=_seconds_to_rank, reverse=True)


def _timed_in_every_run(jobs: Iterable[JobTimes]) -> set[tuple[str, bool]]:
    """Return the tests that have a time in every run of their file, so that the runs add up the same tests.

    The first test of a class pays for the setup, so a test counts only when it was the first in every run or in none.
    """
    runs_of_file: dict[str, set[int]] = defaultdict(set)
    runs_of_test: dict[tuple[str, bool], set[int]] = defaultdict(set)
    for job in jobs:
        for file in job.files:
            runs_of_file[file].add(job.run)
        for result in job.results:
            runs_of_test[result.test, result.first_in_scope].add(job.run)
    return {key for key, runs in runs_of_test.items() if runs == runs_of_file[_file(key[0])]}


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


def _times_per_run(
    current: Sequence[JobTimes], previous: Sequence[JobTimes]
) -> dict[str, tuple[list[float], list[float]]]:
    """Return the time of each file in every run, now and before, over the tests that both periods ran."""
    common = _timed_in_every_run(current) & _timed_in_every_run(previous)
    now = _sum_per_run(current, lambda r: r.file if (r.test, r.first_in_scope) in common else None)
    before = _sum_per_run(previous, lambda r: r.file if (r.test, r.first_in_scope) in common else None)
    return {file: (seconds, before[file]) for file, seconds in now.items()}


def _job_of_file(jobs: Iterable[JobTimes]) -> dict[str, JobTimes]:
    return {file: job for job in sorted(jobs, key=lambda job: job.run) for file in job.files}


def slower_files(
    current: Sequence[JobTimes], previous: Sequence[JobTimes], codecov: CodecovTimes = NO_CODECOV_TIMES
) -> list[SlowerFile]:
    """Find the files whose fastest run is slower than their slowest earlier run."""
    job_of_file = _job_of_file(current)
    codecov_files = {
        file: (round(statistics.median(now), 1), round(statistics.median(before), 1))
        for file, (now, before) in _times_per_run(codecov.current, codecov.previous).items()
    }
    slower_tests = _slower_tests(median_test_times(current), median_test_times(previous))
    rows: list[SlowerFile] = [
        {
            "file": file,
            "job": job_of_file[file].job,
            "machine_seconds": round(statistics.median(now), 1),
            "previous_machine_seconds": round(statistics.median(before), 1),
            "codecov_machine_seconds": codecov_files.get(file, (None, None))[0],
            "previous_codecov_machine_seconds": codecov_files.get(file, (None, None))[1],
            "became_slower_in": None,
            "slower_tests": slower_tests[file][:SLOWEST_TESTS_PER_FILE],
        }
        for file, (now, before) in _times_per_run(current, previous).items()
        if min(len(now), len(before)) >= MIN_RUNS_TO_COMPARE and min(now) - max(before) >= MIN_SLOWER_SECONDS
    ]
    return sorted(rows, key=lambda row: row["previous_machine_seconds"] - row["machine_seconds"])


def _times_without(jobs: Sequence[JobTimes], others: set[str]) -> dict[str, float]:
    return {test: seconds for test, seconds in median_test_times(jobs).items() if test not in others}


def _all_tests(jobs: Iterable[JobTimes]) -> set[str]:
    return {test for job in jobs for test in job.tests}


def new_tests(
    current: Sequence[JobTimes], previous: Sequence[JobTimes], codecov: CodecovTimes = NO_CODECOV_TIMES
) -> list[NewTests]:
    new = _times_without(current, _all_tests(previous))
    codecov_files = _sum_per_file(_codecov_per_test(new, codecov.current))
    tests_of_file = Counter(_file(test) for test in new)
    rows: list[NewTests] = [
        {
            "file": file,
            "tests": tests_of_file[file],
            "machine_seconds": round(seconds, 1),
            "codecov_machine_seconds": round(codecov_files[file], 1) if file in codecov_files else None,
        }
        for file, seconds in _sum_per_file(new).items()
    ]
    return sorted(rows, key=_seconds_to_rank, reverse=True)


def _minutes_per_suite(times: dict[str, float], jobs: Sequence[JobTimes]) -> dict[str, float]:
    suite_of_file = _suite_of_file(jobs)
    minutes: dict[str, float] = defaultdict(float)
    for test, seconds in times.items():
        minutes[suite_of_file[_file(test)]] += seconds / 60
    return minutes


def _suite_times(
    all_current: Sequence[JobTimes], current: Sequence[JobTimes], previous: Sequence[JobTimes]
) -> dict[str, SuiteTime]:
    earlier = _suite_minutes(previous)
    new = _minutes_per_suite(_times_without(current, _all_tests(previous)), current)
    removed = _minutes_per_suite(_times_without(previous, _current_tests(current)), previous)
    return {
        suite: {
            "machine_minutes": round(minutes, 1),
            "previous_machine_minutes": round(earlier[suite], 1) if suite in earlier else None,
            "new_test_minutes": round(new[suite], 1) if suite in earlier else None,
            "removed_test_minutes": round(removed[suite], 1) if suite in earlier else None,
        }
        for suite, minutes in sorted(_suite_minutes(all_current).items())
    }


def _missing_data(period: Period, when: str) -> list[str]:
    newest_passed: dict[str, int] = {}
    for job in period.jobs:
        newest_passed[job.job] = max(job.run, newest_passed.get(job.job, 0))
    return [
        *(f"{job} passed in no run {when}, so its suite is not compared" for job in period.never_passed),
        *(
            f"{job} did not pass in run {period.newest_run[job]} {when}, so tests added since run {run} can be missing"
            for job, run in sorted(newest_passed.items())
            if run < period.newest_run.get(job, 0)
        ),
    ]


def _repeated_tests(jobs: Iterable[JobTimes]) -> list[str]:
    """Name the jobs of one run that repeat the same tests, such as the versions of a matrix."""
    jobs_of_test: dict[tuple[int, str], set[str]] = defaultdict(set)
    for job in jobs:
        for test in job.tests:
            jobs_of_test[job.run, test].add(job.job)
    tests_of_jobs: dict[tuple[str, ...], set[str]] = defaultdict(set)
    for (_, test), names in jobs_of_test.items():
        if len(names) > 1:
            tests_of_jobs[tuple(sorted(names))].add(test)
    return [
        f"{', '.join(names)} run the same {len(tests)} tests, and each time counts for one of these jobs only"
        for names, tests in sorted(tests_of_jobs.items())
    ]


def _repeated_sessions(jobs: Iterable[JobTimes]) -> list[str]:
    return [
        f"{name} starts pytest more than once, and the time around each start counts for one test"
        for name in sorted({job.job for job in jobs if job.sessions > 1})
    ]


def _not_compared(current: Sequence[JobTimes], previous: Sequence[JobTimes]) -> list[str]:
    """Name the files that both periods ran, but that have too few runs or no test with a time in every run."""
    compared = {
        file
        for file, (now, before) in _times_per_run(current, previous).items()
        if min(len(now), len(before)) >= MIN_RUNS_TO_COMPARE
    }
    in_both = {_file(test) for test in _current_tests(current)} & {_file(test) for test in _all_tests(previous)}
    return [f"slower_files leaves out {file}: too few runs to compare" for file in sorted(in_both - compared)]


def _codecov_times(job: JobTimes, seconds: dict[tuple[str, str], float]) -> JobTimes:
    """Return the times that Codecov has for the tests that the log of a job timed."""
    results = [
        replace(result, machine_seconds=seconds[junit_name(result.test)] / job.workers)
        for result in job.results
        if junit_name(result.test) in seconds
    ]
    return replace(job, start_seconds=0.0, first_tests=frozenset(), results=results)


def _share_of_logs(codecov: Iterable[JobTimes], logs: Iterable[JobTimes]) -> float | None:
    """Return the Codecov time of the tests that both sources have, as a share of their time in the logs."""
    codecov_times, log_times = _median_times(codecov), _median_times(logs)
    in_logs = sum(log_times[test] for test in codecov_times)
    return sum(codecov_times.values()) / in_logs if in_logs else None


def _names(runs: Sequence[int]) -> str:
    return f"run{'s' if len(runs) > 1 else ''} {', '.join(str(run) for run in runs)}"


def read_codecov(
    period: Period, read: Callable[[int], dict[tuple[str, str], float]]
) -> tuple[list[JobTimes], list[str]]:
    """Read the Codecov times for the tests of a period, and the warnings about runs that have none to use.

    Raises:
        CodecovError: If Codecov cannot be read.

    """
    runs = sorted({job.run for job in period.jobs})
    with ThreadPoolExecutor(CODECOV_THREADS) as pool:
        seconds_of_run = dict(zip(runs, pool.map(read, runs), strict=True))

    times: list[JobTimes] = []
    without_results: list[int] = []
    low_shares: dict[int, float] = {}
    for run in runs:
        logs = [job for job in period.jobs if job.run == run]
        codecov = [_codecov_times(job, seconds_of_run[run]) for job in logs]
        share = _share_of_logs(codecov, logs)
        if share is None:
            without_results.append(run)
        elif share < MIN_CODECOV_SHARE:
            low_shares[run] = share
        else:
            times.extend(codecov)

    warnings: list[str] = []
    if without_results:
        warnings.append(f"Codecov has no results for the tests of {_names(without_results)}")
    if low_shares:
        warnings.append(
            f"Codecov is not used for {_names(list(low_shares))}: it has only "
            f"{statistics.median(low_shares.values()):.0%} of the time from the logs, probably because the test "
            "reports leave out the setup (junit_duration_report in the pytest settings)"
        )
    return times, warnings


def slower_since(
    file: str, codecov: CodecovTimes, runs: Iterable[int], read: Callable[[int], dict[tuple[str, str], float]]
) -> tuple[int, int] | None:
    """Return the last run with the old time of a file and the first run with its new time.

    Returns nothing when Codecov does not show that the file is slower.

    Raises:
        CodecovError: If Codecov cannot be read.

    """
    before = {test: seconds for test, seconds in _median_times(codecov.previous).items() if _file(test) == file}
    now = {test: seconds for test, seconds in _median_times(codecov.current).items() if test in before}
    increase = sum(now[test] - before[test] for test in now)
    if increase < MIN_SLOWER_SECONDS:
        return None

    workers = _job_of_file(codecov.current)[file].workers
    last_fast = max(job.run for job in codecov.previous if file in job.files)
    first_slow = min(job.run for job in codecov.current if file in job.files)
    between = sorted(run for run in runs if last_fast < run < first_slow)
    while between:
        middle = len(between) // 2
        seconds = read(between[middle])
        tests = [test for test in now if junit_name(test) in seconds]
        fast, slow = sum(before[test] for test in tests), sum(now[test] for test in tests)
        if slow - fast < increase / 2:
            # The run has no results for the tests that became slower.
            del between[middle]
        elif sum(seconds[junit_name(test)] for test in tests) / workers > (fast + slow) / 2:
            first_slow, between = between[middle], between[:middle]
        else:
            last_fast, between = between[middle], between[middle + 1 :]
    return last_fast, first_slow


def _is_slower_in_codecov(row: SlowerFile) -> bool | None:
    """Say whether Codecov confirms that a file is slower, or nothing when it cannot compare the file."""
    now, before = row["codecov_machine_seconds"], row["previous_codecov_machine_seconds"]
    return None if now is None or before is None else now - before >= MIN_SLOWER_SECONDS


def build_report(current: Period, previous: Period, top: int, codecov: CodecovTimes = NO_CODECOV_TIMES) -> Report:
    """Build the report. A suite with a job that never passed is not compared, because its tests are missing."""
    incomplete = {_suite(job) for job in [*current.never_passed, *previous.never_passed]}
    now = current.without_suites(incomplete)
    before = previous.without_suites(incomplete)
    slower = slower_files(now, before, codecov)
    return {
        "warnings": [
            *_missing_data(current, "in the window"),
            *_missing_data(previous, "before the window"),
            *_repeated_tests(current.jobs),
            *_repeated_sessions(current.jobs),
            *_not_compared(now, before),
            *(
                f"slower_files leaves out {row['file']}: it went from {row['previous_machine_seconds']:g} to "
                f"{row['machine_seconds']:g} seconds in the logs, but Codecov does not show an increase"
                for row in slower
                if _is_slower_in_codecov(row) is False
            ),
        ],
        "suites": _suite_times(current.jobs, now, before),
        "new_tests": new_tests(now, before, codecov)[:top] if previous.jobs else None,
        "slower_files": (
            [row for row in slower if _is_slower_in_codecov(row) is not False][:top] if previous.jobs else None
        ),
        "slowest_files": slowest_files(current.jobs, previous.jobs, codecov)[:top],
    }


def build_report_with_codecov(
    current: Period, previous: Period, top: int, read: Callable[[int], dict[tuple[str, str], float]]
) -> Report:
    """Build the report with Codecov as the second source, or from the logs alone when Codecov cannot be read."""
    codecov = NO_CODECOV_TIMES
    warnings: list[str] = []
    commits = previous.commits | current.commits
    ranges: dict[str, str] = {}
    try:
        now, now_warnings = read_codecov(current, read)
        before, before_warnings = read_codecov(previous, read)
        warnings = [*now_warnings, *before_warnings]
        codecov = CodecovTimes(current=now, previous=before)
        for row in build_report(current, previous, top, codecov)["slower_files"] or []:
            if runs := slower_since(row["file"], codecov, runs=commits, read=read):
                ranges[row["file"]] = "..".join(commits[run] for run in runs)
    except CodecovError as exc:
        warnings.append(f"Codecov could not be read ({exc}), so its data is missing or not complete")

    report = build_report(current, previous, top, codecov)
    report["warnings"].extend(warnings)
    for row in report["slower_files"] or []:
        row["became_slower_in"] = ranges.get(row["file"])
    return report


def _report_of_frame(frame: Frame, current: Period, previous: Period, top: int) -> Report:
    if not frame.codecov:
        return build_report(current, previous, top)
    commits = previous.commits | current.commits
    read = functools.cache(lambda run: read_seconds(frame.repo, commits[run]))
    return build_report_with_codecov(current, previous, top, read)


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
    ap.add_argument("--frame", type=Path, default=DEFAULT_FRAME, help=f"the frame (default: {DEFAULT_FRAME})")
    ap.add_argument("--days", type=int, help="length of the window for this run, instead of the days of the frame")
    ap.add_argument("--runs", type=int, default=3, help="passed runs to read per job, on each side of the comparison")
    ap.add_argument("--top", type=int, default=20, help="longest list in the report")
    ap.add_argument("--cache", type=Path, default=Path.home() / "ci-cache")
    args = ap.parse_args()

    try:
        frame = load_frame(args.frame)
    except FrameError as exc:
        print(f"[collect] {exc}; set the frame first", file=sys.stderr)
        return 2
    if args.days:
        frame = replace(frame, days=args.days)
    test_jobs = re.compile(frame.jobs)

    today = dt.datetime.now(tz=dt.UTC).date()
    window_start = today - dt.timedelta(days=frame.days)
    cache = args.cache / frame.repo.replace("/", "-") / "test-times"

    def read(job: PickedJob) -> JobTimes | None:
        log = read_log(frame.repo, job, cache)
        return None if log is None else parse_log(job.name, job.run, log)

    def read_period(since: dt.date, until: dt.date) -> Period:
        runs = list_runs(frame, since, until)
        with ThreadPoolExecutor(DOWNLOAD_THREADS) as pool:
            jobs_by_run = dict(zip(runs, pool.map(lambda run: list_jobs(frame.repo, run), runs), strict=True))
            picked = pick_jobs(jobs_by_run, runs_per_job=args.runs, test_jobs=test_jobs)
            print(f"[collect] {len(picked.jobs)} jobs from {len(runs)} runs in {since}..{until}", file=sys.stderr)
            jobs = [job for job in pool.map(read, picked.jobs) if job is not None]
        return Period(jobs=jobs, newest_run=picked.newest_run, commits=runs)

    earlier_start = window_start - dt.timedelta(days=EARLIER_WINDOWS * frame.days)
    with ThreadPoolExecutor(2) as pool:
        now = pool.submit(read_period, window_start, today)
        before = pool.submit(read_period, earlier_start, window_start - dt.timedelta(days=1))
        current, previous = now.result(), before.result()
    if not current.jobs:
        print(
            f"[collect] since {window_start}, {frame.workflow} on {frame.branch} has no passed job "
            f"with a name that matches {frame.jobs!r}; check the frame",
            file=sys.stderr,
        )
        return 1

    report = {
        "frame": asdict(frame),
        "window": {"since": window_start.isoformat(), "until": today.isoformat()},
        "runs": sorted({job.run for job in current.jobs}, reverse=True),
        "previous_runs": sorted({job.run for job in previous.jobs}, reverse=True),
        **_report_of_frame(frame, current, previous, top=args.top),
    }
    text = json.dumps(report, indent=1)
    (cache / f"{today.isoformat()}.json").write_text(text + "\n", encoding="utf-8")
    all_tests = times_of_all_tests(current.jobs, previous.jobs)
    (cache / f"{today.isoformat()}-tests.json").write_text(json.dumps(all_tests, indent=1) + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
