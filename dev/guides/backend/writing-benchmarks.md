# Writing benchmarks

Use this guide when a change adds or alters a database query, or changes how much work a request
does. The benchmarks live in `backend/tests/benchmark/` and run in CI through CodSpeed, which
compares each result with the base branch. See [Benchmark Tests](../../knowledge/backend/testing.md#benchmark-tests-backendtestsbenchmark)
for the infrastructure.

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

1. Reuse the fixtures in `backend/tests/benchmark/conftest.py` before creating data. The `fleet` fixture creates cars and their owners once per module, `run_graphql` checks, warms up and measures a GraphQL operation, and `create_changed_branch` builds a branch with changes. Build any other dataset in a fixture with `scope="module"`, so CodSpeed measures the operation and not the setup.
2. Run the operation once before measuring and assert on its result. A benchmark whose input misses the changed path reports "no change" without measuring anything.
3. Run a few warm-up calls so Neo4j plans the query text once. Use `NBR_WARMUP` from the neighbouring benchmarks.
4. Pass the coroutine function and its arguments to `aio_benchmark`.

```python
def test_query_filtered_on_relationship_attribute(
    exec_async: Callable[..., Any], aio_benchmark: Callable[..., Any], db: InfrahubDatabase, fleet: Fleet
) -> None:
    kwargs = {"db": db, "schema": "TestCar", "filters": {"owner__name__value": fleet.owner_names[0]}, "branch": fleet.branch}
    assert len(exec_async(NodeManager.query, **kwargs)) == CARS_PER_OWNER

    for _ in range(NBR_WARMUP):
        exec_async(NodeManager.query, **kwargs)

    aio_benchmark(NodeManager.query, **kwargs)
```

`backend/tests/benchmark/test_nodemanager_reads.py` has complete examples for node reads,
`test_writes.py` for writes and mutations, and `test_graphql_reads.py` for GraphQL reads.

## Verify

Run the benchmark locally from the repository root:

```sh
INFRAHUB_LOG_LEVEL=CRITICAL uv run pytest -v backend/tests/benchmark/<file>.py --dist=no --codspeed
```

Without the CodSpeed runner, `--codspeed` measures wall time. To confirm the benchmark reaches the
changed code, run it against the code before your change and compare the two times: a result that
does not move means the input takes a different path.
