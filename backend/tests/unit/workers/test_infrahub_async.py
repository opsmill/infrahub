import ast
import inspect
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from prefect import flow
from prefect.workers.server import build_healthcheck_server

from infrahub import config
from infrahub.services import InfrahubServices
from infrahub.workers import infrahub_async
from infrahub.workers.infrahub_async import (
    PREFECT_WORKER_HEALTHCHECK_PATH,
    InfrahubWorkerAsync,
    inject_service_parameter,
)


@flow
async def flow_with_service(service: InfrahubServices, name: str) -> None: ...


@flow
async def flow_without_service(name: str) -> None: ...


async def test_inject_service_parameter_fills_the_declared_slot() -> None:
    service = await InfrahubServices.new()
    parameters: dict[str, Any] = {"name": "repo-a"}

    inject_service_parameter(func=flow_with_service, parameters=parameters, service=service)

    assert parameters == {"name": "repo-a", "service": service}


@pytest.mark.parametrize("key", ["service", "name"])
async def test_inject_service_parameter_rejects_a_service_already_in_the_payload(key: str) -> None:
    """A service smuggled in under any parameter name is refused, not only under the declared slot."""
    service = await InfrahubServices.new()
    parameters: dict[str, Any] = {"name": "repo-a"} | {key: service}

    with pytest.raises(ValueError, match="should be injected"):
        inject_service_parameter(func=flow_with_service, parameters=parameters, service=service)


async def test_inject_service_parameter_leaves_a_flow_without_the_slot_alone() -> None:
    parameters: dict[str, Any] = {"name": "repo-a"}

    inject_service_parameter(func=flow_without_service, parameters=parameters, service=await InfrahubServices.new())

    assert parameters == {"name": "repo-a"}


def test_prefect_health_check_server_answers_on_the_path_excluded_from_tracing() -> None:
    server = build_healthcheck_server(
        worker=InfrahubWorkerAsync(work_pool_name="infrahub-worker"), query_interval_seconds=30
    )
    health_check_app = server.config.app
    assert isinstance(health_check_app, FastAPI)

    response = TestClient(health_check_app).get(PREFECT_WORKER_HEALTHCHECK_PATH)

    assert response.status_code == 200
    assert response.json() == {"message": "OK"}


def test_worker_excludes_the_health_check_path_when_it_configures_tracing() -> None:
    tree = ast.parse(inspect.getsource(infrahub_async))
    (configure_trace_call,) = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "configure_trace"
    ]
    (excluded_server_paths,) = [
        keyword.value for keyword in configure_trace_call.keywords if keyword.arg == "excluded_server_paths"
    ]

    assert {node.id for node in ast.walk(excluded_server_paths) if isinstance(node, ast.Name)} == {
        "frozenset",
        "PREFECT_WORKER_HEALTHCHECK_PATH",
    }


async def test_set_git_global_config_survives_a_git_config_directory_that_cannot_be_created(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A worker that cannot create the directory of its git config file starts, and changes no git configuration."""
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    monkeypatch.setattr(config.SETTINGS.git, "global_config_file", "/home/infrahub/.gitconfig")
    set_setting = AsyncMock()
    apply_tls = AsyncMock()
    monkeypatch.setattr(infrahub_async, "set_git_global_setting", set_setting)
    monkeypatch.setattr(infrahub_async, "apply_git_tls_config", apply_tls)
    monkeypatch.setattr(Path, "mkdir", MagicMock(side_effect=PermissionError("Permission denied")))
    logger = MagicMock()
    worker = cast("InfrahubWorkerAsync", SimpleNamespace(_logger=logger))

    await InfrahubWorkerAsync.set_git_global_config(worker)

    assert "GIT_CONFIG_GLOBAL" not in os.environ
    set_setting.assert_not_awaited()
    apply_tls.assert_not_awaited()
    logger.error.assert_called_once()
    assert "/home/infrahub/.gitconfig" in logger.error.call_args.args[0]
