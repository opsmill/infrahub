"""The OpenTelemetry Collector of a pytest session: the options that turn it on, its start and its stop.

Turn it on with `--otel`, or by setting a destination: `--otel-otlp-endpoint` (an OTLP/gRPC backend),
`--otel-codspeed` (a copy to CodSpeed, with the token in CODSPEED_OTEL_TOKEN), or
`--otel-metrics-remote-write-endpoint` (the metrics of the stack, to a Prometheus remote-write endpoint).
Every option has an environment variable, so that a CI job turns a destination on or off with one variable.

The session starts the Collector before the first test, so that the spans of every test have a destination,
and stops it after the last stack is down, which sends what it still holds. The pytest-xdist controller
starts nothing: each worker runs its own Collector, because the services of a stack have fixed names.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import unquote

import pytest

from .otel_collector import DEFAULT_IMAGE, OTEL_COLLECTOR, OtelCollector, render_export_counts

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

SUMMARY = pytest.StashKey[str]()

ENV_ENABLE = "INFRAHUB_TESTING_OTEL"
ENV_IMAGE = "INFRAHUB_TESTING_OTEL_IMAGE"
ENV_OTLP_ENDPOINT = "INFRAHUB_TESTING_OTEL_OTLP_ENDPOINT"
ENV_OTLP_INSECURE = "INFRAHUB_TESTING_OTEL_OTLP_INSECURE"
ENV_CODSPEED = "INFRAHUB_TESTING_OTEL_CODSPEED"
ENV_METRICS_ENDPOINT = "INFRAHUB_TESTING_OTEL_METRICS_REMOTE_WRITE_ENDPOINT"
ENV_CONFIG = "INFRAHUB_TESTING_OTEL_CONFIG"
ENV_RESOURCE_ATTRIBUTES = "INFRAHUB_TESTING_OTEL_RESOURCE_ATTRIBUTES"
TRUE_VALUES = {"1", "true", "yes", "on"}


def env_flag(name: str, environ: Mapping[str, str] | None = None) -> bool:
    return (environ if environ is not None else os.environ).get(name, "").strip().lower() in TRUE_VALUES


def add_options(group: pytest.OptionGroup) -> None:
    group.addoption(
        "--otel",
        action="store_true",
        dest="infrahub_otel",
        default=env_flag(ENV_ENABLE),
        help=f"Start an OpenTelemetry Collector for the session (environment variable {ENV_ENABLE})",
    )
    group.addoption(
        "--otel-image",
        action="store",
        dest="infrahub_otel_image",
        default=os.environ.get(ENV_IMAGE) or DEFAULT_IMAGE,
        metavar="IMAGE",
        help=f"Image of the Collector, which must include the contrib components (default: {DEFAULT_IMAGE})",
    )
    group.addoption(
        "--otel-otlp-endpoint",
        action="store",
        dest="infrahub_otel_otlp_endpoint",
        default=os.environ.get(ENV_OTLP_ENDPOINT) or None,
        metavar="HOST:PORT|URL",
        help="Send the traces and the logs to this OTLP/gRPC endpoint, as host:port or as a URL whose host and port "
        "are kept (turns the Collector on)",
    )
    group.addoption(
        "--otel-otlp-insecure",
        action="store_true",
        dest="infrahub_otel_otlp_insecure",
        default=env_flag(ENV_OTLP_INSECURE),
        help="Connect to the OTLP endpoint without TLS",
    )
    group.addoption(
        "--otel-codspeed",
        action="store_true",
        dest="infrahub_otel_codspeed",
        default=env_flag(ENV_CODSPEED),
        help="Also send a copy of the traces and the logs to CodSpeed, with the token of CODSPEED_OTEL_TOKEN "
        "(turns the Collector on)",
    )
    group.addoption(
        "--otel-metrics-remote-write-endpoint",
        action="store",
        dest="infrahub_otel_metrics_endpoint",
        default=os.environ.get(ENV_METRICS_ENDPOINT) or None,
        metavar="URL",
        help="Write the metrics of the stack to this Prometheus remote-write endpoint (turns the Collector on)",
    )
    group.addoption(
        "--otel-config",
        action="append",
        dest="infrahub_otel_config",
        default=[path for path in os.environ.get(ENV_CONFIG, "").split(os.pathsep) if path],
        metavar="FILE",
        help=f"Add a Collector configuration file, merged after the packaged ones (repeat it; {ENV_CONFIG} "
        f"takes a list separated by {os.pathsep!r})",
    )
    group.addoption(
        "--otel-resource-attribute",
        action="append",
        dest="infrahub_otel_resource_attributes",
        default=[],
        metavar="KEY=VALUE",
        help=f"Add a resource attribute to everything the Collector sends (repeat it; {ENV_RESOURCE_ATTRIBUTES} "
        "takes `key=value` pairs separated by commas, with percent-encoded values)",
    )


def parse_resource_attributes(pairs: list[str], environment_value: str = "") -> dict[str, str]:
    """The attributes of `--otel-resource-attribute` options, over those of the environment variable."""
    attributes: dict[str, str] = {}
    for pair in [*(part for part in environment_value.split(",") if part), *pairs]:
        name, separator, value = pair.partition("=")
        if not separator or not name.strip():
            raise pytest.UsageError(f"--otel-resource-attribute expects KEY=VALUE, got {pair!r}")
        attributes[name.strip()] = value
    return attributes


def collector_from_config(config: pytest.Config) -> OtelCollector | None:
    """The Collector that the options ask for, or None when nothing turns it on."""
    otlp_endpoint = config.getoption("infrahub_otel_otlp_endpoint")
    codspeed = config.getoption("infrahub_otel_codspeed")
    metrics_endpoint = config.getoption("infrahub_otel_metrics_endpoint")
    if not (config.getoption("infrahub_otel") or otlp_endpoint or codspeed or metrics_endpoint):
        return None
    environment_attributes = os.environ.get(ENV_RESOURCE_ATTRIBUTES, "")
    attributes = {name: unquote(value) for name, value in parse_resource_attributes([], environment_attributes).items()}
    attributes.update(parse_resource_attributes(config.getoption("infrahub_otel_resource_attributes")))
    return OtelCollector(
        image=config.getoption("infrahub_otel_image"),
        otlp_endpoint=otlp_endpoint,
        otlp_insecure=config.getoption("infrahub_otel_otlp_insecure"),
        codspeed=codspeed,
        metrics_remote_write_endpoint=metrics_endpoint,
        config_files=[Path(path) for path in config.getoption("infrahub_otel_config")],
        resource_attributes=attributes,
    )


def is_xdist_controller(config: pytest.Config) -> bool:
    return config.pluginmanager.hasplugin("dsession") and not hasattr(config, "workerinput")


def start_collector(config: pytest.Config, on_started: Callable[[OtelCollector], None] | None = None) -> None:
    """Start the Collector that the options ask for, if any, and keep it in the config of the session."""
    if is_xdist_controller(config):
        return
    collector = collector_from_config(config)
    if collector is None:
        return
    collector.start()
    config.stash[OTEL_COLLECTOR] = collector
    if on_started is not None:
        on_started(collector)


def stop_collector(config: pytest.Config, before_stop: Callable[[], None] | None = None) -> None:
    """Send what the session still holds to the Collector, record its export counts and stop it.

    The stacks of the test classes are down by now, so their containers have sent their last spans.
    """
    collector = config.stash.get(OTEL_COLLECTOR, None)
    if collector is None:
        return
    del config.stash[OTEL_COLLECTOR]
    try:
        if before_stop is not None:
            before_stop()
        collector.wait_for_empty_queues()
        config.stash[SUMMARY] = render_export_counts(collector.export_counts())
    except OSError as error:
        config.stash[SUMMARY] = f"The export counts of the Collector are not available: {error}"
    finally:
        collector.stop()
    if summary_file := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary_file).open("a", encoding="utf-8") as handle:
            handle.write(f"## Telemetry exported by the Collector\n\n{config.stash[SUMMARY]}\n")


def terminal_summary(terminalreporter: object, config: pytest.Config) -> None:
    summary = config.stash.get(SUMMARY, None)
    if summary is not None:
        terminalreporter.write_sep("-", "OpenTelemetry Collector exports")  # type: ignore[attr-defined]
        terminalreporter.write_line(summary)  # type: ignore[attr-defined]
