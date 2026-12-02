from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx
import pytest
from opentelemetry.trace import SpanKind

from infrahub.server import app
from tests.helpers.trace import recorded_spans

if TYPE_CHECKING:
    from collections.abc import Iterator

    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


@pytest.fixture
def span_exporter(monkeypatch: pytest.MonkeyPatch) -> Iterator[InMemorySpanExporter]:
    """Record the spans of the application without its startup, so admission is turned off by hand."""
    monkeypatch.setattr(app.state, "admission_enabled", False, raising=False)
    with recorded_spans() as exporter:
        yield exporter


async def _send(method: str, url: str) -> httpx.Response:
    # A request that needs the database fails without it, and a failed request records its span too.
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport) as client:
        return await client.request(method, url)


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
async def test_request_with_metrics_elsewhere_in_its_url_records_a_request_span(
    span_exporter: InMemorySpanExporter, case: TracedRequestCase
) -> None:
    await _send(method=case.method, url=case.url)

    assert _request_span_urls(span_exporter) == [case.url]


@dataclass
class MetricsScrapeCase:
    name: str
    url: str


METRICS_SCRAPE_CASES: list[MetricsScrapeCase] = [
    MetricsScrapeCase(name="host_name", url="http://testserver/metrics"),
    MetricsScrapeCase(name="host_name_and_port", url="http://infrahub-server:8000/metrics"),
    MetricsScrapeCase(name="https", url="https://infrahub.example.com/metrics"),
    MetricsScrapeCase(name="ipv6_address_and_port", url="http://[::1]:8000/metrics"),
]


@pytest.mark.parametrize("case", [pytest.param(tc, id=tc.name) for tc in METRICS_SCRAPE_CASES])
async def test_metrics_scrape_records_no_request_span(
    span_exporter: InMemorySpanExporter, case: MetricsScrapeCase
) -> None:
    response = await _send(method="GET", url=case.url)

    assert response.status_code == 200
    assert _request_span_urls(span_exporter) == []
