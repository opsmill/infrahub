import json
import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass

import pytest
from invoke import Context

from tasks import shared

COMMUNITY_IMAGE = "neo4j:2026.10.1-community"
ENTERPRISE_IMAGE = "neo4j:2026.10.1-enterprise"


@dataclass(frozen=True)
class Neo4jCase:
    name: str
    expected_image: str
    neo4j_image: str = shared.DEFAULT_NEO4J_DOCKER_IMAGE
    database_image: str | None = None
    agreement: str | None = None
    expected_agreement: str | None = None
    metrics_target: str | None = None


@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker Compose is required")
@pytest.mark.parametrize("namespace", [shared.Namespace.DEFAULT, shared.Namespace.DEV])
@pytest.mark.parametrize(
    "case",
    [
        Neo4jCase("default_community", COMMUNITY_IMAGE),
        Neo4jCase("default_eval", ENTERPRISE_IMAGE, neo4j_image=ENTERPRISE_IMAGE, expected_agreement="eval"),
        Neo4jCase(
            "empty_uses_eval", ENTERPRISE_IMAGE, neo4j_image=ENTERPRISE_IMAGE, agreement="", expected_agreement="eval"
        ),
        Neo4jCase(
            "licensed", ENTERPRISE_IMAGE, database_image=ENTERPRISE_IMAGE, agreement="yes", expected_agreement="yes"
        ),
        Neo4jCase(
            "community_ignores_agreement",
            COMMUNITY_IMAGE,
            neo4j_image=ENTERPRISE_IMAGE,
            database_image=COMMUNITY_IMAGE,
            agreement="yes",
        ),
        Neo4jCase("custom_metrics_target", COMMUNITY_IMAGE, metrics_target="exporter:9090"),
        Neo4jCase(
            "disabled_metrics",
            ENTERPRISE_IMAGE,
            neo4j_image=ENTERPRISE_IMAGE,
            expected_agreement="eval",
            metrics_target="",
        ),
    ],
    ids=lambda case: case.name,
)
def test_neo4j_compose_edition(
    monkeypatch: pytest.MonkeyPatch,
    namespace: shared.Namespace,
    case: Neo4jCase,
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("COMPOSE_DISABLE_ENV_FILE", "1")
    monkeypatch.setattr(shared, "INFRAHUB_DEBUG", True)
    monkeypatch.setattr(shared, "INFRAHUB_DEBUG_TRACE", False)
    if case.metrics_target is None:
        monkeypatch.delenv("INFRAHUB_NEO4J_METRICS_TARGET", raising=False)
    else:
        monkeypatch.setenv("INFRAHUB_NEO4J_METRICS_TARGET", case.metrics_target)

    if case.agreement is None:
        monkeypatch.delenv("NEO4J_ACCEPT_LICENSE_AGREEMENT", raising=False)
    else:
        monkeypatch.setenv("NEO4J_ACCEPT_LICENSE_AGREEMENT", case.agreement)

    monkeypatch.setattr(shared, "DATABASE_DOCKER_IMAGE", case.database_image)
    monkeypatch.setattr(shared, "INFRAHUB_DATABASE", "neo4j")
    monkeypatch.setattr(shared, "NEO4J_DOCKER_IMAGE", case.neo4j_image)

    if namespace == shared.Namespace.DEFAULT:
        files = shared.build_compose_files_cmd("neo4j", namespace)
    else:
        files = shared.build_dev_compose_files_cmd("neo4j")
    environment = dict(item.split("=", 1) for item in shlex.split(shared.get_env_vars(Context(), namespace)))
    result = subprocess.run(
        [*shlex.split(shared.get_compose_cmd(namespace)), *shlex.split(files), "config", "--format", "json"],
        env={**os.environ, **environment},
        capture_output=True,
        text=True,
        check=True,
    )
    services = json.loads(result.stdout)["services"]
    database = services["database"]
    assert database["image"] == case.expected_image
    default_target = "" if case.expected_image == COMMUNITY_IMAGE else "database:2004"
    expected_target = case.metrics_target if case.metrics_target is not None else default_target
    assert services["infrahub-alloy"]["environment"]["NEO4J_METRICS_TARGET"] == expected_target

    enterprise_settings = {
        key: value
        for key, value in database["environment"].items()
        if key == "NEO4J_ACCEPT_LICENSE_AGREEMENT" or key.startswith(("NEO4J_server_backup", "NEO4J_metrics"))
    }
    if case.expected_image == COMMUNITY_IMAGE:
        assert enterprise_settings == {}
    else:
        assert enterprise_settings == {
            "NEO4J_ACCEPT_LICENSE_AGREEMENT": case.expected_agreement,
            "NEO4J_server_backup_enabled": "true",
            "NEO4J_server_backup_listen__address": "0.0.0.0:6362",
            "NEO4J_metrics_prometheus_enabled": "true",
            "NEO4J_metrics_enabled": "true",
            "NEO4J_metrics_prometheus_endpoint": "0.0.0.0:2004",
        }
