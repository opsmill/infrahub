from __future__ import annotations

import re
import subprocess  # noqa: S404
from typing import TYPE_CHECKING

import pytest
import yaml
from testcontainers.core.config import testcontainers_config
from testcontainers.core.exceptions import ContainerIsNotRunning

from infrahub_testcontainers.container import InfrahubDockerCompose
from infrahub_testcontainers.reaper import ComposeProjectReaper

if TYPE_CHECKING:
    import socket
    from pathlib import Path

ACKNOWLEDGEMENT_TIMEOUT_SECONDS = 1.0


class RefusingConnector:
    """Records each connection attempt to Ryuk and refuses it."""

    def __init__(self) -> None:
        self.attempts = 0

    def __call__(self) -> socket.socket:
        self.attempts += 1
        raise ConnectionRefusedError


def build_compose(tmp_path: Path, project_name: str | None, connector: RefusingConnector) -> InfrahubDockerCompose:
    return InfrahubDockerCompose(
        context=tmp_path,
        project_name=project_name,
        # `false` stands in for the docker binary so that reaching the compose command fails without Docker.
        docker_command_path="false",
        compose_project_reaper=ComposeProjectReaper(
            connect=connector, acknowledgement_timeout=ACKNOWLEDGEMENT_TIMEOUT_SECONDS
        ),
    )


@pytest.mark.parametrize("start_method", ["start", "start_container"])
def test_starting_fails_with_the_ryuk_opt_out_when_ryuk_refuses_the_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, start_method: str
) -> None:
    monkeypatch.setattr(testcontainers_config, "ryuk_disabled", False)
    connector = RefusingConnector()
    compose = build_compose(tmp_path=tmp_path, project_name="infrahub-test-1a2b3c4d", connector=connector)
    start_arguments = {"service_name": "database"} if start_method == "start_container" else {}

    with pytest.raises(RuntimeError) as exc_info:
        getattr(compose, start_method)(**start_arguments)

    assert str(exc_info.value) == (
        "Could not register the compose project infrahub-test-1a2b3c4d with Ryuk, the testcontainers cleanup "
        "container; set TESTCONTAINERS_RYUK_DISABLED=true to start the stack without it"
    )
    assert isinstance(exc_info.value.__cause__, ConnectionRefusedError)
    assert connector.attempts == 1


@pytest.mark.parametrize(
    ("ryuk_disabled", "project_name"),
    [
        pytest.param(True, "infrahub-test-1a2b3c4d", id="ryuk_disabled"),
        pytest.param(False, None, id="no_project_name"),
    ],
)
def test_start_skips_the_ryuk_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, ryuk_disabled: bool, project_name: str | None
) -> None:
    monkeypatch.setattr(testcontainers_config, "ryuk_disabled", ryuk_disabled)
    connector = RefusingConnector()
    compose = build_compose(tmp_path=tmp_path, project_name=project_name, connector=connector)

    with pytest.raises(subprocess.CalledProcessError, match=re.escape("'false', 'compose'")):
        compose.start()

    assert connector.attempts == 0


class StackWithoutMonitoring(InfrahubDockerCompose):
    """Publishes a port for each service except the monitoring ones, which have no container."""

    def get_service_port(self, service_name: str | None = None, port: int | None = None) -> int | None:
        if service_name in {"scraper", "cadvisor"}:
            message = f"{service_name} is not running in the compose context"
            raise ContainerIsNotRunning(message)
        return port


def test_services_port_leaves_out_the_monitoring_services_that_are_turned_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INFRAHUB_TESTING_MONITORING_REPLICAS", "0")
    compose = StackWithoutMonitoring.init(directory=tmp_path, version="local")

    assert compose.get_services_port() == {"server": 8000, "task-manager": 4200, "database": 7687}


def test_services_port_reports_a_monitoring_service_that_should_run_but_does_not(tmp_path: Path) -> None:
    compose = StackWithoutMonitoring.init(directory=tmp_path, version="local")

    with pytest.raises(ContainerIsNotRunning, match=r"^scraper is not running in the compose context$"):
        compose.get_services_port()


@pytest.mark.parametrize("deployment_type", [None, "cluster"])
def test_one_variable_turns_off_both_monitoring_services(tmp_path: Path, deployment_type: str | None) -> None:
    InfrahubDockerCompose.init(directory=tmp_path, version="local", deployment_type=deployment_type)

    services = yaml.safe_load((tmp_path / "docker-compose.yml").read_text(encoding="utf-8"))["services"]

    assert services["scraper"]["deploy"]["replicas"] == "${INFRAHUB_TESTING_MONITORING_REPLICAS:-1}"
    assert services["cadvisor"]["deploy"]["replicas"] == "${INFRAHUB_TESTING_MONITORING_REPLICAS:-1}"
