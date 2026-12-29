---
paths:
  - "backend/infrahub/**/*.py"
---

# Query construction

Applies when writing or changing a `Query` class or the code that creates one.

- A `Query` sends nothing to the database while it is built: when its text depends on a lookup, a builder or planner does the lookup and passes the decision to the query.
- Build the text of a new query in `__init__`; `query_init()` is for the older queries that already have one.
- For automatic pagination, set `order_by` on `Query` to a unique key; `render()` places `ORDER BY` after `RETURN` and before `SKIP`/`LIMIT`. A read that pages in its own text sorts directly before its `SKIP`/`LIMIT`; without a total order a page can skip or repeat rows.
- Do not add a caller of `AttributeSchema.get_query_filter` or `RelationshipSchema.get_query_filter`; write the Cypher pattern in the query module.
- Keep a list you `collect()`, such as `branch_windows` or a list of ids, out of the keys of a `DISTINCT`, a `UNION` or a grouping with many rows: Neo4j counts the memory of the list for each distinct row, and the query runs out of memory at scale. Make the rows distinct in a subquery that does not import the list, and use `UNION ALL` in a subquery that does.
- In a `CALL` subquery that runs for many rows, keep one row with `ORDER BY` and `LIMIT 1`, and do not group by a variable that has several values for each row: the parallel runtime, which Infrahub Enterprise uses, keeps every group in memory until the query ends. For a query that can run after a write in the same transaction, first read when a `LIMIT` fails: `dev/knowledge/backend/cypher-runtimes.md`.

Full reference: `dev/knowledge/backend/query-shape-from-data.md`, `dev/knowledge/backend/query-pattern.md` §"Initialization", §"Pagination" and §"Keep a collected list out of the keys of a `DISTINCT`, a `UNION` or a grouping", `dev/knowledge/backend/cypher-runtimes.md` §"What the parallel runtime keeps in memory".
