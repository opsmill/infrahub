"""Write a ``pytest-split`` durations file from the test results stored in Codecov Test Analytics.

Uses the standard library only, so that CI can run it before installing any dependency.

The commits are read newest first until enough of them have results. When Codecov cannot be
reached, the file holds what was read so far, possibly nothing: the split is then less balanced
but every test still runs.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import statistics
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

API_URL = "https://api.codecov.io/api/v2"
PAGE_SIZE = 10_000
REQUEST_ATTEMPTS = 3
REQUEST_TIMEOUT_SECONDS = 60
COMMITS_WITH_RESULTS = 3
"""Number of commits whose durations are combined, to even out the differences between runners."""


FETCH_ERRORS = (OSError, ValueError, http.client.HTTPException)
"""``HTTPException`` covers a connection that drops while the response is read."""


def _read_json(request: urllib.request.Request) -> dict[str, Any]:
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:  # noqa: S310
        return json.load(response)


def _get_json(url: str) -> dict[str, Any]:
    """Fetch a Codecov API page.

    Raises:
        OSError: If every attempt fails to connect.
        ValueError: If every attempt returns something other than JSON.
        HTTPException: If every attempt drops before the whole response is read.

    """
    headers = {"Accept": "application/json"}
    if token := os.environ.get("CODECOV_API_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)  # noqa: S310
    for _ in range(REQUEST_ATTEMPTS - 1):
        try:
            return _read_json(request)
        except FETCH_ERRORS:
            continue
    return _read_json(request)


def fetch_results(service: str, repository: str, commit: str) -> list[dict[str, Any]]:
    """Return every test result Codecov holds for a commit."""
    owner, name = repository.split("/", 1)
    # The parameter is ``commit_sha``: Codecov ignores ``commit_id`` and returns the whole history.
    query = urllib.parse.urlencode({"commit_sha": commit, "page_size": PAGE_SIZE})
    url: str | None = f"{API_URL}/{service}/{owner}/repos/{name}/test-analytics/?{query}"
    results: list[dict[str, Any]] = []
    while url:
        page = _get_json(url)
        results.extend(page["results"])
        # The API links the next page over plain HTTP.
        url = page["next"] and page["next"].replace("http://", "https://", 1)
    return results


class NodeIdResolver:
    """Turn the ``classname`` and ``name`` of a JUnit report back into a pytest node id."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._prefixes: dict[str, str | None] = {}

    def resolve(self, classname: str, name: str) -> str | None:
        """Return the node id, or ``None`` when no module of the checkout matches ``classname``."""
        if classname not in self._prefixes:
            self._prefixes[classname] = self._resolve_prefix(classname)
        prefix = self._prefixes[classname]
        return f"{prefix}::{name}" if prefix else None

    def _resolve_prefix(self, classname: str) -> str | None:
        parts = classname.split(".")
        for end in range(len(parts), 0, -1):
            module = "/".join(parts[:end]) + ".py"
            if (self.root / module).is_file():
                return "::".join([module, *parts[end:]])
        return None


def collect_durations(
    commits: Iterable[str],
    fetch: Callable[[str], list[dict[str, Any]]],
    resolver: NodeIdResolver,
    paths: list[str],
    commits_with_results: int = COMMITS_WITH_RESULTS,
) -> dict[str, float]:
    """Return the median duration of each test under ``paths``, over the newest commits that have results.

    Several results of one test on one commit, from re-runs, count once through their median.
    """
    per_commit: defaultdict[str, list[float]] = defaultdict(list)
    found = 0
    for commit in commits:
        try:
            results = fetch(commit)
        except (*FETCH_ERRORS, KeyError) as exc:
            # ``::warning::`` makes GitHub Actions show the message on the run page.
            print(f"::warning::Could not read the results of {commit} from Codecov: {exc!r}")
            break

        durations: defaultdict[str, list[float]] = defaultdict(list)
        for result in results:
            if result["duration_seconds"] is None or not result["classname"]:
                continue
            nodeid = resolver.resolve(classname=result["classname"], name=result["name"])
            if nodeid and any(nodeid.startswith(f"{path}/") for path in paths):
                durations[nodeid].append(result["duration_seconds"])
        print(f"{commit}: {len(durations)} tests with a duration", file=sys.stderr)

        if not durations:
            continue
        for nodeid, values in durations.items():
            per_commit[nodeid].append(statistics.median(values))
        found += 1
        if found == commits_with_results:
            break

    return {nodeid: statistics.median(values) for nodeid, values in per_commit.items()}


def rewrite_prefixes(durations: dict[str, float], rewrites: list[tuple[str, str]]) -> dict[str, float]:
    """Rename the leading path of node ids, for a repository that runs the tests from another directory."""
    renamed: dict[str, float] = {}
    for nodeid, duration in durations.items():
        for old, new in rewrites:
            if nodeid.startswith(f"{old}/"):
                renamed[new + nodeid.removeprefix(old)] = duration
                break
        else:
            renamed[nodeid] = duration
    return renamed


def _rewrite(value: str) -> tuple[str, str]:
    old, separator, new = value.partition("=")
    if not separator:
        raise argparse.ArgumentTypeError(f"expected OLD=NEW, got {value!r}")
    return old.rstrip("/"), new.rstrip("/")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repository", required=True, help="Repository on Codecov, as owner/name.")
    parser.add_argument("--service", default="github", help="Codecov service of the repository.")
    parser.add_argument(
        "--commit", action="append", required=True, dest="commits", help="Commit to read, newest first. Repeatable."
    )
    parser.add_argument(
        "--path", action="append", required=True, dest="paths", help="Test directory to keep. Repeatable."
    )
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Checkout that holds the test modules.")
    parser.add_argument(
        "--rewrite-prefix", action="append", default=[], type=_rewrite, help="OLD=NEW on node id paths. Repeatable."
    )
    parser.add_argument("--output", type=Path, default=Path(".test_durations"), help="Durations file to write.")
    args = parser.parse_args()

    durations = collect_durations(
        commits=args.commits,
        fetch=lambda commit: fetch_results(service=args.service, repository=args.repository, commit=commit),
        resolver=NodeIdResolver(root=args.root),
        paths=[path.rstrip("/") for path in args.paths],
    )
    durations = rewrite_prefixes(durations=durations, rewrites=args.rewrite_prefix)

    args.output.write_text(json.dumps(durations, sort_keys=True, indent=0), encoding="utf-8")
    if not durations:
        print("::warning::No test duration found, the tests are split by count")
    print(f"Wrote the duration of {len(durations)} tests to {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
