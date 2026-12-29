# Writing benchmarks

Use this guide when a change adds or alters a database query, or changes how much work a request
does. The benchmarks live in `backend/tests/benchmark/` and run in CI through CodSpeed, which
compares each result with the base branch. See [Benchmark Tests](../../knowledge/backend/testing.md#benchmark-tests-backendtestsbenchmark)
for the infrastructure.

CI compares the CPU work of the Python process, not the time Neo4j spends on a query. When a change is
about the speed of a query, time the old and the new query yourself and put the comparison in the pull
request description.

## Decide whether a benchmark is needed

- If the change adds or alters a Cypher query, add a benchmark.
- If the change adds a loop of database calls, or changes batching or caching, add a benchmark.
- If the change makes the cost of a request grow with the number of stored nodes, branches or relationships, add a benchmark.
- If the change only renames, moves or reformats code, add none.

Search `backend/tests/benchmark/` for the function or query you changed. If a benchmark already
runs it with an input that takes your path, keep it. If it runs a neighbouring path, extend it.

## Choose where it goes

- If it runs in a few seconds with a small dataset, add it to `backend/tests/benchmark/`.
- If it needs a large dataset or runs for minutes, add it to `backend/tests/benchmark/intensive/`. CI runs that directory only on pull requests with the `ci/run-intensive-benchmarks` label.
- If it cannot run in CI, add it to `backend/tests/query_benchmark/`, which is run by hand, and state why in the pull request description.

## Write the benchmark

1. Reuse the fixtures in `backend/tests/benchmark/conftest.py` (`exec_async`, `aio_benchmark`) before creating data. A dataset fixture is private to the module that defines it, so move it to `conftest.py` or copy it before another module can use it. Build any other dataset in a fixture with `scope="module"`, so CodSpeed measures the operation and not the setup.
2. Run the operation once before measuring and assert on its result. A benchmark whose input misses the changed path measures a different path and can report "no change", so check that the input reaches the changed code.
3. Run a few warm-up calls so Neo4j plans the query text once. Use `NBR_WARMUP`, as the neighbouring benchmarks do.
4. Pass the coroutine function and its arguments to `aio_benchmark`.

```python
def test_lookup_by_owner_with_few_cars(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    default_branch: Branch,
    filtered_lookup_data: FilteredLookupData,
) -> None:
    kwargs = {
        "db": db,
        "schema": "TestCar",
        "filters": {"owner__ids": [filtered_lookup_data.john_id]},
        "branch": default_branch,
    }
    assert len(exec_async(NodeManager.query, **kwargs)) == CARS_OF_JOHN

    for _ in range(NBR_WARMUP):
        exec_async(NodeManager.query, **kwargs)

    aio_benchmark(NodeManager.query, **kwargs)
```

`backend/tests/benchmark/test_nodemanager_filtered_lookups.py` has this example with its dataset
fixture. `backend/tests/benchmark/test_graphql_query.py` has GraphQL reads, and
`backend/tests/benchmark/intensive/test_batch_create.py` has an intensive benchmark.

## Limit the memory of Neo4j

CodSpeed measures the Python process, so a query that starts to use much more memory in Neo4j still
reports "no change". If the query makes rows distinct, groups or sorts them, or collects a list, also
check its memory:

1. Take the `check_peak_memory` fixture and call it before `aio_benchmark`, with the query and a limit in bytes. It runs the query once with `PROFILE`, fails above the limit, lists the memory at the end of the test output, and adds it to the CodSpeed telemetry run as `neo4j.peak_memory_bytes`.
2. Call `refresh_planner_statistics` (`backend/tests/helpers/planner_statistics.py`) at the end of the dataset fixture. Without it, the plan can come from the data of an earlier module, and the memory changes with the order of the modules.
3. Set the limit to about twice the value of a run, and create enough branches and nodes that the query you want to prevent goes over it.

```python
check_peak_memory(exec_async(build_query), PAGE_MEMORY_LIMIT)
aio_benchmark(read_page)
```

Use it only for a query that changes nothing during the benchmark. The memory in a profile leaves out
the changes that a transaction holds until it ends, and Neo4j counts them against the same limit, so
the check fails for a query that writes. To measure one, read `estimatedUsedHeapMemory` of
`SHOW TRANSACTIONS` in the same transaction after the query, and then roll back.

When a benchmark fails on its limit, look for a list in the keys of a `DISTINCT`, a `UNION` or a
grouping before you raise it: [Query Pattern](../../knowledge/backend/query-pattern.md#keep-a-collected-list-out-of-the-keys-of-a-distinct-a-union-or-a-grouping).
`backend/tests/benchmark/test_reads_across_branches.py` has complete examples.

## Verify

Run the benchmark locally from the repository root:

```sh
INFRAHUB_LOG_LEVEL=CRITICAL uv run pytest -v backend/tests/benchmark/<file>.py --dist=no --codspeed
```

Without the CodSpeed runner, `--codspeed` measures wall time. To confirm the benchmark reaches the
changed code, run it against the code before your change and compare the two times: a result that
does not move means the input takes a different path.

## Compare two texts of a query

Use these steps when you rewrite a query and need to know which text is faster, before a benchmark
records the result.

1. Build the data once. Run each text in a transaction that you roll back, so that every run starts
   from the same graph: a write query that commits changes the graph that the next run reads.
2. Alternate the texts between rounds, and discard the first round of each text, in which Neo4j
   plans it.
3. Compare the time that the server reports, `result_available_after` plus `result_consumed_after`
   of the result summary of the driver. Measure on the default runtime, which is the one that
   Infrahub uses for a write query.
4. Do not rank the texts by the database hits of a `PROFILE`. Hits count reads of the store, and
   one of two texts with nearly the same hits took 4.9 times as long as the other: see
   [What write subqueries and `Eager` operators cost on the pipelined runtime](../../knowledge/backend/cypher-runtimes.md#what-write-subqueries-and-eager-operators-cost-on-the-pipelined-runtime).
5. For a write query, read the vertices and edges that each text wrote before the rollback, and
   check that both texts wrote the same ones.
6. Repeat with several times as much data. A difference that grows with the data comes from the
   work for each row, and a difference that stays the same is a fixed cost.
