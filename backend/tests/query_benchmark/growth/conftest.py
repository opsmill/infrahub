from __future__ import annotations

from typing import TYPE_CHECKING

from tests.query_benchmark.growth.report import DEFAULT_UNITS

if TYPE_CHECKING:
    import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("query growth")
    group.addoption("--growth-case", default="", help="Measure only the cases whose name contains this text")
    group.addoption(
        "--growth-units",
        type=int,
        default=DEFAULT_UNITS,
        help="Grow the graph to this many times its base size (default: %(default)s)",
    )
