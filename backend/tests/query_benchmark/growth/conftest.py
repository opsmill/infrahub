from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

from tests.query_benchmark.growth.graph import MAX_UNITS
from tests.query_benchmark.growth.report import DEFAULT_UNITS

if TYPE_CHECKING:
    import pytest


def _units(value: str) -> int:
    units = int(value)
    if not 1 < units <= MAX_UNITS:
        raise argparse.ArgumentTypeError(f"must be from 2 to {MAX_UNITS}")
    return units


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("query growth")
    group.addoption("--growth-case", default="", help="Measure only the cases whose name contains this text")
    group.addoption(
        "--growth-units",
        type=_units,
        default=DEFAULT_UNITS,
        help="Grow the graph to this many times its base size (default: %(default)s)",
    )
