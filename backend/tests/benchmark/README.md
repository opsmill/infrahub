# Performance benchmarks

The tests in this directory use [pytest-codspeed](https://github.com/CodSpeedHQ/pytest-codspeed).
From the repository root, run a benchmark locally with:

```sh
INFRAHUB_LOG_LEVEL=CRITICAL uv run pytest -v backend/tests/benchmark/test_schemabranch_process.py --dist=no --codspeed
```

Without the CodSpeed runner, `--codspeed` measures wall time locally. CI runs benchmarks through
the CodSpeed action in simulation mode and uploads results for comparison. CI excludes the
`intensive` directory unless the pull request has the `ci/run-intensive-benchmarks` label.

To decide whether a change needs a benchmark and how to write one, see
[Writing benchmarks](../../../dev/guides/backend/writing-benchmarks.md).

## Spans and logs of the benchmarks

CI runs the benchmarks a second time in the CodSpeed telemetry mode (`mode: simulation,telemetry`).
The telemetry run measures nothing: the CodSpeed runner starts an OTLP receiver, pytest-codspeed runs
each benchmark once and exports the spans and the `logging` records of the code, and CodSpeed links
them to the benchmark. The simulation run exports nothing, so the measurements do not change.

- Spans: every span the code starts, such as the `execute_db_query_with_metadata` span of each
  database query and the spans of the GraphQL resolvers. The plugin sets its own tracer provider, so
  the run does not need `INFRAHUB_TRACE_ENABLE`. In the telemetry run, `aio_benchmark` starts one
  parent span per measured call with `measure` of `infrahub_testcontainers.otel` (the helper that the
  other test suites use), named after the called function, such as `graphql`, so its
  duration is the duration of the whole call, such as one GraphQL query. The runs that measure
  leave the span out, so the measured code does not change. A benchmark that calls `check_peak_memory`
  also gets `neo4j.peak_memory_bytes` on that span: the peak memory that Neo4j reports for its query.
- Logs: the records at the `info` level and above, except for two loggers set higher: the test
  setup sets `prefect` to WARNING and Infrahub sets `httpx` to ERROR. The message of an Infrahub
  record is the text of its structlog event dict, such as
  `{'branch': 'main', 'event': 'menu_request', ...}`.
- Set `CODSPEED_TELEMETRY_FILTER` to change the exported levels, for example `info,infrahub=debug`.
  The plugin lowers the root logger to the lowest level of the filter, so a `debug` level also
  writes the debug records of every library to the test output; only the export leaves them out.

The export needs the `telemetry` extra of pytest-codspeed, which the `dev` dependency group installs.
To view what the benchmarks export, run them in the telemetry mode against any OTLP/HTTP receiver,
such as an OpenTelemetry Collector that listens on port 4318:

```sh
CODSPEED_OTEL_ENDPOINT=http://localhost:4318 uv run pytest -v backend/tests/benchmark/test_graphql_query.py --dist=no --codspeed --codspeed-mode telemetry
```
