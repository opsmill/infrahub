from pathlib import Path

import pytest
from fastapi.templating import Jinja2Templates
from fastapi.testclient import TestClient

from infrahub import config
from infrahub.core.branch import Branch
from infrahub.core.schema.schema_branch import SchemaBranch


async def test_web_interface_page_is_requested_again_on_every_visit(
    client: TestClient,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "index.html").write_text('<script src="/assets/index-PUVkmycS.js"></script>')
    monkeypatch.setattr("infrahub.server.templates", Jinja2Templates(directory=tmp_path))

    with client:
        response = client.get("/objects/BuiltinTag")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-cache"


async def test_compressed_schema_is_confirmed_when_unchanged(
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
) -> None:
    with client:
        first_response = client.get("/api/schema", headers=client_headers)
        response = client.get(
            "/api/schema", headers={**client_headers, "If-None-Match": first_response.headers["ETag"]}
        )

    assert first_response.headers["Content-Encoding"] == "gzip"
    assert response.status_code == 304
    assert response.content == b""


async def test_schema_is_not_confirmed_to_an_unauthenticated_client(
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with client:
        entity_tag = client.get("/api/schema", headers=client_headers).headers["ETag"]
        monkeypatch.setattr(config.SETTINGS.main, "allow_anonymous_access", False)
        response = client.get("/api/schema", headers={"If-None-Match": entity_tag})

    assert response.status_code == 401
