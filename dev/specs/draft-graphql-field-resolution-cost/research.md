# Research: Cost of GraphQL Field Resolution for List Queries

**Feature**: draft-graphql-field-resolution-cost

**Date**: 2026-12-12

**Branch**: Not known. No branch exists for this work.

**Ticket**: None. This is exploration work, so it has no Jira or JPD ticket.

## Summary

**Problem.** A client that reads 1,000 nodes with their peers in one GraphQL query waits mainly for
Python code on the API server. For that request, the GraphQL execution library and asyncio take about
14% of the CPU time, the relationship resolvers add about 5% of per-node work, and the repeated
construction of the same peers adds about 9%. For a list with attributes only, field resolution takes
about 3%. The first profile measured less than a real request costs, because it used one request
context for every run.

**What is needed.**

- Measure list queries with a new request context for each request.
- Construct each distinct peer once for a request.
- Read the `count` and `edges` fields of the paginated types without an awaitable.
- Resolve the relationships of the whole list in one step, for the query forms that have no arguments
  for each node.

Together these changes are expected to lower the CPU time of a list of 1,000 nodes with peers by 15% to
24%. They need no new dependency and no GraphQL schema change.

**Not decided yet.** The decisions are listed in [Open decisions](#open-decisions). The main ones are
the tracing spans for each node, the content of the `errors` list when a relationship fails for the
whole list, which specification covers the peer construction, and whether a dependency change or a Rust
executor is wanted at all. This research does not recommend a Rust executor: it can gain at most the
14% and 3% above, and the changes in Python give most of that gain.

## Sources

Each finding below is marked as verified by code, verified by measurement, or not verified. Code
citations name the file and the symbol. Line numbers are left out, as
[dev/guidelines/documentation.md](../../guidelines/documentation.md) requires.

Repository files:

- [dev/knowledge/backend/graphql-execution.md](../../knowledge/backend/graphql-execution.md)
- [dev/knowledge/backend/architecture.md](../../knowledge/backend/architecture.md)
- [backend/infrahub/graphql/app.py](../../../backend/infrahub/graphql/app.py)
- [backend/infrahub/graphql/execution.py](../../../backend/infrahub/graphql/execution.py)
- [backend/infrahub/graphql/middleware.py](../../../backend/infrahub/graphql/middleware.py)
- [backend/infrahub/graphql/manager.py](../../../backend/infrahub/graphql/manager.py)
- [backend/infrahub/graphql/registry.py](../../../backend/infrahub/graphql/registry.py)
- [backend/infrahub/graphql/initialization.py](../../../backend/infrahub/graphql/initialization.py)
- [backend/infrahub/graphql/resolvers/resolver.py](../../../backend/infrahub/graphql/resolvers/resolver.py)
- [backend/infrahub/graphql/resolvers/single_relationship.py](../../../backend/infrahub/graphql/resolvers/single_relationship.py)
- [backend/infrahub/graphql/resolvers/many_relationship.py](../../../backend/infrahub/graphql/resolvers/many_relationship.py)
- [backend/infrahub/graphql/resolvers/object_by_id.py](../../../backend/infrahub/graphql/resolvers/object_by_id.py)
- [backend/infrahub/graphql/loaders/peers.py](../../../backend/infrahub/graphql/loaders/peers.py)
- [backend/infrahub/graphql/loaders/node.py](../../../backend/infrahub/graphql/loaders/node.py)
- [backend/infrahub/graphql/field_extractor.py](../../../backend/infrahub/graphql/field_extractor.py)
- [backend/infrahub/graphql/parser.py](../../../backend/infrahub/graphql/parser.py)
- [backend/infrahub/graphql/permissions.py](../../../backend/infrahub/graphql/permissions.py)
- [backend/infrahub/graphql/error_formatter.py](../../../backend/infrahub/graphql/error_formatter.py)
- [backend/infrahub/graphql/directives.py](../../../backend/infrahub/graphql/directives.py)
- [backend/infrahub/graphql/types/interface.py](../../../backend/infrahub/graphql/types/interface.py)
- [backend/infrahub/graphql/api/dependencies.py](../../../backend/infrahub/graphql/api/dependencies.py)
- [backend/infrahub/graphql/subscription/graphql_query.py](../../../backend/infrahub/graphql/subscription/graphql_query.py)
- [backend/infrahub/api/query.py](../../../backend/infrahub/api/query.py)
- [backend/infrahub/core/manager.py](../../../backend/infrahub/core/manager.py)
- [backend/infrahub/core/node/\_\_init\_\_.py](../../../backend/infrahub/core/node/__init__.py)
- [backend/infrahub/core/attribute.py](../../../backend/infrahub/core/attribute.py)
- [backend/infrahub/core/constants/\_\_init\_\_.py](../../../backend/infrahub/core/constants/__init__.py)
- [backend/infrahub/database/\_\_init\_\_.py](../../../backend/infrahub/database/__init__.py)
- [backend/infrahub/server.py](../../../backend/infrahub/server.py)
- [backend/infrahub/middleware.py](../../../backend/infrahub/middleware.py)
- [backend/infrahub/serve/worker.py](../../../backend/infrahub/serve/worker.py)
- [backend/infrahub/config.py](../../../backend/infrahub/config.py)
- [backend/tests/benchmark/test_graphql_query.py](../../../backend/tests/benchmark/test_graphql_query.py)
- [backend/tests/unit/graphql/test_middleware.py](../../../backend/tests/unit/graphql/test_middleware.py)
- [backend/tests/unit/graphql/test_execution.py](../../../backend/tests/unit/graphql/test_execution.py)
- [backend/tests/test_data/dataset04.py](../../../backend/tests/test_data/dataset04.py)
- [frontend/app/src/shared/utils/pagination.ts](../../../frontend/app/src/shared/utils/pagination.ts)
- [python_sdk/infrahub_sdk/config.py](../../../python_sdk/infrahub_sdk/config.py)
- [python_sdk/pyproject.toml](../../../python_sdk/pyproject.toml)
- [pyproject.toml](../../../pyproject.toml) and [uv.lock](../../../uv.lock)

Installed libraries, read in `.venv/lib/python3.13/site-packages/`: graphql-core 3.2.13
(`graphql/execution/execute.py`), graphene 3.4.3 (`graphene/types/resolver.py`,
`graphene/types/schema.py`), aiodataloader 0.4.3 (`aiodataloader/__init__.py`), and Starlette 1.3.1
(`starlette/responses.py`). The versions are the ones in `uv.lock`.

Measurement files:

- First profile: [profile.json](../draft-read-path-baseline/profile.json). Its harness and method are in
  [draft-read-path-baseline/README.md](../draft-read-path-baseline/README.md).
- Measurements of this research: the result files and the scripts are in
  [measurements/README.md](measurements/README.md). The section
  [What was measured and how](#what-was-measured-and-how) names each file.
- Version constraints and package metadata: [package_checks.txt](measurements/package_checks.txt).
  graphql-core 3.3.2 was read in a separate environment (`graphql/execution/execute.py` and
  `graphql/execution/executor.py`).

## Limits of the measurements

Limits of the first profile, which also apply here:

- One run on a 4-CPU cloud container, with Neo4j in a local container.
- The virtual environment is Python 3.13. The repository targets Python 3.14.
- The database tests ran on the default asyncio event loop, not uvloop.
- The harness calls graphql-core directly: no HTTP layer, no authentication, no permission checks, and
  no ASGI middleware.
- One branch with no history.

Limits added by this research:

- Two other benchmarks ran on the same 4 CPUs at the same time. Absolute times are indicative. In the
  two tests on the real request, the slowest round of a variant used 15% to 46% more CPU time than the
  fastest round ([whatif.json](measurements/whatif.json),
  [whatif_distinct.json](measurements/whatif_distinct.json)). Replay figures are the minimum of 7
  rounds. The figures of the two tests on the real request are the median of 7 rounds. The figures of
  the context comparison are the mean of 10 runs.
- The replay without the database keeps less data in memory than an API server. The garbage collector
  takes a large part of the cost of asynchronous completion (see
  [the replay](#time-of-graphql-core-over-data-in-memory)), and that part depends on the amount of data
  in memory. The cost on an API server may differ.
- The effect of Python 3.14 on the cost of coroutines, tasks, and the garbage collector is not known.
- The tests ran without tracing. `TraceSettings.enable` in `backend/infrahub/config.py` defaults to
  `False`, and `backend/infrahub/server.py` configures tracing only when it is `True`. The spans that
  the resolvers create record nothing in the tests. The cost with tracing enabled is not measured.
- The data set is `backend/tests/test_data/dataset04.py`: 1,000 `CoreGraphQLQuery` nodes, 10
  repositories, and 29 tags, with 3 tags chosen at random for each node. A list where each node has a
  different peer was not measured.

## The first profile measured less than a real request costs

Verified by measurement and by code.

The harness of the first profile calls `prepare_graphql_params` once and passes the same context to
every run. The context contains `SingleRelationshipResolver` and `ManyRelationshipResolver`, and each
keeps its dataloaders in `_data_loader_instances`
(`backend/infrahub/graphql/initialization.py::prepare_graphql_params`). aiodataloader keeps the result
of each key (`DataLoader.cache` defaults to `True`). From the second run, the peers come from memory,
and the request runs no peer query.

The HTTP handler creates a new context for each request
(`backend/infrahub/graphql/app.py::InfrahubGraphQLApp._handle_http_request`).

Measured for the list of 1,000 nodes with relationships, in one session
([full.json](measurements/full.json)):

| Context | Database queries | Rows | CPU per request |
|---------|------------------|------|-----------------|
| Same context for every run, as in the first profile | 5 | 5,001 | 2,173 ms |
| New context for each run, graphql-core `graphql()` | 10 | 8,079 | 3,381 ms |
| New context for each run, `execute_graphql_query` | 10 | 8,079 | 2,888 ms |

The request with a new context uses 1.3 to 1.6 times the CPU time. The five more queries are one
`relationship_get_peer`, two `node_list_get_info`, and two `node_list_get_attribute`. The absolute
times are higher than in the first profile (1,645 ms of CPU) because other benchmarks ran at the same
time.

The four tests in `backend/tests/benchmark/test_graphql_query.py` (`test_query_one_model`,
`test_query_rel_many`, `test_query_rel_one`, `test_query_rel_one_id_only`) also call
`prepare_graphql_params` once and pass the same context to the warm-up runs and to the measured run.
Their measured runs of relationship queries read the peers from memory.

## Question 1: which fields complete synchronously and which return an awaitable

### Fields and coroutines of the two queries of 1,000 nodes

Verified by measurement ([full.json](measurements/full.json), new context, one request each).

| Count for one request | Attributes only | With relationships |
|-----------------------|-----------------|--------------------|
| Fields resolved | 7,003 | 20,688 |
| Resolvers that return an awaitable | 3 | 3,003 |
| Fields whose completed value is an awaitable | 3 | 4,003 |
| `asyncio.gather` calls in graphql-core | 2 | 3,003 |
| asyncio tasks created | 3 | 5,008 |
| Coroutines started in graphql-core | 6 | 8,007 |
| Coroutines started in `infrahub/graphql` | 20 | 7,035 |
| Coroutines started in `infrahub/database` | 33 | 7,079 |
| Coroutines started in OpenTelemetry | 6 | 3,012 |
| Coroutines started in total | 138,759 | 306,685 |
| Database queries | 4 | 10 |

Most coroutines of both requests start in the Neo4j driver (65,330 and 107,827), the standard library
(40,331 and 71,374), and `infrahub/core` (33,029 and 102,337). Other specifications cover these.

The response of the query with relationships contains 1,000 nodes, 1,000 repository peers, and 2,895 tag
edges.

### Why each field is synchronous or not

Verified by code.

graphql-core decides for each field. When the resolver returns a plain value, the field completes
inline. When it returns an awaitable, graphql-core creates a coroutine for the field, and a selection
set with at least one such field calls `asyncio.gather`, which creates one task for each awaitable
(`graphql/execution/execute.py::ExecutionContext.execute_field`, `execute_fields`, and
`complete_list_value`). The repository documents this rule in
`dev/knowledge/backend/graphql-execution.md`.

Fields that return an awaitable in the attributes-only query:

- `Query.CoreGraphQLQuery`: `default_paginated_list_resolver` is an `async def` that reads the
  database (`backend/infrahub/graphql/resolvers/resolver.py`).
- `PaginatedCoreGraphQLQuery.count` and `PaginatedCoreGraphQLQuery.edges`:
  `GraphQLSchemaManager.generate_graphql_paginated_object` sets `default_resolver` as the default
  resolver of each `Paginated<Kind>` and `NestedPaginated<Kind>` type of a node kind
  (`backend/infrahub/graphql/manager.py`). `default_resolver` is an `async def` with a tracing span and
  the `retry_db_transaction` decorator. For a field that is not a relationship of the node kind, it
  returns `parent.get(field_name)`.

Every other field of that query (7,000 of 7,003) uses the default resolver of graphene,
`dict_or_attr_resolver`, which returns a plain value.

Fields that return an awaitable for each node in the query with relationships:

- `CoreGraphQLQuery.repository`, 1,000 calls: `single_relationship_resolver`.
- `CoreGraphQLQuery.tags`, 1,000 calls: `many_relationship_resolver`.
- `NestedPaginatedBuiltinTag.edges`, 1,000 calls: `default_resolver`, as above. It reads the key
  `edges` of the dict that `many_relationship_resolver` returned.

`EdgedCoreGraphQLQuery.node` has a synchronous resolver, but its 1,000 completed values are awaitables
because each node contains awaitable fields. This gives the 4,003 fields above.

### What makes the query with relationships cost more for each node

Verified by code, with shares verified by measurement
([breakdown.json](measurements/breakdown.json), share of sampled time of the request with a new
context).

- Each relationship resolver call is an `async def` behind two decorators, a tracing span and
  `retry_db_transaction` (`backend/infrahub/graphql/resolvers/resolver.py::single_relationship_resolver`
  and `many_relationship_resolver`). One call starts five coroutines: the span, the retry, the resolver
  function, the `resolve` method of the resolver class, and the coroutine of graphql-core.
- Each call reads the selection of the query again with `extract_graphql_fields`, builds the metadata
  options, and builds the key of the dataloader. The key converts the requested fields to a frozen set
  for each call (`QueryPeerParams.__hash__`, `GetManyParams.__hash__`). Share: 0.6% for the selection
  and 1.1% for the keys.
- Each call that found a peer opens a database session to convert the peer to a dict
  (`SingleRelationshipResolver.resolve` and `ManyRelationshipResolver.resolve` use
  `graphql_context.db.start_session(read_only=True)`). The request opens about 2,000 sessions: the
  count of a second request on the same context is 2,001. Share of entering the sessions: 2.3%. The
  knowledge document explains why each query resolver opens its own session.
- The dataloaders group the keys. The request runs one `relationship_get_peer` query for the tags of
  all nodes and one `NodeManager.get_many` call for the 10 distinct repositories. The number of
  database queries does not grow with the number of nodes: 10 queries for 50 nodes
  ([quick.json](measurements/quick.json)) and for 1,000 nodes.
- The body of the two relationship resolvers takes 9.4% of the sampled time (5.6% for cardinality many
  and 3.8% for cardinality one). Of this, 3.9% converts peers to dicts (`Node.to_graphql` and
  `Relationship.to_graphql`), which any design still needs.

### The same peer is constructed again for each node that has it

Verified by code and by measurement.

`NodeManager.query_peers` collects one peer identifier for each relationship row and passes the list,
with repeated identifiers, to `NodeManager.get_many`. `get_many` loops over that list and constructs a
node for each entry. It returns a dict keyed by identifier, so only the last node constructed for each
identifier is kept (`backend/infrahub/core/manager.py`). The database queries of `get_many` already use
the distinct identifiers.

For the measured request, `Node.init` runs 3,905 times: 1,000 nodes of the list, 10 repositories, and
2,895 tags, for 29 distinct tags. The dataloader batch of the peers takes 25.3% of the sampled time of
the request ([breakdown.json](measurements/breakdown.json)). A test that passed distinct identifiers
to `get_many` lowered `Node.init` calls from 3,922 to 1,039 and the median CPU time per request from
2,825 ms to 2,575 ms, which is 9% ([whatif_distinct.json](measurements/whatif_distinct.json)). The
test loaded the data again, so its request has 3,922 `Node.init` calls where the first has 3,905. The
response was the same with and without the change. The count of `Node.init` calls is exact. The rounds
vary by more than the difference in CPU time, so the 9% is indicative.

This code is in `infrahub/core`, outside `backend/infrahub/graphql/`. Which specification covers it is an
open decision.

### Query forms that run a database query for each node

Verified by code. Not measured.

- A relationship of cardinality many with `limit` or `offset`:
  `ManyRelationshipResolver._get_entities_simple` calls `NodeManager.query_peers` for each node.
- `count` on a relationship of cardinality many: `ManyRelationshipResolver.get_peer_count` runs for
  each node.
- `include_descendants`: `ManyRelationshipResolver.get_descendant_ids` runs for each node.
- Relationship properties or relationship metadata on a relationship of cardinality one:
  `SingleRelationshipResolver._get_entities_simple` calls `NodeManager.query_peers` for each node.

## Question 2: what the resolvers receive and return

Verified by code and by measurement.

`default_paginated_list_resolver` returns a plain dict: `count`, `edges`, and `permissions` when the
query requests it. Each edge is `{"node": <dict>, "node_metadata": <dict>}`. `Node.to_graphql` builds
the node dict: `id`, `__kind__`, `display_label`, one dict for each requested attribute from
`BaseAttribute.to_graphql` (for example `{"id": ..., "value": ...}`), and, for each requested
relationship of cardinality one, a list with one peer reference
`{"node": {"id": ..., "__kind__": ...}}`. The captured node dicts hold no key for the relationship of
cardinality many. The relationship resolvers return plain dicts too: `{"node": ..., "properties": {}}`
for cardinality one and `{"edges": [...], "count": None}` for cardinality many. The file with the
captured dicts is 2 MB and was not kept. The harness in
[measurements/README.md](measurements/README.md) writes it again.

The dict is close to the final form but not equal to it:

- It contains keys that the client did not request: `__kind__`, the `id` of each attribute,
  `node_metadata`, and the peer references.
- Some values need conversion by the scalar type. For example `node_metadata.created_at` is a
  `datetime`, and the `DateTime` scalar of graphene converts it to text.
- A generic peer needs its concrete type, which `InfrahubInterface.resolve_type` reads from `__kind__`.

For the attributes-only query, graphql-core therefore calls the default resolver of graphene 7,000
times to read one key of a dict. Measured cost:

- In the profile of the real request, graphql-core takes 3.0% of the sampled time and graphene 0.3%
  ([breakdown.json](measurements/breakdown.json)).
- In the replay, graphql-core needs 25 ms of CPU to resolve the 7,003 fields over the captured dict,
  about 3.6 microseconds for each field. The real request needs about 1,000 ms of CPU in the same
  session. A prototype that copies the requested keys without graphql-core needs 1.1 ms. The prototype
  does no scalar conversion, no error handling, no abstract types, and no directives.

The reading of dict keys is therefore not the main cost. The cost of the list with relationships comes
from the awaitables, not from the default resolver.

### Time of graphql-core over data in memory

Verified by measurement ([nodb_full_asyncio.json](measurements/nodb_full_asyncio.json) and
[nodb_full_uvloop.json](measurements/nodb_full_uvloop.json)).

The replay runs graphql-core over the dicts captured from the real resolvers, without the database.
Only the resolvers change between variants. CPU time for one execution, 1,000 nodes, minimum of 7
rounds:

| Variant | asyncio | asyncio, garbage collector off | uvloop |
|---------|---------|--------------------------------|--------|
| Attributes only, resolvers of today | 25.4 ms | 24.9 ms | 24.5 ms |
| Attributes only, every resolver synchronous | 25.1 ms | 24.6 ms | 24.8 ms |
| Attributes only, one synchronous middleware added that only calls the resolver | 27.4 ms | 27.4 ms | 25.7 ms |
| Attributes only, one async middleware added that only calls the resolver | 425.0 ms | 117.1 ms | 323.6 ms |
| Relationships, resolvers of today, with the span and retry decorators | 378.8 ms | 172.5 ms | 313.2 ms |
| Relationships, resolvers async without the two decorators | 308.8 ms | 151.9 ms | 292.9 ms |
| Relationships, resolvers synchronous, `edges` still async | 271.7 ms | 139.5 ms | 263.5 ms |
| Relationships, resolvers async, `count` and `edges` synchronous | 205.8 ms | 134.9 ms | 215.1 ms |
| Relationships, every resolver synchronous | 91.6 ms | 84.1 ms | 86.8 ms |
| Relationships, prototype that copies the requested keys | 4.7 ms | 4.2 ms | 4.6 ms |

What the table shows:

- For the list with relationships, asynchronous completion costs 287 ms for each request (378.8 against
  91.6). The real request needs 2,650 to 2,850 ms of CPU in the same conditions, so this is about 10%.
- The garbage collector takes about two thirds of that cost. Without it the difference is 88 ms. The
  request with the resolvers of today triggers 65 collections, and the synchronous variant triggers 7.
- The two decorators on the 2,000 relationship calls cost 70 ms, with spans that record nothing.
- Reading `count` and `edges` synchronously saves 103 ms.
- uvloop gives the same result within the variation. The cost is in coroutines, tasks, and the
  garbage collector, not in the event loop.
- An async middleware makes the attributes-only execution 17 times slower. This agrees with the case in
  the knowledge document (12.3 s against 0.85 s for introspection).
- All of graphql-core over data in memory costs 379 ms for the list with relationships, about 14% of
  the CPU time of the request, and 25 ms for the attributes-only list, about 3%. No executor can gain
  more than this.

A test on the real request, with the database and a new context, read `count` and `edges` of
`PaginatedCoreGraphQLQuery` and `NestedPaginatedBuiltinTag` synchronously. The median CPU time went from
2,853 ms to 2,703 ms, which is 5%, and the collections of the garbage collector from 264 to 250 for
each request ([whatif.json](measurements/whatif.json)). The rounds vary by more than this difference,
so the result is indicative.

## Question 3: what the production path adds

`InfrahubGraphQLApp._handle_http_request` runs these steps for each request. Unless marked, the steps
are verified by code and not measured.

- Authentication (`authenticate_connection`) and the lookup of the branch.
- `prepare_graphql_params`. It reads the schema manager of the branch from a cache keyed by the schema
  hash. When the request has an account session, it loads the permissions of the account from the
  database with `PermissionManager.load_for_account`.
- `InfrahubGraphQLQueryAnalyzer`, built for each request from the cached document. Measured: 0.12 to
  0.15 ms for the two queries, including the report that the permission checkers read.
- Permission checks, once for each request and not for each field:
  `GraphQLQueryPermissionChecker` with nine checkers
  (`backend/infrahub/graphql/api/dependencies.py::build_graphql_query_permission_checker`).
- In the list resolver, `get_permissions` runs whenever the context has permissions, also when the
  query does not request the `permissions` field
  (`backend/infrahub/graphql/resolvers/resolver.py::default_paginated_list_resolver`).
- Parsing and validation. `cached_parse` keeps 1,024 documents by query text, and `cached_validate`
  keeps 1,024 valid documents for each schema (`backend/infrahub/graphql/execution.py`). A query with
  `@expand` is parsed and validated for each request. Measured without the cache: 0.3 to 0.4 ms to
  parse and 1.1 to 1.4 ms to validate. With the cache: less than 0.01 ms. The harness of the first
  profile used graphql-core `graphql()`, which parses and validates for each call.
- graphql-core middleware. `backend/infrahub/graphql/` has one middleware,
  `raise_on_mutation_for_branch_status`. It is a plain `def` and returns a coroutine only for the
  top-level field of a mutation, so it follows the synchronous-dispatch rule.
  `branch_status_middleware` returns `None` for a document without a mutation, so a list query runs
  with no middleware. Verified by measurement: it returned `None` for both queries. The subscription
  path passes the middleware for every document
  (`backend/infrahub/graphql/subscription/graphql_query.py`).
- Metrics after execution: `calculate_depth` and `calculate_height`. Measured: 0.01 to 0.02 ms.
- JSON encoding. The handler returns a Starlette `JSONResponse`, which calls `json.dumps` of the
  standard library. The GraphQL response does not use `ujson`: `app.py` uses `ujson` only to read
  multipart requests. Measured in [full.json](measurements/full.json):

  | Encoder | 179 KB response (attributes only) | 465 KB response (relationships) |
  |---------|-----------------------------------|---------------------------------|
  | `json.dumps` through `JSONResponse` | 2.3 ms | 4.0 ms |
  | `ujson.dumps` | 1.4 ms | 2.7 ms |
  | `orjson.dumps` | 0.3 ms | 0.9 ms |

  The encoding takes 0.1% to 0.2% of the CPU time of the request. `orjson` is in `uv.lock` because
  `prefect` depends on it. It is not a direct dependency in `pyproject.toml`.
- ASGI middleware in `backend/infrahub/server.py`, once for each request: three functions registered
  with `@app.middleware("http")`, `CorrelationIdMiddleware`, `PrometheusMiddleware`,
  `ConditionalGZipMiddleware`, `RequestPriorityMiddleware`, `AdmissionMiddleware`, and
  `InfrahubCORSMiddleware`. `ConditionalGZipMiddleware` compresses only the paths `/assets`,
  `/favicons`, `/docs`, and `/api/schema`, so a GraphQL response is not compressed by the API server.
- Tracing. With tracing enabled, each relationship resolver call and each `default_resolver` call
  records a span: about 3,000 spans for the measured request.
- Event loop. The API server worker is `InfrahubUvicorn`, a subclass of `UvicornWorker`, and
  `uvicorn[standard]` installs uvloop. Which event loop a running API server uses was not verified.

Parsing, validation, analysis, and JSON encoding together take less than 1% of the CPU time of a list
of 1,000 nodes. The cost of authentication, of loading permissions, and of the ASGI middleware is not
known.

## Question 4: the behaviour that any change must keep

- The schema is built at runtime for each branch. Verified by code.
  `GraphQLSchemaRegistry.get_manager_for_branch` keeps one `GraphQLSchemaManager` for each schema hash,
  and the manager creates graphene types with `type(...)` from the schema of the branch. The resolvers
  read the Infrahub schema of a kind from `info.parent_type.graphene_type._meta.schema`, so they
  depend on graphene types in the resolve info.
- Error format. Verified by measurement
  ([error_check_output.txt](measurements/error_check_output.txt)). `format_graphql_errors` returns
  `message`, `locations`, `path`, and `extensions` with `code`, `http_status`, and `data`. The HTTP
  status of an executed query is 200.
- Partial results. Verified by measurement. Relationship fields are non-null, and `node` of an edge is
  nullable (`build_edge_fields`). When the `tags` resolver of one node of 50 raised an error, the
  response held 49 nodes, `null` for the affected node, and one error with the path
  `["CoreGraphQLQuery", "edges", 1, "node", "tags"]`.
- Failure of a whole batch. Verified by code. When the batch function of a dataloader fails,
  aiodataloader sets the error on every key (`failed_dispatch`). Each node then becomes `null` with
  its own error entry.
- Permissions. Verified by code. The checkers run before execution and refuse the whole query. The
  list has a `permissions` field, and each attribute has a `permissions` field that
  `BaseAttribute.to_graphql` fills.
- Fragments and inline fragments. Verified by code. graphql-core applies type conditions.
  `extract_graphql_fields` merges all fragments without their type conditions, so the API server may
  load fields that the response does not contain.
- Aliases. Verified by code. Field extraction uses the field name. graphql-core calls the relationship
  resolver once for each alias, with the arguments of that alias.
- Directives. Verified by code. `DIRECTIVES` contains the standard directives and `@expand`.
  `GraphQLExtractor` implements `@expand` by adding fields to the document during the top-level
  resolver. Field extraction does not read `@skip` or `@include`. graphql-core applies them.
- Identifiers of returned nodes. Verified by code. The resolvers add each node and peer identifier to
  `GraphqlContext.related_node_ids`. `backend/infrahub/api/query.py` sends them to the workflow that
  updates the group of a stored GraphQL query.
- Callers. Verified by code. `execute_graphql_query` is called by the `/graphql` handler,
  `backend/infrahub/api/query.py`, `backend/infrahub/api/transformation.py`,
  `backend/infrahub/actions/gather.py`, and the subscription for stored queries.
- Tests that check the current rules: `test_query_execution_stays_synchronous` and
  `test_introspection_execution_stays_synchronous` in `backend/tests/unit/graphql/test_middleware.py`,
  and `test_execution_context_class_is_used` in `backend/tests/unit/graphql/test_execution.py`.
- Page sizes of the clients. Verified by code. The web interface requests pages of 40 to 200 nodes
  (`DEFAULT_PAGE_SIZE` and `MAX_PAGE_SIZE` in `frontend/app/src/shared/utils/pagination.ts`). The
  Python SDK requests pages of 50 by default (`pagination_size` in `python_sdk/infrahub_sdk/config.py`).
  A list query without `limit` returns every node.
- A relationship named `count` or `edges`. Verified by code. These names are not in
  `RESERVED_ATTR_REL_NAMES`. For a kind with such a relationship, `default_resolver` would read the
  peers for the paginated type. Whether any schema has such a relationship is not known.

## Question 5: the options compared

Gains are shares of the CPU time of one request, for the list of 1,000 nodes with relationships and
for the list with attributes only. They are estimates from the measurements above and are not additive
without a new measurement.

| Option | Gain, list with relationships | Gain, attributes only | Risk | Effort | Decision needed |
|--------|-------------------------------|-----------------------|------|--------|-----------------|
| A. Read `count` and `edges` of paginated types synchronously | About 4% in the replay, 5% in the test on the real request | None | Low | Small | Behaviour for a relationship named `count` or `edges` |
| B. Remove the span and retry decorators from relationship resolvers | About 2.5% | None | Low for the retry, a product choice for the spans | Small | Tracing spans |
| C. Resolve the relationships of the whole list in one step | About 10% from asynchronous completion and about 5% from per-node work | None | Medium | Large | `errors` content, tracing spans |
| D. Construct each distinct peer once | About 9% in the test on the real request | None | Low | Small | Which specification owns it |
| E. Return a response in final form and skip completion for each field | About 3% after option C | About 2.5% | High | Large | None |
| F. Upgrade to graphql-core 3.3 | About 3% before option C (estimate), close to none after it | None measured | Medium | Medium, and not possible today | Dependency change |
| G. Replace the executor with a Rust executor through PyO3 | At most 14% before option C, at most 3% after it | At most 3% | High | Very large | Dependency, Rust toolchain |
| H. Replace the JSON encoder | 0.1% | 0.2% | Low | Small | Dependency for `orjson` |

### Option A: read `count` and `edges` synchronously

`default_resolver` returns `parent.get(field_name)` for these fields, through an `async def` with two
decorators. A synchronous resolver for the fields that are not relationships removes 1,000 awaitables
of the measured request. The gain alone is limited, because each node still has two awaitable
relationship fields. Risk: a kind with a relationship named `count` or `edges` uses the asynchronous
branch today.

### Option B: remove the two decorators from the relationship resolvers

For the measured query, the database queries run in the dataloader batch, outside the decorated
resolver call. For the query forms that run a database query for each node, the query runs inside the
decorated call. Whether removing `retry_db_transaction` from the resolver is safe was not checked. The
spans are visible to operators who enabled tracing. Removing them changes what an operator views in a
trace.

### Option C: resolve the relationships of the whole list in one step

The dataloaders already load the peers of all nodes with one grouped read for each relationship. The
cost is in the 2,000 resolver calls that wait for that read and convert its result. In this option the API
server reads the peers of each requested relationship once for the list, before graphql-core resolves
the nodes, and places the peer dicts in the node dicts. The relationship fields then complete without
an awaitable. In the replay this variant needs 92 ms instead of 379 ms. It also removes the per-node
work measured in the profile: about 2,000 sessions, 2,000 readings of the selection, and 2,000
dataloader keys.

What the top-level resolver has after `NodeManager.query`: the peer identifier of each node for
relationships of cardinality one, because `NodeManager` reads them with `node_list_get_relationship`
and `Node.to_graphql` returns them. For relationships of cardinality many it has no peer identifiers.
They come from the `relationship_get_peer` query.

Conditions that need resolution for each node, or a different design:

- Arguments on the relationship: filters, `order`, `limit`, `offset`, `include_descendants`.
- `count` on a relationship of cardinality many.
- Relationship properties and relationship metadata.
- The same relationship requested twice with aliases and different arguments.
- Nested relationships of the peers.

Risks:

- If the one step runs in the top-level resolver and fails, the top-level field fails. That field is
  non-null, so the response would have `data: null` and one error, instead of 1,000 `null` nodes and
  1,000 errors.
- The API server keeps all peers in memory at once, as it does today after the dataloader batch.
- The knowledge document requires a session for each query resolver. One step in the top-level
  resolver keeps that rule.

### Option D: construct each distinct peer once

`NodeManager.query_peers` can pass distinct identifiers to `NodeManager.get_many`. The result is the
same dict, and each relationship already receives the one node kept for its peer. The test in
[the section above](#the-same-peer-is-constructed-again-for-each-node-that-has-it) measured 9%. The
gain depends on how many nodes have the same peer. It is none when each node has a different peer.

### Option E: return a response in final form and skip completion for each field

After option C the whole response is in memory as dicts. A function that copies the requested keys
needs 4.7 ms where graphql-core needs 92 ms. The function would have to repeat what graphql-core does:
type conditions of fragments, aliases, `@skip` and `@include` with variables, `__typename`, scalar
conversion, null handling for non-null fields, error paths, and concrete types of generic peers. The
gain is about 3% of the request for a second implementation of the execution rules.

### Option F: upgrade to graphql-core 3.3

Verified by measurement and by code, for graphql-core 3.3.2 installed in a separate environment
([package_checks.txt](measurements/package_checks.txt)).

- `import infrahub.graphql.app` fails with graphql-core 3.3.2:
  `ImportError: cannot import name 'ExecutionContext' from 'graphql'`. `execute()` no longer has the
  parameter `execution_context_class`, which `execute_graphql_query` passes. The parameter is now
  `executor_class`.
- graphene 3.4.3 declares `graphql-core<3.3,>=3.1`. The Python SDK declares
  `graphql-core>=3.2.14,<3.3`. Whether a graphene release supports graphql-core 3.3 is not known.
- graphql-core 3.3.2 still decides for each field and still uses `asyncio.gather`. It awaits directly
  when a selection set or a list has one awaitable, and it cancels the other awaitables when one fails
  (`gather_with_cancel`). The second point changes which resolvers finish when a field fails.
- On a schema of the same form built with graphql-core only, without graphene and without Infrahub
  (`synthetic_bench.py` in [measurements/README.md](measurements/README.md)), the synchronous
  execution takes the same time on both versions. The execution with the same async resolvers as
  Infrahub takes 182 ms on 3.2.13 and 125 ms on 3.3.2, which is 31% less. Both figures are the minimum
  of three runs. The Infrahub schema could not be measured on 3.3.2 without changing production code,
  so the gain of 3% in the table is an estimate.

### Option G: replace the executor with a Rust executor through PyO3

Not verified by measurement.

- The upper limit is the whole cost of graphql-core over data in memory: about 14% of the request for the
  list with relationships and about 3% for attributes only. A Rust executor that calls the Python
  resolvers for each field keeps the cost of those calls and adds the cost of passing awaitables
  between asyncio and Rust.
- Infrahub builds graphene types at runtime, and the resolvers read graphene types from the resolve
  info. A different executor needs its own schema built from the Infrahub schema, and resolvers that no
  longer depend on graphene.
- One Rust-backed GraphQL library for Python was found on the package index: `grommet` 0.1.0
  ([package_checks.txt](measurements/package_checks.txt)). Its metadata says "Development Status :: 3
  - Alpha", "High performance type-driven Python GraphQL library backed by Rust", and Python 3.13 or
  later. The names it exports are `Schema`, `Context`, `Field`, `Hidden`, `Union`, and the decorators
  `type`, `input`, `interface`, `field`, and `subscription`. Whether it supports a schema built at
  runtime, or the behaviours of [Question 4](#question-4-the-behaviour-that-any-change-must-keep), is
  not known. No other candidate was verified.
- `rustberry` has no build for Python 3.13 on the package index. What it provides was not verified.

### Option H: replace the JSON encoder

The response is encoded by `json.dumps`, not by `ujson`. `orjson` would save 2 to 3 ms for each response
of 1,000 nodes. `ujson` would save 1 ms.

## Recommendation

1. Measure with a new request context for each request, and measure the baseline again on a machine
   with no other load. This comes first, because every gain below is a share of that baseline.
2. Option D. It is the smallest change and gave about 9% in the test, an indicative figure.
3. Option A. It is a small change and gave about 4% in the replay and 5% in the test, an indicative
   figure.
4. Option C, for relationships without arguments, properties, metadata, or `count`. It is expected to
   give about 15% in total, including the gain of option A.

Expected gain of the three changes together for the list of 1,000 nodes with relationships: 15% to 24%
of the CPU time of the request. The lower figure is option C alone. The higher figure adds option D. The
figures are not additive without a new measurement. For the list with attributes only, the expected
gain is none.

Not recommended for this work:

- Option E: about 3% for a second implementation of the execution rules.
- Option F: not possible today because of graphene and the Python SDK, and little cost remains after
  option C.
- Option G: the upper limit is 14% before option C and about 3% after it.
- Option H: 0.1% to 0.2%.
- Option B: decide it together with the tracing decision of option C.

For the question that started this work: a Rust executor cannot make a list query more than 14% faster
on CPU, and after option C not more than about 3%. The larger shares of the request are the
construction of nodes and the Neo4j driver.

## What was measured and how

The result files, the conditions of the runs, and the source of each script are in
[measurements/README.md](measurements/README.md).

- `test_tmp_profile_graphql.py` is a copy of the harness of the first profile with four tests. It needs
  Neo4j.
  - `test_measure` wrote [full.json](measurements/full.json) for 1,000 nodes and
    [quick.json](measurements/quick.json) for 50 nodes. It counts fields with an `ExecutionContext`
    subclass, awaitables with a synchronous middleware, `asyncio.gather` calls with a wrapper, tasks
    with a task factory, and started coroutines with `sys.monitoring`. It captures the dicts that the
    resolvers return. It times the two queries with the same context and with a new context, and it
    times the steps around the execution.
  - `test_profile_breakdown` wrote [breakdown.json](measurements/breakdown.json): the share of sampled
    time below selected functions, with pyinstrument, for requests with a new context.
  - `test_whatif_sync_edges` wrote [whatif.json](measurements/whatif.json): the real query with `count`
    and `edges` read synchronously, in 7 alternating rounds of 3 requests.
  - `test_whatif_distinct_peer_ids` wrote [whatif_distinct.json](measurements/whatif_distinct.json):
    the real query with distinct identifiers passed to `NodeManager.get_many`, in 7 alternating rounds
    of 3 requests.
- `nodb_bench.py` is the replay without the database. It builds the GraphQL schema from the core schema,
  replaces resolvers on the schema object with functions that return the captured dicts, and times
  `graphql.execute` in 7 alternating rounds of 5 executions, with the garbage collector on and off. It
  wrote [nodb_full_asyncio.json](measurements/nodb_full_asyncio.json) and
  [nodb_full_uvloop.json](measurements/nodb_full_uvloop.json).
- `synthetic_bench.py` compares graphql-core 3.2.13 and 3.3.2 on a schema built with graphql-core only.
  Three alternating runs for each version wrote `synthetic_gc32_1.json` to `synthetic_gc32_3.json` and
  `synthetic_gc33_1.json` to `synthetic_gc33_3.json`.
- `error_check.py` prints the response when the relationship resolver of one node raises an error. Its
  output is [error_check_output.txt](measurements/error_check_output.txt).

The two files with the captured dicts are above 100 KB and were not kept. `nodb_bench.py` and
`error_check.py` read one of them, so `test_measure` must run first.

No production code, test, or configuration of the repository was changed. The tests replaced resolvers
on schema objects and one method of `NodeManager` in memory, for the duration of the test.

Not measured, because the measurements stopped before it: the query forms that run a database query for
each node, a list where each node has a different peer, the request through the HTTP layer, and the
cost with tracing enabled.

## Open decisions

1. Dependency: whether to plan an upgrade to graphql-core 3.3. It needs a graphene release that
   supports it and a change in the Python SDK.
2. Dependency and toolchain: whether a Rust executor is wanted. It adds a Rust build toolchain and a
   new dependency.
3. Dependency: whether to add `orjson` as a direct dependency for the response.
4. GraphQL schema: none of the recommended options changes the schema. Any option that changes it
   needs approval first.
5. Tracing: whether the span for each relationship of each node must stay, or whether one span for
   each relationship of the list is enough.
6. Errors: whether the response may hold one error for the list, and `data: null`, when a relationship
   cannot be read for the whole list.
7. Ownership: whether option D belongs to this specification or to the specification about node
   construction.
8. Scope: whether the query forms that run a database query for each node belong to this work.
9. Reserved names: whether `count` and `edges` become reserved relationship names, or whether the
   current behaviour for such a relationship must stay.
10. Baseline: who measures the baseline again on a machine with no other load, on Python 3.14, and
    through the HTTP layer, and which target figure follows from it.
11. Benchmark: whether the measurement with a new context replaces the tests in
    `backend/tests/benchmark/test_graphql_query.py`, and whether CI runs it. A CI workflow change needs
    approval first.
