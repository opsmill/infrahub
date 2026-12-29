from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from infrahub.api.dependencies import get_current_user, get_db
from infrahub.api.exception_handlers import generic_api_exception_handler
from infrahub.api.schema import get_service, router
from infrahub.core.branch import Branch
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.manager import SchemaManager
from infrahub.exceptions import Error
from infrahub.middleware import ConditionalGZipMiddleware
from infrahub.schema.export.exporter import copy_core_schema_baseline
from tests.helpers.unusable_database import UnusableDatabase

if TYPE_CHECKING:
    from collections.abc import Generator

SITE_LABELS = {"main": "Site", "rename-site": "Location"}
"""Label of the site attribute on each branch."""


@pytest.fixture
def schema_of_two_branches() -> Generator[None]:
    """Serve the schema of two branches from memory, and put the original registry content back."""
    original_schema, original_branches = registry._schema, registry.branch
    registry.schema = SchemaManager()
    registry.branch = {name: Branch(name=name, is_default=name == "main") for name in SITE_LABELS}
    for name, label in SITE_LABELS.items():
        schema_branch = copy_core_schema_baseline(name)
        attributes = [{"name": "name", "kind": "Text"}, {"name": "site", "kind": "Text", "label": label}]
        schema_branch.load_schema(
            schema=SchemaRoot(nodes=[{"name": "Device", "namespace": "Testing", "attributes": attributes}])
        )
        schema_branch.process()
        registry.schema.set_schema_branch(name=name, schema=schema_branch)
    yield
    registry._schema, registry.branch = original_schema, original_branches


@pytest.fixture
def app(schema_of_two_branches: None) -> FastAPI:
    app = FastAPI()
    app.add_middleware(ConditionalGZipMiddleware, include_paths=("/api/schema",))
    app.add_exception_handler(Error, generic_api_exception_handler)
    app.include_router(router, prefix="/api")
    app.dependency_overrides[get_db] = UnusableDatabase
    app.dependency_overrides[get_service] = lambda: None
    app.dependency_overrides[get_current_user] = lambda: None
    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def get_site_label(schema: dict[str, Any]) -> str:
    device = next(node for node in schema["nodes"] if node["kind"] == "TestingDevice")
    return next(attribute["label"] for attribute in device["attributes"] if attribute["name"] == "site")


def test_unchanged_schema_is_confirmed_without_being_sent_again(client: TestClient) -> None:
    first_response = client.get("/api/schema")

    response = client.get("/api/schema", headers={"If-None-Match": first_response.headers["ETag"]})

    assert first_response.status_code == 200
    assert first_response.headers["Content-Encoding"] == "gzip"
    assert first_response.headers["Vary"] == "Accept-Encoding"
    assert first_response.headers["Cache-Control"] == "private, no-cache"
    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["ETag"] == first_response.headers["ETag"]
    assert response.headers["Vary"] == first_response.headers["Vary"]
    assert response.headers["Cache-Control"] == "private, no-cache"


def test_schema_revalidation_preserves_both_vary_fields_for_cross_origin_requests(app: FastAPI) -> None:
    origin = "https://example.test"
    app.add_middleware(CORSMiddleware, allow_origins=[origin])
    client = TestClient(app)
    first_response = client.get("/api/schema", headers={"Origin": origin})

    response = client.get("/api/schema", headers={"Origin": origin, "If-None-Match": first_response.headers["ETag"]})

    assert response.status_code == 304
    assert set(first_response.headers["Vary"].split(", ")) == {"Accept-Encoding", "Origin"}
    assert response.headers["Vary"] == first_response.headers["Vary"]


def test_schema_matches_a_tag_on_an_intermediate_header_line(client: TestClient) -> None:
    entity_tag = client.get("/api/schema").headers["ETag"]

    response = client.get(
        "/api/schema",
        headers=[
            ("If-None-Match", '"old"'),
            ("If-None-Match", f'"other", {entity_tag}'),
            ("If-None-Match", '"last"'),
        ],
    )

    assert response.status_code == 304
    assert response.headers["ETag"] == entity_tag


def test_wildcard_matches_an_existing_schema(client: TestClient) -> None:
    entity_tag = client.get("/api/schema").headers["ETag"]

    response = client.get("/api/schema", headers={"If-None-Match": "*"})

    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["ETag"] == entity_tag


def test_copy_of_the_schema_of_one_branch_does_not_replace_the_schema_of_another_branch(client: TestClient) -> None:
    main_response = client.get("/api/schema")
    main_tag = {"If-None-Match": main_response.headers["ETag"]}

    branch_response = client.get("/api/schema?branch=rename-site", headers=main_tag)
    main_response_again = client.get("/api/schema?branch=main", headers=main_tag)

    assert get_site_label(main_response.json()) == "Site"
    assert branch_response.status_code == 200
    assert get_site_label(branch_response.json()) == "Location"
    assert main_response_again.status_code == 304


def test_schema_is_not_confirmed_to_a_client_with_invalid_credentials(app: FastAPI, client: TestClient) -> None:
    entity_tag = client.get("/api/schema").headers["ETag"]
    del app.dependency_overrides[get_current_user]

    for condition in (entity_tag, "*"):
        response = client.get(
            "/api/schema", headers={"Authorization": "Bearer not-a-token", "If-None-Match": condition}
        )
        assert response.status_code == 401
