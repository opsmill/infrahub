"""An OpenTelemetry Collector for the test stacks, started once per pytest session.

The Infrahub containers and the test process send their traces and logs (OTLP) to one Collector, which
sends them on to the destinations that the session turns on: an OTLP/gRPC backend, CodSpeed, or only a
count (see `otel-collector/`). The same Collector scrapes the metrics of the stack and writes them to a
Prometheus remote-write endpoint when one is set. Routing lives in the Collector configuration, not in
Infrahub or in the tests.

The Collector runs on a Docker network of its own. `InfrahubDockerCompose` writes a compose override file
that connects `infrahub-server`, `task-worker` and `cadvisor` to that network, so that

* the containers send to `otel-collector:4317` and need no port on the host, so sessions that share a host
  do not conflict, and
* the Collector reaches the services by name to scrape their metrics.

The Collector outlives the stacks, which a test class creates and removes one after the other, so the
test process can always send to it. The test process sends to a port that the Collector publishes on the host.
"""

from __future__ import annotations

import os
import re
import time
import urllib.request
import warnings
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

import pytest
from testcontainers.core.container import DockerContainer
from testcontainers.core.network import Network
from testcontainers.core.waiting_utils import wait_for_logs

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

DEFAULT_IMAGE = "ghcr.io/open-telemetry/opentelemetry-collector-releases/opentelemetry-collector-contrib:0.167.0"
CONFIG_DIRECTORY = Path(__file__).resolve().parent / "otel-collector"

# The hostname of the Collector on its network, and the ports of its receivers and of its own telemetry.
COLLECTOR_ALIAS = "otel-collector"
GRPC_PORT = 4317
HTTP_PORT = 4318
TELEMETRY_PORT = 8888

# The services that the compose override file connects to the network of the Collector.
CONNECTED_SERVICES = ("infrahub-server", "task-worker", "cadvisor")
TRACED_SERVICES = ("infrahub-server", "task-worker")
OVERRIDE_FILE = "docker-compose.override.yml"

STARTUP_TIMEOUT_SECONDS = 60
# The Collector sends what it holds when it stops, and the exporters retry until their own limit.
STOP_TIMEOUT_SECONDS = 60
QUEUE_DRAIN_TIMEOUT_SECONDS = 120.0

SAMPLE_RE = re.compile(r"^(?P<name>[a-zA-Z_:][a-zA-Z0-9_:]*)\{(?P<labels>[^}]*)\}\s+(?P<value>\S+)$")
LABEL_RE = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')
COUNTERS = {
    "sent_spans": "Spans sent",
    "send_failed_spans": "Spans failed",
    "sent_log_records": "Log records sent",
    "send_failed_log_records": "Log records failed",
}


@dataclass
class ExportCounts:
    """What an exporter of the Collector sent, and what failed."""

    sent_spans: int = 0
    send_failed_spans: int = 0
    sent_log_records: int = 0
    send_failed_log_records: int = 0
    queue_size: int = 0


def parse_export_counts(text: str) -> dict[str, ExportCounts]:
    """The counters of each exporter, from the Prometheus text of the Collector's own telemetry.

    Depending on the version, the Collector names a counter `otelcol_exporter_sent_spans` or adds `_total`.
    """
    values: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for line in text.splitlines():
        match = SAMPLE_RE.match(line.strip())
        if not match:
            continue
        labels = dict(LABEL_RE.findall(match["labels"]))
        exporter = labels.get("exporter")
        if exporter is None:
            continue
        name = match["name"].removeprefix("otelcol_exporter_").removesuffix("_total")
        if name in COUNTERS or name == "queue_size":
            values[exporter][name] += float(match["value"])
    return {
        exporter: ExportCounts(**{name: int(value) for name, value in counters.items()})
        for exporter, counters in values.items()
    }


def render_export_counts(counts: Mapping[str, ExportCounts]) -> str:
    """The counters as a Markdown table, one row per exporter."""
    if not counts:
        return "The Collector reported no exporter counters."
    lines = [
        "| Exporter | " + " | ".join(COUNTERS.values()) + " |",
        "|---|" + "---|" * len(COUNTERS),
    ]
    for exporter in sorted(counts):
        cells = [str(getattr(counts[exporter], name)) for name in COUNTERS]
        lines.append(f"| `{exporter}` | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def normalize_otlp_endpoint(endpoint: str) -> tuple[str, bool | None]:
    """The `host:port` of an OTLP/gRPC endpoint given as a URL or as `host[:port][/path]`, and whether it is plaintext.

    The gRPC exporter of the Collector needs `host:port`. The gRPC exporter of Infrahub reads a URL by keeping
    its host and port and dropping its path, and so does this function. A `http` scheme means no TLS, a `https`
    scheme means TLS, and the second value is None when the endpoint says nothing about it. Without a port the
    default port of the scheme applies (80 for `http`, 443 otherwise).
    """
    scheme, separator, rest = endpoint.partition("://")
    if not separator:
        scheme, rest = "", endpoint
    host_port = rest.split("/", maxsplit=1)[0]
    if ":" not in host_port:
        host_port = f"{host_port}:{80 if scheme == 'http' else 443}"
    insecure = None if not scheme else scheme == "http"
    return host_port, insecure


def format_resource_attributes(attributes: Mapping[str, str]) -> str:
    """The `key=value` pairs of OTEL_RESOURCE_ATTRIBUTES, with the values percent-encoded as its specification asks."""
    return ",".join(f"{name}={quote(str(value), safe='')}" for name, value in attributes.items() if value)


def render_compose_override(network_name: str, sample_ratio: str = "1") -> str:
    """The content of the compose override file that connects the services to the network of the Collector.

    Docker Compose reads `docker-compose.override.yml` next to the compose file when it is not given `-f`
    options, which `InfrahubDockerCompose` does not give. A service that lists a network leaves the default
    one, so the default network is listed too. The compose file does not set the sample ratio of the
    containers, and Infrahub records 10% of the traces by default: the override records them all.
    """
    traced = "".join(
        f"""  {service}:
    environment:
      INFRAHUB_TRACE_ENABLE: "true"
      INFRAHUB_TRACE_EXPORTER_TYPE: otlp
      INFRAHUB_TRACE_EXPORTER_PROTOCOL: grpc
      INFRAHUB_TRACE_EXPORTER_ENDPOINT: {COLLECTOR_ALIAS}:{GRPC_PORT}
      INFRAHUB_TRACE_INSECURE: "true"
      INFRAHUB_TRACE_SAMPLE_RATIO: "{sample_ratio}"
    networks:
      - default
      - collector
"""
        for service in TRACED_SERVICES
    )
    metrics_only = "".join(
        f"""  {service}:
    networks:
      - default
      - collector
"""
        for service in CONNECTED_SERVICES
        if service not in TRACED_SERVICES
    )
    return f"""---
services:
{traced}{metrics_only}
networks:
  collector:
    external: true
    name: "{network_name}"
"""


@dataclass
class OtelCollector:
    """The Collector container and its network. See the module description.

    `otlp_endpoint` (gRPC), `codspeed` and `metrics_remote_write_endpoint` turn on the destinations. Without
    a destination for the traces and the logs, the Collector only counts them. `config_files` are merged
    after the packaged ones, so that a test suite can add destinations of its own (the Collector merges the
    maps of the files and replaces their lists). `resource_attributes` are added to every span, log record
    and metric.
    """

    image: str = DEFAULT_IMAGE
    otlp_endpoint: str | None = None
    otlp_insecure: bool = False
    codspeed: bool = False
    metrics_remote_write_endpoint: str | None = None
    config_files: Sequence[Path] = ()
    resource_attributes: Mapping[str, str] = field(default_factory=dict)
    sample_ratio: str = "1"
    _network: Network | None = field(default=None, init=False, repr=False)
    _container: DockerContainer | None = field(default=None, init=False, repr=False)

    @property
    def codspeed_enabled(self) -> bool:
        """Whether the copy to CodSpeed is on: it needs the token that CodSpeed gave to the repository."""
        if not self.codspeed:
            return False
        if not os.environ.get("CODSPEED_OTEL_TOKEN"):
            warnings.warn("CODSPEED_OTEL_TOKEN is not set: the telemetry is not sent to CodSpeed.", stacklevel=2)
            return False
        return True

    def packaged_config_files(self) -> list[str]:
        """The names of the packaged files that this Collector loads, in the order of the merge."""
        files = ["collector.yaml"]
        has_destination = False
        if self.otlp_endpoint:
            files.append("otlp.yaml")
            has_destination = True
        if self.codspeed_enabled:
            files.append("codspeed.yaml")
            has_destination = True
        if not has_destination:
            files.append("debug.yaml")
        if self.metrics_remote_write_endpoint:
            files.append("metrics.yaml")
        return files

    def environment(self) -> dict[str, str]:
        """The environment variables of the container, which the configuration files read."""
        environment = {}
        if self.otlp_endpoint:
            host_port, endpoint_insecure = normalize_otlp_endpoint(self.otlp_endpoint)
            insecure = self.otlp_insecure if endpoint_insecure is None else endpoint_insecure
            environment["INFRAHUB_TESTING_OTEL_OTLP_ENDPOINT"] = host_port
            environment["INFRAHUB_TESTING_OTEL_OTLP_INSECURE"] = "true" if insecure else "false"
        if self.codspeed_enabled:
            environment["CODSPEED_OTEL_TOKEN"] = os.environ["CODSPEED_OTEL_TOKEN"]
        if self.metrics_remote_write_endpoint:
            environment["INFRAHUB_TESTING_OTEL_METRICS_REMOTE_WRITE_ENDPOINT"] = self.metrics_remote_write_endpoint
        if self.resource_attributes:
            environment["OTEL_RESOURCE_ATTRIBUTES"] = format_resource_attributes(self.resource_attributes)
        return environment

    @property
    def network_name(self) -> str:
        if self._network is None:
            raise RuntimeError("The Collector is not started")
        return str(self._network.name)

    @property
    def container_endpoint(self) -> str:
        """Where the Infrahub containers send their traces (gRPC), on the network of the Collector."""
        return f"{COLLECTOR_ALIAS}:{GRPC_PORT}"

    def _published_port(self, port: int) -> str:
        if self._container is None:
            raise RuntimeError("The Collector is not started")
        return f"{self._container.get_container_host_ip()}:{self._container.get_exposed_port(port)}"

    @property
    def http_endpoint(self) -> str:
        """Where the test process sends its traces and logs (OTLP over HTTP), on the host."""
        return f"http://{self._published_port(HTTP_PORT)}"

    @property
    def telemetry_url(self) -> str:
        return f"http://{self._published_port(TELEMETRY_PORT)}/metrics"

    def start(self) -> None:
        """Create the network and start the Collector. Testcontainers' reaper removes both if the process dies."""
        self._network = Network()
        self._network.create()
        container = (
            DockerContainer(self.image)
            .with_network(self._network)
            .with_network_aliases(COLLECTOR_ALIAS)
            .with_exposed_ports(HTTP_PORT, TELEMETRY_PORT)
            .with_volume_mapping(str(CONFIG_DIRECTORY), "/etc/otelcol/packaged", "ro")
        )
        configs = [f"--config=/etc/otelcol/packaged/{name}" for name in self.packaged_config_files()]
        for index, path in enumerate(self.config_files):
            target = f"/etc/otelcol/extra/{index}-{Path(path).name}"
            container = container.with_volume_mapping(str(Path(path).resolve()), target, "ro")
            configs.append(f"--config={target}")
        for name, value in self.environment().items():
            container = container.with_env(name, value)
        self._container = container.with_command(" ".join(configs))
        try:
            self._container.start()
            wait_for_logs(self._container, "Everything is ready", timeout=STARTUP_TIMEOUT_SECONDS)
        except Exception:
            self.stop(flush=False)
            raise

    def export_counts(self) -> dict[str, ExportCounts]:
        with urllib.request.urlopen(self.telemetry_url, timeout=30) as response:  # noqa: S310
            return parse_export_counts(response.read().decode())

    def wait_for_empty_queues(self, timeout: float = QUEUE_DRAIN_TIMEOUT_SECONDS, interval: float = 2.0) -> None:
        """Wait until the exporters hold nothing to send, or until the timeout.

        The batch processors send after a short delay, so the wait starts with a pause.
        """
        deadline = time.monotonic() + timeout
        time.sleep(interval)
        while time.monotonic() < deadline:
            if not any(counts.queue_size for counts in self.export_counts().values()):
                return
            time.sleep(interval)

    def stop(self, *, flush: bool = True) -> None:
        """Send what the Collector still holds, stop it and remove its network."""
        container, network = self._container, self._network
        self._container = self._network = None
        if container is not None:
            wrapped = container.get_wrapped_container()
            try:
                if flush and wrapped is not None:
                    wrapped.stop(timeout=STOP_TIMEOUT_SECONDS)
            finally:
                container.stop(force=True)
        if network is not None:
            network.remove()


# Where the pytest session keeps its Collector, for the `otel_collector` fixture.
OTEL_COLLECTOR = pytest.StashKey[OtelCollector]()
