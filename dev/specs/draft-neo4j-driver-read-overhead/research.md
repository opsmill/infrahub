# Research: cost of reading rows with the Neo4j driver

**Feature**: draft-neo4j-driver-read-overhead

**Date**: 2026-12-12

**Ticket**: Not known. No Jira or JPD ticket exists for this work.

**Branch**: Not known. No feature branch has been named.

## Summary

- Problem: when a user views a list of 1,000 nodes or a script exports every node of a kind, the Infrahub process spends 32% to 53% of its sampled time on the result reading step, which is receiving rows from Neo4j and converting them into values. Three causes were measured. Their effects overlap and cannot be added.
  - The attribute read returns one row for every attribute of every node, and each row holds four database nodes and three database relationships with all their properties. The same attribute values returned as plain values, one row per node, need 88% to 92% less CPU time to read.
  - The driver performs two socket reads for every row and wraps each read in `asyncio.wait_for` with a timer, also when the bytes are already in memory. Removing this for reads that do not wait reduced the CPU time of a read by 15% to 21% for rows with nodes and relationships and by about half for rows of plain values, on the default event loop and on uvloop.
  - The Python garbage collector takes about a quarter of the CPU time of a read that builds node and relationship objects.
- What is needed: the reads that return many rows must return plain values and not complete database nodes and relationships. One read query already does this in one case. The per-read timer needs a change in the Neo4j driver, which Neo4j maintains.
- Not decided yet:
  - Which options to build, and in which order.
  - Whether a new dependency or a Rust build toolchain is acceptable. The recommended option needs neither.
  - Whether Infrahub may change private code of the driver while a change in the driver is not released.
  - The thresholds of the success criteria in [spec.md](spec.md#success-criteria-mandatory).

## Sources and how to read the citations

- Repository files are cited as a file path and a symbol, in the form `path/to/file.py::Symbol`, with a relative link to the file. The citations were checked against commit `6368701`.
- The Neo4j driver is `neo4j==6.4.1` with `neo4j-rust-ext==6.4.1.0` ([`pyproject.toml::project.dependencies`](../../../pyproject.toml)). Paths that start with `neo4j/`, `uvicorn/`, or `prefect/` are relative to the installed packages, `.venv/lib/python3.13/site-packages/` after `uv sync --all-groups`. They are not links because the virtual environment is not part of the repository.
- Paths that start with `asyncio/` are relative to the standard library of Python 3.13.18.
- The baseline is the first profile: results in [../draft-read-path-baseline/profile.json](../draft-read-path-baseline/profile.json), harness and method in [../draft-read-path-baseline/README.md](../draft-read-path-baseline/README.md).
- The result files and the scripts of this research are in [measurements/](measurements/README.md). Every figure of a measurement in this document comes from a file in that directory or from the baseline.
- Each finding is marked as verified by code, verified by measurement, or not verified. Three outputs were not saved; they are listed under [Observations with no saved result](#observations-with-no-saved-result) and count as not verified.

## Baseline from the first profile

The first profile read 1,000 `CoreGraphQLQuery` nodes. The figures are averages per run, from [profile.json](../draft-read-path-baseline/profile.json).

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

The limits of the first profile are in [the baseline README](../draft-read-path-baseline/README.md#limits-of-the-baseline-run) and are repeated under [Limits of these measurements](#limits-of-these-measurements).

## Findings from the code and from measurements

### The driver sets one timer for every socket read

Verified by code and by measurement.

The call chain for one read is:

1. `AsyncResult.__aiter__` calls `self._connection.fetch_message()` when its record buffer is empty (`neo4j/_async/work/result.py::AsyncResult.__aiter__`).
2. `AsyncBolt.fetch_message` calls `self.inbox.pop(...)` once per message (`neo4j/_async/io/_bolt/_base.py::AsyncBolt.fetch_message`).
3. `AsyncInbox._buffer_one_chunk` calls `receive_into_buffer` twice for a message that fits in one chunk: once for the 2-byte chunk header, and once for the chunk body together with the next 2-byte header (`neo4j/_async/io/_bolt/_common.py::AsyncInbox._buffer_one_chunk`).
4. `receive_into_buffer` calls `sock.recv_into` until it has the requested bytes (`neo4j/_async/io/_bolt/_common.py::receive_into_buffer`).
5. `AsyncBoltSocketBase.recv_into` calls `self._wait_for_read(self._reader.read, nbytes)` (`neo4j/_async_compat/network/_bolt_socket.py::AsyncBoltSocketBase.recv_into`).
6. `AsyncBoltSocketBase._wait_for_io` ends with `await wait_for(io_fut, timeout)` (`neo4j/_async_compat/network/_bolt_socket.py::AsyncBoltSocketBase._wait_for_io`). On Python 3.12 and later, `wait_for` is `asyncio.wait_for` (`neo4j/_async_compat/shims/_wait_for.py::wait_for`).
7. `asyncio.wait_for` runs `async with timeouts.timeout(timeout)` (`asyncio/tasks.py::wait_for`).
8. `Timeout.reschedule` calls `loop.call_at(when, self._on_timeout)` when the timeout is not `None` (`asyncio/timeouts.py::Timeout.reschedule`). `loop.call_at` creates a `TimerHandle` and adds it to the list of scheduled timers of the event loop (`asyncio/base_events.py::BaseEventLoop.call_at`). When the read returns, the timer is cancelled.

The driver does this for every read, also when the bytes are already in the buffer of the asyncio stream reader. In the measured reads of 11,000 rows, between 90 and 846 of about 22,080 reads found the buffer empty ([matrix.jsonl](measurements/matrix.jsonl), `counters_one_run`). More than 96% of the reads returned bytes that were already in memory, and each of them still created and cancelled a timer.

When the timeout is `None`, `asyncio.wait_for` and `asyncio.timeout` still run, but `Timeout.reschedule` creates no timer.

### The database server announces the timeout and no Infrahub setting controls it

Verified by code. The value of the timeout is verified by measurement.

- The timeout comes from the Neo4j server. When a connection opens, the server can send the hint `connection.recv_timeout_seconds`, and the driver then calls `self.socket.set_read_timeout(recv_timeout)` (`neo4j/_async/io/_bolt/_bolt6.py::AsyncBolt6x0.hello`). The same code exists for the other protocol versions in `_bolt4.py` and `_bolt5.py`. The only other code that sets the read timeout is the handshake, which restores the earlier value afterwards (`neo4j/_async/io/_bolt/_bolt_socket.py::AsyncBoltSocket._handshake_read`).
- With the measured server (`neo4j:2026.05.0-enterprise`, default Bolt settings), the read timeout on the driver socket was 120 seconds in every run with the driver as installed ([matrix.jsonl](measurements/matrix.jsonl), `read_timeout_on_socket`).
- The driver has no public option that ignores the hint. `recv_timeout` appears only in the code that applies the hint, and the socket class is fixed in `AsyncBolt.ping` and `AsyncBolt.open` (`neo4j/_async/io/_bolt/_base.py::AsyncBolt.ping`, `neo4j/_async/io/_bolt/_base.py::AsyncBolt.open`).
- The compose files of this repository set no `server.bolt.connection_keep_alive` setting ([`docker-compose.yml::services.database.environment`](../../../docker-compose.yml); [`development/docker-compose-database-neo4j.yml::services.database.environment`](../../../development/docker-compose-database-neo4j.yml)), so a deployment from these files uses the Neo4j defaults. The Helm chart is in another repository and was not checked.
- What the timeout protects: when no data arrives within the timeout, `_wait_for_io` raises `TimeoutError`, `AsyncInbox._buffer_one_chunk` passes it to the error handler of the connection, and the read ends with an error (`neo4j/_async/io/_bolt/_common.py::AsyncInbox._buffer_one_chunk`). Without the timeout, nothing in this code ends a read on a connection that no longer delivers data.
- The driver sets two other timeouts that do not create one timer per read:
  - The write timeout is 30 seconds by default (`neo4j/_async/config.py::AsyncPoolConfig.connection_write_timeout`; applied in `neo4j/_async/io/_bolt/_base.py::AsyncBolt.open`). It creates one timer each time the driver sends data. A read of 11,000 rows with the read timeout ignored created 11 timers ([matrix.jsonl](measurements/matrix.jsonl), `call_at`).
  - A read deadline is set only while a connection opens (`neo4j/_async/io/_bolt/_base.py::AsyncBolt.open`) and while the pool tests an idle connection, which happens only when `liveness_check_timeout` is set (`neo4j/_async/io/_pool.py::AsyncBoltPool._acquire`).
- Infrahub settings and per-query timeouts do not change the read timeout:
  - `InfrahubDatabase.run_query` passes `timeout_seconds` as `Query(timeout=...)` ([`backend/infrahub/database/__init__.py::InfrahubDatabase.run_query`](../../../backend/infrahub/database/__init__.py)). The driver sends this value to the server as `tx_timeout` (`neo4j/_async/io/_bolt/_bolt6.py::AsyncBolt6x0.run`). The driver sets no timer for it.
  - `get_db` passes `max_connection_pool_size` and, when set, `max_connection_lifetime` and `liveness_check_timeout` to the driver ([`backend/infrahub/database/__init__.py::get_db`](../../../backend/infrahub/database/__init__.py); [`backend/infrahub/config.py::DatabaseSettings`](../../../backend/infrahub/config.py)). None of them affects reads of rows.
- Whether Memgraph sends the hint is not known.

### One row costs two socket reads and two timers

Verified by measurement. Counts for one read of 11,000 rows with the driver default `fetch_size` of 1,000, from the ten processes of the variant "asyncio, driver as installed" in [matrix.jsonl](measurements/matrix.jsonl):

- Messages received: 11,012, which is 11,000 rows and 12 summary messages.
- Calls of `AsyncBoltSocketBase.recv_into`: 22,070 to 22,087.
- Reads that found the stream buffer empty and waited for the socket: 90 to 373.
- Calls of `loop.call_at` on the default event loop: 22,081 to 22,098.
- Calls of `loop.call_at` when the read timeout is ignored: 11.
- Bytes received: 18,067,099.

From these counts:

- One query of N rows with a `fetch_size` of 1,000 produces about `2 × (N + 1 + ceil(N / 1000))` reads and the same number of read timers. A row larger than 65,535 bytes needs more than one chunk and adds reads.
- For the baseline workflows this gives about 10,000 read timers for one GraphQL list request (5,001 rows) and about 26,000 for one `NodeManager.query` call (13,000 rows). These two figures are calculated from the row counts, not counted.
- For 22,000 calls of the read function, a count of Python calls shows 22,000 calls each of `asyncio.wait_for`, `asyncio/timeouts.py:timeout`, `Timeout.__aenter__`, `Timeout.__aexit__`, `Timeout.reschedule`, `loop.call_at`, and `loop._timer_handle_cancelled` ([read_micro_asyncio.json](measurements/read_micro_asyncio.json)).

### Infrahub code adds no timer per row or per read

Verified by code.

- A search for `asyncio.wait_for`, `asyncio.timeout`, and `wait_for(` in `backend/infrahub` finds matches in the heartbeat, telemetry, message bus, and Git code only. It finds none in `backend/infrahub/database/` or `backend/infrahub/core/query/`.
- `InfrahubDatabase._run_and_fetch_once` reads all rows with `[item async for item in response]` and adds no timeout ([`backend/infrahub/database/__init__.py::InfrahubDatabase._run_and_fetch_once`](../../../backend/infrahub/database/__init__.py)).
- `InfrahubDatabase.execute_query_with_metadata` adds work once per query, not per row: one metric update, one tracing span, and one timing ([`backend/infrahub/database/__init__.py::InfrahubDatabase.execute_query_with_metadata`](../../../backend/infrahub/database/__init__.py)).

### The cost remains under uvloop

Verified by measurement for the read of a result and for the export workflow. Not verified for a complete API request.

- Which loop each process uses:
  - The API server process uses uvloop. `worker_class` is `infrahub.serve.worker.InfrahubUvicorn` ([`backend/infrahub/serve/gunicorn_config.py::worker_class`](../../../backend/infrahub/serve/gunicorn_config.py)), a `UvicornWorker` ([`backend/infrahub/serve/worker.py::InfrahubUvicorn`](../../../backend/infrahub/serve/worker.py)). `UvicornWorker.CONFIG_KWARGS` sets `"loop": "auto"` (`uvicorn/workers.py::UvicornWorker.CONFIG_KWARGS`), and `auto` selects uvloop when it can be imported (`uvicorn/loops/auto.py::auto_loop_setup`). The dependency `uvicorn[standard]` installs uvloop ([`pyproject.toml::project.dependencies`](../../../pyproject.toml)). With these settings a new event loop was a `uvloop.Loop` ([environment_check.json](measurements/environment_check.json)). This was checked with the Uvicorn configuration only, not in a running API server.
  - The task worker process is started with `prefect worker start` ([`docker-compose.yml::services.task-worker.command`](../../../docker-compose.yml)). Nothing in `backend/infrahub` imports uvloop, and the health check server of the Prefect worker sets `loop="asyncio"` with the comment "prevent uvloop from setting global policy" (`prefect/workers/server.py::build_healthcheck_server`). From this, the task worker runs on the default asyncio loop. This was not observed in a running task worker.
- What uvloop replaces: uvloop provides the event loop and `loop.call_at`. `asyncio.wait_for`, `asyncio.timeout`, and `asyncio.StreamReader` stay the Python code of the standard library. Under uvloop, 22,000 calls of the read function still show 22,000 calls each of `asyncio.wait_for`, `asyncio/timeouts.py:timeout`, `Timeout.__aenter__`, `Timeout.__aexit__`, `Timeout.reschedule`, and `StreamReader.read` ([read_micro_uvloop.json](measurements/read_micro_uvloop.json)).
- CPU time for one read of 11,000 rows, three modes alternated run by run in one process, 24 runs per mode ([ab.jsonl](measurements/ab.jsonl)):

  | Rows contain | Event loop | Driver as installed | Read timeout ignored | Buffered read without timer (experiment) | Saving, timeout ignored | Saving, experiment |
  |--------------|------------|--------------------:|---------------------:|-----------------------------------------:|------------------------:|-------------------:|
  | Database nodes and relationships | asyncio | 1,189 ms | 1,068 ms | 1,010 ms | 176 ms | 254 ms |
  | Database nodes and relationships | uvloop | 1,056 ms | 985 ms | 835 ms | 161 ms | 201 ms |
  | Plain values | asyncio | 374 ms | 288 ms | 191 ms | 90 ms | 182 ms |
  | Plain values | uvloop | 364 ms | 303 ms | 183 ms | 61 ms | 179 ms |

  The first three figure columns are medians. The two saving columns are the median of the differences between runs that followed each other, so they do not equal the difference of the medians. "Buffered read without timer" is defined in the [appendix](#appendix-queries-and-the-experimental-change-used-in-the-measurements).

- The same comparison in the Infrahub export workflow, `NodeManager.query` for 1,000 nodes, 12 runs per mode ([harness_ab_asyncio.json](measurements/harness_ab_asyncio.json), [harness_ab_uvloop.json](measurements/harness_ab_uvloop.json)):

  | Event loop | Driver as installed | Read timeout ignored | Buffered read without timer (experiment) | Saving, timeout ignored | Saving, experiment |
  |------------|--------------------:|---------------------:|-----------------------------------------:|------------------------:|-------------------:|
  | asyncio | 2,788 ms | 2,389 ms | 2,696 ms | 249 ms | 213 ms |
  | uvloop | 2,073 ms | 1,956 ms | 1,829 ms | 139 ms | 232 ms |

  The experiment saved 8% of the CPU time of the workflow on asyncio and 11% on uvloop. The run on uvloop is the more reliable of the two: its minimum and median differ by 3%, against 31% for the run on asyncio.

- For the two GraphQL list workflows the same comparison gave no usable medians, because the runs of one mode differed more than the modes (for the list with `display_label` on asyncio the medians were 913, 1,065, and 1,284 ms). The minimum CPU time was lower without the timer in both files: 587, 560, and 530 ms on asyncio and 599, 537, and 510 ms on uvloop, for the driver as installed, the read timeout ignored, and the experiment.
- The read function of the driver socket alone, with no database and no decoding, costs per read (minimum of nine repetitions of 22,000 reads, [read_micro_asyncio.json](measurements/read_micro_asyncio.json), [read_micro_uvloop.json](measurements/read_micro_uvloop.json)):

  | Mode | asyncio | uvloop |
  |------|--------:|-------:|
  | Driver as installed, read timeout 120 seconds | 4.4 µs | 4.3 µs |
  | Read timeout ignored | 2.7 µs | 2.7 µs |
  | Buffered read without timer (experiment) | 0.9 µs | 0.9 µs |
  | `asyncio.StreamReader.read` alone | 0.5 µs | 0.5 µs |

- Result: uvloop does not remove the cost. In the complete read the experiment saved about 180 to 250 ms for 22,080 reads on asyncio and about 180 to 200 ms on uvloop, which is 8 to 11 microseconds per read. In the isolated function the difference is 3.5 microseconds per read. The isolated measurement ran on an idle machine and the complete reads on a loaded machine. A second possible reason is that each timer creates objects that the garbage collector tracks, as [Share of each part in the CPU time of one large read](#share-of-each-part-in-the-cpu-time-of-one-large-read) describes. Neither reason is verified.

### Which parts of row decoding run in Rust and which stay in Python

Verified by code and by measurement.

- The Rust extension is active in this environment. `neo4j._codec.packstream.v1._rust_unpack` is a built-in function, and `Unpacker.unpack` is the variant that calls it (`neo4j/_codec/packstream/v1/__init__.py::_rust_unpack`, `neo4j/_codec/packstream/v1/__init__.py::Unpacker.unpack`; [environment_check.json](measurements/environment_check.json)). The lock file holds wheels of the extension for Python 3.12, 3.13, and 3.14 ([uv.lock](../../../uv.lock), package `neo4j-rust-ext`).
- The extension exports three functions: `codec.packstream.v1.pack`, `codec.packstream.v1.unpack`, and `vector.swap_endian`. Its software bill of materials lists PyO3 0.29.3 ([environment_check.json](measurements/environment_check.json)). It exports no function for the network or for the Bolt message layer.
- Without the extension the same read needs 2.8 times the CPU time: 3,447 ms against 1,220 ms, medians of 30 runs ([matrix_summary.txt](measurements/matrix_summary.txt)).
- What runs in Rust: decoding the bytes of one message into Python integers, strings, lists, and maps. PackStream is the binary format of the Bolt protocol. The driver calls `unpack` once per message field (`neo4j/_async/io/_bolt/_common.py::AsyncInbox.pop`). For rows of plain values and for rows with a list of maps, one decoding of all messages makes no call into the hydration functions of the driver ([decode_messages.json](measurements/decode_messages.json)).
- What stays in Python:
  - Building graph objects, which the driver calls hydration. For each `Node` and `Relationship` structure the Rust code calls the Python function `HydrationScopeBolt._hydrate_structure` (`neo4j/_codec/hydration/bolt/_common.py::HydrationScopeBolt._hydrate_structure`), which calls `hydrate_node` or `hydrate_relationship` (`neo4j/_codec/hydration/bolt/v1/hydration_handler.py::_GraphHydrator`). These create `Node` and `Relationship` objects (`neo4j/graph/__init__.py::Entity.__init__`, `neo4j/graph/__init__.py::Node.__init__`, `neo4j/graph/__init__.py::Relationship.__init__`). `hydrate_relationship` also calls `hydrate_node` for the start node and the end node.
  - For 11,000 rows that each hold four nodes and three relationships, one decoding makes 77,000 calls of `_hydrate_structure`, 110,000 calls of `hydrate_node`, 33,000 calls of `hydrate_relationship` and 112,005 calls of the constructors in `neo4j/graph/__init__.py` ([decode_messages.json](measurements/decode_messages.json)).
  - The header of every message (`Unpacker.unpack_structure_header`, called in `AsyncInbox.pop`).
  - Buffer handling and message framing: `receive_into_buffer`, `UnpackableBuffer.pop_u16`, and `AsyncInbox._buffer_one_chunk`.
  - `Record` construction: `Record._new` creates one tuple subclass instance per row (`neo4j/_data.py::Record._new`).
  - Dispatch of every message: `ConnectionErrorHandler.__getattr__` builds two closures and calls `inspect.iscoroutinefunction` each time `fetch_message` is looked up (`neo4j/_async/io/_common.py::ConnectionErrorHandler.__getattr__`); `AsyncUtil.callback` calls `inspect.isawaitable` for every callback (`neo4j/_async_compat/util.py::AsyncUtil.callback`); and `log.debug` runs once per row (`neo4j/_async/io/_bolt/_bolt6.py::AsyncBolt6x0._process_message`).

### Share of each part in the CPU time of one large read

Verified by measurement, except where stated.

- A sampling profile of the read of 11,000 rows with nodes and relationships on the default loop (pyinstrument, 0.5 ms interval, ten reads, [sampling_profile_entities_asyncio.json](measurements/sampling_profile_entities_asyncio.json)) gives these shares:
  - `asyncio.wait_for`, `asyncio.timeout`, `loop.call_at`, and `TimerHandle`: 24.5%.
  - Driver hydration into `Node` and `Relationship`: 16.3%.
  - PackStream decoding: 12.1%.
  - Driver message framing and dispatch: 12.1%.
  - Driver socket functions: 7.5%.
  - Driver result and session code: 7.7%.
  - `asyncio.StreamReader`: 2.3%.
  - `Record` construction: 0.7%.
  - Built-in functions, other event loop code, and other code: 16.7%.
- Decoding messages with the same structure again, with no socket and no event loop (CPU time, minimum of nine repetitions, idle machine, [decode_messages.json](measurements/decode_messages.json)):

  | Rows contain | Rows | Bytes per row | Rust decoding, structures not converted | Rust decoding and Python hydration | Python decoding and hydration, extension not used | `Record` construction |
  |--------------|-----:|--------------:|----------------------------------------:|-----------------------------------:|--------------------------------------------------:|----------------------:|
  | Database nodes and relationships | 11,000 | 1,590 | 205 ms | 239 ms | 1,438 ms | 8 ms |
  | Plain values | 11,000 | 366 | 18 ms | 17 ms | 156 ms | 6 ms |
  | One row per node with a list of maps | 1,000 | 5,211 | 35 ms | 38 ms | 328 ms | 0.3 ms |

  All three shapes hold the same 11,000 attribute values. The messages were built in the measurement process and not captured from the server. Their size is close to the size counted on the connection to Neo4j: 1,638, 365, and 5,205 bytes per row ([matrix.jsonl](measurements/matrix.jsonl), bytes received minus four bytes of framing per message).
- A row that holds database nodes and relationships is 4.5 times as large as a row of plain values (1,638 against 365 bytes), because every node and relationship arrives with all its properties, and the node `n` and the `Boolean` node arrive again with every row.
- Hydration: the two measurements do not agree. The decoding measurement gives 34 ms more for Python hydration than for decoding that keeps the structures (239 ms against 205 ms). This is a lower estimate, because the second variant still creates and keeps 77,000 `Structure` objects. The sampling profile gives hydration 16.3% of the read, more than decoding (12.1%). A profiler adds time to every Python call. Which figure is closer is not known.
- Decoding, hydration, and `Record` construction together are 29.1% of the sampled time of the complete read. The other 70.9% is the socket read with its timers, the dispatch of messages, the result and session code, and time that the profile does not attribute.
- The Python garbage collector: with the cyclic garbage collector turned off (`gc.disable()`), the read of rows with nodes and relationships took 912 ms against 1,199 ms (medians of 20 runs), which is 24% less. For rows of plain values the difference was 4% (413 ms against 429 ms) ([gc_summary.txt](measurements/gc_summary.txt)). The effect of the garbage collector of Python 3.14 on this read is not known.
- A sampling profile of the Infrahub workflows with a harness copy that separates these parts (1,000 nodes, ten runs, [harness_asyncio_none.json](measurements/harness_asyncio_none.json), [harness_uvloop_none.json](measurements/harness_uvloop_none.json)) gives:

  | Part | GraphQL list with `display_label`, asyncio | GraphQL list with `display_label`, uvloop | `NodeManager.query`, asyncio | `NodeManager.query`, uvloop |
  |------|-------------------------------------------:|------------------------------------------:|-----------------------------:|----------------------------:|
  | Driver: socket read and message dispatch | 9.2% | 9.3% | 12.6% | 11.2% |
  | Driver: hydration into `Node` and `Relationship` | 5.3% | 5.1% | 8.6% | 8.7% |
  | Driver: PackStream decoding | 4.0% | 4.0% | 5.7% | 6.0% |
  | Driver: other | 5.6% | 5.7% | 7.7% | 7.7% |
  | asyncio timer for each socket read | 10.2% | 6.9% | 12.1% | 17.8% |
  | asyncio stream reader | 1.1% | 1.1% | 1.2% | 1.3% |
  | Sum, the result reading step | 35.4% | 32.1% | 47.9% | 52.7% |

  The profiles on uvloop hold no entry for `loop.call_at` and `TimerHandle`. The row of the timer then holds `asyncio.wait_for` and `asyncio.timeout` only.

### What Infrahub controls without changing the driver

#### Fetch size has no measurable effect

Verified by measurement.

Infrahub does not set `fetch_size`. `InfrahubDatabase._open_session` passes only `database` and `default_access_mode` ([`backend/infrahub/database/__init__.py::InfrahubDatabase._open_session`](../../../backend/infrahub/database/__init__.py)), so the driver default of 1,000 applies (`neo4j/_conf.py::WorkspaceConfig.fetch_size`). For the read of 11,000 rows with nodes and relationships, the median CPU time of 30 runs was ([matrix_summary.txt](measurements/matrix_summary.txt)):

- `fetch_size` 100: 1,325 ms.
- `fetch_size` 1,000: 1,220 ms.
- `fetch_size` 10,000: 1,222 ms.
- `fetch_size` -1, all rows in one request: 1,378 ms.

The differences between 1,000, 10,000 and -1 are within the variation between the rounds of one variant.

#### The content of the rows has the largest effect

Verified by code and by measurement.

- What the four list queries return:
  - `NodeGetListQuery` (`node_get_list`) returns plain values: `n.uuid`, `rb.branch`, and the identifier of `rb` ([`backend/infrahub/core/query/node.py::NodeGetListQuery.query_init`](../../../backend/infrahub/core/query/node.py)).
  - `NodeListGetInfoQuery` (`node_list_get_info`) returns plain values ([`backend/infrahub/core/query/node.py::NodeListGetInfoQuery.query_init`](../../../backend/infrahub/core/query/node.py)).
  - `NodeListGetRelationshipsQuery` (`node_list_get_relationship`) returns plain values ([`backend/infrahub/core/query/node.py::NodeListGetRelationshipsQuery.query_init`](../../../backend/infrahub/core/query/node.py)).
  - `NodeListGetAttributeQuery` (`node_list_get_attribute`) returns `n`, `a`, `av`, `r1`, `r2`, `is_from_profile`, `isp`, and `rel_isp` ([`backend/infrahub/core/query/node.py::NodeListGetAttributeQuery.query_init`](../../../backend/infrahub/core/query/node.py)). These are four database nodes, three database relationships, and one boolean for every attribute of every node.
- `NodeListGetAttributeQuery` has a second form. With `group_values=True` it returns one row per node: `node_uuid` and a list of maps with the plain values of each attribute ([`backend/infrahub/core/query/node.py::NodeListGetAttributeQuery.query_init`](../../../backend/infrahub/core/query/node.py)).
- When the second form is used: `NodeManager.get_many` uses it only when a `GroupedAttributeReadPolicy` is passed and applies ([`backend/infrahub/core/manager.py::NodeManager.get_many`](../../../backend/infrahub/core/manager.py)). The policy applies when all of these hold ([`backend/infrahub/core/grouped_attribute_read.py::GroupedAttributeReadPolicy`](../../../backend/infrahub/core/grouped_attribute_read.py)):
  - The database is Neo4j.
  - The read requests no metadata.
  - Every selected field other than `id` and `__typename` is an attribute of the schema.
  - The selection inside every attribute is not empty and holds only `id`, `__typename`, `value`, `is_default`, `is_from_profile`, and `is_protected`.
- Where the second form is not used:
  - A GraphQL query that selects `display_label` or `hfid`. The list view of the web interface selects both ([`frontend/app/src/entities/nodes/object/api/get-objects-from-api.ts::getObjectsQuery`](../../../frontend/app/src/entities/nodes/object/api/get-objects-from-api.ts); [`frontend/app/src/shared/api/graphql/fragments.ts::nodeCoreFragment`](../../../frontend/app/src/shared/api/graphql/fragments.ts)). For `display_label` this is also measured in the next table. For `hfid` it follows from the code of the policy only.
  - A call of `NodeManager.query` without a policy. `grouped_attribute_read_policy` is passed in the GraphQL list resolver ([`backend/infrahub/graphql/resolvers/resolver.py::default_paginated_list_resolver`](../../../backend/infrahub/graphql/resolvers/resolver.py)), in the many-peer relationship resolver and in the peer loader.
  - A read that requests metadata.
- Measured effect in Infrahub (harness copy, 1,000 nodes, ten runs, [harness_asyncio_none.json](measurements/harness_asyncio_none.json), [harness_uvloop_none.json](measurements/harness_uvloop_none.json)):

  | GraphQL list of 1,000 nodes | Event loop | Rows of `node_list_get_attribute` | Time of `node_list_get_attribute` | CPU time per request | Total time per request |
  |-----------------------------|------------|----------------------------------:|----------------------------------:|---------------------:|-----------------------:|
  | `id`, `display_label`, `name { value }`, `query { value }` | asyncio | 3,000 | 508 ms | 1,148 ms | 1,535 ms |
  | `id`, `name { value }`, `query { value }` | asyncio | 1,000 | 196 ms | 653 ms | 894 ms |
  | `id`, `display_label`, `name { value }`, `query { value }` | uvloop | 3,000 | 398 ms | 951 ms | 1,161 ms |
  | `id`, `name { value }`, `query { value }` | uvloop | 1,000 | 104 ms | 492 ms | 608 ms |

  The request without `display_label` also does not compute display labels, so the difference of 459 to 495 ms CPU time is not only the result reading step. In the profile of that request the share of driver hydration was 0.0%.

- Measured effect on the result reading step alone (driver only, 11,000 attribute values, CPU time, median of 30 runs and minimum, [matrix_summary.txt](measurements/matrix_summary.txt)):

  | Rows contain | Rows | asyncio, median | asyncio, minimum | uvloop, median | uvloop, minimum |
  |--------------|-----:|----------------:|-----------------:|---------------:|----------------:|
  | Database nodes and relationships | 11,000 | 1,220 ms | 860 ms | 1,241 ms | 841 ms |
  | Plain values, one row per attribute | 11,000 | 479 ms | 308 ms | 409 ms | 318 ms |
  | One row per node with a list of maps | 1,000 | 141 ms | 91 ms | 107 ms | 82 ms |

  One row per node with a list of maps needs 88% to 92% less CPU time than rows with nodes and relationships. Plain values with one row per attribute need 61% to 67% less in this table and 69% less in the comparison run by run (374 ms against 1,189 ms).

- What a change of the row content must keep: the Python code that reads the rows of the first form uses the relationships `r1`, `r2`, and `rel_isp` to choose between rows of several branches and to skip deleted attributes ([`backend/infrahub/core/query/__init__.py::Query.get_results_group_by`](../../../backend/infrahub/core/query/__init__.py); [`backend/infrahub/core/query/node.py::NodeListGetAttributeQuery.get_attributes_group_by_node`](../../../backend/infrahub/core/query/node.py)). The Cypher of both forms already selects one relationship per attribute with `ORDER BY ... LIMIT 1`. Whether the choice in Python is still needed for the first form was not checked.

#### How Infrahub consumes the result has no cheaper alternative in the driver

Verified by code.

`[item async for item in response]` asks the driver for one record at a time. The other ways the driver offers to read a whole result (`AsyncResult.to_eager_result` and `AsyncResult._buffer`) use the same iteration and call `fetch_message` once per message (`neo4j/_async/work/result.py::AsyncResult.__aiter__`, `neo4j/_async/work/result.py::AsyncResult._buffer`, `neo4j/_async/work/result.py::AsyncResult.to_eager_result`). No function was found in that module that reads several messages in one call.

#### Session and timeout settings do not change the cost per row

Verified by code, except the last point.

- Infrahub passes no setting that affects how rows are read, as described under [The database server announces the timeout and no Infrahub setting controls it](#the-database-server-announces-the-timeout-and-no-infrahub-setting-controls-it).
- Running the processes that use the default loop on uvloop would not remove the cost, as described under [The cost remains under uvloop](#the-cost-remains-under-uvloop).
- When the server sends no hint, the driver sets no read timeout and creates no timer. Ignoring the read timeout saved 61 to 176 ms for 22,080 reads ([ab.jsonl](measurements/ab.jsonl)). The detection of a connection that no longer delivers data is then also gone. Which Neo4j server setting stops the hint is not verified ([Observations with no saved result](#observations-with-no-saved-result)).

## Options compared

"Gain" is the expected reduction of the CPU time of the result reading step for one read of 11,000 attribute values, unless stated. The gains of options 1 to 3 come from the measurements above. The gain of option 4 is a calculated upper limit, because no prototype was built.

| Option | Expected gain | Risk | Effort | Needs a decision before work starts |
|--------|---------------|------|--------|-------------------------------------|
| 1. Configuration only | None from fetch size or uvloop. If the database server sends no receive timeout hint: about 4% to 15% for rows with nodes and relationships and 17% to 24% for rows of plain values. | High for the hint: the driver no longer ends a read on a connection that stops delivering data. | Small. | Yes: a change of the database settings in the deployment files. |
| 2. Return plain values and not database nodes and relationships | 61% to 69% with one row per attribute. 88% to 92% with one row per node. | Medium: the choice of the value per branch and time, deleted attributes, metadata, and profiles must give the same result. | Medium, per query. One query has one case done. | No new dependency. Sequencing with the other read specifications. |
| 3. A change in the Neo4j driver | 15% to 21% for rows with nodes and relationships and 49% to 53% for rows of plain values from the read without timer. A further amount, not measured, from less work per message and from hydration in Rust. | Low for Infrahub once released. The release date depends on Neo4j and is not known. | Small for a report with the measurements. Not known for Neo4j. | Who contacts Neo4j. Whether Infrahub may change private driver code in the meantime. |
| 4. A Rust replacement of the read path | Upper limit: about 71% for rows with nodes and relationships, about 93% for rows of plain values, about 59% for one row per node. | High: the replacement must keep connection handling, routing, TLS, transactions, and errors, or depend on private driver code. | Large. | Yes: a Rust build toolchain and new dependencies. |

### Option 1: configuration only

- Fetch size: no gain ([Fetch size has no measurable effect](#fetch-size-has-no-measurable-effect)).
- uvloop for the task worker: no gain for the read of rows ([The cost remains under uvloop](#the-cost-remains-under-uvloop)).
- A database server that sends no receive timeout hint: saves the timer, 61 to 176 ms of 364 to 1,189 ms in the comparison run by run. It does not save `asyncio.wait_for` and `asyncio.timeout`, which still run with no timeout. It removes the protection described in [User Story 3 of the specification](spec.md#user-story-3---an-operator-relies-on-infrahub-to-detect-a-database-connection-that-stops-responding-priority-p1). It does not help customers who operate their own database with default settings.
- Result: this option does not meet the success criteria.

### Option 2: return plain values and not database nodes and relationships

- What changes: the read queries that return many rows return the values that Infrahub uses, as the second form of `NodeListGetAttributeQuery` does. The first candidates are the cases in which that query still returns the first form: a selection that includes `display_label` or `hfid`, callers of `NodeManager.query` without a policy, and reads with metadata.
- Why the gain is large: fewer bytes (5,205 against 18,023 bytes for one node with 11 attributes), no Python hydration, fewer objects for the garbage collector, and one row per node, which also divides the number of socket reads and timers by the number of attributes per node.
- Expected gain for the baseline workflows, calculated from the measurements and not measured in Infrahub:
  - Export of 1,000 nodes with all attributes: the result reading step of the attribute read decreases from about 860 to 1,220 ms to about 90 to 140 ms. This is a saving of about 770 to 1,080 ms. The lower figures come from the fastest runs and compare with the 2,177 ms CPU time of the baseline: 35%. The higher figures are medians on the loaded machine and compare with the 2,459 ms measured for the workflow under the same load: 44%.
  - GraphQL list of 1,000 nodes with `display_label`: 3,000 rows with nodes and relationships cost about 235 to 335 ms to read (78 to 111 microseconds per row). As one row per node with three attributes they would cost about 25 to 40 ms (8 to 13 microseconds per attribute value). This is a saving of about 210 to 295 ms: 210 ms of the 932 ms CPU time of the baseline (22%) with the figures of the fastest runs, and 295 ms of the 1,148 ms measured under load (26%).
- Risk: the second form must return the same values as the first on branches with history, for deleted attributes, with profiles, and with number pools. The existing policy excludes metadata. The measurements used one branch with no history.
- Other queries: [`backend/infrahub/core/query/relationship.py::RelationshipGetPeerQuery.query_init`](../../../backend/infrahub/core/query/relationship.py) holds queries that return database nodes and relationships, for example `return_labels = ["rl", "peer", "rels", "source_node"]`, where `rels` is a list of two relationships. A list of all read queries that return database nodes or relationships, with their row counts, was not made.
- No new dependency and no build toolchain.

### Option 3: a change in the Neo4j driver

- Three changes would reduce the cost:
  - Skip the timer and `asyncio.wait_for` when the requested bytes are already in memory. A read that does not wait cannot exceed the receive timeout, so the protection stays. The experiment in this research measured this change: 180 to 250 ms less for 22,080 reads.
  - Do less work per message: one read per message in place of two, and no `inspect` call and no new closures per message. Not measured separately. Together with the result and session code, message framing and dispatch is 19.8% of the sampled time of the read.
  - Build `Node` and `Relationship` objects in the Rust extension. The saving is between 34 ms of 239 ms in the decoding measurement and 16.3% of the read in the sampling profile, and less than that if the Rust code needs time to create the same Python objects.
- Neo4j maintains the driver and the extension. Whether Neo4j already plans any of these changes is not known. No external service was contacted in this research.
- Infrahub pins exact versions (`neo4j==6.4.1`, `neo4j-rust-ext==6.4.1.0`), so a released change arrives with a version upgrade.
- Interim variant: Infrahub replaces `AsyncBoltSocketBase.recv_into` at start-up with a function like the experiment. This depends on private names of the driver and of asyncio (`StreamReader._buffer`), which can change in any release. It needs a decision.
- After option 2 the number of rows of the attribute read decreases from one per attribute to one per node, so the gain of the read without timer for that query decreases to about 16 to 22 ms per 1,000 nodes (2,000 reads at 8 to 11 microseconds). It stays relevant for queries that return one row per item, such as `node_get_list`, `node_list_get_info`, and `node_list_get_relationship`: about 16 to 22 microseconds per row.

### Option 4: a Rust replacement of the read path

- Upper limit of the gain: a replacement that still gives Infrahub the same Python values cannot cost less than creating those values. Two calculations give this limit.
  - From the sampling profile of the read of rows with nodes and relationships: decoding, hydration, and `Record` construction are 29.1% of the read, so at most 70.9% can be removed.
  - From the decoding measurement and the minimum CPU time of the complete read: 247 of 860 ms must stay for rows with nodes and relationships (71% can be removed), 23 of 308 ms for rows of plain values (93%), and 38 of 91 ms for one row per node (59%). The two figures of each pair come from different machine loads, so these percentages are estimates.
  - The cost of the garbage collector depends on the objects that the read creates, so a replacement that creates the same objects does not remove it. With it, the real limit is lower. How much lower is not known.
- After option 2, the attribute read returns one row per node. Its result reading step then costs about 90 to 140 ms for 1,000 nodes with 11 attributes, of which about 38 ms must stay. A replacement can save at most about 50 to 100 ms of the 2,177 ms CPU time of the export, which is 2% to 5%.
- Two ways to build it:
  - Replace only the reading and decoding of messages on the connections of the Neo4j driver, with a PyO3 extension. This depends on private classes of the driver (`AsyncInbox`, `AsyncBoltSocket`) and must be checked again at every driver upgrade.
  - Use a separate Rust Bolt client for read queries. It must provide what Infrahub uses from the driver today: routing to cluster members with the `neo4j` protocol, a custom address resolver, TLS trust settings, read and write access modes, the connection pool with its size, lifetime, and liveness settings, transactions (a read inside a transaction must run on the connection of that transaction), query metadata and timeouts, and the error classes that Infrahub imports from `neo4j` ([`backend/infrahub/database/__init__.py::get_db`](../../../backend/infrahub/database/__init__.py), and the `neo4j` imports at the top of the same module).
- Rust Bolt code that could be reused:
  - `neo4j-rust-ext`, already a dependency. It covers PackStream only, which is verified in this document.
  - Other Rust crates for Bolt: not verified. From general knowledge, `neo4rs`, a crate named `neo4j`, and `bolt-proto` with `bolt-client` exist. No external service was contacted, so their maintenance state, licenses, supported Bolt versions, and support for routing are not known.
- Needs a Rust build toolchain in the build of Infrahub and wheels for every platform that Infrahub supports. This is an open decision.

## Recommendation

1. Build option 2 first: extend the read of plain values to the cases that still return database nodes and relationships, starting with `node_list_get_attribute`. Expected gain: 88% to 92% less CPU time for the result reading step of the attribute read, which is an estimated 35% to 44% less CPU time for the export of 1,000 nodes and 22% to 26% less for the GraphQL list with `display_label`. It needs no new dependency.
2. In parallel, report the per-read timer and the work per message to Neo4j with the measurements of this research (option 3). Expected gain once released: 8 to 11 microseconds per socket read, about 16 to 22 microseconds per row, for every query.
3. Do not change the database configuration (option 1). The only setting with an effect removes the detection of a connection that stops responding.
4. Do not start a Rust replacement of the read path now (option 4). After option 2 the calculated upper limit of its gain for the export is 2% to 5% of the CPU time. Measure again after option 2 and decide then.

How the thresholds in the specification follow from this:

- SC-001 (at least 50% less time outside the database server for the attribute read of the export): option 2 is expected to give 85% or more. The threshold is lower than the estimate, because the rows of a real database differ from the rows of the measurement graph.
- SC-002 (at least 30% less CPU time for the export): the estimate is 35% to 44%.
- SC-003 (at least 15% less CPU time for the GraphQL list): the estimate is 22% to 26%.
- Options 1 and 3 alone do not meet these thresholds. In the Infrahub export workflow, the buffered read without timer saved 8% to 11% of the CPU time.

## Measurements of this research

### Environment

- One cloud container with four CPUs. Other benchmarks ran on the same CPUs during the measurements that needed a Neo4j server. The two measurements that need no database (`read_micro_*.json` and `decode_messages.json`) ran later on the idle machine.
- Python 3.13.18, `neo4j` 6.4.1, `neo4j-rust-ext` 6.4.1.0, `uvloop` 0.22.1, `uvicorn` 0.32.1 ([environment_check.json](measurements/environment_check.json)).
- Neo4j `neo4j:2026.05.0-enterprise` in a container on the same machine, default Bolt settings, no TLS. The command is in [measurements/README.md](measurements/README.md#how-the-neo4j-server-was-started-for-the-scripts-that-need-one).

### Method

- Measurement graph: 1,000 `Node` nodes, each with 11 `Attribute` nodes, each attribute with one `AttributeValue` node and a relationship to one shared `Boolean` node. Labels, relationship types, and property names follow the Infrahub graph. All data is on one branch.
- Three queries return the same 11,000 attribute values as rows with nodes and relationships (the `RETURN` clause of `node_list_get_attribute`), as plain values with one row per attribute, and as one row per node with a list of maps (the `RETURN` clause of the second form of `node_list_get_attribute`). They are in the appendix.
- Each read uses `session.run(query)` and `[item async for item in result]`, as Infrahub does.
- CPU time is `time.process_time()` around one read. Database server time is not part of it.
- Separate processes: each variant ran in its own process, three warm-up reads, ten measured reads, three rounds, 30 reads per variant.
- Run by run in one process: the three modes alternate inside one process, so that a change of the machine load affects all modes. 24 reads per mode.
- Isolated functions: the read function of the driver socket on a stream reader that already holds the bytes, and the decoding of messages built in the process. Minimum of nine repetitions.
- Counts: wrappers around `AsyncBoltSocketBase.recv_into` and `loop.call_at` in one more read after the measured reads, and cProfile call counts in the two isolated measurements.
- Infrahub workflows: a copy of the baseline harness that ran in `backend/tests/benchmark/`, with the event loop as a parameter, the three read modes, rows per query, and separate profile categories for the timer, the stream reader, and the parts of the driver. The copy was deleted from that directory after the measurement.
- The source of every script, and the command for each, is in [measurements/README.md](measurements/README.md).

### Results in separate processes

CPU time per read of 11,000 attribute values, 30 reads per variant ([matrix_summary.txt](measurements/matrix_summary.txt), from [matrix.jsonl](measurements/matrix.jsonl)).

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

The medians of the three rounds of one variant differed by up to 43% (for example 1,178, 1,210, and 1,552 ms for the first line). The comparison run by run in [The cost remains under uvloop](#the-cost-remains-under-uvloop) is the more reliable source for the difference between read modes.

### Results in the Infrahub workflows

Harness copy, 1,000 `CoreGraphQLQuery` nodes, driver as installed, ten runs ([harness_asyncio_none.json](measurements/harness_asyncio_none.json), [harness_uvloop_none.json](measurements/harness_uvloop_none.json)).

| Workflow | Event loop | Total time | CPU time | Neo4j server time | Rows | Rows and time of `node_list_get_attribute` |
|----------|------------|-----------:|---------:|------------------:|-----:|--------------------------------------------|
| GraphQL list, `id`, `display_label`, two attribute values | asyncio | 1,535 ms | 1,148 ms | 525 ms | 5,001 | 3,000 rows, 508 ms |
| GraphQL list, `id`, two attribute values | asyncio | 894 ms | 653 ms | 253 ms | 3,001 | 1,000 rows, 196 ms |
| `NodeManager.query`, all attributes | asyncio | 2,951 ms | 2,459 ms | 860 ms | 13,000 | 11,000 rows, 1,804 ms |
| GraphQL list, `id`, `display_label`, two attribute values | uvloop | 1,161 ms | 951 ms | 254 ms | 5,001 | 3,000 rows, 398 ms |
| GraphQL list, `id`, two attribute values | uvloop | 608 ms | 492 ms | 124 ms | 3,001 | 1,000 rows, 104 ms |
| `NodeManager.query`, all attributes | uvloop | 2,324 ms | 2,088 ms | 399 ms | 13,000 | 11,000 rows, 1,397 ms |

The two event loops cannot be compared with this table, because the runs happened at different times with a different load on the machine. The run on asyncio took longer than the baseline for the same workflows (1,149 ms and 2,466 ms on asyncio).

The comparison of the three read modes in these workflows is in [The cost remains under uvloop](#the-cost-remains-under-uvloop).

### Limits of these measurements

- The limits of the first profile apply ([baseline README](../draft-read-path-baseline/README.md#limits-of-the-baseline-run)):
  - One run on a cloud container with four CPUs.
  - Neo4j in a container on the same machine.
  - Python 3.13 in the virtual environment, while the repository targets Python 3.14.
  - The first profile ran on the default asyncio loop.
  - No HTTP layer and no permission checks.
  - One branch with no history.
- Other benchmarks ran on the same four CPUs during the measurements that needed a Neo4j server. Absolute times are indicative. Ratios and CPU time are more reliable than total time, and the medians of repeated rounds still differed by up to 43%.
- The two isolated measurements ran on the idle machine. A figure of those measurements and a figure of a complete read come from different machine loads, and a difference between them is an estimate.
- The measurement graph has the labels and relationship types of the Infrahub graph but its own property values. The size of a row in a customer database is not known.
- The messages of the decoding measurement were built in the process. Their size differs from the size on the connection by 3% or less.
- The Neo4j server time that the driver reports for a read (`t_first` plus `t_last`) was between 284 and 1,420 ms for the same query in the processes of [matrix.jsonl](measurements/matrix.jsonl) and [gc.jsonl](measurements/gc.jsonl). What it includes is not known.
- The buffered read without timer is an experiment that uses private names of the driver and of asyncio. It shows the size of the cost. It is not a proposed implementation.
- The gain of option 2 for the Infrahub workflows is calculated from the driver measurements. It was not measured by changing Infrahub queries.
- The gain of option 4 is a calculated upper limit. No Rust code was written.
- Memory use was not measured.
- No measurement used TLS, a Neo4j cluster, or a database on another host.
- The measurements that need a Neo4j server were not repeated after the scripts were stored in [measurements/README.md](measurements/README.md).

### Observations with no saved result

These outputs were printed in a terminal during the research and were not saved to a file. They could not be produced again, because no Neo4j server was available afterwards. They are not verified, and no conclusion of this document depends on them alone.

- The connection hints of the measured server. The hint `connection.recv_timeout_seconds` had the value 120, the server settings were `server.bolt.connection_keep_alive: 1m`, `server.bolt.connection_keep_alive_probes: 2` and `server.bolt.connection_keep_alive_for_requests: ALL`, and the connection used Bolt protocol version 6.0. What is saved is the read timeout of 120 seconds on the driver socket.
- A second server, started with `server.bolt.connection_keep_alive_for_requests=OFF`, sent no hint, and the read timeout of the driver socket was `None`.
- cProfile call counts of a complete read against the server. The call counts in this document come from the two isolated measurements.

## Open decisions

1. Which options to build and in which order. The recommendation is option 2, then option 3 through Neo4j, and no work on options 1 and 4 now.
2. Whether a new dependency or a Rust build toolchain is acceptable. Option 4 needs both. Options 2 and 3 need neither. Adding a dependency is an "ask first" item in [AGENTS.md](../../../AGENTS.md).
3. Whether Infrahub may replace private functions of the Neo4j driver at start-up until a change in the driver is released (the interim variant of option 3).
4. Who reports the findings to Neo4j, and through which channel.
5. Whether the deployment files may change Neo4j server settings for the receive timeout hint. The recommendation is not to change them.
6. The thresholds of SC-001 to SC-004 and SC-006 in the specification.
7. Whether the time reduction must also apply to Memgraph (FR-013 in the specification).
8. How this work is sequenced with the other draft specifications that use the same baseline ([node construction cost](../draft-node-construction-cost/spec.md), [GraphQL field resolution cost](../draft-graphql-field-resolution-cost/spec.md)), because option 2 changes the rows that the code of those specifications reads.
9. Whether to repeat the measurements on Python 3.14, on an idle machine, and through the HTTP layer before the work starts.
10. The ticket and the feature branch for this work. None exists.

## Facts that are not known

- The cost of the result reading step on Python 3.14.
- The share of the result reading step in a complete API request with the HTTP layer and permission checks.
- The cost of reads on branches with history, where one attribute has rows from several branches.
- Whether the task worker process runs on the default asyncio loop. This is inferred from code and was not observed.
- Whether the Helm chart sets Neo4j Bolt keep-alive settings.
- Which Neo4j server setting stops the receive timeout hint. One observation exists and was not saved.
- Whether Memgraph sends a receive timeout hint.
- Whether Neo4j already plans a change for the per-read timer, for the work per message, or for hydration in Rust.
- The state, licenses, and Bolt version support of Rust Bolt crates other than `neo4j-rust-ext`.
- Which customer actions call `NodeManager.query` for 1,000 or more nodes with all attributes.
- How many read queries besides `node_list_get_attribute` return database nodes and relationships for many rows.
- The memory use of a large read before and after any option.
- How much of the read is Python hydration. Two measurements disagree.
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
