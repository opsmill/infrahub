from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import TYPE_CHECKING

import httpx
import pytest

pytest.importorskip("opentelemetry.sdk")

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

try:
    from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter  # ty: ignore[import-not-found]
except ImportError:  # version 1.45 of the SDK
    from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter  # noqa: PLC2701

from infrahub_testcontainers import otel
from infrahub_testcontainers.measurements import DATABASE_SIZE, NODE_QUERY_TIME

if TYPE_CHECKING:
    from collections.abc import Iterator

    from opentelemetry.trace import Tracer

pytest_plugins = ["pytester"]


@pytest.fixture(autouse=True)
def reset_global_provider() -> Iterator[None]:
    """OpenTelemetry sets the global tracer provider once per process, so the tests reset it."""
    yield
    otel.shutdown()
    trace._TRACER_PROVIDER_SET_ONCE._done = False  # noqa: SLF001
    trace._TRACER_PROVIDER = None  # noqa: SLF001


@pytest.fixture
def exporters() -> tuple[InMemorySpanExporter, InMemoryLogRecordExporter]:
    spans, logs = InMemorySpanExporter(), InMemoryLogRecordExporter()
    otel.setup(span_exporter=spans, log_exporter=logs)
    return spans, logs


def active_tracer() -> Tracer:
    tracer = otel._tracer()  # noqa: SLF001
    assert tracer is not None
    return tracer


def finished(spans: InMemorySpanExporter) -> dict:
    tracer_provider = otel._state.tracer_provider  # noqa: SLF001
    assert tracer_provider is not None
    tracer_provider.force_flush()
    return {span.name: span for span in spans.get_finished_spans()}


def test_final_outcome() -> None:
    assert otel.final_outcome({"setup": "passed", "call": "passed", "teardown": "passed"}) == "passed"
    assert otel.final_outcome({"setup": "passed", "call": "failed", "teardown": "failed"}) == "failed"
    assert otel.final_outcome({"setup": "failed", "teardown": "passed"}) == "error"
    assert otel.final_outcome({"setup": "passed", "call": "passed", "teardown": "failed"}) == "error"
    assert otel.final_outcome({"setup": "skipped"}) == "skipped"


def test_measure_is_a_child_span_with_the_dimensions_as_attributes(
    exporters: tuple[InMemorySpanExporter, InMemoryLogRecordExporter],
) -> None:
    spans, _ = exporters
    with (
        active_tracer().start_as_current_span("test"),
        otel.measure("node_query", kind="InfraDevice", branch=None, count=3, tags=["a"], name="n"),
    ):
        pass
    recorded = finished(spans)
    assert recorded["node_query"].parent.span_id == recorded["test"].context.span_id
    assert dict(recorded["node_query"].attributes) == {"kind": "InfraDevice", "count": 3, "tags": "['a']", "name": "n"}


def test_a_measurement_definition_names_the_span(
    exporters: tuple[InMemorySpanExporter, InMemoryLogRecordExporter],
) -> None:
    spans, _ = exporters
    with otel.measure(NODE_QUERY_TIME, kind="x"):
        pass
    assert "node_query" in finished(spans)


def test_measure_marks_the_span_as_failed_when_the_block_raises(
    exporters: tuple[InMemorySpanExporter, InMemoryLogRecordExporter],
) -> None:
    spans, _ = exporters

    def failing_block() -> None:
        with otel.measure("branch_merge", name="b"):
            message = "boom"
            raise ValueError(message)

    with pytest.raises(ValueError, match="boom"):
        failing_block()
    assert finished(spans)["branch_merge"].status.status_code == StatusCode.ERROR


def test_record_span_uses_the_given_times(exporters: tuple[InMemorySpanExporter, InMemoryLogRecordExporter]) -> None:
    spans, _ = exporters
    start = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    otel.record_span("diff_create", start, start + timedelta(seconds=2), phase="compute")
    span = finished(spans)["diff_create"]
    assert span.end_time - span.start_time == int(timedelta(seconds=2).total_seconds() * 1_000_000_000)
    assert span.attributes["phase"] == "compute"


def test_record_value_adds_an_event_to_the_current_span(
    exporters: tuple[InMemorySpanExporter, InMemoryLogRecordExporter],
) -> None:
    spans, _ = exporters
    with active_tracer().start_as_current_span("test"):
        otel.record_value("database_size", 12, "MiB")
        otel.record_value("node_count", 3, "count", kind="InfraDevice")
        otel.record_value(DATABASE_SIZE, 5)
    events = finished(spans)["test"].events
    assert [event.name for event in events] == ["database_size", "node_count", "database_size"]
    assert dict(events[0].attributes) == {"value": 12, "unit": "MiB"}
    assert dict(events[1].attributes) == {"value": 3, "unit": "count", "kind": "InfraDevice"}
    # The unit of a definition: the database size is in bytes.
    assert dict(events[2].attributes) == {"value": 5, "unit": "By"}


def test_a_value_needs_a_unit_when_the_measurement_is_a_name() -> None:
    with pytest.raises(TypeError, match="needs a unit"):
        otel.record_value("database_size", 12)


def test_log_records_are_exported_with_the_span_they_belong_to(
    exporters: tuple[InMemorySpanExporter, InMemoryLogRecordExporter],
) -> None:
    spans, logs = exporters
    with active_tracer().start_as_current_span("test"):
        logging.getLogger("test_otel").warning("slow query")
        logging.getLogger("test_otel").debug("not exported")
    otel._state.logger_provider.force_flush()  # noqa: SLF001
    bodies = [entry.log_record.body for entry in logs.get_finished_logs()]
    assert "slow query" in bodies
    assert "not exported" not in bodies
    (record,) = [entry for entry in logs.get_finished_logs() if entry.log_record.body == "slow query"]
    assert record.log_record.span_id == finished(spans)["test"].context.span_id


def test_info_records_are_exported_and_the_log_levels_are_restored() -> None:
    root, httpx_logger = logging.getLogger(), logging.getLogger("httpx")
    initial = root.level, httpx_logger.level
    root.setLevel(logging.WARNING)
    httpx_logger.setLevel(logging.NOTSET)
    logs = InMemoryLogRecordExporter()
    try:
        otel.setup(span_exporter=InMemorySpanExporter(), log_exporter=logs)
        logging.getLogger("test_otel").info("stack started")
        httpx_logger.info("HTTP Request: GET")
        otel._state.logger_provider.force_flush()  # noqa: SLF001
        bodies = [entry.log_record.body for entry in logs.get_finished_logs()]
        otel.shutdown()
        assert "stack started" in bodies
        assert "HTTP Request: GET" not in bodies
        assert (root.level, httpx_logger.level) == (logging.WARNING, logging.NOTSET)
    finally:
        root.setLevel(initial[0])
        httpx_logger.setLevel(initial[1])


def test_the_helpers_do_nothing_when_otel_is_off() -> None:
    assert not otel.is_enabled()
    with otel.measure("node_query", kind="x"):
        pass
    otel.record_span("diff_create", datetime.now(UTC), datetime.now(UTC))
    otel.record_value("database_size", 1, "MiB")
    assert not otel.is_enabled()


@pytest.mark.usefixtures("exporters")
def test_requests_inside_a_span_carry_traceparent() -> None:
    received: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            received.append(dict(self.headers))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with active_tracer().start_as_current_span("test") as span:
            httpx.get(f"http://127.0.0.1:{server.server_port}/")
            trace_id = f"{span.get_span_context().trace_id:032x}"
    finally:
        server.shutdown()
        server.server_close()
    [headers] = received
    assert headers["traceparent"].split("-")[1] == trace_id


def test_an_sdk_provider_that_is_already_set_is_kept() -> None:
    """pytest-codspeed sets its own provider in its telemetry run: the module leaves it alone."""
    provider = TracerProvider()
    trace.set_tracer_provider(provider)
    otel.setup(span_exporter=InMemorySpanExporter(), log_exporter=InMemoryLogRecordExporter())
    assert not otel.is_enabled()
    assert trace.get_tracer_provider() is provider


def run_inner(pytester: pytest.Pytester, source: str) -> list:
    spans, logs = InMemorySpanExporter(), InMemoryLogRecordExporter()
    otel.setup(span_exporter=spans, log_exporter=logs)
    pytester.makeini("[pytest]\nasyncio_mode = auto\n")
    pytester.makepyfile(source)
    pytester.runpytest_inprocess("-p", "no:cacheprovider")
    return list(spans.get_finished_spans())


def test_each_test_gets_a_span_with_its_outcome(pytester: pytest.Pytester) -> None:
    spans = run_inner(
        pytester,
        """
        import pytest
        from infrahub_testcontainers.otel import measure, record_value

        @pytest.fixture
        def broken():
            raise RuntimeError("setup")

        def test_passed():
            with measure("node_query", kind="x"):
                pass
            record_value("database_size", 1, "MiB")

        def test_failed():
            assert False

        def test_error(broken):
            pass

        @pytest.mark.skip(reason="no")
        def test_skipped():
            pass
        """,
    )
    by_name = {span.name.split("::")[-1]: span for span in spans if "::" in span.name}
    assert {name: span.attributes["outcome"] for name, span in by_name.items()} == {
        "test_passed": "passed",
        "test_failed": "failed",
        "test_error": "error",
        "test_skipped": "skipped",
    }
    assert by_name["test_failed"].status.status_code == StatusCode.ERROR
    assert by_name["test_error"].status.status_code == StatusCode.ERROR
    assert by_name["test_passed"].status.status_code == StatusCode.UNSET
    assert by_name["test_passed"].parent is None
    assert [event.name for event in by_name["test_passed"].events] == ["database_size"]
    (measured,) = [span for span in spans if span.name == "node_query"]
    assert measured.parent.span_id == by_name["test_passed"].context.span_id
