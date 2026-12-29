from http.client import IncompleteRead
from pathlib import Path
from typing import Any

import pytest

from utilities.ci_split.fetch_timings import NodeIdResolver, collect_durations, rewrite_prefixes


def _result(classname: str, name: str, duration: float | None) -> dict[str, Any]:
    return {"classname": classname, "name": name, "duration_seconds": duration}


@pytest.fixture
def resolver(tmp_path: Path) -> NodeIdResolver:
    (tmp_path / "tests" / "component").mkdir(parents=True)
    (tmp_path / "tests" / "component" / "test_a.py").touch()
    return NodeIdResolver(root=tmp_path)


@pytest.mark.parametrize(
    ("classname", "expected"),
    [
        pytest.param("tests.component.test_a", "tests/component/test_a.py::test_one[x.y]", id="module-function"),
        pytest.param("tests.component.test_a.TestA", "tests/component/test_a.py::TestA::test_one[x.y]", id="method"),
        pytest.param("tests.component.test_removed", None, id="module-not-in-checkout"),
    ],
)
def test_resolve(resolver: NodeIdResolver, classname: str, expected: str | None) -> None:
    assert resolver.resolve(classname=classname, name="test_one[x.y]") == expected


def test_collect_durations_takes_the_median_across_the_newest_commits_with_results(resolver: NodeIdResolver) -> None:
    results = {
        "newest": [],
        "rerun": [
            _result("tests.component.test_a", "test_one", 2.0),
            _result("tests.component.test_a", "test_one", 4.0),
            _result("tests.component.test_a", "test_skipped", None),
        ],
        "older": [
            _result("tests.component.test_a", "test_one", 9.0),
            _result("tests.component.test_a", "test_two", 1.0),
        ],
        "oldest": [_result("tests.component.test_a", "test_one", 100.0)],
    }

    durations = collect_durations(
        commits=list(results),
        fetch=results.__getitem__,
        resolver=resolver,
        paths=["tests/component"],
        commits_with_results=2,
    )

    assert durations == {
        "tests/component/test_a.py::test_one": 6.0,
        "tests/component/test_a.py::test_two": 1.0,
    }


@pytest.mark.parametrize(
    "error",
    [pytest.param(OSError("timed out"), id="unreachable"), pytest.param(IncompleteRead(b""), id="truncated")],
)
def test_collect_durations_keeps_what_was_read_when_codecov_fails(resolver: NodeIdResolver, error: Exception) -> None:
    def fetch(commit: str) -> list[dict[str, Any]]:
        if commit == "failing":
            raise error
        return [_result("tests.component.test_a", "test_one", 3.0)]

    durations = collect_durations(
        commits=["reachable", "failing"], fetch=fetch, resolver=resolver, paths=["tests/component"]
    )

    assert durations == {"tests/component/test_a.py::test_one": 3.0}


def test_rewrite_prefixes_renames_only_the_matching_directory() -> None:
    durations = {"tests/component/test_a.py::test_one": 1.0, "tests/component_extra/test_a.py::test_one": 2.0}

    renamed = rewrite_prefixes(durations=durations, rewrites=[("tests/component", "enterprise/tests/component")])

    assert renamed == {
        "enterprise/tests/component/test_a.py::test_one": 1.0,
        "tests/component_extra/test_a.py::test_one": 2.0,
    }
