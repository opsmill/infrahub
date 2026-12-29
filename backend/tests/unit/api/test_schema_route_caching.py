from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from infrahub.api import schema as schema_api
from infrahub.api.dependencies import get_branch_dep, get_current_user, get_db
from infrahub.core.branch import Branch
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.manager import SchemaManager
from infrahub.schema.export.exporter import copy_core_schema_baseline
from tests.helpers.unusable_database import UnusableDatabase

if TYPE_CHECKING:
    from collections.abc import Callable

    from httpx import Response

BRANCH_NAME = "main"
DEVICE_SCHEMA: dict[str, Any] = {
    "version": "1.0",
    "nodes": [
        {
            "name": "Device",
            "namespace": "Testing",
            "order_by": ["name__value", "site__value"],
            "attributes": [
                {"name": "name", "kind": "Text", "unique": True},
                {"name": "site", "kind": "Text", "label": "Site"},
            ],
        }
    ],
}


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(schema_api.router, prefix="/api")
    app.dependency_overrides[get_branch_dep] = lambda: Branch(name=BRANCH_NAME)
    app.dependency_overrides[get_db] = UnusableDatabase
    app.dependency_overrides[get_current_user] = lambda: None
    app.dependency_overrides[schema_api.get_service] = lambda: None
    return TestClient(app)


@pytest.fixture
def serve_schema(monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, Any]], None]:
    """Return a function that makes the API serve a schema, as a server that has just started does."""

    def _serve_schema(schema: dict[str, Any]) -> None:
        schema_branch = copy_core_schema_baseline(BRANCH_NAME)
        schema_branch.load_schema(schema=SchemaRoot(**deepcopy(schema)))
        schema_branch.process()
        manager = SchemaManager()
        manager.set_schema_branch(name=BRANCH_NAME, schema=schema_branch)
        monkeypatch.setattr(registry, "_schema", manager)

    return _serve_schema


def read_schema_again(client: TestClient, first_response: Response, query: str = "") -> Response:
    return client.get(f"/api/schema{query}", headers={"If-None-Match": first_response.headers["ETag"]})


def get_device(response: Response) -> dict[str, Any]:
    return next(node for node in response.json()["nodes"] if node["kind"] == "TestingDevice")


def test_browser_keeps_the_schema_and_asks_before_each_reuse(
    client: TestClient, serve_schema: Callable[[dict[str, Any]], None]
) -> None:
    serve_schema(DEVICE_SCHEMA)

    response = client.get("/api/schema")

    assert response.status_code == 200
    assert get_device(response)["order_by"] == ["name__value", "site__value"]
    assert response.headers["Cache-Control"] == "private, no-cache"
    assert response.headers["ETag"].startswith('W/"')


def test_unchanged_schema_is_confirmed_without_being_sent_again(
    client: TestClient, serve_schema: Callable[[dict[str, Any]], None]
) -> None:
    serve_schema(DEVICE_SCHEMA)
    first_response = client.get("/api/schema")
    serve_schema(DEVICE_SCHEMA)

    response = read_schema_again(client, first_response)

    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["ETag"] == first_response.headers["ETag"]
    assert response.headers["Cache-Control"] == "private, no-cache"


def test_changed_schema_is_sent_again(client: TestClient, serve_schema: Callable[[dict[str, Any]], None]) -> None:
    serve_schema(DEVICE_SCHEMA)
    first_response = client.get("/api/schema")
    changed_schema = deepcopy(DEVICE_SCHEMA)
    changed_schema["nodes"][0]["attributes"][1]["label"] = "Location"
    serve_schema(changed_schema)

    response = read_schema_again(client, first_response)

    assert response.status_code == 200
    labels = {attribute["name"]: attribute["label"] for attribute in get_device(response)["attributes"]}
    assert labels["site"] == "Location"


def test_schema_is_sent_again_when_only_the_order_of_a_list_changed(
    client: TestClient, serve_schema: Callable[[dict[str, Any]], None]
) -> None:
    serve_schema(DEVICE_SCHEMA)
    first_response = client.get("/api/schema")
    reordered_schema = deepcopy(DEVICE_SCHEMA)
    reordered_schema["nodes"][0]["order_by"].reverse()
    serve_schema(reordered_schema)

    response = read_schema_again(client, first_response)

    assert response.status_code == 200
    assert get_device(response)["order_by"] == ["site__value", "name__value"]


def test_schema_is_sent_again_after_an_upgrade_of_infrahub(
    client: TestClient, serve_schema: Callable[[dict[str, Any]], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    serve_schema(DEVICE_SCHEMA)
    monkeypatch.setattr(schema_api, "__version__", "1.0.0")
    first_response = client.get("/api/schema")
    monkeypatch.setattr(schema_api, "__version__", "1.0.1")

    response = read_schema_again(client, first_response)

    assert response.status_code == 200


def test_copy_of_the_complete_schema_does_not_answer_for_one_namespace(
    client: TestClient, serve_schema: Callable[[dict[str, Any]], None]
) -> None:
    serve_schema(DEVICE_SCHEMA)
    first_response = client.get("/api/schema")

    response = read_schema_again(client, first_response, query="?namespaces=Testing")

    assert response.status_code == 200
    assert [node["kind"] for node in response.json()["nodes"]] == ["TestingDevice"]
