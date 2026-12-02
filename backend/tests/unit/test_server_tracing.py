from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient
from opentelemetry.trace import SpanKind

from infrahub.server import app
from tests.helpers.trace import recorded_spans

if TYPE_CHECKING:
    from collections.abc import Iterator

    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


@pytest.fixture
def span_exporter(monkeypatch: pytest.MonkeyPatch) -> Iterator[InMemorySpanExporter]:
    """Record the spans of the application without its startup, so admission is turned off by hand."""
    with recorded_spans() as exporter:
        # The instrumentation middleware resolves its tracer when the middleware stack is built.
        monkeypatch.setattr(app, "middleware_stack", app.build_middleware_stack())
        monkeypatch.setattr(app.state, "admission_enabled", False, raising=False)
        yield exporter


def _request_span_urls(exporter: InMemorySpanExporter) -> list[object]:
    return [
        (span.attributes or {}).get("http.url")
        for span in exporter.get_finished_spans()
        if span.kind == SpanKind.SERVER
    ]


@dataclass
class TracedRequestCase:
    name: str
    method: str
    url: str


TRACED_REQUEST_CASES: list[TracedRequestCase] = [
    TracedRequestCase(
        name="branch_name_starts_with_metrics", method="POST", url="http://testserver/graphql/metrics-cleanup"
    ),
    TracedRequestCase(
        name="branch_name_ends_with_metrics", method="POST", url="http://testserver/graphql/feature/metrics"
    ),
    TracedRequestCase(name="path_starts_with_metrics", method="GET", url="http://testserver/metrics-summary"),
    TracedRequestCase(
        name="host_name_starts_with_metrics", method="GET", url="http://metrics.example.com/api/openapi.json"
    ),
]


@pytest.mark.parametrize("case", [pytest.param(tc, id=tc.name) for tc in TRACED_REQUEST_CASES])
def test_request_with_metrics_elsewhere_in_its_url_records_a_request_span(
    span_exporter: InMemorySpanExporter, case: TracedRequestCase
) -> None:
    # A request that needs the database fails without it, and a failed request records its span too.
    TestClient(app, raise_server_exceptions=False).request(case.method, case.url)

    assert _request_span_urls(span_exporter) == [case.url]


def test_metrics_scrape_records_no_request_span(span_exporter: InMemorySpanExporter) -> None:
    response = TestClient(app).get("/metrics")

    assert response.status_code == 200
    assert _request_span_urls(span_exporter) == []
