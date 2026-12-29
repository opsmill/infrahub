from __future__ import annotations

import pytest

from infrahub_testcontainers.otel_collector import OTEL_COLLECTOR
from infrahub_testcontainers.otel_session import collector_from_config, parse_resource_attributes

pytest_plugins = ["pytester"]

OTEL_VARIABLES = (
    "INFRAHUB_TESTING_OTEL",
    "INFRAHUB_TESTING_OTEL_IMAGE",
    "INFRAHUB_TESTING_OTEL_OTLP_ENDPOINT",
    "INFRAHUB_TESTING_OTEL_OTLP_INSECURE",
    "INFRAHUB_TESTING_OTEL_CODSPEED",
    "INFRAHUB_TESTING_OTEL_METRICS_REMOTE_WRITE_ENDPOINT",
    "INFRAHUB_TESTING_OTEL_CONFIG",
    "INFRAHUB_TESTING_OTEL_RESOURCE_ATTRIBUTES",
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in OTEL_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def test_nothing_turns_the_collector_on_by_default(pytester: pytest.Pytester) -> None:
    assert collector_from_config(pytester.parseconfig()) is None


@pytest.mark.parametrize(
    "arguments",
    [
        ["--otel"],
        ["--otel-otlp-endpoint=tracing.example.com:4317"],
        ["--otel-codspeed"],
        ["--otel-metrics-remote-write-endpoint=http://metrics.example.com/api/v1/write"],
    ],
)
def test_an_option_turns_the_collector_on(pytester: pytest.Pytester, arguments: list[str]) -> None:
    assert collector_from_config(pytester.parseconfig(*arguments)) is not None


def test_an_environment_variable_turns_a_destination_on(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INFRAHUB_TESTING_OTEL_OTLP_ENDPOINT", "tracing.example.com:4317")
    monkeypatch.setenv("INFRAHUB_TESTING_OTEL_OTLP_INSECURE", "true")
    collector = collector_from_config(pytester.parseconfig())
    assert collector is not None
    assert collector.otlp_endpoint == "tracing.example.com:4317"
    assert collector.otlp_insecure is True


def test_the_resource_attributes_come_from_the_environment_and_the_options(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INFRAHUB_TESTING_OTEL_RESOURCE_ATTRIBUTES", "a=1,filter=x%20and%20y")
    config = pytester.parseconfig("--otel", "--otel-resource-attribute=b=2", "--otel-resource-attribute=a=3")
    collector = collector_from_config(config)
    assert collector is not None
    assert dict(collector.resource_attributes) == {"a": "3", "filter": "x and y", "b": "2"}


def test_a_resource_attribute_needs_a_value() -> None:
    with pytest.raises(pytest.UsageError, match="KEY=VALUE"):
        parse_resource_attributes(["novalue"])


def test_the_fixture_has_no_collector_when_the_session_did_not_start_one(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(
        """
        from infrahub_testcontainers.helpers import TestInfrahubDocker

        class TestCollector(TestInfrahubDocker):
            def test_none(self, otel_collector):
                assert otel_collector is None
        """
    )
    pytester.runpytest_inprocess().assert_outcomes(passed=1)
    assert OTEL_COLLECTOR is not None
