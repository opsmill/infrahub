from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub_testcontainers import container
from infrahub_testcontainers.container import InfrahubDockerCompose

if TYPE_CHECKING:
    from pathlib import Path

LICENSE_AGREEMENT_ERROR = (
    "INFRAHUB_TESTING_LICENSE_AGREEMENT is not set: an Infrahub Enterprise test stack requires it, because "
    "Infrahub Enterprise needs an accepted license agreement to start; set it before creating the stack"
)


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every variable the stack reads, so a value set in the shell cannot change what the tests assert."""
    for name in list(os.environ):
        if name.startswith("INFRAHUB_TESTING_") or name in container.PROJECT_ENV_VARIABLES:
            monkeypatch.delenv(name)


def read_env_file(directory: Path) -> dict[str, str]:
    lines = (directory / ".env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines)


@dataclass
class MissingLicenseAgreementCase:
    name: str
    license_agreement: str | None


MISSING_LICENSE_AGREEMENT_CASES = [
    MissingLicenseAgreementCase(name="unset", license_agreement=None),
    MissingLicenseAgreementCase(name="empty", license_agreement=""),
    MissingLicenseAgreementCase(name="whitespace", license_agreement="  "),
]


@pytest.mark.parametrize("case", MISSING_LICENSE_AGREEMENT_CASES, ids=lambda case: case.name)
def test_enterprise_stack_without_license_agreement_is_refused_before_any_file_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: MissingLicenseAgreementCase
) -> None:
    monkeypatch.setenv("INFRAHUB_TESTING_ENTERPRISE", "1")
    if case.license_agreement is not None:
        monkeypatch.setenv("INFRAHUB_TESTING_LICENSE_AGREEMENT", case.license_agreement)

    with pytest.raises(ValueError, match=f"^{LICENSE_AGREEMENT_ERROR}$"):
        InfrahubDockerCompose.init(directory=tmp_path, version="1.0.0")

    assert list(tmp_path.iterdir()) == []


def test_enterprise_stack_writes_the_license_agreement_to_the_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INFRAHUB_TESTING_ENTERPRISE", "1")
    monkeypatch.setenv("INFRAHUB_TESTING_LICENSE_AGREEMENT", "accepted-value")

    compose = InfrahubDockerCompose.init(directory=tmp_path, version="1.0.0")

    assert read_env_file(tmp_path)["INFRAHUB_TESTING_LICENSE_AGREEMENT"] == "accepted-value"
    assert compose.get_env_var("INFRAHUB_TESTING_LICENSE_AGREEMENT") == "accepted-value"
    assert (tmp_path / "docker-compose.yml").exists()


def test_community_stack_starts_without_license_agreement(tmp_path: Path) -> None:
    InfrahubDockerCompose.init(directory=tmp_path, version="1.0.0")

    env_file = read_env_file(tmp_path)
    assert env_file["INFRAHUB_TESTING_DOCKER_IMAGE"] == "registry.opsmill.io/opsmill/infrahub"
    assert "INFRAHUB_TESTING_LICENSE_AGREEMENT" not in env_file
    assert (tmp_path / "docker-compose.yml").exists()


def test_later_stack_without_license_agreement_does_not_reuse_an_earlier_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    monkeypatch.setenv("INFRAHUB_TESTING_LICENSE_AGREEMENT", "accepted-value")
    InfrahubDockerCompose.init(directory=first, version="1.0.0")
    monkeypatch.delenv("INFRAHUB_TESTING_LICENSE_AGREEMENT")

    InfrahubDockerCompose.init(directory=second, version="1.0.0")

    assert read_env_file(first)["INFRAHUB_TESTING_LICENSE_AGREEMENT"] == "accepted-value"
    assert "INFRAHUB_TESTING_LICENSE_AGREEMENT" not in read_env_file(second)


def test_later_community_stack_does_not_reuse_the_enterprise_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    defaults = dict(container.PROJECT_ENV_VARIABLES)
    enterprise, community = tmp_path / "enterprise", tmp_path / "community"
    enterprise.mkdir()
    community.mkdir()
    monkeypatch.setenv("INFRAHUB_TESTING_ENTERPRISE", "1")
    monkeypatch.setenv("INFRAHUB_TESTING_LICENSE_AGREEMENT", "accepted-value")
    InfrahubDockerCompose.init(directory=enterprise, version="1.0.0")
    monkeypatch.delenv("INFRAHUB_TESTING_ENTERPRISE")
    monkeypatch.delenv("INFRAHUB_TESTING_LICENSE_AGREEMENT")

    InfrahubDockerCompose.init(directory=community, version="2.0.0")

    community_env = read_env_file(community)
    shared_names = (
        "INFRAHUB_TESTING_DOCKER_IMAGE",
        "INFRAHUB_TESTING_DOCKER_ENTRYPOINT",
        "INFRAHUB_TESTING_WORKFLOW_DEFAULT_WORKER_TYPE",
        "NEO4J_DOCKER_IMAGE",
    )
    assert {name: community_env[name] for name in shared_names} == {name: defaults[name] for name in shared_names}
    assert community_env["INFRAHUB_TESTING_IMAGE_VERSION"] == "2.0.0"
    assert "INFRAHUB_TESTING_LICENSE_AGREEMENT" not in community_env
    assert defaults == container.PROJECT_ENV_VARIABLES
