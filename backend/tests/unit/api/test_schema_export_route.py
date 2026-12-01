from __future__ import annotations

import asyncio
import threading
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from infrahub import __version__
from infrahub.api.dependencies import get_branch_dep, get_current_user
from infrahub.api.schema import get_schema_export_slots, get_schema_exporter, router
from infrahub.core.branch import Branch
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch  # noqa: TC001
from infrahub.schema.export.exporter import SchemaExporter, copy_core_schema_baseline
from infrahub.schema.export.models import SchemaExportDocument, SchemaExportMode

BRANCH_NAME = "main"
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
def schema_api_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    schema_branch = copy_core_schema_baseline(BRANCH_NAME)
    schema_branch.load_schema(schema=SchemaRoot(**DEVICE_SCHEMA))
    schema_branch.process()
    manager = SchemaManager()
    manager.set_schema_branch(name=BRANCH_NAME, schema=schema_branch)
    monkeypatch.setattr(registry, "_schema", manager)

    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[get_branch_dep] = lambda: Branch(name=BRANCH_NAME)
    app.dependency_overrides[get_current_user] = lambda: None
    return TestClient(app)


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


class RecordingSchemaExporter(SchemaExporter):
    def __init__(self) -> None:
        super().__init__(baseline_factory=copy_core_schema_baseline)
        self.started: list[SchemaExportMode] = []

    def export(
        self, schema_branch: SchemaBranch, mode: SchemaExportMode, namespaces: list[str] | None
    ) -> SchemaExportDocument:
        self.started.append(mode)
        return super().export(schema_branch=schema_branch, mode=mode, namespaces=namespaces)


async def test_export_route_waits_for_a_free_export_slot(schema_api_client: TestClient) -> None:
    export_slots = asyncio.Semaphore(1)
    exporter = RecordingSchemaExporter()
    app = schema_api_client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_schema_export_slots] = lambda: export_slots
    app.dependency_overrides[get_schema_exporter] = lambda: exporter

    await export_slots.acquire()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        request = asyncio.create_task(client.get("/api/schema/export", params={"mode": "FULL"}))
        done, _ = await asyncio.wait({request}, timeout=0.2)
        assert (done, exporter.started) == (set(), [])

        export_slots.release()
        response = await request

    assert (response.status_code, exporter.started) == (200, [SchemaExportMode.FULL])
    assert [node["name"] for node in response.json()["nodes"]] == ["Device"]


THREAD_WAIT_SECONDS = 10
"""Bound on each wait for the export thread, so a regression fails the test instead of hanging it."""


class BlockingSchemaExporter(SchemaExporter):
    """An exporter whose export waits in its thread until the test lets it finish."""

    def __init__(self) -> None:
        super().__init__(baseline_factory=copy_core_schema_baseline)
        self.started = threading.Event()
        self.finish = threading.Event()

    def export(
        self, schema_branch: SchemaBranch, mode: SchemaExportMode, namespaces: list[str] | None
    ) -> SchemaExportDocument:
        self.started.set()
        self.finish.wait(timeout=THREAD_WAIT_SECONDS)
        return super().export(schema_branch=schema_branch, mode=mode, namespaces=namespaces)


async def test_export_route_keeps_the_slot_until_the_export_of_a_cancelled_request_ends(
    schema_api_client: TestClient,
) -> None:
    export_slots = asyncio.Semaphore(1)
    exporter = BlockingSchemaExporter()
    app = schema_api_client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_schema_export_slots] = lambda: export_slots
    app.dependency_overrides[get_schema_exporter] = lambda: exporter

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        request = asyncio.create_task(client.get("/api/schema/export", params={"mode": "FULL"}))
        assert await asyncio.to_thread(exporter.started.wait, THREAD_WAIT_SECONDS)
        request.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request

        assert export_slots.locked()

        exporter.finish.set()
        await asyncio.wait_for(export_slots.acquire(), timeout=THREAD_WAIT_SECONDS)
    export_slots.release()


def test_schema_kind_route_still_serves_a_kind(schema_api_client: TestClient) -> None:
    response = schema_api_client.get("/api/schema/TestingDevice")

    assert response.status_code == 200
    assert response.json()["kind"] == "TestingDevice"
