from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml

from infrahub_testcontainers.container import InfrahubDockerCompose
from infrahub_testcontainers.otel_collector import (
    CONFIG_DIRECTORY,
    OVERRIDE_FILE,
    ExportCounts,
    OtelCollector,
    format_resource_attributes,
    normalize_otlp_endpoint,
    parse_export_counts,
    render_compose_override,
    render_export_counts,
)

if TYPE_CHECKING:
    from pathlib import Path

METRICS = """\
# HELP otelcol_exporter_sent_spans Number of spans successfully sent to destination.
otelcol_exporter_sent_spans{exporter="otlp/destination",server_address="sink",server_port="4317"} 120
otelcol_exporter_sent_spans{exporter="otlphttp/codspeed",url_path="/v1/traces"} 0
otelcol_exporter_send_failed_spans{exporter="otlphttp/codspeed",url_path="/v1/traces"} 15
otelcol_exporter_sent_log_records_total{exporter="otlp/destination"} 7
otelcol_exporter_send_failed_log_records{exporter="otlphttp/codspeed",url_path="/v1/logs"} 3
otelcol_exporter_queue_size{exporter="otlphttp/codspeed",data_type="traces"} 4
otelcol_process_uptime_seconds{service_name="otelcol-contrib"} 12
"""


class FakeCollector:
    """Stands in for a started Collector: only the network and the sample ratio reach the compose override."""

    network_name = "otel-network-42"
    sample_ratio = "1"


def test_the_export_counts_are_summed_by_exporter() -> None:
    counts = parse_export_counts(METRICS)
    assert counts["otlp/destination"] == ExportCounts(sent_spans=120, sent_log_records=7)
    assert counts["otlphttp/codspeed"] == ExportCounts(send_failed_spans=15, send_failed_log_records=3, queue_size=4)


def test_the_export_counts_have_a_row_per_exporter() -> None:
    report = render_export_counts(parse_export_counts(METRICS))
    assert "| `otlp/destination` | 120 | 0 | 7 | 0 |" in report
    assert "| `otlphttp/codspeed` | 0 | 15 | 0 | 3 |" in report
    assert render_export_counts({}) == "The Collector reported no exporter counters."


def test_the_resource_attributes_are_percent_encoded_and_skip_empty_values() -> None:
    value = format_resource_attributes({"a.filter": "TestA and not b, c=d", "b": ""})
    assert value == "a.filter=TestA%20and%20not%20b%2C%20c%3Dd"


def test_the_override_connects_the_services_to_the_network_of_the_collector() -> None:
    override = yaml.safe_load(render_compose_override(network_name="otel-7", sample_ratio="0.5"))
    assert override["networks"] == {"collector": {"external": True, "name": "otel-7"}}
    for service in ("infrahub-server", "task-worker"):
        # A service that lists a network leaves the default one, so it has to be listed too.
        assert override["services"][service]["networks"] == ["default", "collector"]
        environment = override["services"][service]["environment"]
        assert environment["INFRAHUB_TRACE_EXPORTER_ENDPOINT"] == "otel-collector:4317"
        assert environment["INFRAHUB_TRACE_SAMPLE_RATIO"] == "0.5"
        assert environment["INFRAHUB_TRACE_INSECURE"] == "true"
    # cAdvisor only needs to be reachable for the scraping.
    assert override["services"]["cadvisor"] == {"networks": ["default", "collector"]}


@pytest.mark.parametrize("deployment_type", [None, "cluster"])
def test_the_compose_directory_has_the_override_only_with_a_collector(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, deployment_type: str | None
) -> None:
    monkeypatch.delenv("INFRAHUB_TESTING_ENTERPRISE", raising=False)
    without = tmp_path / "without"
    without.mkdir()
    InfrahubDockerCompose.init(directory=without, version="1.0.0", deployment_type=deployment_type)
    assert not (without / OVERRIDE_FILE).exists()

    with_collector = tmp_path / "with"
    with_collector.mkdir()
    InfrahubDockerCompose.init(
        directory=with_collector,
        version="1.0.0",
        deployment_type=deployment_type,
        otel_collector=cast("OtelCollector", FakeCollector()),
    )
    override = yaml.safe_load((with_collector / OVERRIDE_FILE).read_text())
    assert override["networks"]["collector"]["name"] == "otel-network-42"
    compose = yaml.safe_load((with_collector / "docker-compose.yml").read_text())
    # The services that the override names exist in both compose files.
    assert set(override["services"]) <= set(compose["services"])


def test_the_compose_files_pass_the_sample_ratio_to_the_containers() -> None:
    for name in ("docker-compose.test.yml", "docker-compose-cluster.test.yml"):
        compose = yaml.safe_load((CONFIG_DIRECTORY.parent / name).read_text())
        for service in ("infrahub-server", "task-worker"):
            assert "INFRAHUB_TRACE_SAMPLE_RATIO" in compose["services"][service]["environment"]


def test_without_a_destination_the_collector_only_counts() -> None:
    assert OtelCollector().packaged_config_files() == ["collector.yaml", "debug.yaml"]


def test_the_destinations_choose_the_packaged_files(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODSPEED_OTEL_TOKEN", "token")
    collector = OtelCollector(
        otlp_endpoint="tracing.example.com:4317",
        codspeed=True,
        metrics_remote_write_endpoint="http://metrics.example.com/api/v1/write",
    )
    assert collector.packaged_config_files() == ["collector.yaml", "otlp.yaml", "codspeed.yaml", "metrics.yaml"]
    assert collector.environment() == {
        "INFRAHUB_TESTING_OTEL_OTLP_ENDPOINT": "tracing.example.com:4317",
        "INFRAHUB_TESTING_OTEL_OTLP_INSECURE": "false",
        "CODSPEED_OTEL_TOKEN": "token",
        "INFRAHUB_TESTING_OTEL_METRICS_REMOTE_WRITE_ENDPOINT": "http://metrics.example.com/api/v1/write",
    }
    for name in collector.packaged_config_files():
        assert (CONFIG_DIRECTORY / name).is_file()


def test_codspeed_without_its_token_is_left_out_with_a_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CODSPEED_OTEL_TOKEN", raising=False)
    collector = OtelCollector(codspeed=True)
    with pytest.warns(UserWarning, match="CODSPEED_OTEL_TOKEN is not set"):
        assert collector.packaged_config_files() == ["collector.yaml", "debug.yaml"]


def test_the_codspeed_file_has_no_metrics_pipeline() -> None:
    codspeed = yaml.safe_load((CONFIG_DIRECTORY / "codspeed.yaml").read_text())
    assert set(codspeed["service"]["pipelines"]) == {"traces/codspeed", "logs/codspeed"}
    metrics = yaml.safe_load((CONFIG_DIRECTORY / "metrics.yaml").read_text())
    exporters = metrics["service"]["pipelines"]["metrics"]["exporters"]
    assert exporters == ["prometheusremotewrite"]


@pytest.mark.parametrize(
    ("endpoint", "expected"),
    [
        ("tracing.example.com:4317", ("tracing.example.com:4317", None)),
        ("tracing.example.com", ("tracing.example.com:443", None)),
        ("https://tracing.example.com/grpc_traces", ("tracing.example.com:443", False)),
        ("https://tracing.example.com:4317/x", ("tracing.example.com:4317", False)),
        ("http://tracing.example.com", ("tracing.example.com:80", True)),
        ("tracing.example.com/grpc_traces", ("tracing.example.com:443", None)),
    ],
)
def test_an_otlp_endpoint_can_be_a_url(endpoint: str, expected: tuple[str, bool | None]) -> None:
    assert normalize_otlp_endpoint(endpoint) == expected


def test_the_collector_gets_the_host_and_port_of_a_url_endpoint() -> None:
    collector = OtelCollector(otlp_endpoint="https://tracing.example.com/grpc_traces")
    assert collector.environment() == {
        "INFRAHUB_TESTING_OTEL_OTLP_ENDPOINT": "tracing.example.com:443",
        "INFRAHUB_TESTING_OTEL_OTLP_INSECURE": "false",
    }
