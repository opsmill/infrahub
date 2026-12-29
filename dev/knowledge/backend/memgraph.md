# Memgraph Compatibility

> Part of: `dev/knowledge/backend/` | Related: [Query Pattern](query-pattern.md), [Testing](testing.md)

Every Cypher query must run on both Neo4j and Memgraph. Read this before you write or change one.

## Where the two databases differ

Queries are written in Neo4j Cypher. The dialects in
[`infrahub/database/dialect/`](../../../backend/infrahub/database/dialect/) hold what differs.
For Memgraph, [`MemgraphDialect.adapt_index_hints`](../../../backend/infrahub/database/dialect/memgraph.py)
also rewrites each query as it runs: it removes index hints, and applies regular expressions that
match the text of specific clauses.

A rewrite that does not match leaves the Neo4j text in the query, and Memgraph refuses it. Run a new
or changed query on both databases.

## Rules for a query

**Give a dynamic relationship type a variable name, and set its properties afterwards.** Memgraph has
no dynamic types, so the rewrite creates one statement for each known type. It only reads each `SET`
that starts its own line.

```cypher
// ✅
CREATE (a)-[edge:$(edge_type)]->(b)
SET edge = $properties
SET edge.branch = $branch

// ❌ no variable name, a property map in the pattern
CREATE (a)-[:$(edge_type) $properties]->(b)

// ❌ the second property is not on a line that starts with SET
SET edge.branch = $branch,
    edge.from = $at
```

**Put a `WITH` between an update and an `UNWIND`.** Memgraph refuses an `UNWIND` right after a `SET`.

**Put a `WITH` before an `ORDER BY` that follows a `WHERE`.**

**Do not rely on a quantified path pattern.** Memgraph has none. Where Neo4j walks a variable number
of hops with conditions on each hop, Memgraph reads one level per query with
[`walk_levels`](../../../backend/infrahub/core/ownership/walk.py). Keep the conditions of one level in
one method that both databases use. The levels are separate queries, so a change between two of them
can give a mixed result.

**Keep the `NoOwner` vertex when a delete removes vertices without edges.** Every "no owner" write
ends at it.

## Behavior that differs

- Memgraph gets no edge indexes. With them, Memgraph 3.14.0 returned wrong results for some reads.
- Batched transactions run without batches.
- A mutation that draws from an IP pool through a relationship is refused.
- A transaction that needs a lock another one holds gets a conflict on Memgraph, where Neo4j makes it
  wait. The tests of lock waits run on Neo4j only, so the writes they cover are not verified on
  Memgraph.

## Tests

```bash
INFRAHUB_DB_TYPE=memgraph uv run pytest backend/tests/component/<path>
INFRAHUB_DB_TYPE=neo4j uv run pytest --neo4j backend/tests/component/<path>
```

Mark a test `neo4j` only when it reads something that Neo4j alone provides, such as a query plan or a
blocked transaction. A test so marked runs only with `--neo4j`.

A migration that fails on Memgraph can surface as `TransactionError: Transaction failed`. Search the
log for `MemgraphError` to find the query that failed first.
