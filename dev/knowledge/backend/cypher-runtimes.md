# Cypher Runtimes and Row Order

> Part of: `dev/knowledge/backend/` | Related: [Query Pattern](query-pattern.md), [Testing](testing.md)

Before you push a change to a query whose result depends on row order, run its tests on the Neo4j parallel runtime locally, not only on the pipelined runtime. Never commit a test or a fixture that sets the parallel runtime: the CI of this repository runs on the default runtime, and checking the parallel runtime in CI belongs to the Infrahub Enterprise repository. Infrahub Enterprise runs read queries that run outside a transaction on the parallel runtime, and the parallel runtime does not keep row order in places where the pipelined runtime does, so a query can pass its tests here and return a wrong result in production.

## Queries that depend on row order

- `head(collect(...))` after an `ORDER BY`, such as the election of the latest edge of a node
- `LIMIT` that keeps the first rows of an `ORDER BY`
- `collect(...)` whose list order the caller reads
- rows that the caller reads in order, such as a page of results

## Which runtime a query runs on

`InfrahubDatabase.execute_query_with_metadata` in `backend/infrahub/database/__init__.py` adds `CYPHER runtime = <runtime>` to the query when all of these hold:

- the query has the type `QueryType.READ`
- a runtime other than `DEFAULT` is configured: the entry for the query name in `queries_names_to_config`, else `default_neo4j_runtime`
- the runtime is not `PARALLEL` while the database object is in a transaction

Otherwise Neo4j runs the query on its default runtime, which is the pipelined runtime on Neo4j Enterprise.

Infrahub Community configures no runtime. Infrahub Enterprise sets `PARALLEL` as the default runtime of the database object of the API server, the task workers and the CLI, so every read query that runs outside a transaction uses the parallel runtime there.

## What the parallel runtime reorders

The parallel runtime runs parts of a query on several threads at the same time. Measured on Neo4j 2026.05 Enterprise, with 50,000 nodes and five runs of each query:

| Query shape | Pipelined | Parallel |
|---|---|---|
| `ORDER BY`, then `collect()` or `head(collect())` | Order kept | Order kept |
| `ORDER BY` and `LIMIT`, then `collect()` | Order kept | Order kept |
| `ORDER BY`, then `MATCH`, then `collect()` | Order kept | Order lost in every run |
| `ORDER BY`, then a `CALL` subquery, then `collect()` | Order kept | Order lost in every run |
| No `ORDER BY`, then `collect()` | Creation order kept | Order lost in every run |

Put the `ORDER BY` directly before the clause that uses the order:

```cypher
// ❌ the MATCH between ORDER BY and collect() can reorder the rows on the parallel runtime
WITH n, r ORDER BY r.branch_level DESC, r.from DESC
MATCH (n)-[:IS_PART_OF]->(:Root)
WITH n, head(collect(r)) AS latest_edge
// ✅ the order reaches collect() unchanged
MATCH (n)-[:IS_PART_OF]->(:Root)
WITH n, r ORDER BY r.branch_level DESC, r.from DESC
WITH n, head(collect(r)) AS latest_edge
```

## What the pipelined runtime can fail after a write in the same transaction

Inside a `CALL` subquery of a query that can run after a write in the same transaction, do not let a `LIMIT` end a read that sorts on one indexed property alone, or that reads the value of an indexed property without sorting. Sort on a second key that no index holds together with the first, or keep the first row with `head(collect())`: Neo4j then reads every row. On the pipelined runtime, Neo4j fails the query with `Index cursor cannot have transaction state with values and without values simultaneously` when all of these hold:

- the transaction holds uncommitted writes that an index covers
- Neo4j reads the rows from that index and takes the values of the property from it, to give the order of an `ORDER BY` on that property or because the query reads the property, and the `LIMIT` ends the read before it reaches every uncommitted entry
- a later step of the same query seeks an exact value in an index of the same kind, node or relationship

```cypher
// ❌ can fail: the LIMIT ends a read of IS_RELATED(from), and the next MATCH can seek IS_RELATED(branch)
CALL (n, rel, peer) {
    MATCH (n)-[r:IS_RELATED]->(rel)
    WHERE %(branch_filter)s
    WITH n, rel, peer, r
    ORDER BY r.from DESC
    LIMIT 1
    WITH n, rel, peer, r AS r1
    MATCH (rel)<-[r:IS_RELATED]-(peer)
    WHERE %(branch_filter)s
    RETURN r1, r AS r2
}
// ✅ with a second sort key, the read reaches every row before the LIMIT
CALL (n, rel, peer) {
    MATCH (n)-[r:IS_RELATED]->(rel)
    WHERE %(branch_filter)s
    WITH n, rel, peer, r
    ORDER BY r.from DESC, r.status ASC
    LIMIT 1
    WITH n, rel, peer, r AS r1
    MATCH (rel)<-[r:IS_RELATED]-(peer)
    WHERE %(branch_filter)s
    RETURN r1, r AS r2
}
```

- A second sort key has no measurable cost: the query ran in 0.86 to 1.11 times the time of the one-key order. In a profile on Neo4j 2026.05.0, the index read returns one row to a `LIMIT 1` that follows a one-key order, and every row when the order has a second key.
- A second sort key protects the read only while no index gives the order of both keys. With a composite index on `(from, status)`, `ORDER BY r.from DESC, r.status DESC LIMIT 1` fails again. A single-property index on the second key does not have this effect, and neither does that composite index when the two keys sort in opposite directions. Before you rely on a second key, look for a composite index on the two keys in `node_indexes` and `rel_indexes` (`backend/infrahub/core/graph/index.py`), and read the plan with `EXPLAIN` and an index hint on the sorted read: `PartialTop` or `Top` above the index read means that Neo4j reads every row, and `Limit` means that the query can fail.
- An order whose first key has no index is not affected either, such as the election `ORDER BY r.branch_level DESC, r.from DESC, r.status ASC` of [Query Pattern](query-pattern.md#branch-aware-edge-resolution).
- `head(collect())` after the `ORDER BY` also reads every row, and ran 1.03 to 1.34 times as long as `LIMIT 1` in a read of the relationships of 500 to 20,000 nodes. Keep a grouping key in its `WITH`, such as `n, rel, peer`: without one, it returns one row with `NULL` when no row matches, where `LIMIT 1` returns no row.
- A passing test does not show that a query is safe. The planner reads an index only with some statistics, and Neo4j samples index statistics in the background: the query fails when they describe an earlier state of the database, such as the empty database that a test starts from.
- The slotted runtime runs the same query without the error. Neo4j Community does not have the pipelined runtime.

Reproduced on Neo4j 2025.10.1, 2026.05.0, 2026.10.1 and 2026.11.0 Enterprise. `NodeListGetRelationshipsQuery` (`backend/infrahub/core/query/node.py`) sorts on `r.status` after `r.from` for this reason.

## What the pipelined runtime can lose in a subquery

Inside a `CALL` subquery, do not keep one row with `ORDER BY` and `LIMIT` after a filter on a value that the subquery computes, such as `IS NOT NULL`. Take the value with `max()` or `min()`, or filter before you compute it. On Neo4j 2026.05.0, the pipelined runtime can return no row from the subquery for some rows of the outer query. The query does not fail: `CALL` drops those rows, so an attribute or a peer is missing from the result.

```cypher
// ❌ returns 873 rows, not 1,000
UNWIND range(1, 1000) AS x
CALL (x) {
    UNWIND range(1, 1 + x % 40) AS i
    UNWIND [i, NULL] AS v
    WITH [v] AS change
    WITH change[0] AS changed_at
    WHERE changed_at IS NOT NULL
    ORDER BY changed_at DESC
    LIMIT 1
    RETURN changed_at
}
RETURN x, changed_at ORDER BY x
// ✅ returns every row, with these lines after WITH [v] AS change
    RETURN max(change[0]) AS changed_at
// ✅ also returns every row: the filter is before the value that the ORDER BY sorts on
    WITH change
    WHERE change[0] IS NOT NULL
    RETURN change[0] AS changed_at ORDER BY changed_at DESC LIMIT 1
```

Without a grouping key, `max()` and `min()` return one row with `NULL` when no row matches, where `LIMIT 1` returns no row. Filter out the `NULL` after the subquery. To return more than one value of the latest row, take `max()` of a list that starts with the value to sort on.

Neo4j lost rows when all of these held:

- The plan sorts before it filters: `EXPLAIN` shows `Limit`, `Filter` and `Sort` for the subquery. That was the plan for `IS NOT NULL` and for `<>`. With `=`, `<` or `>`, the plan has `Top` after the filter, and no row was lost.
- The outer query has about 100 rows or more, and the subquery sorts about 12 rows or more for some of them. With fewer, no row was lost, so a test on little data does not show the problem.
- The outer query does more after the subquery than return or aggregate the rows, such as another `CALL`, an `OPTIONAL MATCH`, an `UNWIND` or an `ORDER BY`.

The slotted and the parallel runtime return every row, and so does the pipelined runtime of Neo4j 2026.10.1. `build_latest_change` in `backend/infrahub/core/query/subquery.py` uses `max()` for this reason.

## Run tests on the parallel runtime locally

Load a pytest plugin from outside the repository, so that no file of the repository changes. Save it as `/tmp/parallel-runtime-plugin/parallel_runtime.py`:

```python
import collections
from collections.abc import Iterator

import pytest

from infrahub.constants.database import Neo4jRuntime
from infrahub.database import InfrahubDatabase
from infrahub.database.metrics import QUERY_EXECUTION_METRICS


@pytest.fixture(autouse=True)
def parallel_runtime(db: InfrahubDatabase) -> Iterator[None]:
    original = db.default_neo4j_runtime
    db.default_neo4j_runtime = Neo4jRuntime.PARALLEL
    yield
    db.default_neo4j_runtime = original


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    counts: collections.Counter[tuple[str, str]] = collections.Counter()
    for metric in QUERY_EXECUTION_METRICS.collect():
        for sample in metric.samples:
            if sample.name.endswith("_count"):
                counts[(sample.labels["query"], sample.labels["runtime"])] += int(sample.value)
    for (query, runtime), count in sorted(counts.items()):
        terminalreporter.write_line(f"{query} {runtime}: {count}")
```

Run the component tests of the query with it, in one process so that the summary counts every query:

```bash
PYTHONPATH=/tmp/parallel-runtime-plugin uv run pytest -p parallel_runtime -n 0 backend/tests/component/<module>.py
```

- Check in the summary that the query ran on `parallel`. A query that runs inside `db.start_transaction()`, or that is not a read query, stays on `default`.
- Check the query text as well. With the few nodes that a component test creates, the parallel runtime usually keeps the order: with the `ORDER BY`, then `MATCH` shape, 100 nodes or fewer kept the order in 10 runs out of 10. A passing run therefore does not prove that the query keeps its order on a production graph.
