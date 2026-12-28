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
| A question about one query, such as "does it run out of memory?" | [The growth check](#1-run-the-growth-check), with a case for that query |
| A slow operation, or a query that ran out of memory | [Diagnose one query](#diagnose-one-query) |

## Find queries that grow

### 1. Run the growth check

```bash
uv run pytest backend/tests/query_benchmark/growth
```

It needs Docker and takes about a minute. It measures each query at a base size, with 4 times the
nodes, then with 4 times the open branches, and projects the database hits and the memory to a large
instance.

| Finding | Meaning |
|---|---|
| Runs out of memory on the small size, the small and medium sizes, or every documented size | One call needs more than Neo4j allows for all transactions together, with the heap of the sizes in the Enterprise installation guide |
| Takes N% of the memory of the small size | One call fits, but a few users at the same time do not |
| Is slow | The user waits about 5 seconds or more |
| Does work that grows faster than the data | An expansion or a check is repeated for every row |
| Reads more to return the same rows | The query reads the whole kind for an answer of a fixed size |
| Runs out of the memory of the test container | The query failed on the slotted and on the default runtime, which is a finding for its size |
| Is not projected | The query ran out of memory on the slotted runtime but not on the default one. The two do not compare, so use a smaller graph for the projection |

The projection can be wrong by a factor of two or more. It leaves out the cost of values that were
changed on the open branches, because these branches are empty. It counts what Neo4j reads and holds,
not the time it spends comparing values.

The memory is that of the slotted runtime. The default runtime can need less, so when a projection is
near a limit, measure the query at full size on both. For a query that writes, the memory includes the
changes that are not committed yet.

The check stores the plan of each query in
`backend/tests/query_benchmark/query_performance_results/growth/`. To measure one query closer to a
large instance, select its case and a larger graph of up to 60 units. 40 units take about 2 minutes:

```bash
uv run pytest backend/tests/query_benchmark/growth -k report --growth-case "a namespace" --growth-units 40
```

The check measures only the queries in `cases.py`. For each query in the area you examine:

1. Find the call: do the action once on a local instance and list its queries with `find-slow`, which
   is described below. One action can run several queries, such as a page and its count. Add one case
   for each.
2. Use the arguments of that call, with the same order and limit. A query without them measures
   something else.
3. Set `reads_every_node` only when the query cannot avoid the read, such as for a sorted page or a
   count, and give the reason.

A case that returns no rows fails the test, because it does not reach the data.

### 2. Scan for lists in `DISTINCT` rows

```bash
python .agents/skills/optimizing-neo4j-cypher-query/scripts/scan_distinct_lists.py
```

Each line is a candidate, and `COLLECT { }` stands for a list that the clause itself builds. It is a
problem when both the number of rows and the length of the list grow with the instance, and the plan runs
the clause with `Distinct` and not with `OrderedDistinct`.

### 3. Read the query log of a large run

Neo4j Enterprise logs the time, memory and page hits of every query. With the logs of a performance
test in a folder, rank the queries, or compare the same test on a small and a large dataset:

```bash
SCRIPT=.agents/skills/optimizing-neo4j-cypher-query/scripts/profile_slow_query.py
python $SCRIPT --logs <folder> summary --sort memory
python $SCRIPT compare <folder of the small run> <folder of the large run> --sort memory
```

The memory in the log leaves out the changes that a query has not committed yet. A query that writes can
show 0 MiB there, so use `profile` or the growth check for it.

Queries that Infrahub runs inside a transaction have no name in the log. They appear as `unnamed` with
the start of their text. A query that is missing from the log was not called, which does not mean that
it is fast.

### 4. Read the code for what the tools do not see

Compare the queries of the area with `references/cypher-profile-anti-patterns.md`. Also look for cost
outside the query: a loop that runs one query per node, a transaction that writes a whole branch, or an
event that lists every changed node.

### 5. Confirm each candidate

Add it to `cases.py` or profile it. Report only what you measured, and list the candidates that a
measurement ruled out, so nobody examines them again.

## Diagnose one query

`$SCRIPT` is the path above. It reads the log of the local `infrahub-database-1` container. Use
`--container` for another one. The Community edition writes no query log.

1. **Reproduce the operation once** on a dataset where it is slow. For a query that is only slow on a
   large instance, add a growth case instead. The check stores its plan, so continue with reading it.
2. **Find the query**: `python $SCRIPT find-slow`, with `--name <query name>` when you know it, or
   `--text <part of the query>` for a query without a name. Failed queries come first. Compare `planning ms` with `ms`: when most of the time is planning, the query
   text is the problem, not the data.
3. **Get its text and parameters**: `python $SCRIPT extract <bolt_id>`. When the log has no ids, use
   `--time` instead. The script warns when a value holds an apostrophe, because the log does not show
   where such a value ends. Compare the values with the call then.
4. **Profile it**: `python $SCRIPT profile <bolt_id>`. The script removes a runtime option, such as
   `parallel`, and rolls the transaction back, so profiling a write changes nothing. It only plans a
   query that runs out of memory, or one with `CALL IN TRANSACTIONS`, which Neo4j cannot roll back.
   For a query that writes, use the memory that the transaction holds, which is printed after the plan.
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

- **Optimizing the first slow query in the log.** Rank by time multiplied by the number of calls.
- **Comparing the times of two runs.** The first run reads from disk and the second from memory. Compare
  database hits and memory, and report the time of a repeated run for the user's view.
- **Measuring memory with the default runtime on a small graph.** It reserves a fixed buffer, which
  hides the growth. The growth check uses `CYPHER runtime = slotted`.
- **Calling a label scan a problem.** A scan of 1,000 nodes that returns 1,000 rows is correct. Compare
  database hits with the rows returned.
