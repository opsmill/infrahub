from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from testcontainers.core.exceptions import ContainerIsNotRunning

from infrahub_testcontainers import container as container_module
from infrahub_testcontainers.container import InfrahubDockerCompose

if TYPE_CHECKING:
    from pathlib import Path


class StopAfterStartError(Exception):
    def __init__(self, service_name: str, command: list[str]) -> None:
        super().__init__(f"{service_name}: {' '.join(command)}")


def test_cluster_database_restore_starts_stopped_database_containers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    compose = InfrahubDockerCompose.__new__(InfrahubDockerCompose)
    compose.context = tmp_path
    compose.deployment_type = "cluster"
    compose.env_vars = {
        "INFRAHUB_TESTING_LOCAL_DB_BACKUP_DIRECTORY": "backups",
        "INFRAHUB_TESTING_INTERNAL_DB_BACKUP_DIRECTORY": "/backups",
        "NEO4J_DOCKER_IMAGE": "neo4j:2026.05.0-enterprise",
    }
    compose.external_backup_dir.mkdir(parents=True)

    def _get_container(service_name: str) -> None:
        if service_name == "database-core3":
            raise ContainerIsNotRunning(service_name)

    started_services: list[str | list[str]] = []

    def _start_container(service_name: str | list[str]) -> None:
        started_services.append(service_name)

    def _exec_in_container(command: list[str], service_name: str) -> tuple[str, str, int]:
        raise StopAfterStartError(service_name=service_name, command=command)

    monkeypatch.setattr(compose, "get_container", _get_container)
    monkeypatch.setattr(compose, "start_container", _start_container)
    monkeypatch.setattr(compose, "exec_in_container", _exec_in_container)
    monkeypatch.setattr(container_module.time, "sleep", lambda _: None)

    backup_file = tmp_path / "neo4j_database.backup"
    backup_file.write_bytes(b"backup")

    with pytest.raises(StopAfterStartError, match=r"^database: cypher-shell -u neo4j -p admin DROP DATABASE neo4j;$"):
        compose.database_restore_backup(backup_file=backup_file)

    assert started_services == [["database", "database-core2", "database-core3"]]
