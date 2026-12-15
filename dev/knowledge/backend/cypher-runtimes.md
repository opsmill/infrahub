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

## What the pipelined runtime fails after a write in the same transaction

Inside a `CALL` subquery of a query that can run after a write in the same transaction, do not keep the first row of an `ORDER BY` on one indexed property with `LIMIT`: keep it with `head(collect())`. On the pipelined runtime, Neo4j fails the query with `Index cursor cannot have transaction state with values and without values simultaneously` when all of these hold:

- the transaction holds uncommitted writes that the index of the `ORDER BY` property covers
- Neo4j reads the rows in the order of that index, and the `LIMIT` ends the read before it reaches every uncommitted entry
- a later step of the same query seeks an exact value in an index of the same kind, node or relationship

```cypher
// ❌ fails when Neo4j reads IS_RELATED(from) in index order
MATCH (n)-[r:IS_RELATED]->(rel)
WHERE %(branch_filter)s
WITH n, rel, r
ORDER BY r.from DESC
LIMIT 1
// ✅ reads every row, then keeps the first one
MATCH (n)-[r:IS_RELATED]->(rel)
WHERE %(branch_filter)s
WITH n, rel, r
ORDER BY r.from DESC
WITH n, rel, head(collect(r)) AS r
```

- A passing test does not show that a query is safe. The planner reads an index in order only with some statistics, and Neo4j samples index statistics in the background: the query fails when they describe an earlier state of the database, such as the empty database that a test starts from.
- An `ORDER BY` whose first key has no index is not affected, because Neo4j then reads every row before the `LIMIT`. The election `ORDER BY r.branch_level DESC, r.from DESC, r.status ASC` of [Query Pattern](query-pattern.md#branch-aware-edge-resolution) is such an order.
- The slotted runtime runs the same query without the error. Neo4j Community does not have the pipelined runtime.

Reproduced on Neo4j 2025.10.1, 2026.05.0, 2026.10.1 and 2026.11.0 Enterprise. `NodeListGetRelationshipsQuery` (`backend/infrahub/core/query/node.py`) keeps the latest edge with `head(collect())` for this reason.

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
