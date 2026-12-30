from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from infrahub import __version__
from infrahub.api.dependencies import get_branch_dep, get_current_user, get_db
from infrahub.api.schema import get_schema_export_runner, get_service, router
from infrahub.core.branch import Branch
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.manager import SchemaManager
from infrahub.schema.export.exporter import SchemaExporter, copy_core_schema_baseline
from infrahub.schema.export.runner import SchemaExportRunner
from tests.helpers.unusable_database import UnusableDatabase

if TYPE_CHECKING:
    from collections.abc import Iterator

BRANCH_NAME = "main"
EXPORT_THREADS = 1
DEVICE_SCHEMA: dict[str, Any] = {
    "version": "1.0",
    "nodes": [
        {
            "name": "Device",
            "namespace": "Testing",
            "attributes": [
                {"name": "name", "kind": "Text", "unique": True},
                {"name": "description", "kind": "Text", "optional": True},
            ],
        }
    ],
}


@pytest.fixture
def schema_api_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    schema_branch = copy_core_schema_baseline(BRANCH_NAME)
    schema_branch.load_schema(schema=SchemaRoot(**DEVICE_SCHEMA))
    schema_branch.process()
    manager = SchemaManager()
    manager.set_schema_branch(name=BRANCH_NAME, schema=schema_branch)
    monkeypatch.setattr(registry, "_schema", manager)

    executor = ThreadPoolExecutor(max_workers=EXPORT_THREADS)
    runner = SchemaExportRunner(
        exporter=SchemaExporter(baseline_factory=copy_core_schema_baseline),
        schema_registry=registry,
        executor=executor,
        max_concurrent=EXPORT_THREADS,
    )
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[get_branch_dep] = lambda: Branch(name=BRANCH_NAME)
    app.dependency_overrides[get_db] = UnusableDatabase
    app.dependency_overrides[get_current_user] = lambda: None
    app.dependency_overrides[get_service] = lambda: None
    app.dependency_overrides[get_schema_export_runner] = lambda: runner
    yield TestClient(app)
    executor.shutdown(wait=True)


def test_export_route_returns_only_the_keys_the_export_kept(schema_api_client: TestClient) -> None:
    response = schema_api_client.get("/api/schema/export")

    assert response.status_code == 200
    assert response.json() == {
        "version": "1.0",
        "infrahub_version": __version__,
        "generics": [],
        "nodes": [
            {
                "name": "Device",
                "namespace": "Testing",
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "description", "kind": "Text", "optional": True},
                ],
            }
        ],
    }


def test_export_route_writes_every_value_in_full_mode(schema_api_client: TestClient) -> None:
    brief = schema_api_client.get("/api/schema/export", params={"mode": "BRIEF"})
    full = schema_api_client.get("/api/schema/export", params={"mode": "FULL"})

    assert (brief.status_code, full.status_code) == (200, 200)
    assert brief.json() == schema_api_client.get("/api/schema/export").json()
    device = full.json()["nodes"][0]
    assert {name: device[name] for name in ("label", "branch", "human_friendly_id")} == {
        "label": "Device",
        "branch": "aware",
        "human_friendly_id": ["name__value"],
    }
    assert "state" not in device
    assert [
        (attribute["name"], attribute["label"], attribute["order_weight"]) for attribute in device["attributes"]
    ] == [("name", "Name", 1000), ("description", "Description", 2000)]


def test_export_route_rejects_an_unknown_mode(schema_api_client: TestClient) -> None:
    response = schema_api_client.get("/api/schema/export", params={"mode": "OTHER"})

    assert response.status_code == 422
    assert response.json() == {
        "detail": [
            {
                "type": "enum",
                "loc": ["query", "mode"],
                "msg": "Input should be 'BRIEF' or 'FULL'",
                "input": "OTHER",
                "ctx": {"expected": "'BRIEF' or 'FULL'"},
            }
        ]
    }


def test_schema_kind_route_still_serves_a_kind(schema_api_client: TestClient) -> None:
    response = schema_api_client.get("/api/schema/TestingDevice")

    assert response.status_code == 200
    assert response.json()["kind"] == "TestingDevice"
