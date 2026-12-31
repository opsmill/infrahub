
# Infrahub Testcontainers

## OpenTelemetry Collector

A test session can start an [OpenTelemetry Collector](https://opentelemetry.io/docs/collector/) that receives
the traces and the logs of the Infrahub containers (OTLP over gRPC), and sends them on to the destinations that
the session turns on. It also scrapes the metrics of the stack and writes them to a Prometheus remote-write
endpoint when one is set. The routing lives in the Collector configuration, not in Infrahub or in the tests.

Turn it on with an option or an environment variable. Nothing starts without one of them.

| Option | Environment variable | Effect |
|---|---|---|
| `--otel` | `INFRAHUB_TESTING_OTEL` | Starts the Collector. Without a destination it only counts what it receives |
| `--otel-otlp-endpoint HOST:PORT` | `INFRAHUB_TESTING_OTEL_OTLP_ENDPOINT` | Sends the traces and the logs to an OTLP/gRPC backend |
| `--otel-otlp-insecure` | `INFRAHUB_TESTING_OTEL_OTLP_INSECURE` | Connects to that backend without TLS |
| `--otel-codspeed` | `INFRAHUB_TESTING_OTEL_CODSPEED` | Also sends a copy to CodSpeed, with the token of `CODSPEED_OTEL_TOKEN`. Without the token the session warns and goes on |
| `--otel-metrics-remote-write-endpoint URL` | `INFRAHUB_TESTING_OTEL_METRICS_REMOTE_WRITE_ENDPOINT` | Writes the metrics of the stack to a Prometheus remote-write endpoint |
| `--otel-config FILE` | `INFRAHUB_TESTING_OTEL_CONFIG` | Adds a Collector configuration file, merged after the packaged ones |
| `--otel-resource-attribute KEY=VALUE` | `INFRAHUB_TESTING_OTEL_RESOURCE_ATTRIBUTES` | Adds a resource attribute to everything the Collector sends |
| `--otel-image IMAGE` | `INFRAHUB_TESTING_OTEL_IMAGE` | Changes the Collector image (it must include the contrib components) |

How it works:

* The session starts one Collector before the first test, on a Docker network of its own, and stops it after the
  last stack is down, so that it sends what it still holds. At the end of the session the terminal summary lists
  how many spans and log records each exporter sent and how many failed. When `GITHUB_STEP_SUMMARY` is set, the
  table is also added to the job summary.
* `InfrahubDockerCompose` writes a `docker-compose.override.yml` that connects `infrahub-server`, `task-worker`
  and `cadvisor` to that network. The containers send their traces to `otel-collector:4317` and Infrahub records
  every trace (`INFRAHUB_TRACE_SAMPLE_RATIO=1`). The network needs no port on the host. With
  `INFRAHUB_TESTING_MONITORING_REPLICAS=0` the stack has no cAdvisor container, so the Collector writes no
  container metrics.
* The packaged files are in `infrahub_testcontainers/otel-collector/`: `collector.yaml` (receivers and the
  resource attributes), `otlp.yaml`, `codspeed.yaml`, `debug.yaml` and `metrics.yaml`. Each destination has its
  own pipelines, batch processor, queue and retries, so an outage of one destination does not delay the others.
  `codspeed.yaml` holds nothing that belongs to a test suite, and can be reused in the Collector or Grafana
  Alloy configuration of other instances. CodSpeed receives traces and logs over OTLP/HTTP only, so no metrics
  pipeline sends to it.
* With pytest-xdist each worker starts its own Collector, because the services of a stack have fixed names.

The `otel_collector` fixture gives the started `OtelCollector`, or `None` when the session did not turn it on.

### Spans for the tests

Install the `otel` extra (`pip install "infrahub-testcontainers[otel]"`) to add the spans of the test process.
They turn on with the Collector of the session, or with the standard `OTEL_EXPORTER_OTLP_ENDPOINT` variable
when the Collector is somebody else's. Without them the helpers below do nothing, and a tracer provider that
another component already set (the telemetry run of pytest-codspeed) is kept.

* One span per test, named with the node id, with the `outcome` attribute (`passed`, `failed`, `error` or
  `skipped`). The span status is an error when the test failed or errored.
* The requests of the Infrahub SDK carry the W3C `traceparent` header (the OpenTelemetry `httpx`
  instrumentation adds it), so the spans that a request causes in Infrahub belong to the test span.
* The `logging` records at INFO and above are exported as OpenTelemetry logs. The level of the root logger is
  lowered to INFO for the session, and `httpx` stays at WARNING because each request already has a span.

Three helpers in `infrahub_testcontainers.otel` record what a test measures. They take a name or a
`MeasurementDefinition` (see `infrahub_testcontainers.measurements`), and their dimensions as keywords:

```python
from infrahub_testcontainers.measurements import NODE_QUERY_TIME
from infrahub_testcontainers.otel import measure, record_span, record_value

with measure(NODE_QUERY_TIME, kind="DcimDevice"):  # a child span, its duration is the measured time
    await client.all(kind="DcimDevice")

record_span("diff_create", task.created_at, task.updated_at, phase="compute")  # a time that is already known
record_value("database_size", size, "By")  # a value that is not a duration: an event of the test span
```
