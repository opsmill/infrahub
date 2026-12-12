# Measurements of the cost of reading rows with the Neo4j driver

These files are the evidence for [research.md](../research.md). They measure how much CPU time the Infrahub process needs to read the rows of one large query result with `neo4j==6.4.1` and `neo4j-rust-ext==6.4.1.0`, and how that time changes with the content of the rows, the event loop, and the read timeout of the driver. The measurements that need a Neo4j server cannot be repeated without one. Two measurements need no database and can be repeated at any time: the read function alone and the decoding of messages.

The scripts are stored in this file as code blocks and not as `.py` files. They import private modules of the driver and read private attributes of asyncio, so they do not pass the linters that CI runs on every `.py` file of the repository. To run a script, copy its code block into a file with the name in the heading, in the root of the repository. The commands in this file run from the root of the repository.

## Result files and the script that produced each of them

| Result file | Script | Needs a Neo4j server | Content |
|-------------|--------|----------------------|---------|
| [matrix.jsonl](matrix.jsonl) | `bench.py`, started by `matrix.sh` | Yes | One line per process: the CPU time of each measured read, the variant, and the counts of socket reads, timers, messages, and bytes of one read. 20 variants, three rounds. |
| [matrix_summary.txt](matrix_summary.txt) | `agg.py` | No | Median and minimum CPU time of each variant of `matrix.jsonl`. |
| [gc.jsonl](gc.jsonl) | `bench.py` | Yes | The same read with the Python garbage collector on and off. Six variants, two rounds. |
| [gc_summary.txt](gc_summary.txt) | `agg.py` | No | Median and minimum CPU time of each variant of `gc.jsonl`. |
| [ab.jsonl](ab.jsonl) | `bench_ab.py` | Yes | Three read modes alternated run by run in one process, for three row contents and two event loops. |
| [read_micro_asyncio.json](read_micro_asyncio.json), [read_micro_uvloop.json](read_micro_uvloop.json) | `read_micro.py` | No | Microseconds per call of the read function of the driver socket, and the count of Python calls for 22,000 reads. |
| [decode_messages.json](decode_messages.json) | `decode_messages.py` | No | CPU time to decode the messages of 11,000 attribute values in three row contents, and the count of Python calls that the Rust decoder makes into the driver. |
| [environment_check.json](environment_check.json) | `environment_check.py` | No | Package versions, the decoder that the driver uses, the functions that the Rust extension exports, and the event loop class that the Uvicorn worker settings select. |
| [sampling_profile_entities_asyncio.json](sampling_profile_entities_asyncio.json) | `profile_read.py` | Yes | Shares of sampled time for the read of rows with database nodes and relationships on the default event loop. |
| [harness_asyncio_none.json](harness_asyncio_none.json), [harness_uvloop_none.json](harness_uvloop_none.json) | `test_tmp_profile_driver.py` | Yes | Time, CPU time, rows for each query, and shares of sampled time for three Infrahub read workflows, on the default event loop and on uvloop. |
| [harness_ab_asyncio.json](harness_ab_asyncio.json), [harness_ab_uvloop.json](harness_ab_uvloop.json) | `test_tmp_profile_driver.py` | Yes | Three read modes alternated run by run for the same three Infrahub read workflows. |

No result file was left out because of its size. The largest is `matrix.jsonl` with 37,785 bytes.

Three outputs of this research were printed in a terminal and not saved, and they cannot be produced again without a Neo4j server. [research.md](../research.md#observations-with-no-saved-result) lists them and marks them as not verified.

## Names used in the scripts and in the result files

- `entities`: rows that hold database nodes and relationships. `scalars`: rows of plain values, one row per attribute. `grouped`: one row per node with a list of maps.
- `keep` or `read_timeout: keep`: the driver as installed. `none` or `READ_TIMEOUT=none`: the read timeout is ignored.
- `fast` or `FASTPATH=on`: the buffered read without timer, an experiment that copies bytes from the stream buffer without `asyncio.wait_for` when the buffer already holds bytes.
- `rust: off`: the Rust extension is hidden from the driver, so the driver decodes in Python.
- `mode: sync`: the synchronous driver, which uses blocking sockets and no event loop.

## How the Neo4j server was started for the scripts that need one

The scripts connect to `bolt://127.0.0.1:17687` with the user `neo4j` and the password `admin`. The server ran in a container on the measurement machine with the default Bolt settings:

```bash
docker run -d --name drvspec-neo4j -p 127.0.0.1:17687:7687 \
  -e NEO4J_AUTH=neo4j/admin -e NEO4J_ACCEPT_LICENSE_AGREEMENT=yes \
  -e NEO4J_dbms_security_auth__minimum__password__length=4 \
  -e NEO4J_server_memory_heap_initial__size=1g -e NEO4J_server_memory_heap_max__size=1g \
  -e NEO4J_server_memory_pagecache_size=512m neo4j:2026.05.0-enterprise
```

The Infrahub harness starts its own Neo4j container through the test fixtures of the repository.

## `load.py`: create the measurement graph

Creates 1,000 `Node` nodes, each with 11 `Attribute` nodes, each attribute with one `AttributeValue` node and a relationship to one shared `Boolean` node. It deletes every node of the database first. Run it once before the scripts that need a Neo4j server: `.venv/bin/python load.py 1000`.

```python
"""Load a graph with the shape of the Infrahub attribute read: Node -> Attribute -> AttributeValue / Boolean."""

import asyncio
import sys

from neo4j import AsyncGraphDatabase

URI = "bolt://127.0.0.1:17687"
NBR_NODES = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
NBR_ATTRS = 11


async def main() -> None:
    driver = AsyncGraphDatabase.driver(URI, auth=("neo4j", "admin"))
    async with driver.session() as session:
        await (await session.run("MATCH (n) DETACH DELETE n")).consume()
        await (await session.run("CREATE INDEX node_uuid IF NOT EXISTS FOR (n:Node) ON (n.uuid)")).consume()
        await (
            await session.run(
                """
                MERGE (isp:Boolean {value: false})
                WITH isp
                UNWIND range(1, $nbr_nodes) AS i
                CREATE (n:Node:CoreGraphQLQuery:CoreNode {
                    uuid: randomUUID(), kind: "CoreGraphQLQuery", namespace: "Core",
                    branch_support: "aware", created_at: "2026-12-12T00:00:00.000000Z",
                    created_by: "__system__", updated_at: "2026-12-12T00:00:00.000000Z", updated_by: "__system__"
                })
                WITH isp, n, i
                UNWIND range(1, $nbr_attrs) AS j
                CREATE (n)-[:HAS_ATTRIBUTE {
                    branch: "main", branch_level: 1, status: "active",
                    from: "2026-12-12T00:00:00.000000Z", from_user_id: "__system__"
                }]->(a:Attribute {
                    uuid: randomUUID(), name: "attribute_" + toString(j), branch_support: "aware",
                    created_at: "2026-12-12T00:00:00.000000Z", created_by: "__system__",
                    updated_at: "2026-12-12T00:00:00.000000Z", updated_by: "__system__"
                })
                CREATE (a)-[:HAS_VALUE {
                    branch: "main", branch_level: 1, status: "active",
                    from: "2026-12-12T00:00:00.000000Z", from_user_id: "__system__"
                }]->(:AttributeValue {
                    uuid: randomUUID(), value: "value of attribute " + toString(j) + " on node " + toString(i),
                    is_default: false
                })
                CREATE (a)-[:IS_PROTECTED {
                    branch: "main", branch_level: 1, status: "active",
                    from: "2026-12-12T00:00:00.000000Z", from_user_id: "__system__"
                }]->(isp)
                """,
                nbr_nodes=NBR_NODES,
                nbr_attrs=NBR_ATTRS,
            )
        ).consume()
        result = await session.run("MATCH (n:Node) RETURN count(n) AS nodes")
        print(await result.single())
    await driver.close()


asyncio.run(main())
```

## `bench.py`: CPU time of one read, one variant per process

Reads the result of one query with `session.run` and `[item async for item in result]`, three warm-up reads and then `RUNS` measured reads, and prints one JSON line. Environment variables select the variant, as the docstring lists. After the measured reads it counts the socket reads, the timers, and the messages of one more read. Run one variant with `LOOP=uvloop SHAPE=scalars .venv/bin/python bench.py >> matrix.jsonl`. `gc.jsonl` was produced with `GC=off` and `GC=on` for the variants in the file, ten runs and two rounds. The `GC` switch was added while `matrix.sh` was running. It changes nothing unless `GC=off` is set.

```python
"""Measure the client CPU cost of reading one large result with the Neo4j Python driver.

Each variant runs in its own process. Settings come from environment variables:
    LOOP=asyncio|uvloop       event loop
    READ_TIMEOUT=keep|none    keep or ignore the server hint connection.recv_timeout_seconds
    RUST=on|off               use or hide the neo4j-rust-ext PackStream functions
    FASTPATH=off|on           experiment: copy from the stream buffer without a timer when bytes are already there
    SHAPE=entities|scalars|grouped
    MODE=async|sync           AsyncGraphDatabase or GraphDatabase (blocking sockets, no event loop)
    RUNS, WARMUP              number of measured and warm-up runs
"""

import asyncio
import json
import os
import resource
import sys
import time

LOOP = os.getenv("LOOP", "asyncio")
READ_TIMEOUT = os.getenv("READ_TIMEOUT", "keep")
RUST = os.getenv("RUST", "on")
FASTPATH = os.getenv("FASTPATH", "off")
SHAPE = os.getenv("SHAPE", "entities")
MODE = os.getenv("MODE", "async")
RUNS = int(os.getenv("RUNS", "15"))
WARMUP = int(os.getenv("WARMUP", "3"))
FETCH_SIZE = int(os.getenv("FETCH_SIZE", "1000"))
GC = os.getenv("GC", "on")
if GC == "off":
    import gc

    gc.disable()
URI = "bolt://127.0.0.1:17687"

if RUST == "off":
    sys.modules["neo4j._rust"] = None  # type: ignore[assignment]

import neo4j  # noqa: E402
from neo4j import AsyncGraphDatabase, GraphDatabase  # noqa: E402
from neo4j._async_compat.network import _bolt_socket as async_socket_module  # noqa: E402
from neo4j._codec.packstream.v1 import _rust_unpack  # noqa: E402

AsyncSocketBase = async_socket_module.AsyncBoltSocketBase

MATCH = """
MATCH (n:Node)-[r1:HAS_ATTRIBUTE]->(a:Attribute)-[r2:HAS_VALUE]->(av:AttributeValue)
MATCH (a)-[rel_isp:IS_PROTECTED]->(isp:Boolean)
"""

QUERIES = {
    "entities": MATCH + "RETURN n, a, av, r1, r2, false AS is_from_profile, isp, rel_isp",
    "scalars": MATCH
    + """
RETURN n.uuid AS node_uuid, a.name AS name, labels(a) AS attr_labels, elementId(a) AS attr_id,
    a.uuid AS attr_uuid, elementId(av) AS attr_value_id, av.uuid AS attr_value_uuid, av.value AS value,
    properties(av) AS content, av.is_default AS is_default, false AS is_from_profile,
    isp.value AS is_protected, rel_isp.status = "deleted" AS deleted
""",
    "grouped": MATCH
    + """
WITH n.uuid AS node_uuid, collect({
    name: a.name, attr_labels: labels(a), attr_id: elementId(a), attr_uuid: a.uuid,
    attr_value_id: elementId(av), attr_value_uuid: av.uuid,
    value: av.value, content: properties(av), is_default: av.is_default,
    is_from_profile: false,
    flag_properties: {is_protected: isp.value},
    deleted: rel_isp.status = "deleted"
}) AS attributes
RETURN node_uuid, attributes
""",
}
QUERY = QUERIES[SHAPE]

COUNTERS = {"recv_into": 0, "recv_into_waited": 0, "bytes": 0, "call_at": 0, "fetch_message": 0}
COUNTING = False

if READ_TIMEOUT == "none":

    def _ignore_read_timeout(self, timeout):  # noqa: ANN001, ANN202, ARG001
        self._read_timeout = None

    AsyncSocketBase.set_read_timeout = _ignore_read_timeout

if FASTPATH == "on":
    _slow_recv_into = AsyncSocketBase.recv_into

    async def _fast_recv_into(self, buffer, nbytes):  # noqa: ANN001, ANN202
        stream_buffer = self._reader._buffer
        if stream_buffer:
            size = min(len(stream_buffer), nbytes)
            buffer[:size] = memoryview(stream_buffer)[:size]
            del stream_buffer[:size]
            self._reader._maybe_resume_transport()
            return size
        return await _slow_recv_into(self, buffer, nbytes)

    AsyncSocketBase.recv_into = _fast_recv_into


def install_counters(loop: asyncio.AbstractEventLoop | None) -> None:
    original_recv_into = AsyncSocketBase.recv_into

    async def counting_recv_into(self, buffer, nbytes):  # noqa: ANN001, ANN202
        if COUNTING:
            COUNTERS["recv_into"] += 1
            if not self._reader._buffer:
                COUNTERS["recv_into_waited"] += 1
        size = await original_recv_into(self, buffer, nbytes)
        if COUNTING:
            COUNTERS["bytes"] += size
        return size

    AsyncSocketBase.recv_into = counting_recv_into

    if loop is not None and LOOP == "asyncio":
        original_call_at = loop.call_at

        def counting_call_at(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
            if COUNTING:
                COUNTERS["call_at"] += 1
            return original_call_at(*args, **kwargs)

        loop.call_at = counting_call_at  # type: ignore[method-assign]

    from neo4j._async.io._bolt._base import AsyncBolt  # noqa: PLC0415

    original_fetch_message = AsyncBolt.fetch_message

    async def counting_fetch_message(self):  # noqa: ANN001, ANN202
        if COUNTING:
            COUNTERS["fetch_message"] += 1
        return await original_fetch_message(self)

    AsyncBolt.fetch_message = counting_fetch_message


def summary(samples: list[dict[str, float]], rows: int, extra: dict) -> dict:
    cpu = sorted(s["cpu_ms"] for s in samples)
    wall = sorted(s["wall_ms"] for s in samples)
    return {
        "samples_cpu_ms": [round(v, 1) for v in cpu],
        "variant": {
            "mode": MODE,
            "loop": LOOP if MODE == "async" else "none",
            "read_timeout": READ_TIMEOUT,
            "rust": "on" if _rust_unpack else "off",
            "fastpath": FASTPATH,
            "shape": SHAPE,
            "fetch_size": FETCH_SIZE,
            "gc": GC,
        },
        "rows": rows,
        "runs": len(samples),
        "cpu_ms_median": round(cpu[len(cpu) // 2], 1),
        "cpu_ms_min": round(cpu[0], 1),
        "cpu_ms_mean": round(sum(cpu) / len(cpu), 1),
        "wall_ms_median": round(wall[len(wall) // 2], 1),
        "server_ms_mean": round(sum(s["server_ms"] for s in samples) / len(samples), 1),
        **extra,
    }


async def run_async() -> dict:
    loop = asyncio.get_running_loop()
    driver = AsyncGraphDatabase.driver(URI, auth=("neo4j", "admin"))
    samples: list[dict[str, float]] = []
    rows = 0
    extra: dict = {"loop_class": type(loop).__module__ + "." + type(loop).__name__}
    async with driver.session(fetch_size=FETCH_SIZE) as session:

        async def one() -> tuple[int, float]:
            result = await session.run(QUERY)
            records = [item async for item in result]
            metadata = result._metadata or {}
            return len(records), float(metadata.get("t_first") or 0) + float(metadata.get("t_last") or 0)

        probe = await session.run("RETURN 1 AS x")
        extra["read_timeout_on_socket"] = session._connection.socket.get_read_timeout()
        await probe.consume()
        for _ in range(WARMUP):
            await one()
        for _ in range(RUNS):
            usage_start = resource.getrusage(resource.RUSAGE_SELF)
            wall_start = time.perf_counter()
            cpu_start = time.process_time()
            rows, server_ms = await one()
            cpu = time.process_time() - cpu_start
            wall = time.perf_counter() - wall_start
            usage_end = resource.getrusage(resource.RUSAGE_SELF)
            samples.append(
                {
                    "cpu_ms": cpu * 1000,
                    "wall_ms": wall * 1000,
                    "server_ms": server_ms,
                    "user_ms": (usage_end.ru_utime - usage_start.ru_utime) * 1000,
                    "sys_ms": (usage_end.ru_stime - usage_start.ru_stime) * 1000,
                }
            )
        extra["user_ms_mean"] = round(sum(s["user_ms"] for s in samples) / len(samples), 1)
        extra["sys_ms_mean"] = round(sum(s["sys_ms"] for s in samples) / len(samples), 1)

        global COUNTING  # noqa: PLW0603
        install_counters(loop)
        COUNTING = True
        await one()
        COUNTING = False
        extra["counters_one_run"] = dict(COUNTERS)
    await driver.close()
    return summary(samples, rows, extra)


def run_sync() -> dict:
    driver = GraphDatabase.driver(URI, auth=("neo4j", "admin"))
    samples: list[dict[str, float]] = []
    rows = 0
    with driver.session(fetch_size=FETCH_SIZE) as session:

        def one() -> tuple[int, float]:
            result = session.run(QUERY)
            records = list(result)
            metadata = result._metadata or {}
            return len(records), float(metadata.get("t_first") or 0) + float(metadata.get("t_last") or 0)

        for _ in range(WARMUP):
            one()
        for _ in range(RUNS):
            wall_start = time.perf_counter()
            cpu_start = time.process_time()
            rows, server_ms = one()
            cpu = time.process_time() - cpu_start
            wall = time.perf_counter() - wall_start
            samples.append({"cpu_ms": cpu * 1000, "wall_ms": wall * 1000, "server_ms": server_ms})
    driver.close()
    return summary(samples, rows, {})


def main() -> None:
    if MODE == "sync":
        output = run_sync()
    elif LOOP == "uvloop":
        import uvloop  # noqa: PLC0415

        output = uvloop.run(run_async())
    else:
        output = asyncio.run(run_async())
    output["python"] = sys.version.split()[0]
    output["neo4j"] = neo4j.__version__
    print(json.dumps(output))


main()
```

## `matrix.sh`: run every variant of `bench.py` in three rounds

Run it with `./matrix.sh matrix.jsonl 3`. The two paths at the top were absolute paths on the measurement machine. They are the only lines changed in this copy.

```bash
#!/bin/bash
# Usage: matrix.sh <output jsonl> <rounds>
OUT=$1; ROUNDS=${2:-3}
PY=.venv/bin/python
B=bench.py
run() { env "$@" RUNS=${RUNS:-10} WARMUP=3 $PY $B >> $OUT; }
for round in $(seq 1 $ROUNDS); do
  run LOOP=asyncio
  run LOOP=asyncio READ_TIMEOUT=none
  run LOOP=asyncio FASTPATH=on
  run LOOP=uvloop
  run LOOP=uvloop READ_TIMEOUT=none
  run LOOP=uvloop FASTPATH=on
  run LOOP=asyncio RUST=off
  run MODE=sync
  run MODE=sync RUST=off
  run LOOP=asyncio SHAPE=scalars
  run LOOP=asyncio SHAPE=grouped
  run LOOP=uvloop SHAPE=scalars
  run LOOP=uvloop SHAPE=grouped
  run LOOP=asyncio SHAPE=scalars FASTPATH=on
  run LOOP=asyncio SHAPE=grouped FASTPATH=on
  run MODE=sync SHAPE=scalars
  run MODE=sync SHAPE=grouped
  run LOOP=asyncio FETCH_SIZE=100
  run LOOP=asyncio FETCH_SIZE=10000
  run LOOP=asyncio FETCH_SIZE=-1
done
```

## `agg.py`: median and minimum of each variant

Reads a file written by `bench.py` and prints one line per variant: the number of measured reads, the median and the minimum CPU time over all reads of the variant, the median of each round, and the counts of the last process. Run it with `.venv/bin/python agg.py matrix.jsonl > matrix_summary.txt`.

```python
import json, sys, statistics
from collections import defaultdict
rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
groups = defaultdict(list)
meta = {}
for r in rows:
    v = r["variant"]
    key = (v["shape"], v["mode"], v["loop"], v["read_timeout"], v["rust"], v["fastpath"], str(v["fetch_size"]) + ("/gc-off" if v.get("gc") == "off" else ""))
    groups[key].append(r)
    meta[key] = r
print(f"{'shape':9} {'mode':5} {'loop':8} {'rdto':5} {'rust':4} {'fast':4} {'fetch':11} {'n':>3} {'cpu_med':>8} {'cpu_min':>8} {'med_of_rounds':>22} {'wall_med':>8} {'srv':>6} rows recv waited call_at bytes")
for key, rs in groups.items():
    samples = [s for r in rs for s in r["samples_cpu_ms"]]
    c = rs[-1].get("counters_one_run", {})
    print(f"{key[0]:9} {key[1]:5} {key[2]:8} {key[3]:5} {key[4]:4} {key[5]:4} {key[6]:11} {len(samples):3} {statistics.median(samples):8.1f} {min(samples):8.1f} {str([r['cpu_ms_median'] for r in rs]):>22} {statistics.median([r['wall_ms_median'] for r in rs]):8.1f} {statistics.mean([r['server_ms_mean'] for r in rs]):6.1f} {rs[-1]['rows']} {c.get('recv_into','')} {c.get('recv_into_waited','')} {c.get('call_at','')} {c.get('bytes','')}")
```

## `bench_ab.py`: three read modes run by run in one process

Alternates the three read modes inside one process, so that a change of the machine load affects all modes. It reports the median and the minimum CPU time of each mode and the median of the differences between runs that followed each other. Run it with `LOOP=asyncio SHAPE=entities ITERATIONS=24 .venv/bin/python bench_ab.py >> ab.jsonl`, for `LOOP` in `asyncio` and `uvloop` and `SHAPE` in `entities`, `scalars`, and `grouped`.

```python
"""Compare three read modes inside one process, alternating them run by run so that noise affects all equally.

Modes:
    keep  the driver as installed: read timeout from the server hint, one asyncio.wait_for per socket read
    none  the read timeout is ignored: asyncio.wait_for still runs, but sets no timer
    fast  experiment: when the stream buffer already holds bytes, copy them without asyncio.wait_for
Environment: LOOP=asyncio|uvloop, SHAPE=entities|scalars|grouped, ITERATIONS.
"""

import asyncio
import json
import os
import statistics
import sys
import time

from neo4j import AsyncGraphDatabase
from neo4j._async_compat.network._bolt_socket import AsyncBoltSocketBase

LOOP = os.getenv("LOOP", "asyncio")
SHAPE = os.getenv("SHAPE", "entities")
ITERATIONS = int(os.getenv("ITERATIONS", "25"))
URI = "bolt://127.0.0.1:17687"
MODES = ["keep", "none", "fast"]
MODE = "keep"

MATCH = """
MATCH (n:Node)-[r1:HAS_ATTRIBUTE]->(a:Attribute)-[r2:HAS_VALUE]->(av:AttributeValue)
MATCH (a)-[rel_isp:IS_PROTECTED]->(isp:Boolean)
"""
QUERIES = {
    "entities": MATCH + "RETURN n, a, av, r1, r2, false AS is_from_profile, isp, rel_isp",
    "scalars": MATCH
    + """
RETURN n.uuid AS node_uuid, a.name AS name, labels(a) AS attr_labels, elementId(a) AS attr_id,
    a.uuid AS attr_uuid, elementId(av) AS attr_value_id, av.uuid AS attr_value_uuid, av.value AS value,
    properties(av) AS content, av.is_default AS is_default, false AS is_from_profile,
    isp.value AS is_protected, rel_isp.status = "deleted" AS deleted
""",
    "grouped": MATCH
    + """
WITH n.uuid AS node_uuid, collect({
    name: a.name, attr_labels: labels(a), attr_id: elementId(a), attr_uuid: a.uuid,
    attr_value_id: elementId(av), attr_value_uuid: av.uuid,
    value: av.value, content: properties(av), is_default: av.is_default,
    is_from_profile: false,
    flag_properties: {is_protected: isp.value},
    deleted: rel_isp.status = "deleted"
}) AS attributes
RETURN node_uuid, attributes
""",
}
QUERY = QUERIES[SHAPE]

_original_recv_into = AsyncBoltSocketBase.recv_into


def _wait_for_read(self, io_async_fn, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
    timeout = None if MODE == "none" else self._read_timeout
    return self._wait_for_io("read", timeout, self._read_deadline, io_async_fn, *args, **kwargs)


async def _recv_into(self, buffer, nbytes):  # noqa: ANN001, ANN202
    if MODE == "fast":
        stream_buffer = self._reader._buffer
        if stream_buffer:
            size = min(len(stream_buffer), nbytes)
            buffer[:size] = memoryview(stream_buffer)[:size]
            del stream_buffer[:size]
            self._reader._maybe_resume_transport()
            return size
    return await _original_recv_into(self, buffer, nbytes)


AsyncBoltSocketBase._wait_for_read = _wait_for_read
AsyncBoltSocketBase.recv_into = _recv_into


async def main() -> None:
    global MODE  # noqa: PLW0603
    loop = asyncio.get_running_loop()
    driver = AsyncGraphDatabase.driver(URI, auth=("neo4j", "admin"))
    samples: dict[str, list[float]] = {mode: [] for mode in MODES}
    rows = 0
    async with driver.session() as session:

        async def one() -> int:
            result = await session.run(QUERY)
            return len([item async for item in result])

        for mode in MODES:
            MODE = mode
            await one()
            await one()

        for iteration in range(ITERATIONS):
            order = MODES[iteration % 3 :] + MODES[: iteration % 3]
            for mode in order:
                MODE = mode
                start = time.process_time()
                rows = await one()
                samples[mode].append((time.process_time() - start) * 1000)
    await driver.close()

    def paired(mode: str) -> float:
        return statistics.median(a - b for a, b in zip(samples["keep"], samples[mode], strict=True))

    print(
        json.dumps(
            {
                "loop": type(loop).__module__ + "." + type(loop).__name__,
                "shape": SHAPE,
                "rows": rows,
                "iterations": ITERATIONS,
                "python": sys.version.split()[0],
                "cpu_ms_median": {mode: round(statistics.median(values), 1) for mode, values in samples.items()},
                "cpu_ms_min": {mode: round(min(values), 1) for mode, values in samples.items()},
                "median_paired_saving_vs_keep_ms": {mode: round(paired(mode), 1) for mode in ("none", "fast")},
            }
        )
    )


if LOOP == "uvloop":
    import uvloop

    uvloop.run(main())
else:
    asyncio.run(main())
```

## `read_micro.py`: the read function of the driver socket alone

Needs no database. It repeats the two reads that the driver performs for each message, 11,000 times, on a stream reader that already holds the bytes, and reports the minimum of nine repetitions in microseconds per read. A last pass counts the Python calls with cProfile. Run it with `.venv/bin/python read_micro.py read_micro_asyncio.json` and `LOOP=uvloop .venv/bin/python read_micro.py read_micro_uvloop.json`.

```python
"""Time the driver's socket read wrapper alone, on a stream reader that already holds the bytes.

No Neo4j server and no decoding: the loop repeats, for each message, the two reads that the driver's inbox
performs (a 2-byte chunk header, then the chunk body plus the 2-byte end marker).
Environment: LOOP=asyncio|uvloop. Usage: read_micro.py <output json>
"""

import asyncio
import cProfile
import json
import pstats
import os
import sys
import time

from neo4j._async.io._bolt._common import receive_into_buffer
from neo4j._async_compat.network._bolt_socket import AsyncBoltSocketBase
from neo4j._codec.packstream._common import UnpackableBuffer

LOOP = os.getenv("LOOP", "asyncio")
MESSAGES = 11_000
BODY = int(os.getenv("BODY", "1638"))
REPEAT = 9
CHUNK = bytes(65536)


class Socket(AsyncBoltSocketBase):
    pass


Socket.__abstractmethods__ = frozenset()


async def fast_recv_into(self, buffer, nbytes):  # noqa: ANN001, ANN202
    stream_buffer = self._reader._buffer
    if stream_buffer:
        size = min(len(stream_buffer), nbytes)
        buffer[:size] = memoryview(stream_buffer)[:size]
        del stream_buffer[:size]
        self._reader._maybe_resume_transport()
        return size
    return await AsyncBoltSocketBase.recv_into(self, buffer, nbytes)


async def read_messages(sock: Socket, reader: asyncio.StreamReader) -> None:
    buffer = UnpackableBuffer()
    for _ in range(MESSAGES):
        if len(reader._buffer) < BODY + 8:
            reader.feed_data(CHUNK)
        await receive_into_buffer(sock, buffer, 2)
        buffer.used -= 2
        await receive_into_buffer(sock, buffer, BODY + 2)
        buffer.used = 0


async def read_direct(reader: asyncio.StreamReader) -> None:
    for _ in range(MESSAGES):
        if len(reader._buffer) < BODY + 8:
            reader.feed_data(CHUNK)
        await reader.read(2)
        await reader.read(BODY + 2)


async def main() -> None:
    loop = asyncio.get_running_loop()
    results: dict[str, float] = {}

    async def measure(name: str, make) -> None:  # noqa: ANN001
        timings = []
        for _ in range(REPEAT):
            reader = asyncio.StreamReader(limit=65536)
            coroutine = make(reader)
            start = time.process_time()
            await coroutine
            timings.append(time.process_time() - start)
        results[name] = round(min(timings) * 1e6 / (MESSAGES * 2), 2)

    def with_timeout(timeout: float | None, fast: bool = False):  # noqa: ANN202
        def make(reader: asyncio.StreamReader):  # noqa: ANN202
            sock = Socket(reader, None, None)
            sock.set_read_timeout(timeout)
            if fast:
                sock.recv_into = fast_recv_into.__get__(sock)  # type: ignore[method-assign]
            return read_messages(sock, reader)

        return make

    await measure("driver as installed, read timeout 120 s", with_timeout(120))
    await measure("read timeout ignored", with_timeout(None))
    await measure("buffered read without timer (experiment)", with_timeout(120, fast=True))
    await measure("asyncio.StreamReader.read alone", read_direct)

    profiler = cProfile.Profile()
    reader = asyncio.StreamReader(limit=65536)
    coroutine = with_timeout(120)(reader)
    profiler.enable()
    await coroutine
    profiler.disable()
    calls: dict[str, int] = {}
    for (file_path, _line, function), stat in pstats.Stats(profiler).stats.items():  # type: ignore[attr-defined]
        if "/asyncio/" in file_path or "neo4j/" in file_path:
            name = file_path.split("site-packages/")[-1].split("/lib/python3.13/")[-1] + ":" + function
            calls[name] = calls.get(name, 0) + stat[1]

    output = {
        "loop": type(loop).__module__ + "." + type(loop).__name__,
        "python": sys.version.split()[0],
        "reads": MESSAGES * 2,
        "body_bytes": BODY,
        "repetitions": REPEAT,
        "microseconds_per_read_min": results,
        "python_calls_for_22000_reads_driver_as_installed": dict(sorted(calls.items(), key=lambda item: -item[1])),
    }
    with open(sys.argv[1], "w", encoding="utf-8") as handle:
        json.dump(output, handle, indent=2)
    print(json.dumps(results, indent=1))


if LOOP == "uvloop":
    import uvloop

    uvloop.run(main())
else:
    asyncio.run(main())
```

## `decode_messages.py`: decoding of messages with no database

Needs no database. It builds the RECORD messages of 11,000 attribute values in this process with the packer of the driver, in the three row contents, and times their decoding: with the Rust decoder and Python hydration, with the Rust decoder when the structures are not converted into `Node` and `Relationship` objects, and with the Python decoder. It also times `Record` construction and counts the Python calls that one decoding makes into the driver. Run it with `.venv/bin/python decode_messages.py decode_messages.json`.

```python
"""Time the decoding of RECORD messages with no database, no socket and no event loop.

The messages are built in this process with the driver's own packer. They have the structure of the rows
that the three measurement queries return for 1,000 nodes with 11 attributes each:
    entities  four database nodes, three database relationships and one boolean per row
    scalars   plain values, one row per attribute
    grouped   one row per node with a list of maps
Usage: decode_messages.py <output json>
"""

import cProfile
import json
import pstats
import sys
import time
import uuid

import neo4j
from neo4j._async.io._bolt._bolt6 import AsyncBolt6x0
from neo4j._codec.packstream._common import UnpackableBuffer
from neo4j._codec.packstream.v1 import Packer, Structure, Unpacker, _rust_unpack
from neo4j._data import Record

NBR_NODES = 1000
NBR_ATTRS = 11
REPEAT = 9
DATABASE_ID = str(uuid.uuid4())
TIME = "2026-12-12T00:00:00.000000Z"
EDGE = {"branch": "main", "branch_level": 1, "status": "active", "from": TIME, "from_user_id": "__system__"}
KEYS = {
    "entities": ["n", "a", "av", "r1", "r2", "is_from_profile", "isp", "rel_isp"],
    "scalars": [
        "node_uuid", "name", "attr_labels", "attr_id", "attr_uuid", "attr_value_id", "attr_value_uuid",
        "value", "content", "is_default", "is_from_profile", "is_protected", "deleted",
    ],
    "grouped": ["node_uuid", "attributes"],
}


def node_id(number: int) -> str:
    return f"4:{DATABASE_ID}:{number}"


def edge_id(number: int) -> str:
    return f"5:{DATABASE_ID}:{number}"


def node(number: int, labels: list[str], properties: dict) -> Structure:
    return Structure(b"N", number, labels, properties, node_id(number))


def edge(number: int, start: int, end: int, kind: str) -> Structure:
    return Structure(b"R", number, start, end, kind, dict(EDGE), edge_id(number), node_id(start), node_id(end))


def build_rows() -> dict[str, list[list]]:
    rows: dict[str, list[list]] = {"entities": [], "scalars": [], "grouped": []}
    isp_number = 0
    isp = node(isp_number, ["Boolean"], {"value": False})
    counter = 1
    for i in range(1, NBR_NODES + 1):
        n_number = counter
        counter += 1
        n_properties = {
            "uuid": str(uuid.uuid4()), "kind": "CoreGraphQLQuery", "namespace": "Core", "branch_support": "aware",
            "created_at": TIME, "created_by": "__system__", "updated_at": TIME, "updated_by": "__system__",
        }
        n = node(n_number, ["Node", "CoreGraphQLQuery", "CoreNode"], n_properties)
        grouped = []
        for j in range(1, NBR_ATTRS + 1):
            a_number, av_number = counter, counter + 1
            counter += 2
            a_properties = {
                "uuid": str(uuid.uuid4()), "name": f"attribute_{j}", "branch_support": "aware",
                "created_at": TIME, "created_by": "__system__", "updated_at": TIME, "updated_by": "__system__",
            }
            av_properties = {
                "uuid": str(uuid.uuid4()), "value": f"value of attribute {j} on node {i}", "is_default": False,
            }
            rows["entities"].append([
                n,
                node(a_number, ["Attribute"], a_properties),
                node(av_number, ["AttributeValue"], av_properties),
                edge(counter, n_number, a_number, "HAS_ATTRIBUTE"),
                edge(counter + 1, a_number, av_number, "HAS_VALUE"),
                False,
                isp,
                edge(counter + 2, a_number, isp_number, "IS_PROTECTED"),
            ])
            counter += 3
            rows["scalars"].append([
                n_properties["uuid"], a_properties["name"], ["Attribute"], node_id(a_number), a_properties["uuid"],
                node_id(av_number), av_properties["uuid"], av_properties["value"], dict(av_properties),
                False, False, False, False,
            ])
            grouped.append({
                "name": a_properties["name"], "attr_labels": ["Attribute"], "attr_id": node_id(a_number),
                "attr_uuid": a_properties["uuid"], "attr_value_id": node_id(av_number),
                "attr_value_uuid": av_properties["uuid"], "value": av_properties["value"],
                "content": dict(av_properties), "is_default": False, "is_from_profile": False,
                "flag_properties": {"is_protected": False}, "deleted": False,
            })
        rows["grouped"].append([n_properties["uuid"], grouped])
    return rows


def pack_value(packer: Packer, value: object) -> None:
    if isinstance(value, Structure):
        packer.pack_struct(value.tag, value.fields)
    elif isinstance(value, list) and any(isinstance(item, Structure) for item in value):
        packer._pack_list_header(len(value))
        for item in value:
            pack_value(packer, item)
    else:
        packer.pack(value)


def pack_record(row: list) -> tuple[bytearray, int]:
    """Return the bytes of one RECORD message and the position after its two-byte structure header."""
    buffer = Packer.new_packable_buffer()
    packer = Packer(buffer)
    buffer.write(b"\xb1\x71")
    pack_value(packer, row)
    return bytearray(buffer.data), 2


def best(function) -> float:  # noqa: ANN001
    timings = []
    for _ in range(REPEAT):
        start = time.process_time()
        function()
        timings.append(time.process_time() - start)
    return round(min(timings) * 1000, 1)


def measure(shape: str, rows: list[list]) -> dict:
    messages = [pack_record(row) for row in rows]
    handler = AsyncBolt6x0.HYDRATION_HANDLER_CLS()
    keys = KEYS[shape]

    def decode_with_hydration() -> list:
        hooks = handler.new_hydration_scope().hydration_hooks
        return [_rust_unpack(data, position, hooks)[0] for data, position in messages]

    def decode_keep_structures() -> list:
        hooks = {Structure: lambda structure: structure}
        return [_rust_unpack(data, position, hooks)[0] for data, position in messages]

    def decode_python_with_hydration() -> list:
        hooks = handler.new_hydration_scope().hydration_hooks
        out = []
        for data, position in messages:
            buffer = UnpackableBuffer(data)
            buffer.p = position
            out.append(Unpacker(buffer)._unpack(hooks))
        return out

    values = decode_with_hydration()
    assert all(len(value) == len(keys) for value in values)

    def build_records() -> list:
        return [Record._new(keys, value) for value in values]

    profiler = cProfile.Profile()
    profiler.enable()
    decode_with_hydration()
    profiler.disable()
    calls: dict[str, int] = {}
    for (file_path, _line, function), stat in pstats.Stats(profiler).stats.items():  # type: ignore[attr-defined]
        if "neo4j/" in file_path:
            name = file_path.split("site-packages/")[-1] + ":" + function
            calls[name] = calls.get(name, 0) + stat[1]

    total_bytes = sum(len(data) for data, _ in messages)
    return {
        "rows": len(rows),
        "attribute_values": NBR_NODES * NBR_ATTRS,
        "message_bytes": total_bytes,
        "message_bytes_per_row": round(total_bytes / len(rows)),
        "cpu_ms_min": {
            "rust_decode_with_python_hydration": best(decode_with_hydration),
            "rust_decode_structures_not_hydrated": best(decode_keep_structures),
            "python_decode_with_python_hydration": best(decode_python_with_hydration),
            "record_construction": best(build_records),
        },
        "python_calls_into_the_driver_during_one_rust_decode_with_hydration": dict(
            sorted(calls.items(), key=lambda item: -item[1])
        ),
    }


def main() -> None:
    rows = build_rows()
    output = {
        "python": sys.version.split()[0],
        "neo4j": neo4j.__version__,
        "rust_extension_used": _rust_unpack is not None,
        "repetitions": REPEAT,
        "shapes": {shape: measure(shape, shape_rows) for shape, shape_rows in rows.items()},
    }
    with open(sys.argv[1], "w", encoding="utf-8") as handle:
        json.dump(output, handle, indent=2)
    print(json.dumps({s: (v["message_bytes_per_row"], v["cpu_ms_min"]) for s, v in output["shapes"].items()}, indent=1))


main()
```

## `environment_check.py`: decoder, Rust extension, and event loop of the Uvicorn worker

Needs no database. Run it with `.venv/bin/python environment_check.py environment_check.json`.

```python
"""Record which decoder the driver uses, what the Rust extension exports and which event loop Uvicorn selects.

Needs no database. Usage: environment_check.py <output json>
"""

import asyncio
import importlib
import importlib.metadata
import json
import sys
from pathlib import Path

import neo4j
from neo4j._codec.packstream.v1 import Unpacker, _rust_pack, _rust_unpack
from uvicorn import Config
from uvicorn.workers import UvicornWorker


def main() -> None:
    rust = importlib.import_module("neo4j._rust")
    packstream = importlib.import_module("neo4j._rust.codec.packstream.v1")
    vector = importlib.import_module("neo4j._rust.vector")
    distribution = importlib.metadata.distribution("neo4j-rust-ext")
    sbom_files = [file for file in (distribution.files or []) if file.name.endswith(".cyclonedx.json")]
    sbom = json.loads(Path(str(sbom_files[0].locate())).read_text(encoding="utf-8"))

    config = Config(app=None, **UvicornWorker.CONFIG_KWARGS)
    config.setup_event_loop()
    loop = asyncio.new_event_loop()
    loop_class = type(loop).__module__ + "." + type(loop).__name__
    loop.close()

    output = {
        "python": sys.version.split()[0],
        "packages": {
            name: importlib.metadata.version(name) for name in ("neo4j", "neo4j-rust-ext", "uvloop", "uvicorn")
        },
        "neo4j_module_version": neo4j.__version__,
        "rust_unpack": repr(_rust_unpack),
        "rust_pack": repr(_rust_pack),
        "unpacker_unpack_first_line": Unpacker.unpack.__code__.co_firstlineno,
        "rust_extension_file": Path(str(rust.__file__)).name,
        "rust_extension_exports": {
            "neo4j._rust": sorted(name for name in dir(rust) if not name.startswith("__")),
            "neo4j._rust.codec.packstream.v1": sorted(name for name in dir(packstream) if not name.startswith("__")),
            "neo4j._rust.vector": sorted(name for name in dir(vector) if not name.startswith("__")),
        },
        "rust_extension_sbom_components": {item["name"]: item["version"] for item in sbom.get("components", [])},
        "uvicorn_worker_config_kwargs": UvicornWorker.CONFIG_KWARGS,
        "event_loop_class_after_uvicorn_worker_setup": loop_class,
    }
    with open(sys.argv[1], "w", encoding="utf-8") as handle:
        json.dump(output, handle, indent=2)
    print(json.dumps(output, indent=1))


main()
```

## `profile_read.py`: sampling profile of one read

Profiles ten reads with pyinstrument at an interval of 0.5 ms and groups the sampled time by part of the read. Run it with `uv run --with pyinstrument python profile_read.py > sampling_profile_entities_asyncio.json`. With `COUNT=1` the script prints exact call counts from cProfile. The output of that mode was not saved.

```python
"""Sampling profile and exact call counts for one large result read with the async Neo4j driver.

Environment: LOOP=asyncio|uvloop, SHAPE=entities|scalars|grouped, COUNT=1 to print cProfile call counts instead.
"""

import asyncio
import cProfile
import json
import os
import pstats
import sys
from collections import defaultdict

from neo4j import AsyncGraphDatabase

sys.path.insert(0, os.path.dirname(__file__))

LOOP = os.getenv("LOOP", "asyncio")
SHAPE = os.getenv("SHAPE", "entities")
COUNT = os.getenv("COUNT", "0") == "1"
RUNS = int(os.getenv("RUNS", "10"))
URI = "bolt://127.0.0.1:17687"

MATCH = """
MATCH (n:Node)-[r1:HAS_ATTRIBUTE]->(a:Attribute)-[r2:HAS_VALUE]->(av:AttributeValue)
MATCH (a)-[rel_isp:IS_PROTECTED]->(isp:Boolean)
"""
QUERIES = {
    "entities": MATCH + "RETURN n, a, av, r1, r2, false AS is_from_profile, isp, rel_isp",
    "scalars": MATCH
    + """
RETURN n.uuid AS node_uuid, a.name AS name, labels(a) AS attr_labels, elementId(a) AS attr_id,
    a.uuid AS attr_uuid, elementId(av) AS attr_value_id, av.uuid AS attr_value_uuid, av.value AS value,
    properties(av) AS content, av.is_default AS is_default, false AS is_from_profile,
    isp.value AS is_protected, rel_isp.status = "deleted" AS deleted
""",
    "grouped": MATCH
    + """
WITH n.uuid AS node_uuid, collect({
    name: a.name, attr_labels: labels(a), attr_id: elementId(a), attr_uuid: a.uuid,
    attr_value_id: elementId(av), attr_value_uuid: av.uuid,
    value: av.value, content: properties(av), is_default: av.is_default,
    is_from_profile: false,
    flag_properties: {is_protected: isp.value},
    deleted: rel_isp.status = "deleted"
}) AS attributes
RETURN node_uuid, attributes
""",
}
QUERY = QUERIES[SHAPE]


def categorize(file_path: str, function: str) -> str:
    if "asyncio/timeouts.py" in file_path or (file_path.endswith("asyncio/tasks.py") and function == "wait_for"):
        return "1 timer: asyncio.wait_for and asyncio.timeout"
    if "asyncio/base_events.py" in file_path and function in {"call_at", "call_later", "_timer_handle_cancelled"}:
        return "1 timer: loop.call_at"
    if "asyncio/events.py" in file_path:
        return "1 timer: TimerHandle create and cancel"
    if "heapq" in file_path or function in {"heappush", "heappop", "heapify"}:
        return "1 timer: heap of scheduled timers"
    if "asyncio/streams.py" in file_path:
        return "2 asyncio stream read"
    if "asyncio/" in file_path or "selectors.py" in file_path or "uvloop" in file_path:
        return "3 event loop (other)"
    if "_bolt_socket.py" in file_path:
        return "4 driver socket wrapper"
    if "_bolt/_common.py" in file_path or "_bolt/_base.py" in file_path or "_bolt/_bolt" in file_path:
        return "5 driver message framing and dispatch"
    if "neo4j/_codec/hydration" in file_path or "neo4j/graph" in file_path:
        return "7 driver hydration into Node and Relationship (Python)"
    if "neo4j/_codec/packstream" in file_path or "neo4j/_rust" in file_path:
        return "6 PackStream decode (Rust extension, includes time in its own frame only)"
    if "neo4j/_data.py" in file_path:
        return "8 driver Record construction"
    if "neo4j/_async/work" in file_path or "neo4j/_async_compat" in file_path or "neo4j/" in file_path:
        return "9 driver result and session"
    if "<built-in>" in file_path:
        return "a built-in functions (unattributed)"
    return "b other"


def aggregate(frame, totals, functions) -> None:  # noqa: ANN001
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
    short = file_path.split("site-packages/")[-1].split("/lib/python3.13/")[-1]
    functions[f"{short}:{frame.function}"] += self_time


async def main() -> None:
    driver = AsyncGraphDatabase.driver(URI, auth=("neo4j", "admin"))
    async with driver.session() as session:

        async def one() -> int:
            result = await session.run(QUERY)
            return len([item async for item in result])

        for _ in range(3):
            await one()

        if COUNT:
            profiler = cProfile.Profile()
            profiler.enable()
            rows = await one()
            profiler.disable()
            stats = pstats.Stats(profiler)
            counts = {}
            for (file_path, _line, function), (_cc, ncalls, _tt, _ct, _callers) in stats.stats.items():  # type: ignore[attr-defined]
                if ncalls >= rows // 2:
                    short = file_path.split("site-packages/")[-1].split("/lib/python3.13/")[-1]
                    counts[f"{short}:{function}"] = ncalls
            print(
                json.dumps(
                    {"loop": LOOP, "shape": SHAPE, "rows": rows, "calls": dict(sorted(counts.items(), key=lambda i: -i[1]))},
                    indent=1,
                )
            )
        else:
            from pyinstrument import Profiler  # noqa: PLC0415

            profiler = Profiler(interval=0.0005, async_mode="disabled")
            profiler.start()
            for _ in range(RUNS):
                await one()
            profiler.stop()
            totals: dict[str, float] = defaultdict(float)
            functions: dict[str, float] = defaultdict(float)
            aggregate(profiler.last_session.root_frame(), totals, functions)
            total = sum(totals.values())
            print(
                json.dumps(
                    {
                        "loop": LOOP,
                        "shape": SHAPE,
                        "share_percent": {k: round(v / total * 100, 1) for k, v in sorted(totals.items())},
                        "top_functions_percent": {
                            k: round(v / total * 100, 1) for k, v in sorted(functions.items(), key=lambda i: -i[1])[:30]
                        },
                    },
                    indent=1,
                )
            )
    await driver.close()


if LOOP == "uvloop":
    import uvloop

    uvloop.run(main())
else:
    asyncio.run(main())
```

## `test_tmp_profile_driver.py`: the Infrahub harness with event loop and read mode as parameters

A copy of the baseline harness in [../../draft-read-path-baseline/README.md](../../draft-read-path-baseline/README.md) with these changes: `PROFILE_LOOP` selects the event loop, `PROFILE_DRIVER_PATCH=ab` alternates the three read modes run by run, the recorder stores the rows of each query, the profile categories separate the timer, the stream reader, and the parts of the driver, and the workflows are the GraphQL list with `display_label`, the GraphQL list with attribute values only, and `NodeManager.query`. The file ran as `backend/tests/benchmark/test_tmp_profile_driver.py`, because it needs the fixtures of that directory, and was deleted from there after the runs. Command, from the root of the repository: `PROFILE_OUTPUT=harness_ab_uvloop.json PROFILE_LOOP=uvloop PROFILE_DRIVER_PATCH=ab PROFILE_NBR_NODES=1000 PROFILE_NBR_RUNS=12 INFRAHUB_LOG_LEVEL=CRITICAL uv run --with pyinstrument pytest -q backend/tests/benchmark/test_tmp_profile_driver.py --dist=no -p no:cacheprovider`. The files `harness_asyncio_none.json` and `harness_uvloop_none.json` used `PROFILE_DRIVER_PATCH=none` and `PROFILE_NBR_RUNS=10`. `harness_asyncio_none.json` was produced before the value `ab` of `PROFILE_DRIVER_PATCH` was added to the file. The code that runs with `PROFILE_DRIVER_PATCH=none` did not change.

```python
"""Temporary profiling harness, not meant to be committed."""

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

PROFILE_LOOP = os.getenv("PROFILE_LOOP", "asyncio")
PROFILE_DRIVER_PATCH = os.getenv("PROFILE_DRIVER_PATCH", "none")
PROFILE_SAMPLING = os.getenv("PROFILE_SAMPLING", "1") == "1"

if PROFILE_LOOP == "uvloop":
    import uvloop

    @pytest.fixture(scope="session")
    def event_loop_policy() -> Any:
        return uvloop.EventLoopPolicy()


from neo4j._async_compat.network._bolt_socket import AsyncBoltSocketBase  # noqa: E402

AB_MODE = "keep"

if PROFILE_DRIVER_PATCH == "ab":
    _original_recv_into = AsyncBoltSocketBase.recv_into

    def _ab_wait_for_read(self: Any, io_async_fn: Any, *args: Any, **kwargs: Any) -> Any:
        timeout = None if AB_MODE == "none" else self._read_timeout
        return self._wait_for_io("read", timeout, self._read_deadline, io_async_fn, *args, **kwargs)

    async def _ab_recv_into(self: Any, buffer: Any, nbytes: int) -> int:
        if AB_MODE == "fast":
            stream_buffer = self._reader._buffer
            if stream_buffer:
                size = min(len(stream_buffer), nbytes)
                buffer[:size] = memoryview(stream_buffer)[:size]
                del stream_buffer[:size]
                self._reader._maybe_resume_transport()
                return size
        return await _original_recv_into(self, buffer, nbytes)

    AsyncBoltSocketBase._wait_for_read = _ab_wait_for_read  # type: ignore[method-assign]
    AsyncBoltSocketBase.recv_into = _ab_recv_into  # type: ignore[method-assign]


async def measure_ab(name: str, run: Callable[[], Awaitable[Any]], iterations: int) -> None:
    import asyncio  # noqa: PLC0415
    import statistics  # noqa: PLC0415

    global AB_MODE  # noqa: PLW0603
    modes = ["keep", "none", "fast"]
    samples: dict[str, list[float]] = {mode: [] for mode in modes}
    for mode in modes:
        AB_MODE = mode
        await run()
        await run()
    for iteration in range(iterations):
        order = modes[iteration % 3 :] + modes[: iteration % 3]
        for mode in order:
            AB_MODE = mode
            start = time.process_time()
            await run()
            samples[mode].append((time.process_time() - start) * 1000)
    AB_MODE = "keep"
    RESULTS[name] = {
        "loop_class": type(asyncio.get_running_loop()).__module__ + "." + type(asyncio.get_running_loop()).__name__,
        "iterations": iterations,
        "cpu_ms_median": {mode: round(statistics.median(values), 1) for mode, values in samples.items()},
        "cpu_ms_min": {mode: round(min(values), 1) for mode, values in samples.items()},
        "median_paired_saving_vs_keep_ms": {
            mode: round(statistics.median(a - b for a, b in zip(samples["keep"], samples[mode], strict=True)), 1)
            for mode in ("none", "fast")
        },
    }
    OUTPUT.write_text(json.dumps(RESULTS, indent=2))


class DbRecorder:
    def __init__(self) -> None:
        self.intervals: list[tuple[float, float]] = []
        self.server_ms = 0.0
        self.queries = 0
        self.rows = 0
        self.by_name: dict[str, list[float]] = defaultdict(lambda: [0, 0.0, 0.0, 0])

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
        entry[3] += len(results)
        return results, metadata

    monkeypatch.setattr(InfrahubDatabase, "execute_query_with_metadata", wrapper)
    return recorder


def categorize(file_path: str, function: str) -> str:
    if "selectors.py" in file_path and function in {"select", "poll"}:
        return "idle, waiting for the database"
    if "asyncio/timeouts.py" in file_path or (file_path.endswith("asyncio/tasks.py") and function == "wait_for"):
        return "asyncio timer per socket read (wait_for, timeout)"
    if "asyncio/events.py" in file_path or (
        "asyncio/base_events.py" in file_path and function in {"call_at", "_timer_handle_cancelled"}
    ):
        return "asyncio timer per socket read (call_at, TimerHandle)"
    if "asyncio/streams.py" in file_path:
        return "asyncio stream reader"
    if "/asyncio/" in file_path:
        return "asyncio (other)"
    if "site-packages/uvloop" in file_path:
        return "uvloop"
    if "neo4j/_codec/hydration" in file_path or "neo4j/graph" in file_path:
        return "neo4j driver: hydration into Node and Relationship"
    if "neo4j/_codec/packstream" in file_path:
        return "neo4j driver: PackStream decode"
    if "neo4j/_async_compat/network" in file_path or "neo4j/_async/io" in file_path:
        return "neo4j driver: socket read and message dispatch"
    if "site-packages/neo4j" in file_path:
        return "neo4j driver: other"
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
    import asyncio  # noqa: PLC0415

    plain = {
        "loop_class": type(asyncio.get_running_loop()).__module__ + "." + type(asyncio.get_running_loop()).__name__,
        "driver_patch": PROFILE_DRIVER_PATCH,
        "runs": runs,
        "wall_ms_per_run": wall / runs * 1000,
        "process_cpu_ms_per_run": cpu / runs * 1000,
        "db_call_wall_ms_per_run": recorder.union_seconds() / runs * 1000,
        "neo4j_server_ms_per_run": recorder.server_ms / runs,
        "queries_per_run": recorder.queries / runs,
        "rows_per_run": recorder.rows / runs,
        "by_query": {
            key: {
                "count_per_run": v[0] / runs,
                "wall_ms_per_run": v[1] / runs * 1000,
                "server_ms_per_run": v[2] / runs,
                "rows_per_run": v[3] / runs,
            }
            for key, v in sorted(recorder.by_name.items(), key=lambda item: -item[1][1])
        },
    }

    if not PROFILE_SAMPLING:
        RESULTS[name] = plain
        OUTPUT.write_text(json.dumps(RESULTS, indent=2))
        return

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

QUERY_VALUES_ONLY = """
query {
    CoreGraphQLQuery {
        count
        edges { node { id name { value } query { value } } }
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

    async def node_manager_query() -> None:
        nodes = await NodeManager.query(db=db, schema=InfrahubKind.GRAPHQLQUERY, branch=default_branch)
        assert len(nodes) == NBR_NODES

    if PROFILE_DRIVER_PATCH == "ab":
        await measure_ab(f"NodeManager.query, {NBR_NODES} nodes, no GraphQL", node_manager_query, NBR_RUNS)
        await measure_ab(
            f"graphql list, {NBR_NODES} nodes, attributes only", graphql_run(QUERY_ATTRIBUTES), NBR_RUNS
        )
        await measure_ab(
            f"graphql list, {NBR_NODES} nodes, attribute values only, no display_label",
            graphql_run(QUERY_VALUES_ONLY),
            NBR_RUNS,
        )
        return

    await measure(f"graphql list, {NBR_NODES} nodes, attributes only", db_recorder, graphql_run(QUERY_ATTRIBUTES))
    await measure(
        f"graphql list, {NBR_NODES} nodes, attribute values only, no display_label",
        db_recorder,
        graphql_run(QUERY_VALUES_ONLY),
    )

    await measure(f"NodeManager.query, {NBR_NODES} nodes, no GraphQL", db_recorder, node_manager_query)
```
