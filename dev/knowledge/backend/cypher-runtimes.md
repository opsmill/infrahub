# Cypher Runtimes and Row Order

> Part of: `dev/knowledge/backend/` | Related: [Query Pattern](query-pattern.md), [Testing](testing.md)

Before you push a change to a query whose result depends on row order, run its tests on the Neo4j parallel runtime locally, not only on the pipelined runtime. Never commit a test or a fixture that sets the parallel runtime: the CI of this repository runs on the default runtime, and checking the parallel runtime in CI belongs to the Infrahub Enterprise repository. Infrahub Enterprise runs read queries that run outside a transaction on the parallel runtime, and the parallel runtime does not keep row order in places where the pipelined runtime does, so a query can pass its tests here and return a wrong result in production.

## Queries that depend on row order

- `head(collect(...))` after an `ORDER BY`, such as the election of the latest edge of a node
- `LIMIT` that keeps the first rows of an `ORDER BY`
- `collect(...)` whose list order the caller reads
- rows that the caller reads in order, such as a page of results

## Which runtime a query runs on

`InfrahubDatabase.get_query_runtime` in `backend/infrahub/database/__init__.py` returns the runtime of a query. On Neo4j, `execute_query_with_metadata` adds `CYPHER runtime = <runtime>` to the query when that runtime is not `DEFAULT`; on Memgraph, it adds nothing. On Neo4j, the configured runtime is used when all of these hold:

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

## What the pipelined runtime of Neo4j 2026.05 can lose from a `CALL` subquery

While Infrahub supports Neo4j 2026.05, do not put all of these parts in one query, because its pipelined runtime then loses rows of the subquery without an error:

- a `CALL` subquery that sorts, filters the sorted rows, and ends with `LIMIT 1`
- an `ORDER BY` after the subquery
- a last `ORDER BY` that starts with the same key and has a `LIMIT`

The plan shows the three parts as `Limit` above `Filter` above `Sort` in the subquery, and `PartialTop` above a second `Sort`. Neo4j can also choose this plan when the filter comes before the `ORDER BY` in the text. To check a version of Neo4j, run this on an empty database:

```cypher
UNWIND range(1, 10) AS i
CREATE (n:Item {id: i})
WITH n, i UNWIND range(1, 5) AS f
CREATE (n)-[:HAS]->(field:Field)
WITH i, f, field UNWIND range(1, f) AS e
CREATE (field)-[:VALUE {from: 100 * i + 10 * f + e}]->(:Value)
```

```cypher
// The last change of each item ends with 55: 155, 255, 355 and so on
MATCH (n:Item)-[:HAS]->(field)
CALL (field) {
    MATCH (field)-[r:VALUE]->()
    WITH r.from AS changed
    ORDER BY changed DESC
    WITH changed
    WHERE changed > 0
    RETURN changed
    LIMIT 1
}
WITH n, max(changed) AS last_change
ORDER BY n.kind
RETURN n.id, last_change
ORDER BY n.kind, last_change DESC
LIMIT 13
```

On the pipelined runtime, Neo4j 2026.05.0 Enterprise returns 344 for item 3 in every run, which is the last change of its fourth field, not of its fifth. It returns 355 on the slotted and the parallel runtime, and Neo4j 2026.10.1 Enterprise returns 355 on all three, with the same plan on the pipelined runtime. The result depends on the `LIMIT`: with 10 in place of 13, it is correct on both versions.

On a branch other than the default and the global branch, `NodeGetListQuery` (`backend/infrahub/core/query/node.py`) reads the last update of each node with such a subquery. There, `_add_node_order_attributes` therefore does not group the nodes by their peers when the query must read a later sort key and also sorts or filters by the last update: some nodes got an earlier time as their last update, and the pages were wrong. On the default and the global branch, the node itself stores its last update, so the query has no such subquery and groups the nodes. Remove the condition `can_group_by_peers` when Infrahub no longer supports Neo4j 2026.05.

## What write subqueries and `Eager` operators cost on the pipelined runtime

When a write query writes under a condition for each row, write with `FOREACH` over a list of one or zero items, not with one `CALL` subquery per condition, and count the `Eager` operators of the plan with `EXPLAIN`. On the pipelined runtime, a write subquery for each row and each `Eager` operator add time that the database hits of a `PROFILE` do not show, and the `CALL` form needs more `Eager` operators for the same clauses.

```cypher
// ❌ one subquery for each condition
CALL (r, source, target) {
    WITH r, source, target
    WHERE r.branch <> $branch_name
    CREATE (source)-[:$(type(r)) $rel_props_delete ]->(target)
}
CALL (r) {
    WITH r
    WHERE r.branch = $branch_name
    SET r.to = $current_time
}
// ✅ the same conditions without a subquery
FOREACH (_ IN CASE WHEN r.branch <> $branch_name THEN [1] ELSE [] END |
    CREATE (source)-[:$(type(r)) $rel_props_delete ]->(target)
)
FOREACH (_ IN CASE WHEN r.branch = $branch_name THEN [1] ELSE [] END |
    SET r.to = $current_time
)
```

Measured on Neo4j 2026.10.1 Enterprise, with every page in memory. Each query runs five conditional writes for each of 100,000 rows, and each row passes one of the five conditions. The database hits of the four queries are within 10% of each other on the pipelined runtime. The times are relative to the second query:

| Form of the five writes | `Eager` operators | Time, pipelined | Time, slotted |
|---|---|---|---|
| `CALL`, with `CREATE` only | 1 | 2.2 | 1.4 |
| `FOREACH`, with `CREATE` only | 1 | 1 | 1 |
| `CALL`, with `CREATE` and then a `SET` of properties that the query reads from another edge | 15 | 8.5 | 3.2 |
| `FOREACH`, with the same `CREATE` and `SET` | 5 | 4.3 | 1.4 |

- The subquery and the `Eager` operators cost time separately. On the pipelined runtime, the `CALL` form took about twice as long as the `FOREACH` form with the same clauses, and the `SET` clauses, which add the `Eager` operators, made either form take about four times as long.
- The cost of the subqueries grows with their number. With `CREATE` only, one `CALL` took 1.3 times as long as one `FOREACH` on the pipelined runtime, and five took 2.2 times as long.
- The details of an `Eager` operator in the plan name the read and the write that conflict, such as `read/set conflict for property: branch`.
- An attribute rename on 20,000 attributes was measured in two forms. The subquery form read the edges in one `CALL` for each attribute and edge type, and wrote with five `CALL` subqueries for each edge. The other form reads them in one pass and writes with `FOREACH`. The subquery form took 4.9 times as long on the pipelined runtime and 1.3 times as long on the slotted runtime. The plans had 18 and 7 `Eager` operators. The database hits of the two forms were within 20% of each other, and so were the totals of the operator times of their profiles.
- The writes account for most of that difference. With the `FOREACH` writes in both, the one pass, an `ORDER BY` followed by `head(collect())` with the attribute, the edge type and the peer as grouping keys, took up to 20% less time than the read `CALL`. The sort then holds the edges of every attribute at once.
- `FOREACH` holds write clauses only (`CREATE`, `MERGE`, `SET`, `REMOVE`, `DELETE`). Compute what the write needs before it, such as `startNode(r)` and `endNode(r)`. A write that needs a `MATCH` for each row keeps its `CALL` subquery.
- No run read a page from disk. Database hits count for more of the time of a query that does.

`AttributeRenameQuery` (`backend/infrahub/core/migrations/query/attribute_rename.py`) writes with `FOREACH` for this reason. To compare two texts of a query yourself, see [Compare two texts of a query](../../guides/backend/writing-benchmarks.md#compare-two-texts-of-a-query).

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
