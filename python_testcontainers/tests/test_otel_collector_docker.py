"""Tests that start the OpenTelemetry Collector. They are skipped when Docker is not usable."""

from __future__ import annotations

import json
import shutil
import subprocess  # noqa: S404
import time
from typing import TYPE_CHECKING

import httpx
import pytest

from infrahub_testcontainers.otel_collector import CONFIG_DIRECTORY, DEFAULT_IMAGE, OtelCollector

if TYPE_CHECKING:
    from collections.abc import Iterator


def docker_is_usable() -> bool:
    docker = shutil.which("docker")
    if docker is None:
        return False
    return subprocess.run([docker, "info"], capture_output=True, check=False).returncode == 0  # noqa: S603


pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="Docker is not usable")

CONFIG_COMBINATIONS = [
    ["collector.yaml", "debug.yaml"],
    ["collector.yaml", "otlp.yaml"],
    ["collector.yaml", "otlp.yaml", "codspeed.yaml", "metrics.yaml"],
    ["collector.yaml", "debug.yaml", "metrics.yaml"],
]
CONFIG_ENVIRONMENT = {
    "INFRAHUB_TESTING_OTEL_OTLP_ENDPOINT": "tracing.example.com:4317",
    "INFRAHUB_TESTING_OTEL_OTLP_INSECURE": "true",
    "CODSPEED_OTEL_TOKEN": "not-a-token",
    "INFRAHUB_TESTING_OTEL_METRICS_REMOTE_WRITE_ENDPOINT": "http://metrics.example.com/api/v1/write",
}


@pytest.mark.parametrize(
    "files", CONFIG_COMBINATIONS, ids=lambda files: "+".join(name.removesuffix(".yaml") for name in files)
)
def test_the_packaged_files_make_a_valid_configuration(files: list[str]) -> None:
    command = ["docker", "run", "--rm", "-v", f"{CONFIG_DIRECTORY}:/c:ro"]
    for name, value in CONFIG_ENVIRONMENT.items():
        command += ["-e", f"{name}={value}"]
    command += [DEFAULT_IMAGE, "validate", *(f"--config=/c/{name}" for name in files)]
    result = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    assert result.returncode == 0, result.stderr


@pytest.fixture
def collector() -> Iterator[OtelCollector]:
    collector = OtelCollector(resource_attributes={"infrahub.test.run": "1"})
    collector.start()
    try:
        yield collector
    finally:
        collector.stop()


def test_the_collector_counts_what_the_test_process_sends(collector: OtelCollector) -> None:
    now = time.time_ns()
    span = {
        "traceId": "5b8efff798038103d269b633813fc60c",
        "spanId": "eee19b7ec3c1b174",
        "name": "test",
        "kind": 1,
        "startTimeUnixNano": str(now - 1_000_000),
        "endTimeUnixNano": str(now),
    }
    payload = {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "tests"}}]},
                "scopeSpans": [{"spans": [span]}],
            }
        ]
    }
    response = httpx.post(
        f"{collector.http_endpoint}/v1/traces",
        content=json.dumps(payload),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == httpx.codes.OK

    collector.wait_for_empty_queues(timeout=30)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and collector.export_counts().get("debug") is None:
        time.sleep(1)
    assert collector.export_counts()["debug"].sent_spans == 1
    assert collector.container_endpoint == "otel-collector:4317"
