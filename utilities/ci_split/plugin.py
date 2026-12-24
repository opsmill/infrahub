"""Pytest plugin that splits a suite into groups of similar duration without splitting a class.

``pytest-split`` distributes individual tests, so the steps of one test class can land in different
CI jobs. This plugin hands its ``least_duration`` algorithm whole scopes instead: a class, or a module
for the tests outside a class, which is what ``pytest-xdist --dist loadscope`` keeps on one worker.

Load it with ``-p utilities.ci_split.plugin``, then pass ``--scope-splits``, ``--scope-group`` and
``--durations-path``. Every job of a split must receive the same durations file, otherwise a test can
run twice or not at all.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from pytest_split.algorithms import Algorithms

if TYPE_CHECKING:
    from collections.abc import Sequence


@dataclass(frozen=True)
class Scope:
    """A set of tests that runs in one job, in the shape the ``pytest-split`` algorithms accept."""

    nodeid: str

    def __str__(self) -> str:
        """``least_duration`` orders equal durations by this value, which has to be the same in every job."""
        return self.nodeid


def scope_of(nodeid: str) -> str:
    """Return the class of a test, or its module when the test is outside a class."""
    # A parameter can contain "::", for example an IPv6 address.
    return nodeid.split("[", 1)[0].rsplit("::", 1)[0]


def split_scopes(nodeids: Sequence[str], durations: dict[str, float], splits: int) -> list[set[str]]:
    """Distribute the scopes of ``nodeids`` into ``splits`` groups of similar total duration.

    A test without a recorded duration counts as the average of the recorded ones.
    """
    known = [durations[nodeid] for nodeid in nodeids if nodeid in durations]
    default = sum(known) / len(known) if known else 1.0

    scope_durations: defaultdict[str, float] = defaultdict(float)
    for nodeid in nodeids:
        scope_durations[scope_of(nodeid)] += durations.get(nodeid, default)

    scopes = [Scope(nodeid=scope) for scope in scope_durations]
    # The algorithm reads only ``nodeid`` and ``str()`` of what it distributes.
    groups = Algorithms["least_duration"].value(splits, scopes, dict(scope_durations))  # ty: ignore[invalid-argument-type]
    return [{str(scope) for scope in group.selected} for group in groups]


def _load_durations(path: Path) -> dict[str, float]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("scope-split")
    group.addoption("--scope-splits", type=int, help="Number of groups to split the test scopes into.")
    group.addoption("--scope-group", type=int, help="Group to run, starting at 1.")


def pytest_configure(config: pytest.Config) -> None:
    """Validate the split options.

    Raises:
        UsageError: If only one of the two options is set, or the group is outside the splits.

    """
    splits = config.getoption("scope_splits")
    group = config.getoption("scope_group")
    if splits is None and group is None:
        return
    if splits is None or group is None or not 1 <= group <= splits:
        raise pytest.UsageError("--scope-splits and --scope-group go together, with 1 <= group <= splits")


# Last, so that the split applies to the tests left after ``-m`` and ``-k`` deselection.
@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    splits = config.getoption("scope_splits")
    if splits is None:
        return

    durations = _load_durations(path=Path(config.getoption("durations_path")))
    groups = split_scopes(nodeids=[item.nodeid for item in items], durations=durations, splits=splits)
    selected_scopes = groups[config.getoption("scope_group") - 1]

    selected: list[pytest.Item] = []
    deselected: list[pytest.Item] = []
    for item in items:
        (selected if scope_of(item.nodeid) in selected_scopes else deselected).append(item)

    items[:] = selected
    config.hook.pytest_deselected(items=deselected)
