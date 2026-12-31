---
name: optimizing-neo4j-cypher-query
description: Use when an Infrahub page, API call, GraphQL query, branch operation or migration is slow, when a query of the Infrahub backend is slow or its EXPLAIN or PROFILE plan has to be read, when Neo4j reports a MemoryPoolOutOfMemoryError, or when looking for the database queries that become slow or run out of memory on a large instance before a user reports one. For writing a new query, use neo4j-cypher-guide.
---

# Find and fix expensive Cypher queries

Measure before you name a cause, and measure again after the fix. A query that is fast on a small
graph can still fail on a large one.

| You have | Start with |
|---|---|
| No report yet, and you want the queries that fail on a large instance | [Find queries that grow](#find-queries-that-grow) |
| A question about one query, such as "does it run out of memory?" | [Measure how the memory grows](#4-measure-how-the-memory-grows) |
| A slow operation, or a query that ran out of memory | [Diagnose one query](#diagnose-one-query) |

## Find queries that grow

### 1. Scan for lists in `DISTINCT` rows

```bash
python3 .agents/skills/optimizing-neo4j-cypher-query/scripts/scan_distinct_lists.py
```

Each line is a candidate, and `COLLECT { }` stands for a list that the clause itself builds. It is a
problem when both the number of rows and the length of the list grow with the instance, and the plan runs
the clause with `Distinct` and not with `OrderedDistinct`.

### 2. Read the query log of a large run

Neo4j Enterprise logs the time, memory and page hits of every query. With the logs of a performance
test in a folder, rank the queries, or compare the same test on a small and a large dataset:

```bash
SCRIPT=.agents/skills/optimizing-neo4j-cypher-query/scripts/profile_slow_query.py
python3 $SCRIPT --logs <folder> summary --sort memory
python3 $SCRIPT compare <folder of the small run> <folder of the large run> --sort memory
```

The memory in the log leaves out the changes that a query has not committed yet. A query that writes can
show 0 MiB there, so use `profile` for it.

Queries that Infrahub runs inside a transaction have no name in the log. They appear as `unnamed` with
the start of their text. A query can be missing from the log for three reasons, and none of them means
that it is fast: nobody called it, it did not end, or Neo4j deleted the file, because it keeps only the
last files of 20 MB. The script prints the period that the log covers and the queries without an end.

### 3. Read the code for what the tools do not see

Compare the queries of the area with `references/cypher-profile-anti-patterns.md`. Also look for cost
outside the query: a loop that runs one query per node, a transaction that writes a whole branch, or an
event that lists every changed node.

### 4. Measure how the memory grows

The three steps above only give candidates. Measure each one with a benchmark in
`backend/tests/benchmark/`, at three sizes:

1. **Find or write the benchmark.** Search that folder for the query. When no benchmark runs it, write
   one with `dev/guides/backend/writing-benchmarks.md`. Use the arguments of the real call, with the same
   order and limit: do the action once on a local instance and list its queries with `find-slow`, which
   is described below, or read the call in the code. One action can run several queries, such as a page
   and its count.
2. **Make the dataset like the instance.** When the query reads every attribute and relationship of a
   node, their number counts as much as the number of nodes. When it reads what the open branches
   changed, let each branch change a few nodes. 1,000 nodes and 25 branches take about a minute.
3. **Check its memory** with the `check_peak_memory` fixture. The section *Limit the memory of Neo4j* of
   the same guide describes it.
   The fixture refuses a query that writes, and that section says how to measure one.
4. **Run it at three sizes**: as it is, on a copy of the file with 4 times the nodes, and on a copy with 4
   times the open branches. Change only the constants of the dataset, and delete the copies afterwards.

```bash
INFRAHUB_LOG_LEVEL=CRITICAL uv run pytest backend/tests/benchmark/<file>.py --dist=no -s
```

The section *Peak memory in Neo4j* at the end of the output lists the memory of each query, also when a
copy fails on its limit. `check_peak_memory` measures the default runtime. Infrahub Enterprise runs the
queries that read outside a transaction on the parallel runtime, which can need more than twice the
memory. Measure it in the copies only, and print the plan, because the container is gone after the run:

```python
rendered = exec_async(build_query).render()
_, metadata = exec_async(
    db.execute_query_with_metadata,
    query="CYPHER runtime = parallel\nPROFILE\n" + rendered.text,
    params=rendered.params,
    name="growth",
)
print(metadata["profile"]["args"]["GlobalMemory"], "bytes")
print(metadata["profile"]["args"]["string-representation"])
```

Compare the sizes:

| Memory with 4 times the data | Meaning |
|---|---|
| About the same | The memory does not depend on this data |
| Up to about 4 times | It grows with the data. Divide the added memory by the added nodes, and use that for the nodes that the large instance has more |
| Clearly more than 4 times | It grows faster than the data, usually because a list or an expansion is repeated for every row. Fix it, even when the memory is small today |

When the memory grows with the nodes and with the branches, also run a copy with 4 times both. Multiply
the two growths only when this run shows that they multiply, and add them otherwise.

Then say how many of these queries fit at the same time: all running queries share 70% of the Neo4j
heap, and `docs/docs/deploy-manage/install-configure/install/enterprise.mdx` has the heap of each
documented size. The result is a projection, which can be wrong by a factor of two or more.

The plan also shows the database hits. Compare them with the rows returned, because a query can need
little memory and still read the whole kind. The CodSpeed report shows neither: CodSpeed measures the
Python process and not Neo4j.

Keep the benchmark and its limit, so that CI fails when a later change makes the query need more memory.
Report only what you measured, and list the candidates that a measurement ruled out, so nobody examines
them again.

## Diagnose one query

`$SCRIPT` is the path above. It reads the log of the local `infrahub-database-1` container. Use
`--container` for another one. The Community edition writes no query log.

1. **Reproduce the operation once** on a dataset where it is slow. When you have no such dataset, load
   more nodes or open more branches first, and compare the plans of both sizes.
2. **Find the query**: `python3 $SCRIPT find-slow --since "<time before step 1, in UTC>"`, with
   `--name <query name>` when you know it, or `--text <part of the query>` for a query without a name. Failed queries come first. Compare
   `planning ms` with `ms`: when most of the time is planning, the query text is the problem, not the
   data.
3. **Get its text and parameters**: `python3 $SCRIPT extract <bolt_id>`. When the log has no ids, use
   `--time` instead. The script warns when a value holds an apostrophe, because the log does not show
   where such a value ends. Compare the values with the call then.
4. **Profile it**: `python3 $SCRIPT profile <bolt_id>`. The script removes a runtime option, such as
   `parallel`, and rolls the transaction back, so profiling a write changes nothing. Add `--keep-runtime`
   for a query that ran out of memory, because the parallel runtime can need more than twice the memory
   and Infrahub Enterprise uses it for queries that read outside a transaction. The script only plans a
   query that runs out of memory, or one with `CALL IN TRANSACTIONS`, which Neo4j cannot roll back.
   For a query that writes, use the memory that the transaction holds, which is printed after the plan.
   Neo4j stops the query after 5 minutes. Change that with `--time-limit`.
5. **Read the plan from the bottom up**. The last row of the table runs first: it is the entry point of
   the query. Compare the operators with `references/cypher-profile-anti-patterns.md`.
6. **Change one thing and profile again**. Check that both versions return the same rows. When they do
   not, the change is wrong, however fast it is.

## Fix

- Rewrite the query to use an index that exists before you propose a new one. Search
  `backend/infrahub/core/graph/index.py` first: a function around the property, such as `toString()`,
  hides an index that is already there.
- Ask before you add an index, because every write to that label or relationship type also updates it.
  `dev/knowledge/backend/database-indexes.md` describes how to add one.
- Cover the fix with a component test on the rows the query returns, and see
  `dev/guides/backend/writing-benchmarks.md` for the benchmark.

## When this skill does not answer

Open the page of Neo4j's documentation instead of guessing:

| You need | Page |
|---|---|
| What an operator does that the reference does not name | [Operators](https://neo4j.com/docs/cypher-manual/25/planning-and-tuning/operators/) |
| Which clause causes an operator, with an example query | [Operators in detail](https://neo4j.com/docs/cypher-manual/25/planning-and-tuning/operators/operators-detail/). The page is very long, so search it for the name of the operator |
| What a column of the plan means | [Understanding query plans](https://neo4j.com/docs/cypher-manual/25/planning-and-tuning/execution-plans/) |
| Why the estimated rows are wrong, and when Neo4j plans a query again | [Statistics and execution plans](https://neo4j.com/docs/operations-manual/current/performance/statistics-execution-plans/) |
| The syntax of an index, scan or join hint | [Index hints](https://neo4j.com/docs/cypher-manual/25/indexes/performance-indexes/index-hints/) |
| Which transactions run now, and what they hold | [Show and terminate transactions](https://neo4j.com/docs/operations-manual/current/database-internals/show-and-terminate-transactions/) |
| The settings that limit the memory of a transaction | [Memory configuration](https://neo4j.com/docs/operations-manual/current/performance/memory-configuration/) |
| The settings and the fields of the query log | [Logging](https://neo4j.com/docs/operations-manual/current/monitoring/logging/#query-logging) |

Read `dev/knowledge/backend/cypher-runtimes.md` for the runtimes that Infrahub uses. Where the
documentation and this skill differ, follow this skill. Ask before you terminate a transaction on an
instance that other people use, because Neo4j rolls back its writes.

## Report

Give one table, ordered by the effect on the user:

| Column | Content |
|---|---|
| User action | What the user does, such as "open the list of numbers of a pool" |
| Query | Class and module |
| Measured | Rows, database hits and memory at each size |
| Projected | Memory on a large instance, marked as a projection |
| Cause | The operator or the clause, from the plan |
| Fix | The change you tried and its measurements, or "not tried" |

## Common mistakes

- **Optimizing the first slow query in the log.** `summary` ranks by the total time of all calls.
- **Comparing the times of two runs.** The first run reads from disk and the second from memory. Compare
  database hits and memory, and report the time of a repeated run for the user's view.
- **Reading the growth from a very small graph.** The default runtime reserves memory in advance, which
  hides the growth. Use a dataset that is large enough to change the memory.
- **Calling a label scan a problem.** A scan of 1,000 nodes that returns 1,000 rows is correct. Compare
  database hits with the rows returned.
