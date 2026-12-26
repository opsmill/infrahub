"""Measure a query while the graph grows, and project its cost to a large instance."""

from __future__ import annotations

import math
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from neo4j.exceptions import Neo4jError

from infrahub.core.query import QueryType
from tests.query_benchmark.growth.graph import NODES_PER_UNIT

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from infrahub.core.query import Query
    from infrahub.database import InfrahubDatabase
    from tests.query_benchmark.growth.cases import GrowthCase

NODE_FACTOR = 4
BRANCH_FACTOR = 4
BASE_BRANCHES = 5
LARGE_INSTANCE_BRANCHES = 100

MEBIBYTE = 1024 * 1024
# Neo4j shares this limit, 70 % of a 4 GiB heap, between all the transactions that run at the same time.
TRANSACTION_MEMORY_LIMIT = int(0.7 * 4 * 1024 * MEBIBYTE)
CONCURRENT_QUERIES = 4

# Hits that follow the data grow by NODE_FACTOR. The margins leave room for the fixed part of a query.
FASTER_THAN_DATA = NODE_FACTOR * 1.5
FOLLOWS_DATA = NODE_FACTOR / 2


class _RollBackError(Exception):
    """Leave the transaction without keeping what the measured query wrote."""


@dataclass(frozen=True)
class Measurement:
    rows: int = 0
    db_hits: int = 0
    memory: int = 0
    error: str | None = None


@dataclass(frozen=True)
class Growth:
    """One query at the base size, with more nodes, and with more nodes and more branches."""

    case: GrowthCase
    base: Measurement
    more_nodes: Measurement
    more_branches: Measurement

    @property
    def error(self) -> str | None:
        return self.base.error or self.more_nodes.error or self.more_branches.error

    @property
    def hits_ratio(self) -> float:
        return self.more_nodes.db_hits / max(self.base.db_hits, 1)

    @property
    def branch_memory_ratio(self) -> float:
        return self.more_branches.memory / self.more_nodes.memory

    @property
    def projected_memory(self) -> int:
        """Extend the growth between the measured sizes to the size of a large instance."""
        nodes = self.case.full_size / NODES_PER_UNIT[self.case.kind]
        branches = LARGE_INSTANCE_BRANCHES / BASE_BRANCHES
        by_nodes = math.log(max(self.more_nodes.memory / self.base.memory, 1), NODE_FACTOR)
        by_branches = math.log(max(self.branch_memory_ratio, 1), BRANCH_FACTOR)
        return int(self.base.memory * nodes**by_nodes * branches**by_branches)

    def findings(self) -> list[str]:
        if self.error:
            return [f"fails on the small graph: {self.error}"]
        findings = []
        if self.projected_memory > TRANSACTION_MEMORY_LIMIT:
            findings.append("runs out of memory on a large instance")
        elif self.projected_memory * CONCURRENT_QUERIES > TRANSACTION_MEMORY_LIMIT:
            findings.append(f"{CONCURRENT_QUERIES} at the same time run out of memory on a large instance")
        if self.hits_ratio > FASTER_THAN_DATA:
            findings.append(f"does {self.hits_ratio:.1f} times the work for {NODE_FACTOR} times the nodes")
        elif (
            self.hits_ratio > FOLLOWS_DATA
            and self.more_nodes.rows == self.base.rows
            and self.case.reads_every_node is None
        ):
            findings.append(f"reads {self.hits_ratio:.1f} times as much to return the same {self.base.rows} rows")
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
        return Measurement(error=str(exc.message))
    profile = metadata["profile"]
    return Measurement(
        rows=len(records),
        db_hits=sum(operator["args"].get("DbHits", 0) for operator in _operators(profile)),
        memory=profile["args"]["GlobalMemory"],
    )


def render_report(growths: list[Growth]) -> str:
    """Return one line per query, the queries with findings first."""
    lines = [f"{'query':<50} {'rows':>6} {'hits':>7} {'memory':>7} {'memory':>9} {'projected':>10}  finding"]
    lines.append(f"{'':<50} {'':>6} {'nodes':>7} {'nodes':>7} {'branches':>9} {'memory':>10}")
    for growth in sorted(growths, key=lambda item: not item.findings()):
        finding = "; ".join(growth.findings()) or "-"
        if growth.error:
            lines.append(f"{growth.case.name:<50} {'':>6} {'':>7} {'':>7} {'':>9} {'':>10}  {finding}")
            continue
        lines.append(
            f"{growth.case.name:<50} {growth.more_nodes.rows:>6} {growth.hits_ratio:>6.1f}x"
            f" {growth.more_nodes.memory / growth.base.memory:>6.1f}x"
            f" {growth.branch_memory_ratio:>8.1f}x"
            f" {growth.projected_memory / MEBIBYTE:>6,.0f} MiB  {finding}"
        )
    return "\n".join(lines)
