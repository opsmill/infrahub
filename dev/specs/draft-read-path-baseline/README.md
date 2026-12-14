# Baseline profile of list reads on 1,000 nodes

A user who requests a list of 1,000 nodes waits mostly for Python code in the API server, not for
Neo4j: in this baseline run, Python CPU time is 81% to 88% of the total time of the three reads of
1,000 nodes. The three draft specifications listed below each cover one part of that Python time.
The run was made once, on one machine, so the figures are a reference for comparison and not a
target. Whether the same shares apply on Python 3.14, with `uvloop`, and on a customer deployment is
not known.

The results are in [profile.json](profile.json). This is exploration work, so it has no Jira or JPD ticket.

## Time for each read in the baseline run

Each figure is the average for one run. Python CPU time is the CPU time of the test process. Neo4j
server time is the sum, over the queries of the run, of the two times that Neo4j reports for each
query (`t_first` and `t_last`).

| Read | Runs | Total time | Python CPU time | Python CPU share | Neo4j server time | Queries | Rows |
|------|------|------------|-----------------|------------------|-------------------|---------|------|
| GraphQL list of 1,000 nodes, attributes only | 10 | 1,149 ms | 932 ms | 81% | 236 ms | 4 | 5,001 |
| GraphQL list, one page of 50 nodes, attributes only | 10 | 139 ms | 45 ms | 33% | 81 ms | 4 | 251 |
| GraphQL list of 1,000 nodes, with a one-peer and a many-peer relationship | 10 | 1,914 ms | 1,645 ms | 86% | 178 ms | 5 | 5,001 |
| `NodeManager.query` for 1,000 nodes with all attributes, no GraphQL | 10 | 2,466 ms | 2,177 ms | 88% | 462 ms | 3 | 13,000 |
| Create 20 tag nodes | 5 | 224 ms | 48 ms | 21% | 38 ms | 20 | 80 |
| Process the core schema, no database | 5 | 366 ms | 338 ms | 92% | None | None | None |

## Share of the sampled time by library for the three reads of 1,000 nodes

The shares come from a sampling profile of the same reads. The profile attributes a built-in function,
such as `isinstance` or `dict.get`, to the last row and not to the library that called it. The full
list, with the 25 functions that have the largest share for each read, is in
[profile.json](profile.json).

| Library | GraphQL list, attributes only | GraphQL list with relationships | `NodeManager.query`, all attributes |
|---------|-------------------------------|---------------------------------|--------------------------------------|
| Neo4j driver | 23.6% | 18.9% | 33.4% |
| Python standard library, mostly `asyncio` | 17.8% | 19.3% | 31.2% |
| `infrahub/core` | 29.5% | 16.9% | 17.4% |
| `graphql-core` and Graphene | 6.9% | 17.9% | 0.0% |
| `infrahub/graphql` | 0.3% | 4.6% | 0.0% |
| Pydantic | 1.2% | 1.1% | 0.9% |
| Built-in functions and frames with no Python file | 19.7% | 18.1% | 16.5% |

## Limits of the baseline run

- Machine: one run on a cloud container with 4 CPUs, with Neo4j in a container on the same machine.
- Python version: the virtual environment used Python 3.13. The times on Python 3.14 are not known.
- Event loop: the test used the default `asyncio` event loop. The times with `uvloop` are not known
  from this run.
- Layers not measured: the harness calls `graphql-core` and `NodeManager` directly, so the HTTP layer,
  the GraphQL middleware, and the permission checks are not part of the figures.
- Data: 1,000 `CoreGraphQLQuery` nodes, 10 repositories, and 29 tags, loaded by
  `backend/tests/test_data/dataset04.py::load_data`, on one branch with no history.
- Two passes: the times and the sampling profile come from two separate passes over the same read.
- Request context: the harness uses one GraphQL request context for every run, so the dataloaders keep
  the peers after the first run. The figures for the list with relationships are therefore lower than
  the cost of a real request, which gets a new context. With a new context for each run, the same
  request ran 10 queries and returned 8,079 rows, and used 1.3 to 1.6 times the CPU time
  ([research of the GraphQL field resolution cost](../draft-graphql-field-resolution-cost/research.md#the-first-profile-measured-less-than-a-real-request-costs)).

## Draft specifications that use this baseline

- [Neo4j driver read overhead](../draft-neo4j-driver-read-overhead/spec.md)
- [Node construction cost](../draft-node-construction-cost/spec.md)
- [GraphQL field resolution cost](../draft-graphql-field-resolution-cost/spec.md)

## How to run the harness again

The harness needs the fixtures of the backend tests and a Docker daemon, because the tests start Neo4j
in a container. It also needs `pyinstrument`, which is not a dependency of the project. The source is
kept in this file and not as a Python file for that reason.

- Copy the source below to a temporary file in `backend/tests/benchmark/`, for example
  `backend/tests/benchmark/test_tmp_profile_split.py`.
- Run the command below from the root of the repository. A run with 1,000 nodes took about 5 minutes
  on the machine of the baseline run.
- Delete the temporary file after the run.

```bash
PROFILE_OUTPUT=<path of a JSON file> PROFILE_NBR_NODES=1000 PROFILE_NBR_RUNS=10 INFRAHUB_LOG_LEVEL=CRITICAL \
  uv run --with pyinstrument pytest -q backend/tests/benchmark/test_tmp_profile_split.py --dist=no -p no:cacheprovider
```

## Source of the harness

```python
"""Measure how the time of list reads splits between Python and Neo4j."""

import json
import os
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from pyinstrument import Profiler

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_default_branch, create_global_branch, create_root_node
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.utils import delete_all_nodes
from infrahub.database import InfrahubDatabase
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.graphql import graphql
from tests.test_data.dataset04 import load_data

NBR_NODES = int(os.getenv("PROFILE_NBR_NODES", "1000"))
NBR_WARMUP = 3
NBR_RUNS = int(os.getenv("PROFILE_NBR_RUNS", "10"))
OUTPUT = Path(os.environ["PROFILE_OUTPUT"])

RESULTS: dict[str, Any] = {}


class DbRecorder:
    def __init__(self) -> None:
        self.intervals: list[tuple[float, float]] = []
        self.server_ms = 0.0
        self.queries = 0
        self.rows = 0
        self.by_name: dict[str, list[float]] = defaultdict(lambda: [0, 0.0, 0.0])

    def union_seconds(self) -> float:
        total = 0.0
        current_end = -1.0
        for start, end in sorted(self.intervals):
            if start > current_end:
                total += end - start
                current_end = end
            elif end > current_end:
                total += end - current_end
                current_end = end
        return total


@pytest.fixture
def db_recorder(monkeypatch: pytest.MonkeyPatch) -> DbRecorder:
    recorder = DbRecorder()
    original = InfrahubDatabase.execute_query_with_metadata

    async def wrapper(self: InfrahubDatabase, *args: Any, **kwargs: Any) -> Any:
        start = time.perf_counter()
        results, metadata = await original(self, *args, **kwargs)
        end = time.perf_counter()
        recorder.intervals.append((start, end))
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


def categorize(file_path: str, function: str) -> str:
    if "selectors.py" in file_path and function in {"select", "poll"}:
        return "idle, waiting for the database"
    if "site-packages/neo4j" in file_path:
        return "neo4j driver"
    if "site-packages/graphql/" in file_path or "site-packages/graphene" in file_path:
        return "graphql-core and graphene"
    if "site-packages/pydantic" in file_path:
        return "pydantic"
    if "/backend/infrahub/" in file_path:
        parts = file_path.split("/backend/infrahub/")[1].split("/")
        return f"infrahub/{parts[0]}" if len(parts) > 1 else "infrahub/(top level)"
    if "site-packages/" in file_path:
        return "other libraries: " + file_path.split("site-packages/")[1].split("/")[0]
    if "/lib/python3" in file_path:
        return "python standard library (asyncio and others)"
    return "other"


def aggregate(frame: Any, totals: dict[str, float], functions: dict[str, float]) -> None:
    children_time = 0.0
    for child in frame.children:
        if child.is_synthetic:
            continue
        children_time += child.time
        aggregate(child, totals, functions)
    self_time = frame.time - children_time
    if self_time <= 0:
        return
    file_path = frame.file_path or ""
    totals[categorize(file_path, frame.function)] += self_time
    short = file_path.split("site-packages/")[-1].split("/backend/")[-1]
    functions[f"{short}:{frame.function}"] += self_time


async def measure(name: str, recorder: DbRecorder, run: Callable[[], Awaitable[Any]], runs: int = NBR_RUNS) -> None:
    for _ in range(NBR_WARMUP):
        await run()

    recorder.__init__()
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
        "db_call_wall_ms_per_run": recorder.union_seconds() / runs * 1000,
        "neo4j_server_ms_per_run": recorder.server_ms / runs,
        "queries_per_run": recorder.queries / runs,
        "rows_per_run": recorder.rows / runs,
        "by_query": {
            key: {"count_per_run": v[0] / runs, "wall_ms_per_run": v[1] / runs * 1000, "server_ms_per_run": v[2] / runs}
            for key, v in sorted(recorder.by_name.items(), key=lambda item: -item[1][1])
        },
    }

    profiler = Profiler(interval=0.0005, async_mode="disabled")
    profiler.start()
    for _ in range(runs):
        await run()
    profiler.stop()
    totals: dict[str, float] = defaultdict(float)
    functions: dict[str, float] = defaultdict(float)
    root = profiler.last_session.root_frame()
    aggregate(root, totals, functions)
    total = sum(totals.values())
    plain["profile_share_percent"] = {
        key: round(value / total * 100, 1) for key, value in sorted(totals.items(), key=lambda item: -item[1])
    }
    plain["profile_top_functions_percent"] = {
        key: round(value / total * 100, 1) for key, value in sorted(functions.items(), key=lambda item: -item[1])[:25]
    }
    RESULTS[name] = plain
    OUTPUT.write_text(json.dumps(RESULTS, indent=2))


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


QUERY_ATTRIBUTES = """
query {
    CoreGraphQLQuery {
        count
        edges { node { id display_label name { value } query { value } } }
    }
}
"""

QUERY_PAGE_50 = """
query {
    CoreGraphQLQuery(limit: 50) {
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


@pytest.mark.timeout(3600)
async def test_profile_split(
    db: InfrahubDatabase, default_branch: Branch, dataset: None, db_recorder: DbRecorder
) -> None:
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    def graphql_run(source: str) -> Callable[[], Awaitable[Any]]:
        async def _run() -> None:
            result = await graphql(
                schema=gql_params.schema,
                source=source,
                context_value=gql_params.context,
                root_value=None,
                variable_values={},
            )
            assert result.errors is None, result.errors
            assert result.data["CoreGraphQLQuery"]["edges"]

        return _run

    await measure(f"graphql list, {NBR_NODES} nodes, attributes only", db_recorder, graphql_run(QUERY_ATTRIBUTES))
    await measure("graphql list, one page of 50 nodes, attributes only", db_recorder, graphql_run(QUERY_PAGE_50))
    await measure(
        f"graphql list, {NBR_NODES} nodes, with one-peer and many-peer relationships",
        db_recorder,
        graphql_run(QUERY_RELATIONSHIPS),
    )

    async def node_manager_query() -> None:
        nodes = await NodeManager.query(db=db, schema=InfrahubKind.GRAPHQLQUERY, branch=default_branch)
        assert len(nodes) == NBR_NODES

    await measure(f"NodeManager.query, {NBR_NODES} nodes, no GraphQL", db_recorder, node_manager_query)

    tag_schema = registry.schema.get_node_schema(name=InfrahubKind.TAG, branch=default_branch)
    counter = {"value": 0}

    async def create_tags() -> None:
        for _ in range(20):
            counter["value"] += 1
            obj = await Node.init(db=db, schema=tag_schema, branch=default_branch)
            await obj.new(db=db, name=f"profile-tag-{counter['value']:06}")
            await obj.save(db=db)

    await measure("create 20 tag nodes (Node.new and save)", db_recorder, create_tags, runs=5)


def test_profile_schema_process(register_default_schema: SchemaBranch) -> None:
    schema_branch = register_default_schema
    for _ in range(2):
        schema_branch.duplicate().process()
    runs = 5
    wall_start = time.perf_counter()
    cpu_start = time.process_time()
    for _ in range(runs):
        schema_branch.duplicate().process()
    cpu = time.process_time() - cpu_start
    wall = time.perf_counter() - wall_start
    RESULTS["process the core schema (no database)"] = {
        "runs": runs,
        "wall_ms_per_run": wall / runs * 1000,
        "process_cpu_ms_per_run": cpu / runs * 1000,
    }
    OUTPUT.write_text(json.dumps(RESULTS, indent=2))
```
