import ast
import inspect
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from infrahub_sdk import InfrahubClient
from prefect import flow
from prefect.client.orchestration import PrefectClient
from prefect.workers.server import build_healthcheck_server

from infrahub.exceptions import InitializationError
from infrahub.services import InfrahubServices
from infrahub.workers import infrahub_async
from infrahub.workers.infrahub_async import (
    PREFECT_WORKER_HEALTHCHECK_PATH,
    InfrahubWorkerAsync,
    cache_definition_reads,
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


class WorkerWithoutServices(InfrahubWorkerAsync):
    async def setup(
        self, client: InfrahubClient | None = None, metric_port: int | None = None, **kwargs: Any
    ) -> None: ...


class WorkerFailingStartup(InfrahubWorkerAsync):
    async def setup(self, client: InfrahubClient | None = None, metric_port: int | None = None, **kwargs: Any) -> None:
        raise InitializationError("The database is not reachable")


def health_check_app(worker: InfrahubWorkerAsync) -> FastAPI:
    app = build_healthcheck_server(worker=worker, query_interval_seconds=30).config.app
    assert isinstance(app, FastAPI)
    return app


async def test_health_check_answers_on_the_path_excluded_from_tracing_once_the_startup_completed() -> None:
    worker = WorkerWithoutServices(work_pool_name="infrahub-worker")
    client = TestClient(health_check_app(worker))

    assert client.get(PREFECT_WORKER_HEALTHCHECK_PATH).status_code == 503

    async with worker:
        response = client.get(PREFECT_WORKER_HEALTHCHECK_PATH)

    assert response.status_code == 200
    assert response.json() == {"message": "OK"}


async def test_health_check_reports_a_worker_whose_startup_failed_as_unhealthy() -> None:
    worker = WorkerFailingStartup(work_pool_name="infrahub-worker")

    with pytest.raises(InitializationError, match=r"^The database is not reachable$"):
        async with worker:
            pass

    assert TestClient(health_check_app(worker)).get(PREFECT_WORKER_HEALTHCHECK_PATH).status_code == 503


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


def call_parameters(method: Callable[..., object]) -> list[inspect.Parameter]:
    # Prefect writes its annotations as strings, so only the names, kinds and defaults can be compared.
    return [
        parameter.replace(annotation=inspect.Parameter.empty)
        for parameter in inspect.signature(method).parameters.values()
    ]


def test_cached_definition_reads_take_the_parameters_of_the_prefect_client_reads_they_replace() -> None:
    client = PrefectClient(api="http://127.0.0.1:4200/api")
    prefect_reads = [call_parameters(client.read_deployment), call_parameters(client.read_flow)]

    cache_definition_reads(client=client)

    assert [call_parameters(client.read_deployment), call_parameters(client.read_flow)] == prefect_reads
