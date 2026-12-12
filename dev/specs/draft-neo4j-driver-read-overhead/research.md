# Research: cost of reading rows with the Neo4j driver

**Feature**: draft-neo4j-driver-read-overhead

**Date**: 2026-12-12

**Ticket**: Not known. No Jira or JPD ticket exists for this work.

**Branch**: Not known. No feature branch has been named.

## Summary

- Problem: when a user views a list of 1,000 nodes or a script exports every node of a kind, the Infrahub process spends between one third and one half of its sampled time on receiving rows from Neo4j and converting them into values. For the export of 1,000 nodes this was about 48% of the sampled time in this research. Three costs add up:
  - The driver builds four `Node` objects and three `Relationship` objects in Python for every row of the attribute read. This is the largest cost.
  - The driver performs two socket reads for every row and sets one timer for each read, also when the bytes are already in memory. This costs about 8 to 11 microseconds per read, on the default event loop and on uvloop.
  - The Python garbage collector takes about a quarter of the CPU time of a read that builds these objects.
- What is needed: the reads that return many rows must return plain values and not complete database nodes and relationships. One read query already does this in one case. In the measurements this change reduced the CPU time of the result reading step by 88% to 92%. The per-read timer needs a change in the Neo4j driver, which belongs to Neo4j.
- Not decided yet:
  - Which options to build, and in which order.
  - Whether a new dependency or a Rust build toolchain is acceptable. The recommended option needs neither.
  - Whether Infrahub may change private code of the driver while a change in the driver is not released.
  - The thresholds of the success criteria in [spec.md](spec.md#success-criteria-mandatory).

## Sources and how to read the citations

- Repository files are cited with a relative link, the name of the class or function, and line numbers. Line numbers refer to commit `6368701`.
- The Neo4j driver is `neo4j==6.4.1` with `neo4j-rust-ext==6.4.1.0` ([pyproject.toml](../../../pyproject.toml), lines 19 and 20). Paths that start with `neo4j/` are relative to the installed package, `.venv/lib/python3.13/site-packages/` after `uv sync --all-groups`. They are not links because the virtual environment is not part of the repository.
- Paths that start with `asyncio/` are relative to the Python 3.13.18 standard library, `/usr/local/lib/python3.13/` on the measurement machine.
- The first profile is `/tmp/claude-0/s/742227565860/scratchpad/profile.json` and its harness is `/tmp/claude-0/s/742227565860/scratchpad/profile_split_harness.py`.
- The scripts and result files of this research are in `/tmp/claude-0/s/742227565860/scratchpad/drv/`. This directory is temporary. The [appendix](#appendix-queries-and-the-experimental-change-used-in-the-measurements) holds what is needed to repeat the measurements without it.
- Each finding is marked as verified by code, verified by measurement, or not verified.

## Baseline from the first profile

The first profile read 1,000 `CoreGraphQLQuery` nodes. The figures are averages per run, copied from `/tmp/claude-0/s/742227565860/scratchpad/profile.json`.

| Workflow | Total time | CPU time of the Infrahub process | Neo4j server time | Queries | Rows |
|----------|-----------:|---------------------------------:|------------------:|--------:|-----:|
| GraphQL list of 1,000 nodes, attributes only | 1,149 ms | 932 ms | 236 ms | 4 | 5,001 |
| GraphQL list of 1,000 nodes with one-peer and many-peer relationships | 1,914 ms | 1,645 ms | 178 ms | 5 | 5,001 |
| `NodeManager.query` for 1,000 nodes with all attributes, no GraphQL | 2,466 ms | 2,177 ms | 462 ms | 3 | 13,000 |
| GraphQL page of 50 nodes | 139 ms | 45 ms | 81 ms | 4 | 251 |

In the `NodeManager.query` workflow, the query `node_list_get_attribute` took 1,710 ms for 421 ms of Neo4j server time.

Shares of sampled time across the three 1,000-node workflows in the same file:

- Neo4j driver: 19% to 33%.
- Python standard library, mostly asyncio: 18% to 31%.
- `infrahub/core`: 17% to 30%.
- graphql-core and graphene: 7% to 18%.
- pydantic: about 1%.

The limits of the first profile are listed under [Limits of these measurements](#limits-of-these-measurements).

## Findings from the code and from measurements

### The driver sets one timer for every socket read

Verified by code and by measurement.

The call chain for one read is:

1. `AsyncResult.__aiter__` calls `self._connection.fetch_message()` when its record buffer is empty (`neo4j/_async/work/result.py`, lines 390 to 405).
2. `AsyncBolt.fetch_message` calls `self.inbox.pop(...)` once per message (`neo4j/_async/io/_bolt/_base.py`, lines 585 to 604).
3. `AsyncInbox._buffer_one_chunk` calls `receive_into_buffer` twice for a message that fits in one chunk: once for the 2-byte chunk header, and once for the chunk body together with the next 2-byte header (`neo4j/_async/io/_bolt/_common.py`, lines 46 to 73).
4. `receive_into_buffer` calls `sock.recv_into` until it has the requested bytes (`neo4j/_async/io/_bolt/_common.py`, lines 272 to 283).
5. `AsyncBoltSocketBase.recv_into` calls `self._wait_for_read(self._reader.read, nbytes)` (`neo4j/_async_compat/network/_bolt_socket.py`, lines 221 to 225).
6. `AsyncBoltSocketBase._wait_for_io` ends with `await wait_for(io_fut, timeout)` (`neo4j/_async_compat/network/_bolt_socket.py`, lines 141 to 177). On Python 3.12 and later, `wait_for` is `asyncio.wait_for` (`neo4j/_async_compat/shims/_wait_for.py`, lines 30, 134 and 135).
7. `asyncio.wait_for` runs `async with timeouts.timeout(timeout)` (`asyncio/tasks.py`, line 513).
8. `Timeout.reschedule` calls `loop.call_at(when, self._on_timeout)` when the timeout is not `None` (`asyncio/timeouts.py`, lines 51 to 72). `loop.call_at` creates a `TimerHandle` and adds it to the list of scheduled timers of the event loop (`asyncio/base_events.py`, line 806). When the read returns, the timer is cancelled.

The driver does this for every read, also when the bytes are already in the buffer of the asyncio stream reader. In the measured reads of 11,000 rows, between 90 and 229 of about 22,080 reads found the buffer empty. About 99% of the reads returned bytes that were already in memory, and each of them still created and cancelled a timer.

When the timeout is `None`, steps 6 and 7 still run, but step 8 creates no timer.

### The database server announces the timeout and no Infrahub setting controls it

Verified by code and by measurement.

- The timeout comes from the Neo4j server. When a connection opens, the server sends the hint `connection.recv_timeout_seconds`, and the driver calls `self.socket.set_read_timeout(recv_timeout)` (`neo4j/_async/io/_bolt/_bolt6.py`, lines 145 to 153). The same code exists for the other protocol versions in `_bolt4.py` and `_bolt5.py`.
- The measured server (`neo4j:2026.05.0-enterprise` with default settings) sent `connection.recv_timeout_seconds: 120`. Its settings were `server.bolt.connection_keep_alive: 1m`, `server.bolt.connection_keep_alive_probes: 2` and `server.bolt.connection_keep_alive_for_requests: ALL`. The connection used Bolt protocol version 6.0.
- A server started with `server.bolt.connection_keep_alive_for_requests=OFF` sent no hint, and the read timeout of the driver socket was `None`.
- The driver has no public option that ignores the hint. `recv_timeout` appears only in the code that applies the hint, and the socket class is fixed in `AsyncBolt.ping` and `AsyncBolt.open` (`neo4j/_async/io/_bolt/_base.py`, lines 297 and 341).
- The compose files of this repository set no `server.bolt.connection_keep_alive` setting ([docker-compose.yml](../../../docker-compose.yml), lines 273 to 280; [development/docker-compose-database-neo4j.yml](../../../development/docker-compose-database-neo4j.yml), lines 7 to 15), so a deployment from these files uses the Neo4j defaults. The Helm chart is in another repository and was not checked.
- What the timeout protects: when no data arrives within the timeout, `_wait_for_io` raises `TimeoutError`, `AsyncInbox._buffer_one_chunk` passes it to the error handler of the connection, and the driver stops using the connection (`neo4j/_async/io/_bolt/_common.py`, lines 66 to 73). Without the timeout, a read on a connection that no longer delivers data waits until the operating system closes the connection.
- The driver sets two other timeouts that do not create one timer per read:
  - The write timeout is 30 seconds by default (`connection_write_timeout`, `neo4j/_async/config.py`, line 65). It creates one timer each time the driver sends data. The measured read of 11,000 rows created 11 such timers.
  - A read deadline is set only while a connection opens (`neo4j/_async/io/_bolt/_base.py`, lines 388 to 395) and while the pool tests an idle connection, which happens only when `liveness_check_timeout` is set (`neo4j/_async/io/_pool.py`, lines 470 to 490).
- Infrahub settings and per-query timeouts do not change the read timeout:
  - `InfrahubDatabase.run_query` passes `timeout_seconds` as `Query(timeout=...)` ([backend/infrahub/database/__init__.py](../../../backend/infrahub/database/__init__.py), lines 552 to 556). The driver sends this value to the server as `tx_timeout` (`neo4j/_async/io/_bolt/_bolt6.py`, line 328). The server enforces it. The driver sets no timer for it.
  - `get_db` passes `max_connection_pool_size` and, when set, `max_connection_lifetime` and `liveness_check_timeout` to the driver ([backend/infrahub/database/__init__.py](../../../backend/infrahub/database/__init__.py), lines 675 to 695; [backend/infrahub/config.py](../../../backend/infrahub/config.py), lines 484 to 509). None of them affects reads of rows.
  - Whether Memgraph sends the hint is not known.

### One row costs two socket reads and two timers

Verified by measurement. Counts for one read of 11,000 rows with the driver default `fetch_size` of 1,000:

| Item | Count |
|------|------:|
| Messages received (11,000 rows and 12 summary messages) | 11,012 |
| Calls of `AsyncBoltSocketBase.recv_into` | 22,079 |
| Reads that found the stream buffer empty and waited for the socket | 119 (90 to 229 in other runs) |
| Calls of `loop.call_at` on the default event loop | 22,090 |
| Calls of `loop.call_at` when the read timeout is ignored | 11 |
| Bytes received | 18,067,099 |

- One query of N rows with a `fetch_size` of 1,000 produces about `2 × (N + 1 + ceil(N / 1000))` reads and the same number of read timers. A row larger than 65,535 bytes needs more than one chunk and adds reads.
- For the baseline workflows this gives about 10,000 read timers for one GraphQL list request (5,001 rows) and about 26,000 for one `NodeManager.query` call (13,000 rows). These two figures are calculated from the row counts, not counted.
- A count of function calls for one read (cProfile) shows 22,081 calls each of `asyncio/timeouts.py:timeout`, `Timeout.__aenter__`, `Timeout.__aexit__`, `Timeout.reschedule`, `loop.call_at`, `TimerHandle.__init__`, `TimerHandle.cancel` and `heapq.heappush`.

### Infrahub code adds no timer per row or per read

Verified by code.

- A search for `asyncio.wait_for`, `asyncio.timeout` and `wait_for(` in `backend/infrahub` finds matches in the heartbeat, telemetry, message bus and Git code only. It finds none in `backend/infrahub/database/` or `backend/infrahub/core/query/`.
- `InfrahubDatabase._run_and_fetch_once` reads all rows with `[item async for item in response]` and adds no timeout ([backend/infrahub/database/__init__.py](../../../backend/infrahub/database/__init__.py), lines 525 to 531).
- `InfrahubDatabase.execute_query_with_metadata` adds work once per query, not per row: one metric update, one tracing span and one timing ([backend/infrahub/database/__init__.py](../../../backend/infrahub/database/__init__.py), lines 416 to 500).

### The cost remains under uvloop

Verified by measurement for the read of a result. Not verified for a complete API request.

- Which loop each process uses:
  - The API server process uses uvloop. `worker_class` is `infrahub.serve.worker.InfrahubUvicorn` ([backend/infrahub/serve/gunicorn_config.py](../../../backend/infrahub/serve/gunicorn_config.py), line 15), a `UvicornWorker` ([backend/infrahub/serve/worker.py](../../../backend/infrahub/serve/worker.py), line 35). `UvicornWorker.CONFIG_KWARGS` sets `"loop": "auto"` (`uvicorn/workers.py`, line 29), and `auto` selects uvloop when it can be imported (`uvicorn/loops/auto.py`). The dependency `uvicorn[standard]` installs uvloop ([pyproject.toml](../../../pyproject.toml), line 53). With these settings a new event loop was a `uvloop.Loop` on the measurement machine. This was checked with the Uvicorn configuration only, not in a running API server.
  - The task worker process is started with `prefect worker start` ([docker-compose.yml](../../../docker-compose.yml), line 375). Nothing in `backend/infrahub` imports uvloop, and the health check server of the Prefect worker sets `loop="asyncio"` so that uvloop is not set for the whole process (`prefect/workers/server.py`, line 48). From this, the task worker runs on the default asyncio loop. This was not observed in a running task worker.
- What uvloop replaces: uvloop provides the event loop and `loop.call_at`. `asyncio.wait_for`, `asyncio.timeout` and `asyncio.StreamReader` stay the Python code of the standard library. A count of function calls under uvloop shows the same 22,086 calls each of `asyncio/timeouts.py:timeout`, `Timeout.__aenter__`, `Timeout.__aexit__` and `Timeout.reschedule`, and 22,226 calls of `StreamReader.read`.
- CPU time for one read of 11,000 rows, three modes alternated run by run in one process, 24 runs per mode:

| Rows contain | Event loop | Driver as installed | Read timeout ignored | Buffered read without timer (experiment) | Saving, timeout ignored | Saving, experiment |
|--------------|------------|--------------------:|---------------------:|-----------------------------------------:|------------------------:|-------------------:|
| Database nodes and relationships | asyncio | 1,189 ms | 1,068 ms | 1,010 ms | 176 ms | 254 ms |
| Database nodes and relationships | uvloop | 1,056 ms | 985 ms | 835 ms | 161 ms | 201 ms |
| Plain values | asyncio | 374 ms | 288 ms | 191 ms | 90 ms | 182 ms |
| Plain values | uvloop | 364 ms | 303 ms | 183 ms | 61 ms | 179 ms |

  The first three figure columns are medians. The two saving columns are the median of the differences between runs that followed each other, so they do not equal the difference of the medians. "Buffered read without timer" is defined in the [appendix](#appendix-queries-and-the-experimental-change-used-in-the-measurements).

- The driver read function alone, with no database and no decoding, costs per read (minimum of nine repetitions of 22,000 reads):

| Mode | asyncio | uvloop |
|------|--------:|-------:|
| Driver as installed, read timeout 120 seconds | 5.5 µs | 5.4 µs |
| Read timeout ignored | 3.2 µs | 3.1 µs |
| Buffered read without timer (experiment) | 1.1 µs | 1.0 µs |
| `asyncio.StreamReader.read` alone | 0.5 µs | 0.5 µs |

- Result: uvloop does not remove the cost. The saving of the experiment is about 180 to 250 ms for 22,080 reads on asyncio and about 180 to 200 ms on uvloop, which is 8 to 11 microseconds per read. In the complete read the saving is larger than in the isolated function (4.4 µs per read). A possible reason is that each timer creates objects that the garbage collector tracks, see [Where the CPU time of one large read goes](#where-the-cpu-time-of-one-large-read-goes). This reason is not verified.

### Which parts of row decoding run in Rust and which stay in Python

Verified by code and by measurement.

- The Rust extension is active in this environment. `neo4j._codec.packstream.v1._rust_unpack` is the built-in function `neo4j._rust.codec.packstream.v1.unpack`, and `Unpacker.unpack` is the variant that calls it (`neo4j/_codec/packstream/v1/__init__.py`, lines 44 to 51 and 280 to 291). The lock file holds wheels of the extension for Python 3.12, 3.13 and 3.14 on Linux, macOS and Windows ([uv.lock](../../../uv.lock), package `neo4j-rust-ext`).
- The extension exports three functions: `codec.packstream.v1.pack`, `codec.packstream.v1.unpack` and `vector.swap_endian`. Its software bill of materials lists PyO3 0.29.3 (`neo4j_rust_ext-6.4.1.0.dist-info/sboms/neo4j-rust-ext.cyclonedx.json`). It holds no network code and no code for the Bolt message layer.
- Without the extension the same read needs 2.8 times the CPU time (3,447 ms against 1,220 ms, medians of 30 runs).
- What runs in Rust: decoding the bytes of one message into Python integers, strings, lists and maps. PackStream is the binary format of the Bolt protocol. The driver calls `unpack` once per message, 11,012 times for 11,000 rows. For rows of plain values, the count of function calls shows no Python hydration function.
- What stays in Python:
  - Building graph objects, which the driver calls hydration. For each `Node` and `Relationship` structure the Rust code calls the Python function `HydrationScopeBolt._hydrate_structure` (`neo4j/_codec/hydration/bolt/_common.py`, lines 86 to 95), which calls `hydrate_node` or `hydrate_relationship` (`neo4j/_codec/hydration/bolt/v1/hydration_handler.py`, lines 68 to 129). These create `Node` and `Relationship` objects (`neo4j/graph/__init__.py`, lines 107 to 119, 223 to 232 and 249 to 258). `hydrate_relationship` also calls `hydrate_node` for the start node and the end node.
  - For the 11,000 rows of the attribute read, which each hold four nodes and three relationships, the count shows 77,000 calls of `_hydrate_structure`, 110,000 calls of `hydrate_node`, 33,000 calls of `hydrate_relationship` and 56,001 calls of the graph object constructor.
  - The header of every message (`Unpacker.unpack_structure_header`).
  - Buffer handling and message framing: `receive_into_buffer`, `UnpackableBuffer.pop_u16` and `AsyncInbox._buffer_one_chunk`.
  - `Record` construction: `Record._new` creates one tuple subclass instance per row (`neo4j/_data.py`, lines 69 to 83).
  - Dispatch of every message: `ConnectionErrorHandler.__getattr__` builds two closures and calls `inspect.iscoroutinefunction` for every `fetch_message` call (`neo4j/_async/io/_common.py`, lines 51 to 84); `AsyncUtil.callback` calls `inspect.isawaitable` for every message (`neo4j/_async_compat/util.py`, lines 60 to 66); and `log.debug` runs once per row (`neo4j/_async/io/_bolt/_bolt6.py`, `_process_message`, line 517).

### Where the CPU time of one large read goes

Verified by measurement, except where stated.

Decoding the captured messages of one read again, with no socket and no event loop (CPU time, minimum of seven repetitions):

| Rows contain | Rows | Bytes | Bytes per row | Rust decoding only | Rust decoding and Python hydration | Python decoding and hydration, extension not used | `Record` construction |
|--------------|-----:|------:|--------------:|-------------------:|-----------------------------------:|--------------------------------------------------:|----------------------:|
| Database nodes and relationships | 11,000 | 18,022,981 | 1,638 | 324 ms | 519 ms | 2,762 ms | 17 ms |
| Plain values | 11,000 | 4,019,566 | 365 | 22 ms | 23 ms | 237 ms | 14 ms |
| One row per node with a list of maps | 1,000 | 5,205,436 | 5,205 | 76 ms | 75 ms | 624 ms | 1 ms |

All three shapes carry the same 11,000 attribute values. The queries are in the [appendix](#appendix-queries-and-the-experimental-change-used-in-the-measurements).

- A row that holds database nodes and relationships is 4.5 times as large as a row of plain values, because every node and relationship arrives with all its properties, and the node `n` and the `Boolean` node arrive again with every row.
- Python hydration adds 195 ms to 324 ms of Rust decoding for these rows.
- The complete read of the same rows took at least 805 to 860 ms of CPU time (minimum of the runs). About 535 ms of that is decoding, hydration and `Record` construction. The rest, about 270 to 325 ms, is the socket read with its timers and the dispatch of messages.
- The Python garbage collector: with the cyclic garbage collector turned off (`gc.disable()`), the read of rows with nodes and relationships took 912 ms against 1,199 ms (medians of 20 runs), which is 24% less. For rows of plain values the difference was 4% (413 ms against 429 ms). The read creates 56,001 `Node` and `Relationship` objects that the collector tracks. The effect of the garbage collector of Python 3.14 on this read is not known.
- A sampling profile of the read of rows with nodes and relationships on the default loop (pyinstrument, 0.5 ms interval, ten runs) gives these shares:
  - `asyncio.wait_for`, `asyncio.timeout`, `loop.call_at` and `TimerHandle`: 24.5%.
  - Driver hydration into `Node` and `Relationship`: 16.3%.
  - PackStream decoding: 12.1%.
  - Driver message framing and dispatch: 12.1%.
  - Driver socket functions: 7.5%.
  - Driver result and session code: 7.7%.
  - `asyncio.StreamReader`: 2.3%.
  - Built-in functions and other code: 17.5%.
- A sampling profile of the two Infrahub workflows with a harness copy that separates these parts (default loop, 1,000 nodes, ten runs) gives:

| Part | GraphQL list, attributes only | `NodeManager.query`, all attributes |
|------|------------------------------:|------------------------------------:|
| Driver: socket read and message dispatch | 9.2% | 12.6% |
| Driver: hydration into `Node` and `Relationship` | 5.3% | 8.6% |
| Driver: PackStream decoding | 4.0% | 5.7% |
| Driver: other | 5.6% | 7.7% |
| asyncio timer for each socket read | 10.2% | 12.1% |
| asyncio stream reader | 1.1% | 1.2% |
| Sum, the result reading step | 35.4% | 47.9% |

### What Infrahub controls without changing the driver

#### Fetch size has no measurable effect

Verified by measurement.

Infrahub does not set `fetch_size`. `InfrahubDatabase._open_session` passes only `database` and `default_access_mode` ([backend/infrahub/database/__init__.py](../../../backend/infrahub/database/__init__.py), lines 288 to 293), so the driver default of 1,000 applies (`neo4j/_conf.py`, line 379). For the read of 11,000 rows with nodes and relationships, the median CPU time of 30 runs was:

- `fetch_size` 100: 1,325 ms.
- `fetch_size` 1,000: 1,220 ms.
- `fetch_size` 10,000: 1,222 ms.
- `fetch_size` -1, all rows in one request: 1,378 ms.

The differences between 1,000, 10,000 and -1 are within the variation between runs.

#### The content of the rows has the largest effect

Verified by code and by measurement.

- What the four list queries return:
  - `NodeGetListQuery` (`node_get_list`) returns plain values: `n.uuid`, `rb.branch` and the identifier of `rb` ([backend/infrahub/core/query/node.py](../../../backend/infrahub/core/query/node.py), line 2140).
  - `NodeListGetInfoQuery` (`node_list_get_info`) returns plain values ([backend/infrahub/core/query/node.py](../../../backend/infrahub/core/query/node.py), lines 1763 to 1768).
  - `NodeListGetRelationshipsQuery` (`node_list_get_relationship`) returns plain values ([backend/infrahub/core/query/node.py](../../../backend/infrahub/core/query/node.py), line 1430).
  - `NodeListGetAttributeQuery` (`node_list_get_attribute`) returns `n`, `a`, `av`, `r1`, `r2`, `is_from_profile`, `isp` and `rel_isp` ([backend/infrahub/core/query/node.py](../../../backend/infrahub/core/query/node.py), lines 990 and 1018). These are four database nodes, three database relationships and one boolean for every attribute of every node.
- `NodeListGetAttributeQuery` has a second form. With `group_values=True` it returns one row per node: `node_uuid` and a list of maps with the plain values of each attribute ([backend/infrahub/core/query/node.py](../../../backend/infrahub/core/query/node.py), lines 1004 to 1016). Commit `6744bda` added it.
- When the second form is used: `NodeManager.get_many` uses it only when a `GroupedAttributeReadPolicy` is passed and applies ([backend/infrahub/core/manager.py](../../../backend/infrahub/core/manager.py), lines 1230 to 1241). The policy applies when all of these hold ([backend/infrahub/core/grouped_attribute_read.py](../../../backend/infrahub/core/grouped_attribute_read.py), lines 24 to 60):
  - The database is Neo4j.
  - The read requests no metadata.
  - Every selected field other than `id` and `__typename` is an attribute of the schema.
  - The selection inside every attribute is not empty and holds only `id`, `__typename`, `value`, `is_default`, `is_from_profile` and `is_protected`.
- Where the second form is not used:
  - A GraphQL query that selects `display_label` or `hfid`. The list view of the web interface selects both ([frontend/app/src/entities/nodes/object/api/get-objects-from-api.ts](../../../frontend/app/src/entities/nodes/object/api/get-objects-from-api.ts), line 54; [frontend/app/src/shared/api/graphql/fragments.ts](../../../frontend/app/src/shared/api/graphql/fragments.ts), lines 1 to 6).
  - A call of `NodeManager.query` without a policy. `grouped_attribute_read_policy` is passed in the GraphQL list resolver ([backend/infrahub/graphql/resolvers/resolver.py](../../../backend/infrahub/graphql/resolvers/resolver.py), lines 274 to 287), in the many-peer relationship resolver and in the peer loader. `NodeManager.query` has 67 call sites in `backend/infrahub`.
  - A read that requests metadata.
- Measured effect in Infrahub (harness copy, default loop, 1,000 nodes, ten runs, same session):

| GraphQL list of 1,000 nodes | Rows of `node_list_get_attribute` | Time of `node_list_get_attribute` | CPU time per request | Total time per request |
|-----------------------------|----------------------------------:|----------------------------------:|---------------------:|-----------------------:|
| `id`, `display_label`, `name { value }`, `query { value }` | 3,000 | 508 ms | 1,148 ms | 1,535 ms |
| `id`, `name { value }`, `query { value }` | 1,000 | 196 ms | 653 ms | 894 ms |

  The second request also does not compute display labels, so the difference of 495 ms CPU time is not only the result reading step. In the profile of the second request the share of driver hydration was 0.0%.

- Measured effect on the result reading step alone (driver only, 11,000 attribute values, CPU time, median of 30 runs and minimum):

| Rows contain | Rows | asyncio, median | asyncio, minimum | uvloop, median | uvloop, minimum |
|--------------|-----:|----------------:|-----------------:|---------------:|----------------:|
| Database nodes and relationships | 11,000 | 1,220 ms | 860 ms | 1,241 ms | 841 ms |
| Plain values, one row per attribute | 11,000 | 479 ms | 308 ms | 409 ms | 318 ms |
| One row per node with a list of maps | 1,000 | 141 ms | 91 ms | 107 ms | 82 ms |

  One row per node with a list of maps needs 88% to 92% less CPU time than rows with nodes and relationships. Plain values with one row per attribute need 61% to 67% less in this table and 69% less in the comparison run by run (374 ms against 1,189 ms).

- What a change of the row content must keep: the Python code that reads the rows of the first form uses the relationships `r1`, `r2` and `rel_isp` to choose between rows of several branches and to skip deleted attributes (`Query.get_results_group_by`, [backend/infrahub/core/query/__init__.py](../../../backend/infrahub/core/query/__init__.py), lines 736 to 768; `NodeListGetAttributeQuery.get_attributes_group_by_node`, [backend/infrahub/core/query/node.py](../../../backend/infrahub/core/query/node.py), lines 1025 to 1039). The Cypher of both forms already selects one relationship per attribute with `ORDER BY ... LIMIT 1`. Whether the choice in Python is still needed for the first form was not checked.

#### How Infrahub consumes the result has no cheaper alternative in the driver

Verified by code.

`[item async for item in response]` asks the driver for one record at a time. The other ways the driver offers to read a whole result (`AsyncResult.to_eager_result`, `fetch` and `_buffer`) use the same iteration and call `fetch_message` once per message (`neo4j/_async/work/result.py`, lines 390 to 461 and 808 to 813). The driver has no function that reads several messages in one call.

#### Session and timeout settings do not change the cost per row

Verified by code.

- Infrahub passes no setting that affects how rows are read. See [The database server announces the timeout and no Infrahub setting controls it](#the-database-server-announces-the-timeout-and-no-infrahub-setting-controls-it).
- Running the processes that use the default loop on uvloop would not remove the cost. See [The cost remains under uvloop](#the-cost-remains-under-uvloop).
- Turning the hint off on the Neo4j server (`server.bolt.connection_keep_alive_for_requests=OFF`) removes the timer and saves about 60 to 180 ms for 22,080 reads. It also removes the detection of a connection that no longer delivers data, and it is only possible where the operator of Infrahub also operates the database.

## Options compared

"Gain" is the expected change of the CPU time of the result reading step for one read of 11,000 attribute values, unless stated. All gains come from the measurements above. The gain of the fourth option is an estimate, because no prototype was built.

| Option | Expected gain | Risk | Effort | Needs a decision before work starts |
|--------|---------------|------|--------|-------------------------------------|
| 1. Configuration only | None from fetch size or uvloop. From turning the receive timeout hint off on the database server: about 4% to 15% for rows with nodes and relationships and 17% to 24% for rows of plain values. | High for the hint: a connection that stops delivering data is no longer detected by the driver. | Small. | Yes: a change of the database settings in the deployment files. |
| 2. Return plain values and not database nodes and relationships | 61% to 69% with one row per attribute. 88% to 92% with one row per node. | Medium: the choice of the value per branch and time, deleted attributes, metadata and profiles must give the same result. | Medium, per query. One query has one case done. | No new dependency. Sequencing with the other read specifications. |
| 3. A change in the Neo4j driver | About 15% to 21% for rows with nodes and relationships and 49% to 53% for rows of plain values from the read without timer. A further amount, not measured, from hydration in Rust and from less work per message. | Low for Infrahub once released. The release date depends on Neo4j and is not known. | Small for a report with the measurements. Not known for Neo4j. | Who contacts Neo4j. Whether Infrahub may change private driver code in the meantime. |
| 4. A Rust replacement of the read path | Estimated upper limit: about 38% for rows with nodes and relationships, about 88% for rows of plain values, about 17% for one row per node. | High: the replacement must keep connection handling, routing, TLS, transactions and errors, or depend on private driver code. | Large. | Yes: a Rust build toolchain and new dependencies. |

### Option 1: configuration only

- Fetch size: no gain. See [Fetch size has no measurable effect](#fetch-size-has-no-measurable-effect).
- uvloop for the task worker: no gain for the read of rows. See [The cost remains under uvloop](#the-cost-remains-under-uvloop).
- `server.bolt.connection_keep_alive_for_requests=OFF` on the Neo4j server: saves the timer, 61 to 176 ms of 364 to 1,189 ms in the comparison run by run. It does not save `asyncio.wait_for` and `asyncio.timeout`, which still run with no timeout. It removes the protection described in [User Story 3 of the specification](spec.md#user-story-3---an-operator-relies-on-infrahub-to-detect-a-database-connection-that-stops-responding-priority-p1). It does not help customers who operate their own database with default settings.
- Result: this option does not meet the success criteria.

### Option 2: return plain values and not database nodes and relationships

- What changes: the read queries that return many rows return the values that Infrahub uses, as the second form of `NodeListGetAttributeQuery` does. The first candidates are the cases in which that query still returns the first form: a selection that includes `display_label` or `hfid`, callers of `NodeManager.query` without a policy, and reads with metadata.
- Why the gain is large: fewer bytes (5.2 MB against 18.0 MB), no Python hydration, fewer objects for the garbage collector, and one row per node, which also divides the number of socket reads and timers by the number of attributes per node.
- Expected gain for the baseline workflows, calculated from the measurements and not measured in Infrahub:
  - Export of 1,000 nodes with all attributes: the result reading step of the attribute read goes from about 860 to 1,190 ms to about 90 to 140 ms. This is a saving of about 770 to 1,050 ms. The lower figures come from the fastest runs and compare with the 2,177 ms CPU time of the baseline: 35%. The higher figures come from runs on the loaded machine and compare with the 2,459 ms measured for the workflow under the same load: 43%.
  - GraphQL list of 1,000 nodes with `display_label`: 3,000 rows with nodes and relationships cost about 235 to 325 ms to read. As one row per node they would cost about 25 to 40 ms. This is a saving of about 200 to 290 ms: 210 ms of the 932 ms CPU time of the baseline (22%) with the figures of the fastest runs, and 287 ms of the 1,148 ms measured under load (25%). The measured difference between the two GraphQL requests above, 495 ms, includes other work.
- Risk: the second form must return the same values as the first on branches with history, for deleted attributes, with profiles and with number pools. The existing policy excludes metadata. The measurements used one branch with no history.
- Other queries: [backend/infrahub/core/query/relationship.py](../../../backend/infrahub/core/query/relationship.py) holds queries that return database nodes and relationships, for example `return_labels = ["rl", "peer", "rels", "source_node"]` at line 995, where `rels` is a list of two relationships (line 969). A list of all read queries that return database nodes or relationships, with their row counts, was not made.
- No new dependency and no build toolchain.

### Option 3: a change in the Neo4j driver

- Three changes would reduce the cost, in this order of measured or expected effect:
  - Skip the timer and `asyncio.wait_for` when the requested bytes are already in memory. A read that does not wait cannot exceed the receive timeout, so the protection stays. The experiment in this research measured this change: 180 to 250 ms less for 22,080 reads.
  - Build `Node` and `Relationship` objects in the Rust extension. Python hydration cost 195 ms of 519 ms in the decoding measurement. How much of that a Rust implementation saves is not known, because the objects are still Python objects.
  - Do less work per message: one read per message in place of two, and no `inspect` call per message. Not measured separately.
- The driver and the extension belong to Neo4j. Whether Neo4j already tracks any of these changes is not known. No external service was contacted in this research.
- Infrahub pins exact versions (`neo4j==6.4.1`, `neo4j-rust-ext==6.4.1.0`), so a released change arrives with a version upgrade.
- Interim variant: Infrahub replaces `AsyncBoltSocketBase.recv_into` at start-up with a function like the experiment. This depends on private names of the driver and of asyncio (`StreamReader._buffer`), which can change in any release. It needs a decision.
- After option 2 the number of rows of the attribute read falls from one per attribute to one per node, so the gain of the read without timer for that query falls to about 16 to 23 ms per 1,000 nodes (2,000 reads at 8 to 11 microseconds). It stays relevant for queries that return one row per item, such as `node_get_list`, `node_list_get_info` and `node_list_get_relationship`: about 16 to 22 microseconds per row.

### Option 4: a Rust replacement of the read path

- Estimated upper limit of the gain: a replacement that still gives Infrahub the same Python values cannot cost less than creating those values. The decoding measurement gives that lower limit: 324 ms (plus hydration, up to 519 ms) for rows with nodes and relationships, 22 ms for rows of plain values, 76 ms for one row per node. Compared with the minimum CPU time of the complete read (about 860, 308 and 91 ms), the most that a replacement can save is about 325 ms (38%), 270 ms (88%) and 15 ms (17%). These limits are calculated, not measured with a prototype.
- After option 2, the attribute read is in the third case, where at most 17% is left to save.
- Two ways to build it:
  - Replace only the reading and decoding of messages on the connections of the Neo4j driver, with a PyO3 extension. This depends on private classes of the driver (`AsyncInbox`, `AsyncBoltSocket`) and must be checked again at every driver upgrade.
  - Use a separate Rust Bolt client for read queries. It must provide what Infrahub uses from the driver today: routing to cluster members with the `neo4j` protocol, a custom address resolver, TLS trust settings, read and write access modes, the connection pool with its size, lifetime and liveness settings, pool metrics, transactions (a read inside a transaction must run on the connection of that transaction), query metadata and timeouts, and the error classes that 21 files in `backend/infrahub` import from `neo4j` ([backend/infrahub/database/__init__.py](../../../backend/infrahub/database/__init__.py), lines 11 to 29 and 656 to 707).
- Rust Bolt code that could be reused:
  - `neo4j-rust-ext`, already a dependency. It covers PackStream only (verified, see above).
  - Other Rust crates for Bolt exist according to general knowledge: `neo4rs` (an asynchronous driver in the `neo4j-labs` organization), the `neo4j` crate (a driver that is not an official Neo4j product), and `bolt-proto` with `bolt-client`. None of this was verified in this research, because no external service was contacted. Their maintenance state, licences, supported Bolt versions (the measured connection used Bolt 6.0) and support for routing are not known.
- Needs a Rust build toolchain in the build of Infrahub and wheels for every platform that Infrahub supports. This is an open decision.

## Recommendation

1. Build option 2 first: extend the read of plain values to the cases that still return database nodes and relationships, starting with `node_list_get_attribute`. Expected gain: 88% to 92% less CPU time for the result reading step of the attribute read, which is an estimated 35% to 43% less CPU time for the export of 1,000 nodes and 22% to 25% less for the GraphQL list with `display_label`. It needs no new dependency.
2. In parallel, report the per-read timer to Neo4j with the measurements of this research (option 3). Expected gain once released: 8 to 11 microseconds per socket read, about 16 to 22 microseconds per row, for every query.
3. Do not change the database configuration (option 1). The only setting with an effect removes the detection of a connection that stops responding.
4. Do not start a Rust replacement of the read path now (option 4). After option 2 the calculated upper limit of its gain for the attribute read is 17%. Measure again after option 2 and decide then.

How the thresholds in the specification follow from this:

- SC-001 (at least 50% less time outside the database server for the attribute read of the export): option 2 is expected to give 85% or more. The threshold leaves room for the difference between the measurement graph and a real database.
- SC-002 (at least 30% less CPU time for the export): the estimate is 35% to 43%.
- SC-003 (at least 15% less CPU time for the GraphQL list): the estimate is 22% to 25%.
- Options 1 and 3 alone do not reach these thresholds. In the Infrahub export workflow, ignoring the read timeout saved 249 ms and the buffered read without timer saved 213 ms of 2,788 ms, which is 8% to 9% (default loop, 12 runs per mode).

## Measurements of this research

### Environment

- One cloud container with four CPUs and 15 GB of memory. Two other benchmarks ran on the same CPUs during most measurements. The load average was between 3.4 and 9.1.
- Python 3.13.18, `neo4j` 6.4.1, `neo4j-rust-ext` 6.4.1.0, `uvloop` 0.22.1, `uvicorn` 0.32.1.
- Neo4j `neo4j:2026.05.0-enterprise` in a container on the same machine, 1 GB heap, default Bolt settings, no TLS.

### Method

- Measurement graph: 1,000 `Node` nodes, each with 11 `Attribute` nodes, each attribute with one `AttributeValue` node and a relationship to one shared `Boolean` node. Labels, relationship types and property names follow the Infrahub graph. All data is on one branch.
- Three queries return the same 11,000 attribute values as rows with nodes and relationships (the `RETURN` clause of `node_list_get_attribute`), as plain values with one row per attribute, and as one row per node with a list of maps (the `RETURN` clause of the second form of `node_list_get_attribute`). They are in the appendix.
- Each read uses `session.run(query)` and `[item async for item in result]`, as Infrahub does.
- CPU time is `time.process_time()` around one read. Database server time is not part of it.
- Separate processes: each variant ran in its own process, three warm-up reads, ten measured reads, three rounds, 30 reads per variant.
- Run by run in one process: the three modes alternate inside one process, so that a change of the machine load affects all modes. 24 reads per mode.
- Isolated functions: the read function of the driver socket on a stream reader that already holds the bytes, and the decoding of captured messages. Minimum of nine and seven repetitions.
- Counts: wrappers around `AsyncBoltSocketBase.recv_into` and `loop.call_at` in a separate read, and cProfile call counts.
- Infrahub workflows: a copy of the first harness in `backend/tests/benchmark/`, with the event loop as a parameter, the three read modes, rows per query and separate profile categories for the timer, the stream reader and the parts of the driver. The copy was deleted after the measurement.

### Results in separate processes

CPU time per read of 11,000 attribute values, 30 reads per variant. `/tmp/claude-0/s/742227565860/scratchpad/drv/matrix.jsonl`.

| Rows contain | Variant | Median | Minimum |
|--------------|---------|-------:|--------:|
| Database nodes and relationships | asyncio, driver as installed | 1,220 ms | 860 ms |
| Database nodes and relationships | asyncio, read timeout ignored | 1,166 ms | 697 ms |
| Database nodes and relationships | asyncio, buffered read without timer (experiment) | 975 ms | 664 ms |
| Database nodes and relationships | uvloop, driver as installed | 1,241 ms | 841 ms |
| Database nodes and relationships | uvloop, read timeout ignored | 1,342 ms | 763 ms |
| Database nodes and relationships | uvloop, buffered read without timer (experiment) | 1,161 ms | 601 ms |
| Database nodes and relationships | asyncio, Rust extension not used | 3,447 ms | 2,499 ms |
| Database nodes and relationships | Synchronous driver, no event loop | 1,041 ms | 645 ms |
| Database nodes and relationships | Synchronous driver, Rust extension not used | 2,998 ms | 2,192 ms |
| Plain values | asyncio, driver as installed | 479 ms | 308 ms |
| Plain values | asyncio, buffered read without timer (experiment) | 224 ms | 168 ms |
| Plain values | uvloop, driver as installed | 409 ms | 318 ms |
| Plain values | Synchronous driver, no event loop | 265 ms | 183 ms |
| One row per node with a list of maps | asyncio, driver as installed | 141 ms | 91 ms |
| One row per node with a list of maps | asyncio, buffered read without timer (experiment) | 105 ms | 71 ms |
| One row per node with a list of maps | uvloop, driver as installed | 107 ms | 82 ms |
| One row per node with a list of maps | Synchronous driver, no event loop | 96 ms | 71 ms |

The medians of the three rounds of one variant differed by up to 30% (for example 1,178, 1,210 and 1,552 ms for the first line). The comparison run by run in [The cost remains under uvloop](#the-cost-remains-under-uvloop) is the more reliable source for the difference between read modes.

### Results in the Infrahub workflows

Harness copy, 1,000 `CoreGraphQLQuery` nodes.

- Driver as installed, default loop, ten runs (`/tmp/claude-0/s/742227565860/scratchpad/drv/harness_asyncio_none.json`):

| Workflow | Total time | CPU time | Neo4j server time | Rows | Rows and time of `node_list_get_attribute` |
|----------|-----------:|---------:|------------------:|-----:|--------------------------------------------|
| GraphQL list, `id`, `display_label`, two attribute values | 1,535 ms | 1,148 ms | 525 ms | 5,001 | 3,000 rows, 508 ms |
| GraphQL list, `id`, two attribute values | 894 ms | 653 ms | 253 ms | 3,001 | 1,000 rows, 196 ms |
| `NodeManager.query`, all attributes | 2,951 ms | 2,459 ms | 860 ms | 13,000 | 11,000 rows, 1,804 ms |

  These times are higher than the baseline of the first profile for the same workflows (1,149 ms and 2,466 ms), because other benchmarks used the machine.

- Three read modes alternated run by run, 12 runs per mode, CPU time per run:

HARNESS_AB_TABLE

### Limits of these measurements

- The limits of the first profile apply:
  - One run on a cloud container with four CPUs.
  - Neo4j in a container on the same machine.
  - Python 3.13 in the virtual environment, while the repository targets Python 3.14.
  - The first profile ran on the default asyncio loop.
  - No HTTP layer and no permission checks.
  - One branch with no history.
- Other benchmarks ran on the same four CPUs. Absolute times are indicative. Ratios and CPU time are more reliable than total time, and the medians of repeated rounds still differed by 15% to 30%.
- The measurement graph has the labels and relationship types of the Infrahub graph but its own property values. The size of a row in a customer database is not known.
- The Neo4j server time that the driver reports for a read (`t_first` plus `t_last`) changed with the load of the machine (from 319 to 851 ms for the same query). What it includes is not known.
- The buffered read without timer is an experiment that uses private names of the driver and of asyncio. It shows the size of the cost. It is not a proposed implementation.
- The gain of option 2 for the Infrahub workflows is calculated from the driver measurements. It was not measured by changing Infrahub queries.
- The gain of option 4 is a calculated upper limit. No Rust code was written.
- Memory use was not measured.
- No measurement used TLS, a Neo4j cluster or a database on another host.

## Open decisions

1. Which options to build and in which order. The recommendation is option 2, then option 3 through Neo4j, and no work on options 1 and 4 now.
2. Whether a new dependency or a Rust build toolchain is acceptable. Option 4 needs both. Options 2 and 3 need neither. Adding a dependency is an "ask first" item in [AGENTS.md](../../../AGENTS.md).
3. Whether Infrahub may replace private functions of the Neo4j driver at start-up until a change in the driver is released (the interim variant of option 3).
4. Who reports the findings to Neo4j, and through which channel.
5. Whether the deployment files may change Neo4j server settings for the receive timeout hint. The recommendation is not to change them.
6. The thresholds of SC-001 to SC-004 and SC-006 in the specification.
7. Whether the time reduction must also apply to Memgraph (FR-013 in the specification).
8. How this work is sequenced with the other specifications that change how rows become Infrahub nodes, because option 2 changes the rows that this code reads.
9. Whether to repeat the measurements on Python 3.14, with the API server on uvloop and with the HTTP layer before the work starts.
10. The ticket and the feature branch for this work. None exists.

## Facts that are not known

- The cost of the result reading step on Python 3.14.
- The share of the result reading step in a complete API request with the HTTP layer and permission checks.
- The cost of reads on branches with history, where one attribute has rows from several branches.
- Whether the task worker process runs on the default asyncio loop. This is inferred from code and was not observed.
- Whether the Helm chart sets Neo4j Bolt keep-alive settings.
- Whether Memgraph sends a receive timeout hint.
- Whether Neo4j already tracks a change for the per-read timer or for hydration in Rust.
- The state, licences and Bolt version support of Rust Bolt crates other than `neo4j-rust-ext`.
- Which customer actions call `NodeManager.query` for 1,000 or more nodes with all attributes.
- How many read queries besides `node_list_get_attribute` return database nodes and relationships for many rows.
- The memory use of a large read before and after any option.
- Why the saving of the buffered read is larger in a complete read than in the isolated function.

## Appendix: queries and the experimental change used in the measurements

The three queries share this `MATCH` part:

```cypher
MATCH (n:Node)-[r1:HAS_ATTRIBUTE]->(a:Attribute)-[r2:HAS_VALUE]->(av:AttributeValue)
MATCH (a)-[rel_isp:IS_PROTECTED]->(isp:Boolean)
```

Rows with database nodes and relationships:

```cypher
RETURN n, a, av, r1, r2, false AS is_from_profile, isp, rel_isp
```

Plain values with one row per attribute:

```cypher
RETURN n.uuid AS node_uuid, a.name AS name, labels(a) AS attr_labels, elementId(a) AS attr_id,
    a.uuid AS attr_uuid, elementId(av) AS attr_value_id, av.uuid AS attr_value_uuid, av.value AS value,
    properties(av) AS content, av.is_default AS is_default, false AS is_from_profile,
    isp.value AS is_protected, rel_isp.status = "deleted" AS deleted
```

One row per node with a list of maps:

```cypher
WITH n.uuid AS node_uuid, collect({
    name: a.name, attr_labels: labels(a), attr_id: elementId(a), attr_uuid: a.uuid,
    attr_value_id: elementId(av), attr_value_uuid: av.uuid,
    value: av.value, content: properties(av), is_default: av.is_default,
    is_from_profile: false,
    flag_properties: {is_protected: isp.value},
    deleted: rel_isp.status = "deleted"
}) AS attributes
RETURN node_uuid, attributes
```

"Read timeout ignored" replaces `AsyncBoltSocketBase.set_read_timeout` so that the read timeout stays `None`.

"Buffered read without timer" replaces `AsyncBoltSocketBase.recv_into` with this function. When the stream reader already holds bytes, it copies them and does not call `asyncio.wait_for`. When the buffer is empty, it calls the original function, so the receive timeout still applies to every read that waits.

```python
async def recv_into(self, buffer, nbytes):
    stream_buffer = self._reader._buffer
    if stream_buffer:
        size = min(len(stream_buffer), nbytes)
        buffer[:size] = memoryview(stream_buffer)[:size]
        del stream_buffer[:size]
        self._reader._maybe_resume_transport()
        return size
    return await original_recv_into(self, buffer, nbytes)
```

Files of this research, all in `/tmp/claude-0/s/742227565860/scratchpad/drv/`:

- `load.py`: creates the measurement graph.
- `hints.py`: prints the connection hints, the socket timeouts and whether the Rust extension is used.
- `bench.py` and `matrix.sh`: one variant per process. Results in `matrix.jsonl` and `gc.jsonl`.
- `bench_ab.py`: three read modes run by run in one process. Results in `ab.jsonl`.
- `read_micro.py`: the read function of the driver socket alone. Results in `read_micro.json`.
- `decode_bench.py`: decoding of captured messages. Results in `decode.jsonl`.
- `profile_read.py`: sampling profile and call counts of one read. Results in `prof_entities_asyncio.json` and `counts.json`.
- `harness_copy_test_tmp_profile_driver.py`: the harness copy that ran in `backend/tests/benchmark/`. Results in `harness_asyncio_none.json`, `harness_ab_asyncio.json`, `harness_ab_uvloop.json` and `harness_uvloop_none.json`.
