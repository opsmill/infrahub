"""OpenTelemetry for the test process: one span per test, and spans for what the tests measure.

It needs the `otel` extra of the package (the OpenTelemetry SDK and the OTLP/HTTP exporter). Without it, or
when nothing turns it on, the helpers below use the no-operation API of OpenTelemetry, which adds nothing to
the tests. A session turns it on with the Collector of `otel_session.py` (the test process then sends to
that Collector), or with the standard `OTEL_EXPORTER_OTLP_ENDPOINT` variable (or its traces and logs
variants) when the Collector is somebody else's. A session that already has an OpenTelemetry SDK tracer
provider (the telemetry run of pytest-codspeed sets one) keeps it: the helpers use it, and this module
neither replaces it nor adds the span per test.

What the plugin adds when it turns on:

* a span per test, named with the node id, with the `outcome` attribute (passed, failed, error or skipped)
  and an error status when the test failed or errored. It lasts from the start of the setup to the end of the
  teardown. The fixtures, the requests of the test and the Infrahub spans that they cause are descendants.
* the OpenTelemetry `httpx` instrumentation, which adds the W3C `traceparent` header to the requests of the
  Infrahub SDK, so that the spans that a request causes in Infrahub belong to the test span. The Infrahub SDK
  does not add the header by itself.
* the `logging` records at INFO and above, as OpenTelemetry logs. Python drops the records below WARNING by
  default, so the module lowers the level of the root logger to INFO, and restores it when it turns off. It
  keeps `httpx` at WARNING, which logs one line for every request that already has its own span.

The tests use three helpers:

* `measure(name, **dimensions)` times a block with a child span. The span duration is the measured time.
* `record_span(name, start, end, **dimensions)` records a span for a time that is already known, such as a
  duration that the Infrahub server reports in timestamps.
* `record_value(name, value, unit, **dimensions)` records a value that is not a duration (a count, a size or a
  statistic) as an event of the current span, which is the test span. A test records several values with
  different dimensions, so it is always an event and never an attribute.

`name` is a string or a `MeasurementDefinition`. The parameters of the helpers are positional-only, because the
dimensions of some measurements are named `name`.
"""

from __future__ import annotations

import logging
import os
import warnings
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest

from .models import ContextUnit, MeasurementDefinition

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

    from opentelemetry import context, trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SpanExporter
    from opentelemetry.trace import Span, Status, StatusCode, Tracer

    from .otel_collector import OtelCollector
else:
    try:
        from opentelemetry import context, trace
        from opentelemetry.trace import Status, StatusCode
    except ImportError:  # the extra is not installed
        context = trace = Status = StatusCode = None

INSTRUMENTATION_NAME = "infrahub-testcontainers"
DEFAULT_SERVICE_NAME = "infrahub-testcontainers"
ENDPOINT_VARIABLES = (
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
    "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT",
)
FAILED_OUTCOMES = ("failed", "error")
# Loggers that write at INFO what a span already records.
QUIET_LOGGERS = ("httpx",)
# The unit that a value of a measurement definition gets when the helper is not given one.
UNITS = {ContextUnit.COUNT: "count", ContextUnit.TIME: "ms", ContextUnit.MEMORY: "By", ContextUnit.DISK: "By"}

TEST_PHASES = pytest.StashKey[dict[str, str]]()


@dataclass
class _State:
    tracer_provider: TracerProvider | None = None
    logger_provider: Any = None
    log_handler: logging.Handler | None = None
    instrumentor: Any = None
    tracer: Tracer | None = None
    # The level that each logger had before the module changed it.
    logger_levels: dict[logging.Logger, int] = field(default_factory=dict)


_state = _State()


def is_available() -> bool:
    """Whether the OpenTelemetry API is installed."""
    return trace is not None


def final_outcome(phases: Mapping[str, str]) -> str:
    """The outcome of a test from the outcomes of its setup, call and teardown phases."""
    if phases.get("call") == "failed":
        return "failed"
    if "failed" in phases.values():
        return "error"
    if "skipped" in phases.values():
        return "skipped"
    return "passed"


def is_enabled() -> bool:
    """Whether this module set up its own providers, and adds the span per test."""
    return _state.tracer_provider is not None


def _tracer() -> Tracer | None:
    if _state.tracer is not None:
        return _state.tracer
    return trace.get_tracer(INSTRUMENTATION_NAME) if is_available() else None


def _name(measurement: str | MeasurementDefinition) -> str:
    return measurement.name if isinstance(measurement, MeasurementDefinition) else measurement


def _attributes(dimensions: Mapping[str, object]) -> dict[str, Any]:
    """The dimensions as span attributes, which only hold strings, booleans and numbers."""
    return {
        name: value if isinstance(value, (str, bool, int, float)) else str(value)
        for name, value in dimensions.items()
        if value is not None
    }


def _nanoseconds(moment: datetime) -> int:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return int(moment.timestamp() * 1_000_000_000)


@contextmanager
def measure(measurement: str | MeasurementDefinition, /, **dimensions: object) -> Generator[Span | None]:
    """Time the block with a child span of the current span, named after the measurement."""
    tracer = _tracer()
    if tracer is None:
        yield None
        return
    with tracer.start_as_current_span(_name(measurement), attributes=_attributes(dimensions)) as span:
        yield span


def record_span(
    measurement: str | MeasurementDefinition, start: datetime, end: datetime, /, **dimensions: object
) -> None:
    """Record a span of the measurement between two moments that are already known."""
    tracer = _tracer()
    if tracer is None:
        return
    span = tracer.start_span(_name(measurement), start_time=_nanoseconds(start), attributes=_attributes(dimensions))
    span.end(end_time=_nanoseconds(end))


def record_value(
    measurement: str | MeasurementDefinition, value: float, unit: str | None = None, /, **dimensions: object
) -> None:
    """Record a value that is not a duration as an event of the current span (the test span).

    A measurement definition gives the unit when `unit` is left out.
    """
    if not is_available():
        return
    if unit is None:
        if not isinstance(measurement, MeasurementDefinition):
            message = "record_value needs a unit when the measurement is a name"
            raise TypeError(message)
        unit = UNITS[measurement.unit]
    trace.get_current_span().add_event(_name(measurement), {"value": value, "unit": unit, **_attributes(dimensions)})


def _existing_sdk_tracer_provider() -> bool:
    """Whether another component set an OpenTelemetry SDK tracer provider, such as pytest-codspeed."""
    from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider

    return isinstance(trace.get_tracer_provider(), SDKTracerProvider)


def _log_classes() -> tuple[Any, Any, Any]:
    """The log provider, processor and handler classes, which moved in version 1.46 of the SDK."""
    try:
        from opentelemetry.sdk.logs import LoggerProvider  # ty: ignore[import-not-found]
        from opentelemetry.sdk.logs.export import BatchLogRecordProcessor  # ty: ignore[import-not-found]
    except ImportError:
        from opentelemetry.sdk._logs import LoggerProvider
        from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
    try:
        from opentelemetry.sdk._logs import LoggingHandler
    except ImportError:
        from opentelemetry.instrumentation.logging.handler import LoggingHandler
    return LoggerProvider, BatchLogRecordProcessor, LoggingHandler


def _set_log_levels() -> dict[logging.Logger, int]:
    """Let the INFO records through to the handlers, and return the levels to restore."""
    previous: dict[logging.Logger, int] = {}
    root = logging.getLogger()
    if root.level > logging.INFO:
        previous[root] = root.level
        root.setLevel(logging.INFO)
    for name in QUIET_LOGGERS:
        logger = logging.getLogger(name)
        # A level that somebody set on purpose is kept.
        if logger.level == logging.NOTSET:
            previous[logger] = logger.level
            logger.setLevel(logging.WARNING)
    return previous


def setup(
    endpoint: str | None = None,
    span_exporter: SpanExporter | None = None,
    log_exporter: object = None,
    resource: Resource | None = None,
) -> None:
    """Turn the span per test, the log export and the `httpx` instrumentation on.

    `endpoint` is the base URL of an OTLP/HTTP receiver, such as the Collector of the session. Without it,
    and without exporters, the exporters read the standard `OTEL_*` variables. Tests of this module pass
    in-memory exporters. The providers are set globally, so that the instrumentation and the logging handler
    use them. A tracer provider that is already set is left alone, and the module stays off.
    """
    if not is_available() or is_enabled():
        return
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.sdk.resources import Resource as SDKResource
    from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    if _existing_sdk_tracer_provider():
        return
    if span_exporter is None:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        span_exporter = OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces" if endpoint else None)
    if log_exporter is None:
        from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter

        log_exporter = OTLPLogExporter(endpoint=f"{endpoint}/v1/logs" if endpoint else None)
    # An explicit service name takes precedence over OTEL_SERVICE_NAME in Resource.create.
    attributes = {} if os.environ.get("OTEL_SERVICE_NAME") else {"service.name": DEFAULT_SERVICE_NAME}
    resource = resource or SDKResource.create(attributes)

    tracer_provider = SDKTracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(span_exporter))
    trace.set_tracer_provider(tracer_provider)

    logger_provider_class, log_processor_class, handler_class = _log_classes()
    logger_provider = logger_provider_class(resource=resource)
    logger_provider.add_log_record_processor(log_processor_class(log_exporter))
    handler = handler_class(level=logging.INFO, logger_provider=logger_provider)
    logging.getLogger().addHandler(handler)
    _state.logger_levels = _set_log_levels()

    instrumentor = HTTPXClientInstrumentor()
    instrumentor.instrument(tracer_provider=tracer_provider)

    _state.tracer_provider = tracer_provider
    _state.logger_provider = logger_provider
    _state.log_handler = handler
    _state.instrumentor = instrumentor
    _state.tracer = tracer_provider.get_tracer(INSTRUMENTATION_NAME)


def setup_for_collector(collector: OtelCollector) -> None:
    """Send the traces and the logs of the test process to the Collector of the session."""
    if not is_available():
        warnings.warn(
            "The `otel` extra of infrahub-testcontainers is not installed: the test process sends no spans.",
            stacklevel=2,
        )
        return
    setup(endpoint=collector.http_endpoint)


def shutdown() -> None:
    """Send what is still buffered and turn the module off."""
    global _state  # noqa: PLW0603
    if _state.log_handler is not None:
        logging.getLogger().removeHandler(_state.log_handler)
    for logger, level in _state.logger_levels.items():
        logger.setLevel(level)
    if _state.instrumentor is not None:
        _state.instrumentor.uninstrument()
    if _state.tracer_provider is not None:
        _state.tracer_provider.shutdown()
    if _state.logger_provider is not None:
        _state.logger_provider.shutdown()
    _state = _State()


def _configured_in_environment() -> bool:
    return any(os.environ.get(variable) for variable in ENDPOINT_VARIABLES)


def pytest_sessionstart(session: pytest.Session) -> None:  # noqa: ARG001
    if _configured_in_environment():
        setup()


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:  # noqa: ARG001
    shutdown()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo) -> Generator[None]:  # noqa: ARG001
    outcome = yield
    report = outcome.get_result()
    item.stash.setdefault(TEST_PHASES, {})[report.when] = report.outcome


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None) -> Generator[None]:  # noqa: ARG001
    tracer = _tracer() if is_enabled() else None
    if tracer is None:
        yield
        return
    # A test span has no parent: the tests are independent of each other.
    span = tracer.start_span(item.nodeid, context=context.Context())
    token = context.attach(trace.set_span_in_context(span))
    try:
        yield
    finally:
        context.detach(token)
        outcome = final_outcome(item.stash.get(TEST_PHASES, {}))
        span.set_attribute("outcome", outcome)
        if outcome in FAILED_OUTCOMES:
            span.set_status(Status(StatusCode.ERROR, outcome))
        span.end()
