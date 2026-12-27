# ruff: noqa: INP001, PLR2004, S101
"""Tests for codecov_results.py. CI does not run them.

Run them after a change to the script:
  uv run pytest -n 0 .agents/skills/analyzing-slow-tests/scripts
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import codecov_results


def row(name: str, seconds: float | None, classname: str = "tests.api.test_a.TestA") -> dict:
    return {"classname": classname, "name": name, "duration_seconds": seconds}


def serve(monkeypatch: pytest.MonkeyPatch, pages: list[list[dict]]) -> None:
    def fetch(repo: str, commit: str, page: int) -> dict:  # noqa: ARG001
        return {"results": pages[page - 1], "total_pages": len(pages)}

    monkeypatch.setattr(codecov_results, "_fetch_page", fetch)


@pytest.mark.parametrize(
    ("test", "expected"),
    [
        ("tests/api/test_a.py::test_1", ("tests.api.test_a", "test_1")),
        ("tests/api/test_a.py::TestA::test_1", ("tests.api.test_a.TestA", "test_1")),
        ("tests/api/test_a.py::TestA::TestB::test_1", ("tests.api.test_a.TestA.TestB", "test_1")),
        ("tests/api/test_a.py::TestA::test_1[a.b::c/d]", ("tests.api.test_a.TestA", "test_1[a.b::c/d]")),
    ],
)
def test_pytest_id_is_turned_into_the_names_of_the_junit_report(test: str, expected: tuple[str, str]) -> None:
    assert codecov_results.junit_name(test) == expected


def test_results_of_every_page_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, [[row("test_1", 1.5)], [row("test_2", 2.5)], [row("test_3", 3.5)]])

    assert codecov_results.read_seconds("acme/shop", "abc") == {
        ("tests.api.test_a.TestA", "test_1"): 1.5,
        ("tests.api.test_a.TestA", "test_2"): 2.5,
        ("tests.api.test_a.TestA", "test_3"): 3.5,
    }


def test_test_that_ran_several_times_on_a_commit_has_its_median_time(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, [[row("test_1", 1), row("test_1", 9), row("test_1", 2)]])

    assert codecov_results.read_seconds("acme/shop", "abc") == {("tests.api.test_a.TestA", "test_1"): 2}


def test_results_without_a_time_are_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, [[row("test_1", None), row("test_2", 1), row("test_3", 1, classname="")]])

    assert codecov_results.read_seconds("acme/shop", "abc") == {("tests.api.test_a.TestA", "test_2"): 1}


def test_names_are_read_without_their_html_escapes(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, [[row("test_1[&quot;a&quot; &lt; b]", 1)]])

    assert codecov_results.read_seconds("acme/shop", "abc") == {("tests.api.test_a.TestA", 'test_1["a" < b]'): 1}


@pytest.mark.parametrize("error", [TimeoutError("timed out"), ValueError("not JSON")])
def test_request_is_repeated_before_it_fails(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    urls: list[str] = []

    def request(url: str) -> dict:
        urls.append(url)
        raise error

    monkeypatch.setattr(codecov_results, "_get_json", request)

    with pytest.raises(codecov_results.CodecovError, match=str(error)):
        codecov_results.read_seconds("acme/shop", "abc")
    assert len(urls) == 3
    assert set(urls) == {
        "https://api.codecov.io/api/v2/github/acme/repos/shop/test-analytics/?commit_sha=abc&page=1&page_size=10000"
    }
