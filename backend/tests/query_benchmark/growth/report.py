"""Measure a query while the graph grows, and project its cost to a large instance."""

from __future__ import annotations

import math
import re
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from neo4j.exceptions import Neo4jError

from infrahub.core.query import QueryType
from tests.query_benchmark.growth.graph import NODES_PER_UNIT

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

    from infrahub.core.query import Query
    from infrahub.database import InfrahubDatabase
    from tests.query_benchmark.growth.cases import GrowthCase

DEFAULT_UNITS = 4
BRANCH_FACTOR = 4
BASE_BRANCHES = 5
LARGE_INSTANCE_BRANCHES = 100

MEBIBYTE = 1024 * 1024
OUT_OF_MEMORY = "Neo.TransientError.General.MemoryPoolOutOfMemoryError"
# The heap of the smallest and the largest size that the Enterprise installation guide documents.
SMALL_HEAP_GIB = 8
LARGE_HEAP_GIB = 31
# Neo4j shares this part of the heap between all the transactions that run at the same time.
TRANSACTION_SHARE_OF_HEAP = 0.7
SMALL_MEMORY_LIMIT = int(TRANSACTION_SHARE_OF_HEAP * SMALL_HEAP_GIB * 1024 * MEBIBYTE)
LARGE_MEMORY_LIMIT = int(TRANSACTION_SHARE_OF_HEAP * LARGE_HEAP_GIB * 1024 * MEBIBYTE)
NOTABLE_SHARE_OF_LIMIT = 0.1
# The operators that keep their rows. A plan with the same ones needs comparable memory, whichever index it reads.
HOLDS_ROWS = re.compile(r"^(Distinct|EagerAggregation|Eager|Sort|Top|.*HashJoin|Collect.*)$")
# The Neo4j container of the test reads about 4 million records per second, so this takes about 5 seconds.
SLOW_DB_HITS = 20_000_000


class _RollBackError(Exception):
    """Leave the transaction without keeping what the measured query wrote."""


@dataclass(frozen=True)
class Measurement:
    rows: int = 0
    db_hits: int = 0
    memory: int = 0
    plan: str = ""
    operators: tuple[str, ...] = ()
    out_of_memory: bool = False

    @property
    def holding_operators(self) -> tuple[str, ...]:
        return tuple(operator for operator in self.operators if HOLDS_ROWS.match(operator))


def project(small: float, large: float, step: float, target: float, same_plan: bool) -> float:
    """Extend a cost measured at size 1 and at size `step` to the size `target`.

    - A cost that grows faster than the size follows a power of the size.
    - A cost that grows slower has a fixed part, so its growth follows a straight line.
    - When the cost grows faster only because Neo4j chose another plan for the larger size, the larger
      cost is taken as proportional to the size.
    """
    if large <= small:
        return large
    if large <= small * step:
        return small + (large - small) * (target - 1) / (step - 1)
    if not same_plan:
        return large * target / step
    return small * target ** math.log(large / small, step)


@dataclass(frozen=True)
class Growth:
    """One query at the base size, with `units` times the nodes, and with more branches on top."""

    case: GrowthCase
    units: int
    base: Measurement
    more_nodes: Measurement
    more_branches: Measurement

    @property
    def failed_at(self) -> str | None:
        """The first size at which the query ran out of the memory of the test container."""
        if self.base.out_of_memory:
            return "the base size"
        if self.more_nodes.out_of_memory:
            return f"{self.units} times the nodes"
        if self.more_branches.out_of_memory:
            return f"{BRANCH_FACTOR} times the branches"
        return None

    @property
    def hits_ratio(self) -> float:
        return self.more_nodes.db_hits / max(self.base.db_hits, 1)

    @property
    def branch_memory_ratio(self) -> float:
        return self.more_branches.memory / self.more_nodes.memory

    @property
    def plan_changed(self) -> bool:
        return self.base.operators != self.more_nodes.operators

    @property
    def projected_hits(self) -> int:
        return self._project(
            costs=(self.base.db_hits, self.more_nodes.db_hits, self.more_branches.db_hits),
            plans=(self.base.operators, self.more_nodes.operators, self.more_branches.operators),
        )

    @property
    def projected_memory(self) -> int:
        sizes = (self.base, self.more_nodes, self.more_branches)
        return self._project(
            costs=(self.base.memory, self.more_nodes.memory, self.more_branches.memory),
            plans=tuple(size.holding_operators for size in sizes),
        )

    def _project(self, costs: tuple[int, int, int], plans: tuple[tuple[str, ...], ...]) -> int:
        base, more_nodes, more_branches = costs
        size = self.case.full_size / NODES_PER_UNIT[self.case.kind]
        branches = LARGE_INSTANCE_BRANCHES / BASE_BRANCHES
        with_nodes = project(base, more_nodes, step=self.units, target=size, same_plan=plans[0] == plans[1])
        with_branches = project(
            more_nodes, more_branches, step=BRANCH_FACTOR, target=branches, same_plan=plans[1] == plans[2]
        )
        return int(with_nodes * with_branches / max(more_nodes, 1))

    def findings(self) -> list[str]:
        if self.failed_at:
            return [f"runs out of the memory of the test container with {self.failed_at}"]
        findings = []
        if self.projected_memory > LARGE_MEMORY_LIMIT:
            findings.append("runs out of memory on every documented size")
        elif self.projected_memory > SMALL_MEMORY_LIMIT:
            findings.append("runs out of memory on the small size")
        elif self.projected_memory > SMALL_MEMORY_LIMIT * NOTABLE_SHARE_OF_LIMIT:
            findings.append(f"takes {self.projected_memory / SMALL_MEMORY_LIMIT:.0%} of the memory of the small size")
        if self.case.user_waits and self.projected_hits > SLOW_DB_HITS:
            findings.append("is slow")
        # The margins leave room for the part of a query that does not grow.
        if self.hits_ratio > self.units * 1.5:
            findings.append(
                f"does much more work after Neo4j changes the plan at {self.units} times the nodes"
                if self.plan_changed
                else "does work that grows faster than the data"
            )
        elif (
            self.hits_ratio > self.units / 2
            and self.more_nodes.rows == self.base.rows
            and self.case.reads_every_node is None
        ):
            findings.append("reads more to return the same rows")
        return findings


def _operators(plan: dict[str, Any]) -> list[dict[str, Any]]:
    return [plan, *(operator for child in plan.get("children", []) for operator in _operators(child))]


@asynccontextmanager
async def _rolled_back_transaction(db: InfrahubDatabase) -> AsyncIterator[InfrahubDatabase]:
    with suppress(_RollBackError):
        async with db.start_transaction() as transaction:
            yield transaction
            raise _RollBackError


async def measure(db: InfrahubDatabase, query: Query, counts_rows: bool) -> Measurement:
    """Profile the query once and undo its writes.

    The slotted runtime counts the memory of the rows it holds. The default runtime reserves a fixed
    buffer, which hides the growth on a small graph.

    Raises:
        Neo4jError: When the query fails for another reason than a lack of memory.

    """
    rendered = query.render()
    text = query.get_count_query() if counts_rows else rendered.text
    try:
        async with _rolled_back_transaction(db) as transaction:
            records, metadata = await transaction.execute_query_with_metadata(
                query=f"CYPHER runtime = slotted PROFILE\n{text}",
                params=rendered.params,
                name=f"growth_{query.name}",
                type=QueryType.WRITE,
            )
    except Neo4jError as exc:
        if exc.code != OUT_OF_MEMORY:
            raise
        return Measurement(out_of_memory=True)
    profile = metadata["profile"]
    operators = _operators(profile)
    return Measurement(
        rows=records[0]["count"] if counts_rows else len(records),
        db_hits=sum(operator["args"].get("DbHits", 0) for operator in operators),
        memory=profile["args"]["GlobalMemory"],
        plan=profile["args"]["string-representation"],
        operators=tuple(operator["operatorType"].partition("@")[0] for operator in operators),
    )


def write_plans(growths: list[Growth], folder: Path) -> None:
    """Store the plan of each query, from the largest graph on which it finished."""
    folder.mkdir(parents=True, exist_ok=True)
    for growth in growths:
        plan = growth.more_nodes.plan or growth.base.plan
        if not plan:
            continue
        name = re.sub(r"\W+", "-", growth.case.name)
        (folder / f"{name}.txt").write_text(plan, encoding="utf-8")


def _thousands(hits: int) -> str:
    return f"{hits / 1000:,.0f}k"


def _mebibytes(size: int) -> str:
    return f"{size / MEBIBYTE:,.1f}"


def _measured(growth: Growth) -> list[str]:
    base, larger = growth.base, growth.more_nodes
    return [
        "-" if larger.out_of_memory else f"{larger.rows:,}",
        "-" if base.out_of_memory else _thousands(base.db_hits),
        "-" if larger.out_of_memory else _thousands(larger.db_hits),
        "-" if base.out_of_memory else _mebibytes(base.memory),
        "-" if larger.out_of_memory else _mebibytes(larger.memory),
    ]


def describe_large_instance() -> str:
    return (
        f"A large instance has the number of nodes of each case and {LARGE_INSTANCE_BRANCHES} open branches without"
        f" changes. Neo4j allows {_mebibytes(SMALL_MEMORY_LIMIT)} MiB for all transactions with the {SMALL_HEAP_GIB} GiB"
        f" heap of the small size, and {_mebibytes(LARGE_MEMORY_LIMIT)} MiB with the {LARGE_HEAP_GIB} GiB heap of the"
        " large size."
    )


def render_report(growths: list[Growth]) -> str:
    """Return one line per query, the queries with findings first."""
    units = growths[0].units
    header = [
        "query",
        "rows",
        "hits 1x",
        f"hits {units}x",
        "MiB 1x",
        f"MiB {units}x",
        "branches",
        "large hits",
        "large MiB",
        "on a large instance",
    ]
    table = [header]
    for growth in sorted(growths, key=lambda item: not item.findings()):
        finding = ", ".join(growth.findings()) or "-"
        table.append(
            [
                growth.case.name,
                *_measured(growth),
                "-" if growth.failed_at else f"{growth.branch_memory_ratio:.1f}x",
                "-" if growth.failed_at else _thousands(growth.projected_hits),
                "-" if growth.failed_at else _mebibytes(growth.projected_memory),
                finding,
            ]
        )
    widths = [max(len(row[index]) for row in table) for index in range(len(header))]
    return "\n".join(
        "  ".join(
            [
                row[0].ljust(widths[0]),
                *(cell.rjust(width) for cell, width in zip(row[1:-1], widths[1:-1], strict=True)),
                row[-1],
            ]
        )
        for row in table
    )
