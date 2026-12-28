from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.query_benchmark.growth.cases import GrowthCase
from tests.query_benchmark.growth.graph import INTERFACE, NODES_PER_UNIT
from tests.query_benchmark.growth.report import MEBIBYTE, Growth, Measurement, project, render_report

if TYPE_CHECKING:
    from infrahub.core.query import Query
    from tests.query_benchmark.growth.graph import GrowingGraph

UNITS = 4
LARGE_UNITS = 100


async def _unused(graph: GrowingGraph) -> Query:
    raise NotImplementedError


def _case(reads_every_node: str | None = None, user_waits: bool = True) -> GrowthCase:
    return GrowthCase(
        name="case",
        kind=INTERFACE,
        full_size=LARGE_UNITS * NODES_PER_UNIT[INTERFACE],
        build=_unused,
        reads_every_node=reads_every_node,
        user_waits=user_waits,
    )


def _growth(
    case: GrowthCase, hits: tuple[int, int], mebibytes: tuple[int, int] = (1, 1), rows: tuple[int, int] = (40, 40)
) -> Growth:
    base, larger = (
        Measurement(rows=rows[index], db_hits=hits[index], memory=mebibytes[index] * MEBIBYTE) for index in (0, 1)
    )
    return Growth(case=case, units=UNITS, base=base, more_nodes=larger, more_branches=larger)


@pytest.mark.parametrize(
    ("small", "large", "same_plan", "expected"),
    [
        pytest.param(10, 10, True, 10, id="constant"),
        pytest.param(10, 40, True, 1000, id="proportional"),
        pytest.param(100, 130, True, 1090, id="fixed-part"),
        pytest.param(10, 160, True, 100_000, id="square"),
        pytest.param(1, 400, False, 10_000, id="faster-after-another-plan"),
        pytest.param(100, 101, False, 133, id="same-cost-with-another-plan"),
    ],
)
def test_project_extends_the_growth_between_two_sizes(
    small: float, large: float, same_plan: bool, expected: float
) -> None:
    projected = project(small=small, large=large, step=UNITS, target=LARGE_UNITS, same_plan=same_plan)
    assert projected == pytest.approx(expected)


@pytest.mark.parametrize(
    ("growth", "expected"),
    [
        pytest.param(_growth(_case(), hits=(500, 500)), [], id="constant"),
        pytest.param(_growth(_case(), hits=(500, 2000), rows=(10, 40)), [], id="work-follows-the-answer"),
        pytest.param(
            _growth(_case(), hits=(500, 2000)), ["reads more to return the same rows"], id="answer-of-a-fixed-size"
        ),
        pytest.param(_growth(_case(reads_every_node="sorted page"), hits=(500, 2000)), [], id="accepted-read"),
        pytest.param(
            _growth(_case(reads_every_node="count"), hits=(500, 8000)),
            ["does work that grows faster than the data"],
            id="faster-than-the-data",
        ),
        pytest.param(_growth(_case(reads_every_node="count"), hits=(300_000, 1_200_000)), ["is slow"], id="user-waits"),
        pytest.param(
            _growth(_case(reads_every_node="migration", user_waits=False), hits=(300_000, 1_200_000)),
            [],
            id="nobody-waits",
        ),
        pytest.param(
            _growth(_case(), hits=(500, 500), mebibytes=(10, 40)),
            ["takes 17% of the memory of the small size"],
            id="notable-memory",
        ),
        pytest.param(
            _growth(_case(), hits=(500, 500), mebibytes=(100, 400)),
            ["runs out of memory on the small size"],
            id="too-much-for-the-small-size",
        ),
        pytest.param(
            _growth(_case(), hits=(500, 500), mebibytes=(150, 600)),
            ["runs out of memory on the small and medium sizes"],
            id="too-much-for-two-sizes",
        ),
        pytest.param(
            _growth(_case(), hits=(500, 500), mebibytes=(1000, 4000)),
            ["runs out of memory on every documented size"],
            id="too-much-for-every-size",
        ),
    ],
)
def test_findings(growth: Growth, expected: list[str]) -> None:
    assert growth.findings() == expected


def test_reading_another_index_does_not_change_the_projected_memory() -> None:
    def growth(leaf: str) -> Growth:
        base = Measurement(rows=40, db_hits=500, memory=MEBIBYTE, operators=("Distinct", "NodeIndexScan"))
        larger = Measurement(rows=40, db_hits=500, memory=10 * MEBIBYTE, operators=("Distinct", leaf))
        return Growth(case=_case(), units=UNITS, base=base, more_nodes=larger, more_branches=larger)

    assert growth("NodeIndexSeekByRange").projected_memory == growth("NodeIndexScan").projected_memory


def test_report_keeps_the_figures_of_the_sizes_that_finished() -> None:
    finished = Measurement(rows=40, db_hits=5000, memory=3 * MEBIBYTE)
    growth = Growth(
        case=_case(),
        units=UNITS,
        base=finished,
        more_nodes=Measurement(out_of_memory=True),
        more_branches=Measurement(out_of_memory=True),
    )

    line = render_report([growth]).splitlines()[1]

    assert line.split()[:9] == ["case", "-", "5k", "-", "3.0", "-", "-", "-", "-"]
    assert line.endswith("runs out of the memory of the test container with 4 times the nodes")


def test_a_size_that_only_the_default_runtime_finishes_is_not_projected() -> None:
    slotted = Measurement(rows=40, db_hits=500, memory=100 * MEBIBYTE)
    default_runtime = Measurement(rows=40, db_hits=2000, memory=400 * MEBIBYTE, only_on_default_runtime=True)
    growth = Growth(case=_case(), units=UNITS, base=slotted, more_nodes=default_runtime, more_branches=default_runtime)

    assert growth.findings() == ["is not projected, because only the default runtime finishes with 4 times the nodes"]
    line = render_report([growth]).splitlines()[1]
    assert line.split()[:9] == ["case", "40", "0k", "2k", "100.0", "400.0", "-", "-", "-"]
