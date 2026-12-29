# ruff: noqa: INP001
"""Read the time of each test from the test results that CI uploads to Codecov.

Codecov answers without a token for a public repository. Its times come from the JUnit report of pytest, so
they contain the setup and the teardown only when ``junit_duration_report`` is ``total``, the default.
"""

from __future__ import annotations

import html
import http.client
import json
import statistics
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

API_URL = "https://api.codecov.io/api/v2/github"
PAGE_SIZE = 10_000
PAGE_THREADS = 4
REQUEST_ATTEMPTS = 3
REQUEST_TIMEOUT_SECONDS = 60

REQUEST_ERRORS = (OSError, ValueError, http.client.HTTPException)


class CodecovError(RuntimeError):
    """Codecov did not answer, or its answer cannot be read."""


def junit_name(test: str) -> tuple[str, str]:
    """Return the ``classname`` and the ``name`` that pytest writes to its JUnit report for a test id."""
    scope = test.split("[", maxsplit=1)[0].rsplit("::", maxsplit=1)[0]
    file, *classes = scope.split("::")
    return ".".join([file.removesuffix(".py").replace("/", "."), *classes]), test[len(scope) + len("::") :]


def _get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT_SECONDS) as response:  # noqa: S310
        return json.load(response)


def _fetch_page(repo: str, commit: str, page: int) -> dict:
    owner, name = repo.split("/", maxsplit=1)
    query = urllib.parse.urlencode({"commit_sha": commit, "page": page, "page_size": PAGE_SIZE})
    url = f"{API_URL}/{owner}/repos/{name}/test-analytics/?{query}"
    for _ in range(REQUEST_ATTEMPTS - 1):
        try:
            return _get_json(url)
        except REQUEST_ERRORS:
            continue
    try:
        return _get_json(url)
    except REQUEST_ERRORS as exc:
        raise CodecovError(str(exc)) from exc


def read_seconds(repo: str, commit: str) -> dict[tuple[str, str], float]:
    """Return the median time of each test over its runs on a commit, by the names in the JUnit report.

    Raises:
        CodecovError: If a page cannot be read.

    """
    first = _fetch_page(repo, commit, 1)
    with ThreadPoolExecutor(PAGE_THREADS) as pool:
        others = list(pool.map(lambda page: _fetch_page(repo, commit, page), range(2, first["total_pages"] + 1)))
    seconds: dict[tuple[str, str], list[float]] = defaultdict(list)
    for result in [result for page in [first, *others] for result in page["results"]]:
        if result["duration_seconds"] is not None and result["classname"]:
            seconds[result["classname"], html.unescape(result["name"])].append(result["duration_seconds"])
    return {name: statistics.median(values) for name, values in seconds.items()}
