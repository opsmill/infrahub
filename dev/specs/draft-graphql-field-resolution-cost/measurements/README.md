# Measurements of GraphQL field resolution for list queries

> Part of: [draft-graphql-field-resolution-cost](../spec.md) | Related: [research.md](../research.md)

The result files that [research.md](../research.md) cites, and the scripts that produced them.

## Result files

| File | Produced by | Content |
|------|-------------|---------|
| [full.json](full.json) | `test_measure`, 1,000 nodes | Counts of fields, awaitables, tasks, and coroutines. Timings with the same context and with a new context. Timings of parsing, validation, analysis, and JSON encoding |
| [quick.json](quick.json) | `test_measure`, 50 nodes, 3 runs | The same measurements for 50 nodes |
| [breakdown.json](breakdown.json) | `test_profile_breakdown`, 1,000 nodes | Share of sampled time for each origin and below selected functions |
| [whatif.json](whatif.json) | `test_whatif_sync_edges`, 1,000 nodes | CPU time of the real query with `count` and `edges` read synchronously |
| [whatif_distinct.json](whatif_distinct.json) | `test_whatif_distinct_peer_ids`, 1,000 nodes | CPU time of the real query when each distinct peer is constructed once |
| [nodb_full_asyncio.json](nodb_full_asyncio.json) | `nodb_bench.py`, asyncio event loop | CPU time of graphql-core over the captured data, for each variant |
| [nodb_full_uvloop.json](nodb_full_uvloop.json) | `nodb_bench.py`, uvloop | The same on uvloop |
| `synthetic_gc32_1.json` to `synthetic_gc32_3.json` | `synthetic_bench.py`, graphql-core 3.2.13 | CPU time on a schema built with graphql-core only |
| `synthetic_gc33_1.json` to `synthetic_gc33_3.json` | `synthetic_bench.py`, graphql-core 3.3.2 | The same on graphql-core 3.3.2 |
| [error_check_output.txt](error_check_output.txt) | `error_check.py`, 50 nodes | The response when the relationship resolver of one node raises an error |
| [package_checks.txt](package_checks.txt) | The commands in the file | Version constraints, the import error with graphql-core 3.3.2, and the metadata of the packages named in the research |

Files that were not kept:

- `full.capture.json` (2 MB) and `quick.capture.json` (101 KB) hold the dicts that the resolvers
  returned for 1,000 and for 50 nodes. They are above the size kept in the repository. `test_measure`
  writes them again, next to its output file. `nodb_bench.py` and `error_check.py` read one of them.
- The pytest logs. They hold no figure.

## Why the scripts are in this file

The four scripts are stored below as code blocks, not as `.py` files. They do not pass the lint and
type checks that CI runs on every Python file of the repository, and the changes needed to pass them
are not small:

- Each script declares resolvers with `async def` that await nothing. This is what the measurement
  compares.
- The scripts use `Any` for GraphQL values and replace resolvers on schema objects.
- `test_tmp_profile_graphql.py` imports `pyinstrument`, which is not a dependency of the project.

To run a script, save its code block to a file with the name in the heading.

## Conditions of the runs

- One 4-CPU cloud container, Python 3.13.18, graphql-core 3.2.13, graphene 3.4.3.
- Neo4j `2026.05.0-enterprise` in a local container, started by the test fixtures.
- Two other benchmarks ran on the same CPUs at the same time. Absolute times are indicative.
- The data set is `backend/tests/test_data/dataset04.py`.

## `test_tmp_profile_graphql.py`: counts, timings, and profile of the real queries

It needs Docker for the Neo4j container. It is a copy of the harness of the first profile
([draft-read-path-baseline](../../draft-read-path-baseline/README.md)) with four tests:

- `test_measure` counts, for one request with a new context, the fields that graphql-core executes
  (with an `ExecutionContext` subclass), the resolvers that return an awaitable (with a synchronous
  middleware), the `asyncio.gather` calls of graphql-core (with a wrapper), the asyncio tasks (with a
  task factory), and the coroutines that start (with `sys.monitoring`). It captures the dicts that the
  resolvers return. It times the two queries with the same context for every run and with a new context
  for each run. It times the steps that the HTTP handler runs around the execution.
- `test_profile_breakdown` profiles requests with a new context with pyinstrument and reports the
  share of sampled time for each origin and below selected functions.
- `test_whatif_sync_edges` times the real query with the resolvers of today and with `count` and
  `edges` of `PaginatedCoreGraphQLQuery` and `NestedPaginatedBuiltinTag` read synchronously, in 7
  alternating rounds of 3 requests.
- `test_whatif_distinct_peer_ids` times the real query with the code of today and with distinct
  identifiers passed to `NodeManager.get_many`, in 7 alternating rounds of 3 requests.

In the result files, the label `as wired today` means the code of today, without the change that the
test applies.

The tests replace resolvers on the schema object, and one method of `NodeManager`, in memory, and
restore them.

Copy the script to `backend/tests/benchmark/test_tmp_profile_graphql.py`, run one test from the
repository root, and delete the copy:

```bash
PROFILE_OUTPUT=<output.json> PROFILE_NBR_NODES=1000 PROFILE_NBR_RUNS=10 INFRAHUB_LOG_LEVEL=CRITICAL \
  uv run --with pyinstrument pytest -q backend/tests/benchmark/test_tmp_profile_graphql.py \
  --dist=no -p no:cacheprovider -k <test name>
```

`quick.json` used `PROFILE_NBR_NODES=50 PROFILE_NBR_RUNS=3`.

```python
"""Temporary measurement harness for GraphQL field resolution, not meant to be committed."""

import asyncio
import inspect
import json
import os
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
import ujson
from graphql import ExecutionContext, execute, parse, validate
from starlette.responses import JSONResponse

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.initialization import create_default_branch, create_global_branch, create_root_node
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.utils import delete_all_nodes
from infrahub.database import InfrahubDatabase
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.execution import cached_parse, cached_validate, execute_graphql_query
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.middleware import branch_status_middleware
from tests.helpers.graphql import graphql
from tests.test_data.dataset04 import load_data

NBR_NODES = int(os.getenv("PROFILE_NBR_NODES", "1000"))
NBR_WARMUP = 3
NBR_RUNS = int(os.getenv("PROFILE_NBR_RUNS", "10"))
OUTPUT = Path(os.environ["PROFILE_OUTPUT"])
CAPTURE = Path(os.environ.get("PROFILE_CAPTURE", str(OUTPUT.with_suffix(".capture.json"))))

RESULTS: dict[str, Any] = {}
execute_module = sys.modules["graphql.execution.execute"]

QUERY_ATTRIBUTES = """
query {
    CoreGraphQLQuery {
        count
        edges { node { id display_label name { value } query { value } } }
    }
}
"""

QUERY_RELATIONSHIPS = """
query {
    CoreGraphQLQuery {
        count
        edges {
            node {
                id
                display_label
                name { value }
                repository { node { id name { value } } }
                tags { edges { node { id display_label } } }
            }
        }
    }
}
"""


def save() -> None:
    OUTPUT.write_text(json.dumps(RESULTS, indent=2, default=str))


class DbRecorder:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.server_ms = 0.0
        self.queries = 0
        self.rows = 0
        self.by_name: dict[str, list[float]] = defaultdict(lambda: [0, 0.0, 0.0])


@pytest.fixture
def db_recorder(monkeypatch: pytest.MonkeyPatch) -> DbRecorder:
    recorder = DbRecorder()
    original = InfrahubDatabase.execute_query_with_metadata

    async def wrapper(self: InfrahubDatabase, *args: Any, **kwargs: Any) -> Any:
        start = time.perf_counter()
        results, metadata = await original(self, *args, **kwargs)
        end = time.perf_counter()
        server = float(metadata.get("t_first") or 0) + float(metadata.get("t_last") or 0)
        recorder.server_ms += server
        recorder.queries += 1
        recorder.rows += len(results)
        entry = recorder.by_name[kwargs.get("name", "undefined")]
        entry[0] += 1
        entry[1] += end - start
        entry[2] += server
        return results, metadata

    monkeypatch.setattr(InfrahubDatabase, "execute_query_with_metadata", wrapper)
    return recorder


@pytest.fixture(scope="module")
async def reset_environment(db: InfrahubDatabase) -> None:
    registry.delete_all()
    await delete_all_nodes(db=db)
    await create_root_node(db=db)


@pytest.fixture(scope="module")
async def default_branch(reset_environment: None, db: InfrahubDatabase) -> Branch:
    branch = await create_default_branch(db=db)
    await create_global_branch(db=db)
    registry.schema = SchemaManager()
    return branch


@pytest.fixture(scope="module")
async def register_default_schema(db: InfrahubDatabase, default_branch: Branch) -> SchemaBranch:
    schema_branch = registry.schema.get_schema_branch(name=default_branch.name)
    schema_branch.load_schema(schema=SchemaRoot(**internal_schema))
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.process()
    default_branch.update_schema_hash()
    await default_branch.save(db=db)
    return schema_branch


@pytest.fixture(scope="module")
async def dataset(db: InfrahubDatabase, default_branch: Branch, register_default_schema: SchemaBranch) -> None:
    await load_data(db=db, nbr_query=NBR_NODES)


def code_category(filename: str) -> str:
    if "site-packages/graphql/" in filename:
        return "graphql-core"
    if "site-packages/graphene" in filename:
        return "graphene"
    if "site-packages/neo4j" in filename:
        return "neo4j driver"
    if "site-packages/opentelemetry" in filename:
        return "opentelemetry"
    if "site-packages/aiodataloader" in filename:
        return "aiodataloader"
    if "/backend/infrahub/" in filename:
        parts = filename.split("/backend/infrahub/")[1].split("/")
        return f"infrahub/{parts[0]}" if len(parts) > 1 else "infrahub/(top level)"
    if "/backend/tests/" in filename:
        return "test harness"
    if "site-packages/" in filename:
        return "other libraries: " + filename.split("site-packages/")[1].split("/")[0]
    if "/lib/python3" in filename:
        return "python standard library"
    return "other"


class CoroutineCounter:
    """Count the coroutines that start running, by the file that defines them."""

    TOOL_ID = sys.monitoring.PROFILER_ID

    def __init__(self) -> None:
        self.by_category: Counter[str] = Counter()
        self.by_function: Counter[str] = Counter()

    def _on_start(self, code: Any, _offset: int) -> Any:
        if not code.co_flags & inspect.CO_COROUTINE:
            return sys.monitoring.DISABLE
        category = code_category(code.co_filename)
        self.by_category[category] += 1
        self.by_function[f"{category}:{code.co_qualname}"] += 1
        return None

    def __enter__(self) -> "CoroutineCounter":
        sys.monitoring.use_tool_id(self.TOOL_ID, "coroutine-counter")
        sys.monitoring.register_callback(self.TOOL_ID, sys.monitoring.events.PY_START, self._on_start)
        sys.monitoring.set_events(self.TOOL_ID, sys.monitoring.events.PY_START)
        return self

    def __exit__(self, *_: object) -> None:
        sys.monitoring.set_events(self.TOOL_ID, 0)
        sys.monitoring.register_callback(self.TOOL_ID, sys.monitoring.events.PY_START, None)
        sys.monitoring.free_tool_id(self.TOOL_ID)
        sys.monitoring.restart_events()


async def count_one_query(schema: Any, source: str, context: Any, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    stats: dict[str, Any] = {
        "fields_executed": 0,
        "fields_executed_by_field": Counter(),
        "resolver_calls": 0,
        "resolver_returned_awaitable": 0,
        "resolver_returned_awaitable_by_field": Counter(),
        "fields_whose_completed_value_is_awaitable": 0,
        "fields_whose_completed_value_is_awaitable_by_field": Counter(),
        "gather_calls_in_graphql_core": 0,
        "awaitables_passed_to_gather_in_graphql_core": 0,
        "asyncio_tasks_created": 0,
    }

    class CountingContext(ExecutionContext):
        def execute_field(self, parent_type: Any, source: Any, field_nodes: Any, path: Any) -> Any:
            result = super().execute_field(parent_type, source, field_nodes, path)
            name = f"{parent_type.name}.{field_nodes[0].name.value}"
            stats["fields_executed"] += 1
            stats["fields_executed_by_field"][name] += 1
            if self.is_awaitable(result):
                stats["fields_whose_completed_value_is_awaitable"] += 1
                stats["fields_whose_completed_value_is_awaitable_by_field"][name] += 1
            return result

    def counting_middleware(next_: Any, root: Any, info: Any, **kwargs: Any) -> Any:
        result = next_(root, info, **kwargs)
        stats["resolver_calls"] += 1
        if inspect.isawaitable(result):
            stats["resolver_returned_awaitable"] += 1
            stats["resolver_returned_awaitable_by_field"][f"{info.parent_type.name}.{info.field_name}"] += 1
        return result

    original_gather = execute_module.gather

    def counting_gather(*awaitables: Any, **kwargs: Any) -> Any:
        stats["gather_calls_in_graphql_core"] += 1
        stats["awaitables_passed_to_gather_in_graphql_core"] += len(awaitables)
        return original_gather(*awaitables, **kwargs)

    loop = asyncio.get_running_loop()

    def task_factory(loop_: asyncio.AbstractEventLoop, coro: Any, **kwargs: Any) -> asyncio.Task[Any]:
        stats["asyncio_tasks_created"] += 1
        return asyncio.Task(coro, loop=loop_, **kwargs)

    document = parse(source)
    assert not validate(schema, document)
    monkeypatch.setattr(execute_module, "gather", counting_gather)
    loop.set_task_factory(task_factory)
    try:
        with CoroutineCounter() as coroutines:
            result = execute(
                schema=schema,
                document=document,
                context_value=context,
                middleware=[counting_middleware],
                execution_context_class=CountingContext,
            )
            returned_awaitable = inspect.isawaitable(result)
            if returned_awaitable:
                result = await result
    finally:
        loop.set_task_factory(None)
        monkeypatch.setattr(execute_module, "gather", original_gather)
    assert result.errors is None, result.errors

    edges = result.data["CoreGraphQLQuery"]["edges"]
    stats["execute_returned_awaitable"] = returned_awaitable
    stats["nodes_in_response"] = len(edges)
    if edges and "tags" in edges[0]["node"]:
        stats["tag_edges_in_response"] = sum(len(edge["node"]["tags"]["edges"]) for edge in edges)
        stats["nodes_with_a_repository_peer"] = sum(1 for edge in edges if edge["node"]["repository"]["node"])
    stats["coroutines_started_by_origin"] = dict(coroutines.by_category.most_common())
    stats["coroutines_started_total"] = sum(coroutines.by_category.values())
    stats["coroutines_started_top_functions"] = dict(coroutines.by_function.most_common(30))
    for key in list(stats):
        if isinstance(stats[key], Counter):
            stats[key] = dict(stats[key].most_common())
    return stats


async def time_runs(
    name: str, recorder: DbRecorder, run: Callable[[], Awaitable[Any]], runs: int = NBR_RUNS
) -> dict[str, Any]:
    for _ in range(NBR_WARMUP):
        await run()
    recorder.reset()
    wall_start = time.perf_counter()
    cpu_start = time.process_time()
    for _ in range(runs):
        await run()
    cpu = time.process_time() - cpu_start
    wall = time.perf_counter() - wall_start
    plain = {
        "runs": runs,
        "wall_ms_per_run": wall / runs * 1000,
        "process_cpu_ms_per_run": cpu / runs * 1000,
        "neo4j_server_ms_per_run": recorder.server_ms / runs,
        "queries_per_run": recorder.queries / runs,
        "rows_per_run": recorder.rows / runs,
        "by_query": {
            key: {"count_per_run": v[0] / runs, "wall_ms_per_run": v[1] / runs * 1000, "server_ms_per_run": v[2] / runs}
            for key, v in sorted(recorder.by_name.items(), key=lambda item: -item[1][1])
        },
    }
    RESULTS[name] = plain
    save()
    return plain


def time_sync(func: Callable[[], Any], runs: int) -> dict[str, float]:
    func()
    cpu_start = time.process_time()
    wall_start = time.perf_counter()
    for _ in range(runs):
        func()
    return {
        "runs": runs,
        "cpu_ms_per_run": (time.process_time() - cpu_start) / runs * 1000,
        "wall_ms_per_run": (time.perf_counter() - wall_start) / runs * 1000,
    }


@pytest.mark.timeout(3600)
async def test_measure(
    db: InfrahubDatabase,
    default_branch: Branch,
    dataset: None,
    db_recorder: DbRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    default_branch.update_schema_hash()
    shared_params = await prepare_graphql_params(db=db, branch=default_branch)
    schema = shared_params.schema
    RESULTS["environment"] = {
        "python": sys.version,
        "event_loop": type(asyncio.get_running_loop()).__module__,
        "nodes": NBR_NODES,
        "cpu_count": os.cpu_count(),
    }

    # ------------------------------------------------------------------
    # 1. Count fields, awaitables, coroutines and tasks, with a new context as each HTTP request has
    # ------------------------------------------------------------------
    for label, source in (("attributes only", QUERY_ATTRIBUTES), ("with relationships", QUERY_RELATIONSHIPS)):
        params = await prepare_graphql_params(db=db, branch=default_branch)
        db_recorder.reset()
        stats = await count_one_query(schema=schema, source=source, context=params.context, monkeypatch=monkeypatch)
        stats["database_queries"] = {key: value[0] for key, value in db_recorder.by_name.items()}
        RESULTS[f"counts, {NBR_NODES} nodes, {label}, new context"] = stats
        save()

    # second execution on the same context: the dataloaders of the first execution are still on it
    params = await prepare_graphql_params(db=db, branch=default_branch)
    await count_one_query(schema=schema, source=QUERY_RELATIONSHIPS, context=params.context, monkeypatch=monkeypatch)
    db_recorder.reset()
    stats = await count_one_query(
        schema=schema, source=QUERY_RELATIONSHIPS, context=params.context, monkeypatch=monkeypatch
    )
    stats["database_queries"] = {key: value[0] for key, value in db_recorder.by_name.items()}
    RESULTS[f"counts, {NBR_NODES} nodes, with relationships, context used a second time"] = stats
    save()

    # ------------------------------------------------------------------
    # 2. Capture what the resolvers return, to replay it without the database
    # ------------------------------------------------------------------
    capture: dict[str, Any] = {"root": {}, "repository": {}, "tags": {}, "data": {}}
    query_type = schema.query_type
    node_type = schema.type_map["CoreGraphQLQuery"]
    root_field = query_type.fields["CoreGraphQLQuery"]
    original_resolvers = {
        "root": root_field.resolve,
        "repository": node_type.fields["repository"].resolve,
        "tags": node_type.fields["tags"].resolve,
    }

    def capturing(original: Any, store: dict[str, Any], key_of: Callable[[Any], str]) -> Any:
        async def _resolver(root: Any, info: Any, **kwargs: Any) -> Any:
            value = await original(root, info, **kwargs)
            store[key_of(root)] = value
            return value

        return _resolver

    for label, source in (("attributes", QUERY_ATTRIBUTES), ("relationships", QUERY_RELATIONSHIPS)):
        params = await prepare_graphql_params(db=db, branch=default_branch)
        root_store: dict[str, Any] = {}
        root_field.resolve = capturing(original_resolvers["root"], root_store, lambda _root: "value")
        node_type.fields["repository"].resolve = capturing(
            original_resolvers["repository"], capture["repository"], lambda root: root["id"]
        )
        node_type.fields["tags"].resolve = capturing(
            original_resolvers["tags"], capture["tags"], lambda root: root["id"]
        )
        try:
            result = await graphql(schema=schema, source=source, context_value=params.context)
        finally:
            root_field.resolve = original_resolvers["root"]
            node_type.fields["repository"].resolve = original_resolvers["repository"]
            node_type.fields["tags"].resolve = original_resolvers["tags"]
        assert result.errors is None, result.errors
        capture["root"][label] = root_store["value"]
        capture["data"][label] = result.data
    CAPTURE.write_text(json.dumps(capture, default=str))

    # ------------------------------------------------------------------
    # 3. Time the two queries: context used again (as the first harness did) against a new context per run
    # ------------------------------------------------------------------
    def reused_context(source: str) -> Callable[[], Awaitable[Any]]:
        async def _run() -> None:
            result = await graphql(schema=schema, source=source, context_value=shared_params.context)
            assert result.errors is None, result.errors

        return _run

    def new_context(source: str) -> Callable[[], Awaitable[Any]]:
        async def _run() -> None:
            params = await prepare_graphql_params(db=db, branch=default_branch)
            result = await graphql(schema=schema, source=source, context_value=params.context)
            assert result.errors is None, result.errors

        return _run

    def production_function(source: str) -> Callable[[], Awaitable[Any]]:
        async def _run() -> None:
            params = await prepare_graphql_params(db=db, branch=default_branch)
            result = await execute_graphql_query(
                schema=schema,
                source=source,
                context_value=params.context,
                middleware=branch_status_middleware(cached_parse(source)),
            )
            assert result.errors is None, result.errors

        return _run

    for label, source in (("attributes only", QUERY_ATTRIBUTES), ("with relationships", QUERY_RELATIONSHIPS)):
        await time_runs(f"timing, {NBR_NODES} nodes, {label}, same context for every run", db_recorder, reused_context(source))
        await time_runs(f"timing, {NBR_NODES} nodes, {label}, new context per run", db_recorder, new_context(source))
        await time_runs(
            f"timing, {NBR_NODES} nodes, {label}, new context per run, execute_graphql_query",
            db_recorder,
            production_function(source),
        )

    # ------------------------------------------------------------------
    # 4. Steps that the HTTP handler runs around the execution, timed one by one
    # ------------------------------------------------------------------
    schema_branch = db.schema.get_schema_branch(name=default_branch.name)
    steps: dict[str, Any] = {}
    for label, source in (("attributes only", QUERY_ATTRIBUTES), ("with relationships", QUERY_RELATIONSHIPS)):
        document = parse(source)
        data = capture["data"]["attributes" if label == "attributes only" else "relationships"]
        response = {"data": data}

        def analyze(source: str = source) -> None:
            analyzed = InfrahubGraphQLQueryAnalyzer(
                query=source,
                schema_branch=schema_branch,
                schema=schema,
                branch=default_branch,
                document=cached_parse(source),
            )
            _ = analyzed.contains_mutation
            _ = analyzed.query_report.impacted_models
            _ = analyzed.query_report.requested_read
            _ = analyzed.query_report.kind_action_map
            _ = analyzed.operations

        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=source,
            schema_branch=schema_branch,
            schema=schema,
            branch=default_branch,
            document=cached_parse(source),
        )
        depth_start = time.perf_counter()
        for _ in range(50):
            await analyzed_query.calculate_depth()
            await analyzed_query.calculate_height()
        depth_ms = (time.perf_counter() - depth_start) / 50 * 1000

        body = JSONResponse(response).body
        steps[label] = {
            "parse, not cached": time_sync(lambda source=source: parse(source), 200),
            "cached_parse, cached": time_sync(lambda source=source: cached_parse(source), 200),
            "validate, not cached": time_sync(lambda document=document: validate(schema, document), 50),
            "cached_validate, cached": time_sync(
                lambda source=source: cached_validate(schema, cached_parse(source)), 200
            ),
            "query analyzer with the properties the handler and the permission checkers read": time_sync(analyze, 50),
            "calculate_depth and calculate_height, wall_ms_per_run": depth_ms,
            "branch_status_middleware returns": repr(branch_status_middleware(cached_parse(source))),
            "response_bytes": len(body),
            "starlette JSONResponse (json.dumps)": time_sync(lambda response=response: JSONResponse(response), 20),
            "ujson.dumps": time_sync(lambda response=response: ujson.dumps(response), 20),
        }
        try:
            import orjson  # noqa: PLC0415

            steps[label]["orjson.dumps"] = time_sync(lambda response=response: orjson.dumps(response), 20)
        except ImportError:
            steps[label]["orjson.dumps"] = "orjson is not installed"
    RESULTS[f"steps around the execution, {NBR_NODES} nodes"] = steps
    save()


INCLUSIVE_FRAMES = {
    ("graphql/resolvers/resolver.py", "default_paginated_list_resolver"): "top-level list resolver (body)",
    ("graphql/resolvers/many_relationship.py", "resolve"): "many-peer relationship resolver (body, per node)",
    ("graphql/resolvers/single_relationship.py", "resolve"): "one-peer relationship resolver (body, per node)",
    ("graphql/loaders/peers.py", "batch_load_fn"): "peer dataloader batch (query and node construction)",
    ("graphql/loaders/node.py", "batch_load_fn"): "node dataloader batch (query and node construction)",
    ("graphql/resolvers/resolver.py", "default_resolver"): "async default resolver of paginated types (count, edges)",
}
NESTED_FRAMES = {
    ("infrahub/database/__init__.py", "start_session"): "start_session",
    ("infrahub/database/__init__.py", "__aenter__"): "session __aenter__",
    ("infrahub/database/__init__.py", "__aexit__"): "session __aexit__",
    ("graphql/field_extractor.py", "get_fields"): "extract_graphql_fields",
    ("graphql/metadata.py", "build_metadata_query_options"): "build_metadata_query_options",
    ("infrahub/core/relationship/model.py", "to_graphql"): "Relationship.to_graphql",
    ("infrahub/core/node/__init__.py", "to_graphql"): "Node.to_graphql",
    ("graphql/loaders/peers.py", "__hash__"): "QueryPeerParams.__hash__",
    ("graphql/loaders/node.py", "__hash__"): "GetManyParams.__hash__",
    ("aiodataloader/__init__.py", "load"): "DataLoader.load",
}


def match_frame(frame: Any, table: dict[tuple[str, str], str]) -> str | None:
    file_path = frame.file_path or ""
    for (suffix, function), label in table.items():
        if file_path.endswith(suffix) and frame.function == function:
            return label
    return None


def walk(frame: Any, out: dict[str, Any], inside: str | None, seen_nested: frozenset[str]) -> None:
    children_time = 0.0
    for child in frame.children:
        if child.is_synthetic:
            continue
        children_time += child.time
    self_time = max(frame.time - children_time, 0.0)
    file_path = frame.file_path or ""
    out["self_time_by_origin"][code_category(file_path)] += self_time
    if code_category(file_path) in {"graphql-core", "graphene"}:
        out["graphql_core_and_graphene_self_time_by_function"][frame.function] += self_time

    label = match_frame(frame, INCLUSIVE_FRAMES)
    if label and inside is None:
        out["inclusive_time"][label] += frame.time
        inside = label
        seen_nested = frozenset()
    if inside is not None:
        nested = match_frame(frame, NESTED_FRAMES)
        if nested and nested not in seen_nested:
            out["inclusive_time_inside"][inside][nested] += frame.time
            seen_nested = seen_nested | {nested}
    for child in frame.children:
        if not child.is_synthetic:
            walk(child, out, inside, seen_nested)


@pytest.mark.timeout(3600)
async def test_profile_breakdown(db: InfrahubDatabase, default_branch: Branch, dataset: None) -> None:
    from pyinstrument import Profiler  # noqa: PLC0415

    default_branch.update_schema_hash()
    shared_params = await prepare_graphql_params(db=db, branch=default_branch)
    schema = shared_params.schema

    for label, source in (("attributes only", QUERY_ATTRIBUTES), ("with relationships", QUERY_RELATIONSHIPS)):

        async def run(source: str = source) -> None:
            params = await prepare_graphql_params(db=db, branch=default_branch)
            result = await execute_graphql_query(schema=schema, source=source, context_value=params.context)
            assert result.errors is None, result.errors

        for _ in range(NBR_WARMUP):
            await run()
        profiler = Profiler(interval=0.0005, async_mode="disabled")
        profiler.start()
        for _ in range(NBR_RUNS):
            await run()
        profiler.stop()
        root = profiler.last_session.root_frame()
        out: dict[str, Any] = {
            "self_time_by_origin": defaultdict(float),
            "graphql_core_and_graphene_self_time_by_function": defaultdict(float),
            "inclusive_time": defaultdict(float),
            "inclusive_time_inside": defaultdict(lambda: defaultdict(float)),
        }
        walk(root, out, None, frozenset())
        total = root.time

        def share(value: float, total: float = total) -> float:
            return round(value / total * 100, 1)

        RESULTS[f"profile breakdown, {NBR_NODES} nodes, {label}, new context per run"] = {
            "runs": NBR_RUNS,
            "sampled_ms_per_run": round(total / NBR_RUNS * 1000, 1),
            "self_time_share_percent_by_origin": {
                key: share(value) for key, value in sorted(out["self_time_by_origin"].items(), key=lambda i: -i[1])
            },
            "graphql_core_and_graphene_self_time_share_percent_by_function": {
                key: share(value)
                for key, value in sorted(
                    out["graphql_core_and_graphene_self_time_by_function"].items(), key=lambda i: -i[1]
                )[:15]
            },
            "inclusive_time_share_percent": {
                key: share(value) for key, value in sorted(out["inclusive_time"].items(), key=lambda i: -i[1])
            },
            "inclusive_time_share_percent_inside": {
                key: {name: share(value) for name, value in sorted(inner.items(), key=lambda i: -i[1])}
                for key, inner in out["inclusive_time_inside"].items()
            },
        }
        save()


@pytest.mark.timeout(3600)
async def test_whatif_sync_edges(db: InfrahubDatabase, default_branch: Branch, dataset: None) -> None:
    """Time the real query with the count and edges fields of the paginated types read synchronously."""
    import gc  # noqa: PLC0415

    default_branch.update_schema_hash()
    shared_params = await prepare_graphql_params(db=db, branch=default_branch)
    schema = shared_params.schema
    paginated = schema.type_map["PaginatedCoreGraphQLQuery"]
    nested = schema.type_map["NestedPaginatedBuiltinTag"]
    original = {
        (type_.name, name): type_.fields[name].resolve for type_ in (paginated, nested) for name in ("count", "edges")
    }

    def sync_key(root: Any, info: Any, **_: Any) -> Any:
        return root.get(info.field_name)

    def wire(sync: bool) -> None:
        for type_ in (paginated, nested):
            for name in ("count", "edges"):
                type_.fields[name].resolve = sync_key if sync else original[(type_.name, name)]

    async def run() -> Any:
        params = await prepare_graphql_params(db=db, branch=default_branch)
        result = await execute_graphql_query(schema=schema, source=QUERY_RELATIONSHIPS, context_value=params.context)
        assert result.errors is None, result.errors
        return result.data

    rounds, runs_per_round = 7, 3
    samples: dict[str, list[float]] = {"as wired today": [], "count and edges read synchronously": []}
    collections: dict[str, list[int]] = {"as wired today": [], "count and edges read synchronously": []}
    try:
        wire(sync=False)
        expected = await run()
        wire(sync=True)
        assert await run() == expected
        for round_index in range(rounds + 1):
            for label, sync in (("as wired today", False), ("count and edges read synchronously", True)):
                wire(sync=sync)
                before = sum(stat["collections"] for stat in gc.get_stats())
                cpu_start = time.process_time()
                for _ in range(runs_per_round):
                    await run()
                cpu = (time.process_time() - cpu_start) / runs_per_round * 1000
                if round_index:
                    samples[label].append(cpu)
                    collections[label].append(
                        (sum(stat["collections"] for stat in gc.get_stats()) - before) // runs_per_round
                    )
    finally:
        wire(sync=False)

    RESULTS[f"what-if, {NBR_NODES} nodes, with relationships, new context per run"] = {
        label: {
            "cpu_ms_per_run_min": round(min(values), 1),
            "cpu_ms_per_run_median": round(sorted(values)[len(values) // 2], 1),
            "cpu_ms_per_run_all_rounds": [round(value, 1) for value in values],
            "gc_collections_per_run": collections[label],
        }
        for label, values in samples.items()
    }
    save()


@pytest.mark.timeout(3600)
async def test_whatif_distinct_peer_ids(db: InfrahubDatabase, default_branch: Branch, dataset: None) -> None:
    """Time the real query when the peers of a relationship are built once per distinct peer."""
    import gc  # noqa: PLC0415

    from infrahub.core.manager import NodeManager  # noqa: PLC0415

    default_branch.update_schema_hash()
    shared_params = await prepare_graphql_params(db=db, branch=default_branch)
    schema = shared_params.schema
    original_classmethod = NodeManager.__dict__["get_many"]
    original_function = original_classmethod.__func__

    async def get_many_distinct(cls: Any, db: Any, ids: list[str], **kwargs: Any) -> Any:
        return await original_function(cls, db=db, ids=list(dict.fromkeys(ids)), **kwargs)

    def wire(distinct: bool) -> None:
        NodeManager.get_many = classmethod(get_many_distinct) if distinct else original_classmethod

    async def run() -> Any:
        params = await prepare_graphql_params(db=db, branch=default_branch)
        result = await execute_graphql_query(schema=schema, source=QUERY_RELATIONSHIPS, context_value=params.context)
        assert result.errors is None, result.errors
        return result.data

    labels = {False: "as wired today", True: "peers built once per distinct peer"}
    rounds, runs_per_round = 7, 3
    samples: dict[str, list[float]] = {label: [] for label in labels.values()}
    node_inits: dict[str, int] = {}
    try:
        wire(distinct=False)
        expected = await run()
        wire(distinct=True)
        assert await run() == expected
        for distinct, label in labels.items():
            wire(distinct=distinct)
            with CoroutineCounter() as coroutines:
                await run()
            node_inits[label] = coroutines.by_function["infrahub/core:Node.init"]
        for round_index in range(rounds + 1):
            for distinct, label in labels.items():
                wire(distinct=distinct)
                gc.collect()
                cpu_start = time.process_time()
                for _ in range(runs_per_round):
                    await run()
                cpu = (time.process_time() - cpu_start) / runs_per_round * 1000
                if round_index:
                    samples[label].append(cpu)
    finally:
        NodeManager.get_many = original_classmethod

    RESULTS[f"what-if distinct peers, {NBR_NODES} nodes, with relationships, new context per run"] = {
        label: {
            "node_init_calls_per_request": node_inits[label],
            "cpu_ms_per_run_min": round(min(values), 1),
            "cpu_ms_per_run_median": round(sorted(values)[len(values) // 2], 1),
            "cpu_ms_per_run_all_rounds": [round(value, 1) for value in values],
        }
        for label, values in samples.items()
    }
    save()
```

## `nodb_bench.py`: time of graphql-core over captured data, without the database

It builds the GraphQL schema from the core schema, replaces resolvers on the schema object with
functions that return the dicts captured by `test_measure`, and times `graphql.execute` for each
variant. Each variant runs in 7 alternating rounds of 5 executions, once with the garbage collector on
and once with it off. The result holds the minimum and the median of the rounds. It also times parsing,
validation, and JSON encoding.

Run it from `backend/`, with the event loop as the last argument (`asyncio` or `uvloop`):

```bash
INFRAHUB_LOG_LEVEL=CRITICAL uv run python <dir>/nodb_bench.py <dir>/full.capture.json <output.json> asyncio
```

```python
"""Time graphql-core over resolver output captured from a real run, without the database.

Usage: python nodb_bench.py <capture.json> <output.json> [asyncio|uvloop]
"""

import asyncio
import copy
import gc
import inspect
import json
import sys
import time
from types import SimpleNamespace
from typing import Any

import ujson
from graphql import execute, parse, validate
from opentelemetry import trace
from starlette.responses import JSONResponse

from infrahub import config
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import retry_db_transaction
from infrahub.graphql.manager import GraphQLSchemaManager

CAPTURE_PATH, OUTPUT_PATH = sys.argv[1], sys.argv[2]
LOOP = sys.argv[3] if len(sys.argv) > 3 else "asyncio"
RUNS = 20
ROUNDS = 7
RUNS_PER_ROUND = 5

QUERY_ATTRIBUTES = """
query {
    CoreGraphQLQuery {
        count
        edges { node { id display_label name { value } query { value } } }
    }
}
"""

QUERY_RELATIONSHIPS = """
query {
    CoreGraphQLQuery {
        count
        edges {
            node {
                id
                display_label
                name { value }
                repository { node { id name { value } } }
                tags { edges { node { id display_label } } }
            }
        }
    }
}
"""


def build_schema() -> tuple[Any, Any]:
    config.load_and_exit()
    schema_branch = SchemaBranch(cache={}, name="main")
    schema_branch.load_schema(schema=SchemaRoot(**internal_schema))
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.process()
    manager = GraphQLSchemaManager(schema=schema_branch)
    return manager.get_graphql_schema(), manager.get_graphql_types()


def compile_plan(selection_set: Any) -> list[tuple[str, str, Any]]:
    plan = []
    for selection in selection_set.selections:
        key = selection.alias.value if selection.alias else selection.name.value
        sub = compile_plan(selection.selection_set) if selection.selection_set else None
        plan.append((key, selection.name.value, sub))
    return plan


def project(plan: list[tuple[str, str, Any]], value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, list):
        return [project(plan, item) for item in value]
    out = {}
    for key, name, sub in plan:
        item = value.get(name)
        out[key] = item if sub is None else project(sub, item)
    return out


VARIANTS: list[tuple[str, str, Any, Any]] = []


def variant(section: str, label: str, wire_fn: Any, run: Any) -> None:
    VARIANTS.append((section, label, wire_fn, run))


async def one_round(run: Any, runs: int) -> tuple[float, bool, int]:
    returned_awaitable = False
    collections_before = sum(stat["collections"] for stat in gc.get_stats())
    cpu_start = time.process_time()
    for _ in range(runs):
        result = run()
        if inspect.isawaitable(result):
            returned_awaitable = True
            result = await result
    cpu = time.process_time() - cpu_start
    collections = sum(stat["collections"] for stat in gc.get_stats()) - collections_before
    return cpu / runs * 1000, returned_awaitable, collections


async def run_variants(results: dict[str, Any], gc_enabled: bool) -> None:
    samples: dict[tuple[str, str], list[float]] = {}
    meta: dict[tuple[str, str], tuple[bool, int]] = {}
    for round_index in range(ROUNDS + 1):
        for section, label, wire_fn, run in VARIANTS:
            wire_fn()
            if not gc_enabled:
                gc.collect()
                gc.disable()
            try:
                cpu_ms, returned_awaitable, collections = await one_round(run, RUNS_PER_ROUND)
            finally:
                gc.enable()
            if round_index == 0:
                continue
            samples.setdefault((section, label), []).append(cpu_ms)
            meta[(section, label)] = (returned_awaitable, collections)
    key = "garbage collector enabled" if gc_enabled else "garbage collector disabled"
    for (section, label), values in samples.items():
        values.sort()
        results.setdefault(key, {}).setdefault(section, {})[label] = {
            "cpu_ms_per_run_min": round(values[0], 2),
            "cpu_ms_per_run_median": round(values[len(values) // 2], 2),
            "returned_awaitable": meta[(section, label)][0],
            "gc_collections_per_run": round(meta[(section, label)][1] / RUNS_PER_ROUND, 1),
        }


def time_sync(func: Any, runs: int = RUNS) -> dict[str, Any]:
    func()
    cpu_start = time.process_time()
    for _ in range(runs):
        func()
    return {"runs": runs, "cpu_ms_per_run": round((time.process_time() - cpu_start) / runs * 1000, 3)}


async def main() -> None:
    capture = json.load(open(CAPTURE_PATH))
    schema, types = build_schema()
    context = SimpleNamespace(types=types)
    results: dict[str, Any] = {
        "environment": {
            "python": sys.version,
            "event_loop": type(asyncio.get_running_loop()).__module__,
            "nodes": len(capture["root"]["attributes"]["edges"]),
            "rounds": ROUNDS,
            "runs_per_round": RUNS_PER_ROUND,
        }
    }

    root_field = schema.query_type.fields["CoreGraphQLQuery"]
    node_type = schema.type_map["CoreGraphQLQuery"]
    paginated = schema.type_map["PaginatedCoreGraphQLQuery"]
    nested_paginated_tag = schema.type_map["NestedPaginatedBuiltinTag"]
    original = {
        "root": root_field.resolve,
        "repository": node_type.fields["repository"].resolve,
        "tags": node_type.fields["tags"].resolve,
        "count": paginated.fields["count"].resolve,
        "edges": paginated.fields["edges"].resolve,
        "tag_edges": nested_paginated_tag.fields["edges"].resolve,
    }
    repository_by_id = capture["repository"]
    tags_by_id = capture["tags"]

    def sync_key(root: Any, info: Any, **_: Any) -> Any:
        return root.get(info.field_name)

    def wire(root: Any, repository: Any = None, tags: Any = None, list_fields_sync: bool = False) -> Any:
        def _apply() -> None:
            root_field.resolve = root
            node_type.fields["repository"].resolve = repository or original["repository"]
            node_type.fields["tags"].resolve = tags or original["tags"]
            paginated.fields["count"].resolve = sync_key if list_fields_sync else original["count"]
            paginated.fields["edges"].resolve = sync_key if list_fields_sync else original["edges"]
            nested_paginated_tag.fields["edges"].resolve = sync_key if list_fields_sync else original["tag_edges"]

        return _apply

    def passthrough(next_: Any, root: Any, info: Any, **kwargs: Any) -> Any:
        return next_(root, info, **kwargs)

    async def async_passthrough(next_: Any, root: Any, info: Any, **kwargs: Any) -> Any:
        result = next_(root, info, **kwargs)
        if inspect.isawaitable(result):
            return await result
        return result

    def executor(document: Any, middleware: Any = None) -> Any:
        def _run() -> Any:
            return execute(schema=schema, document=document, context_value=context, middleware=middleware)

        return _run

    async def check(wire_fn: Any, run: Any, expected: Any) -> None:
        wire_fn()
        result = run()
        if inspect.isawaitable(result):
            result = await result
        assert result.errors is None, result.errors
        assert result.data == expected

    # ------------------------------------------------------------------ attributes only
    section = "attributes only"
    document_a = parse(QUERY_ATTRIBUTES)
    assert not validate(schema, document_a)
    root_a = capture["root"]["attributes"]
    expected_a = capture["data"]["attributes"]

    async def root_a_async(_root: Any, _info: Any, **_: Any) -> Any:
        return root_a

    def root_a_sync(_root: Any, _info: Any, **_: Any) -> Any:
        return root_a

    plan_a = compile_plan(document_a.definitions[0].selection_set)
    assert project(plan_a, {"CoreGraphQLQuery": root_a}) == expected_a
    attribute_variants = [
        (
            "A0 root resolver async, count and edges through the async default resolver (as wired today)",
            wire(root=root_a_async),
            executor(document_a),
        ),
        ("A1 every resolver synchronous", wire(root=root_a_sync, list_fields_sync=True), executor(document_a)),
        (
            "A1 plus one synchronous pass-through middleware",
            wire(root=root_a_sync, list_fields_sync=True),
            executor(document_a, [passthrough]),
        ),
        (
            "A1 plus one async pass-through middleware",
            wire(root=root_a_sync, list_fields_sync=True),
            executor(document_a, [async_passthrough]),
        ),
    ]
    for label, wire_fn, run in attribute_variants:
        await check(wire_fn, run, expected_a)
        variant(section, label, wire_fn, run)
    variant(
        section,
        "A2 prototype that copies the requested keys without graphql-core",
        lambda: None,
        lambda: project(plan_a, {"CoreGraphQLQuery": root_a}),
    )

    # ------------------------------------------------------------------ with relationships
    section = "with relationships"
    document_r = parse(QUERY_RELATIONSHIPS)
    assert not validate(schema, document_r)
    root_r = capture["root"]["relationships"]
    expected_r = capture["data"]["relationships"]

    async def root_r_async(_root: Any, _info: Any, **_: Any) -> Any:
        return root_r

    def root_r_sync(_root: Any, _info: Any, **_: Any) -> Any:
        return root_r

    @trace.get_tracer(__name__).start_as_current_span("single_relationship_resolver")
    @retry_db_transaction(name="single_relationship_resolver")
    async def repository_wrapped(parent: Any, _info: Any, **_: Any) -> Any:
        return repository_by_id[parent["id"]]

    @trace.get_tracer(__name__).start_as_current_span("many_relationship_resolver")
    @retry_db_transaction(name="many_relationship_resolver")
    async def tags_wrapped(parent: Any, _info: Any, **_: Any) -> Any:
        return tags_by_id[parent["id"]]

    async def repository_async(parent: Any, _info: Any, **_: Any) -> Any:
        return repository_by_id[parent["id"]]

    async def tags_async(parent: Any, _info: Any, **_: Any) -> Any:
        return tags_by_id[parent["id"]]

    def repository_sync(parent: Any, _info: Any, **_: Any) -> Any:
        return repository_by_id[parent["id"]]

    def tags_sync(parent: Any, _info: Any, **_: Any) -> Any:
        return tags_by_id[parent["id"]]

    nested_root = copy.deepcopy(root_r)
    for edge in nested_root["edges"]:
        node = edge["node"]
        node["repository"] = repository_by_id[node["id"]]
        node["tags"] = tags_by_id[node["id"]]
    plan_r = compile_plan(document_r.definitions[0].selection_set)
    assert project(plan_r, {"CoreGraphQLQuery": nested_root}) == expected_r

    relationship_variants = [
        (
            "R0 relationship resolvers async with the span and retry decorators, edges through the async default resolver (as wired today)",
            wire(root=root_r_async, repository=repository_wrapped, tags=tags_wrapped),
        ),
        (
            "R1 relationship resolvers async without the decorators, edges through the async default resolver",
            wire(root=root_r_async, repository=repository_async, tags=tags_async),
        ),
        (
            "R2 relationship resolvers synchronous, edges through the async default resolver",
            wire(root=root_r_async, repository=repository_sync, tags=tags_sync),
        ),
        (
            "R1b relationship resolvers async without the decorators, edges read synchronously",
            wire(root=root_r_async, repository=repository_async, tags=tags_async, list_fields_sync=True),
        ),
        (
            "R3 every resolver synchronous",
            wire(root=root_r_sync, repository=repository_sync, tags=tags_sync, list_fields_sync=True),
        ),
    ]
    for label, wire_fn in relationship_variants:
        await check(wire_fn, executor(document_r), expected_r)
        variant(section, label, wire_fn, executor(document_r))
    variant(
        section,
        "R5 prototype that copies the requested keys without graphql-core",
        lambda: None,
        lambda: project(plan_r, {"CoreGraphQLQuery": nested_root}),
    )

    await run_variants(results, gc_enabled=True)
    await run_variants(results, gc_enabled=False)

    # ------------------------------------------------------------------ parse, validate, serialize
    other: dict[str, Any] = {}
    for label, source in (("attributes only", QUERY_ATTRIBUTES), ("with relationships", QUERY_RELATIONSHIPS)):
        doc = parse(source)
        response = {"data": capture["data"]["attributes" if label == "attributes only" else "relationships"]}
        entry = {
            "parse": time_sync(lambda source=source: parse(source), 200),
            "validate": time_sync(lambda doc=doc: validate(schema, doc), 50),
            "response_bytes": len(JSONResponse(response).body),
            "starlette JSONResponse (json.dumps)": time_sync(lambda response=response: JSONResponse(response)),
            "ujson.dumps": time_sync(lambda response=response: ujson.dumps(response)),
        }
        try:
            import orjson

            entry["orjson.dumps"] = time_sync(lambda response=response: orjson.dumps(response))
        except ImportError:
            entry["orjson.dumps"] = "orjson is not installed"
        other[label] = entry
    results["parse, validate and serialize"] = other

    json.dump(results, open(OUTPUT_PATH, "w"), indent=2)
    print(json.dumps(results, indent=2))


if LOOP == "uvloop":
    import uvloop

    uvloop.run(main())
else:
    asyncio.run(main())
```

## `synthetic_bench.py`: graphql-core 3.2.13 against 3.3.2

It builds a schema with graphql-core only, in the form of an Infrahub list response, with 1,000 nodes
in memory. It times the execution with every resolver synchronous, and with the same resolvers async
as in Infrahub today. It depends on graphql-core only, because Infrahub cannot be imported with
graphql-core 3.3.2.

Each version ran three times, in alternating order. The research uses the minimum of the three runs.

```bash
uv run python <dir>/synthetic_bench.py <output.json>
uv venv --python 3.13 <venv> && uv pip install --python <venv>/bin/python "graphql-core==3.3.2"
<venv>/bin/python <dir>/synthetic_bench.py <output.json>
```

```python
"""Compare graphql-core versions on a schema that has the form of an Infrahub list response.

Depends on graphql-core only. Usage: python synthetic_bench.py <output.json>
"""

import asyncio
import inspect
import json
import sys
import time
from typing import Any

import graphql
from graphql import build_schema, execute, parse, validate

SDL = """
type Query { Items: PaginatedItem! }
type PaginatedItem { count: Int! edges: [EdgedItem!]! }
type EdgedItem { node: Item }
type Item {
  id: String!
  display_label: String
  name: TextAttribute
  query: TextAttribute
  repository: NestedEdgedRepo!
  tags: NestedPaginatedTag!
}
type TextAttribute { id: String value: String }
type NestedEdgedRepo { node: Repo }
type Repo { id: String! name: TextAttribute }
type NestedPaginatedTag { count: Int edges: [NestedEdgedTag!]! }
type NestedEdgedTag { node: Tag }
type Tag { id: String! display_label: String }
"""

QUERY_ATTRIBUTES = "{ Items { count edges { node { id display_label name { value } query { value } } } } }"
QUERY_RELATIONSHIPS = (
    "{ Items { count edges { node { id display_label name { value } "
    "repository { node { id name { value } } } tags { edges { node { id display_label } } } } } } }"
)
NODES = 1000
RUNS = 20


def build_data() -> dict[str, Any]:
    edges = []
    for index in range(NODES):
        edges.append(
            {
                "node": {
                    "id": f"id-{index}",
                    "display_label": f"query-{index}",
                    "name": {"id": f"a-{index}", "value": f"query-{index}"},
                    "query": {"id": f"b-{index}", "value": "query CoreQuery { tag { name { value }}}"},
                    "repository": {
                        "node": {"id": f"repo-{index % 10}", "name": {"id": "x", "value": f"repository-{index % 10}"}}
                    },
                    "tags": {
                        "count": None,
                        "edges": [{"node": {"id": f"tag-{t}", "display_label": f"tag-{t}"}} for t in range(3)],
                    },
                }
            }
        )
    return {"count": NODES, "edges": edges}


async def measure(run: Any) -> dict[str, Any]:
    for _ in range(3):
        result = run()
        if inspect.isawaitable(result):
            await result
    returned_awaitable = False
    cpu_start = time.process_time()
    for _ in range(RUNS):
        result = run()
        if inspect.isawaitable(result):
            returned_awaitable = True
            result = await result
    cpu = time.process_time() - cpu_start
    assert result.errors is None, result.errors
    return {"cpu_ms_per_run": round(cpu / RUNS * 1000, 2), "returned_awaitable": returned_awaitable}


async def main() -> None:
    schema = build_schema(SDL)
    data = build_data()
    item = schema.type_map["Item"]
    paginated = schema.type_map["PaginatedItem"]
    nested_tags = schema.type_map["NestedPaginatedTag"]
    root = schema.query_type.fields["Items"]

    def sync_key(source: Any, info: Any, **_: Any) -> Any:
        return source.get(info.field_name)

    async def async_key(source: Any, info: Any, **_: Any) -> Any:
        return source.get(info.field_name)

    async def root_async(_source: Any, _info: Any) -> Any:
        return data

    def root_sync(_source: Any, _info: Any) -> Any:
        return data

    results: dict[str, Any] = {"graphql-core": graphql.__version__, "python": sys.version, "nodes": NODES}
    for label, source in (("attributes only", QUERY_ATTRIBUTES), ("with relationships", QUERY_RELATIONSHIPS)):
        document = parse(source)
        assert not validate(schema, document)

        def run(document: Any = document) -> Any:
            return execute(schema, document)

        # every resolver synchronous
        root.resolve = root_sync
        for field in ("repository", "tags"):
            item.fields[field].resolve = sync_key
        paginated.fields["count"].resolve = sync_key
        paginated.fields["edges"].resolve = sync_key
        nested_tags.fields["edges"].resolve = sync_key
        results[f"{label}, every resolver synchronous"] = await measure(run)

        # the resolvers that are async in Infrahub today are async here
        root.resolve = root_async
        for field in ("repository", "tags"):
            item.fields[field].resolve = async_key
        paginated.fields["count"].resolve = async_key
        paginated.fields["edges"].resolve = async_key
        nested_tags.fields["edges"].resolve = async_key
        results[f"{label}, same resolvers async as in Infrahub today"] = await measure(run)

    json.dump(results, open(sys.argv[1], "w"), indent=2)
    print(json.dumps(results, indent=2))


asyncio.run(main())
```

## `error_check.py`: response when the relationship resolver of one node fails

It replays the captured data of 50 nodes, makes the `tags` resolver of the second node raise
`NodeNotFoundError`, and prints the number of nodes that are `null` and the formatted errors.

Run it from `backend/`:

```bash
INFRAHUB_LOG_LEVEL=CRITICAL uv run python <dir>/error_check.py <dir>/quick.capture.json
```

```python
"""Check what a list response holds when the relationship resolver of one node raises."""
import asyncio, json, sys
from types import SimpleNamespace
from graphql import execute, parse
from infrahub import config
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.exceptions import NodeNotFoundError
from infrahub.graphql.error_formatter import format_graphql_errors
from infrahub.graphql.manager import GraphQLSchemaManager

QUERY = """
query { CoreGraphQLQuery { count edges { node { id name { value }
  repository { node { id } } tags { edges { node { id } } } } } } }
"""

async def main() -> None:
    config.load_and_exit()
    capture = json.load(open(sys.argv[1]))
    schema_branch = SchemaBranch(cache={}, name="main")
    schema_branch.load_schema(schema=SchemaRoot(**internal_schema))
    schema_branch.load_schema(schema=SchemaRoot(**core_models))
    schema_branch.process()
    manager = GraphQLSchemaManager(schema=schema_branch)
    schema = manager.get_graphql_schema()
    root_value = capture["root"]["relationships"]
    failing_id = root_value["edges"][1]["node"]["id"]
    node_type = schema.type_map["CoreGraphQLQuery"]

    async def root(_r, _i, **_k): return root_value
    async def repository(parent, _i, **_k): return capture["repository"][parent["id"]]
    async def tags(parent, _i, **_k):
        if parent["id"] == failing_id:
            raise NodeNotFoundError(node_type="BuiltinTag", identifier="x")
        return capture["tags"][parent["id"]]

    schema.query_type.fields["CoreGraphQLQuery"].resolve = root
    node_type.fields["repository"].resolve = repository
    node_type.fields["tags"].resolve = tags
    result = await execute(schema, parse(QUERY), context_value=SimpleNamespace(types=manager.get_graphql_types()))
    edges = result.data["CoreGraphQLQuery"]["edges"]
    print("edges:", len(edges), "edges with node null:", sum(1 for e in edges if e["node"] is None), "index of null:", [i for i, e in enumerate(edges) if e["node"] is None])
    print("count:", result.data["CoreGraphQLQuery"]["count"])
    print("errors:", json.dumps(format_graphql_errors(list(result.errors)), indent=1))

asyncio.run(main())
```
