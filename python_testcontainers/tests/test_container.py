from __future__ import annotations

import re
import subprocess  # noqa: S404
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from testcontainers.core.config import testcontainers_config

from infrahub_testcontainers import container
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


@dataclass
class BrokerCase:
    name: str
    environment: dict[str, str]
    expected: dict[str, str]


@pytest.mark.parametrize(
    "case",
    [
        BrokerCase(
            name="default",
            environment={},
            expected={
                "INFRAHUB_TESTING_BROKER_DRIVER": "rabbitmq",
                "INFRAHUB_TESTING_BROKER_ADDRESS": "message-queue",
                "INFRAHUB_TESTING_BROKER_USERNAME": "infrahub",
                "INFRAHUB_TESTING_BROKER_PASSWORD": "infrahub",
            },
        ),
        BrokerCase(
            name="redis_driver",
            environment={"INFRAHUB_TESTING_BROKER_DRIVER": "redis"},
            expected={
                "INFRAHUB_TESTING_BROKER_DRIVER": "redis",
                "INFRAHUB_TESTING_BROKER_ADDRESS": "cache",
                "INFRAHUB_TESTING_BROKER_USERNAME": "",
                "INFRAHUB_TESTING_BROKER_PASSWORD": "",
            },
        ),
        BrokerCase(
            name="redis_driver_with_broker_address",
            environment={"INFRAHUB_TESTING_BROKER_DRIVER": "redis", "INFRAHUB_TESTING_BROKER_ADDRESS": "broker"},
            expected={"INFRAHUB_TESTING_BROKER_DRIVER": "redis", "INFRAHUB_TESTING_BROKER_ADDRESS": "broker"},
        ),
        BrokerCase(
            name="redis_driver_with_broker_credentials",
            environment={
                "INFRAHUB_TESTING_BROKER_DRIVER": "redis",
                "INFRAHUB_TESTING_BROKER_USERNAME": "infrahub",
                "INFRAHUB_TESTING_BROKER_PASSWORD": "s3cret",
            },
            expected={"INFRAHUB_TESTING_BROKER_USERNAME": "infrahub", "INFRAHUB_TESTING_BROKER_PASSWORD": "s3cret"},
        ),
    ],
    ids=lambda case: case.name,
)
def test_env_file_selects_the_broker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: BrokerCase) -> None:
    # Creating the env file records the image version in the module-level variables, so each case gets its own copy.
    monkeypatch.setattr(container, "PROJECT_ENV_VARIABLES", dict(container.PROJECT_ENV_VARIABLES))
    for name in (
        "INFRAHUB_TESTING_BROKER_DRIVER",
        "INFRAHUB_TESTING_BROKER_ADDRESS",
        "INFRAHUB_TESTING_BROKER_USERNAME",
        "INFRAHUB_TESTING_BROKER_PASSWORD",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in case.environment.items():
        monkeypatch.setenv(name, value)

    env_file = InfrahubDockerCompose(context=tmp_path).create_env_file(directory=tmp_path, version="1.0.0")

    variables = dict(line.split("=", 1) for line in env_file.read_text(encoding="utf-8").splitlines())
    assert {name: variables[name] for name in case.expected} == case.expected


@dataclass
class BrokerServicesCase:
    name: str
    deployment_type: str | None
    environment: dict[str, str]
    starts_rabbitmq: bool


CLUSTER_DATABASE_LIMITS = {"INFRAHUB_TESTING_DB_CPU_LIMIT": "0.0", "INFRAHUB_TESTING_DB_MEMORY_LIMIT": "0"}


@pytest.mark.parametrize(
    "case",
    [
        BrokerServicesCase(name="default", deployment_type=None, environment={}, starts_rabbitmq=True),
        BrokerServicesCase(
            name="redis_driver",
            deployment_type=None,
            environment={"INFRAHUB_TESTING_BROKER_DRIVER": "redis"},
            starts_rabbitmq=False,
        ),
        BrokerServicesCase(
            name="cluster_default", deployment_type="cluster", environment=CLUSTER_DATABASE_LIMITS, starts_rabbitmq=True
        ),
        BrokerServicesCase(
            name="cluster_redis_driver",
            deployment_type="cluster",
            environment={**CLUSTER_DATABASE_LIMITS, "INFRAHUB_TESTING_BROKER_DRIVER": "redis"},
            starts_rabbitmq=False,
        ),
    ],
    ids=lambda case: case.name,
)
def test_stack_starts_rabbitmq_only_for_the_rabbitmq_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: BrokerServicesCase
) -> None:
    monkeypatch.setattr(container, "PROJECT_ENV_VARIABLES", dict(container.PROJECT_ENV_VARIABLES))
    for name in ("INFRAHUB_TESTING_BROKER_DRIVER", "INFRAHUB_TESTING_BROKER_ADDRESS", "COMPOSE_PROFILES"):
        monkeypatch.delenv(name, raising=False)
    for name, value in case.environment.items():
        monkeypatch.setenv(name, value)
    compose = InfrahubDockerCompose.init(directory=tmp_path, version="1.0.0", deployment_type=case.deployment_type)

    services = compose.get_config()["services"]

    assert ("message-queue" in services) is case.starts_rabbitmq
