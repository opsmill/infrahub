from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from infrahub.middleware import ConditionalGZipMiddleware
from infrahub.web_interface import add_web_interface

if TYPE_CHECKING:
    from pathlib import Path

ASSET_PATH = "/assets/index-PUVkmycS.js"
PAGE = f'<script type="module" src="{ASSET_PATH}"></script>'


@pytest.fixture
def app(tmp_path: Path) -> FastAPI:
    for directory in ("assets", "favicons"):
        (tmp_path / directory).mkdir()
    (tmp_path / "index.html").write_text(PAGE)
    (tmp_path / ASSET_PATH.removeprefix("/")).write_text("console.log('infrahub');" * 100)
    (tmp_path / "favicons" / "favicon.ico").write_text("icon")
    app = FastAPI()
    app.add_middleware(ConditionalGZipMiddleware, include_paths=("/assets",))
    add_web_interface(app=app, build_directory=tmp_path)
    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def test_browser_reuses_a_hashed_file_for_a_year_without_asking(client: TestClient) -> None:
    response = client.get(ASSET_PATH)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"


def test_unchanged_hashed_file_is_confirmed_without_being_sent_again(client: TestClient) -> None:
    entity_tag = client.get(ASSET_PATH).headers["ETag"]

    response = client.get(ASSET_PATH, headers={"If-None-Match": entity_tag})

    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"


@pytest.mark.parametrize(
    "file_name",
    [
        pytest.param("logo.svg", id="no_suffix"),
        pytest.param("user-settings.js", id="word_as_long_as_a_hash"),
        pytest.param("my-big-logo.svg", id="words_as_long_as_a_hash"),
        pytest.param("index-PUVkmycS1.js", id="longer_than_a_hash"),
    ],
)
def test_browser_asks_before_it_reuses_an_asset_without_a_hash_in_its_name(
    client: TestClient, tmp_path: Path, file_name: str
) -> None:
    (tmp_path / "assets" / file_name).write_text("content")

    response = client.get(f"/assets/{file_name}")
    confirmation = client.get(f"/assets/{file_name}", headers={"If-None-Match": response.headers["ETag"]})

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-cache"
    assert confirmation.status_code == 304
    assert confirmation.headers["Cache-Control"] == "no-cache"


def test_confirmation_of_an_asset_names_the_same_vary_field_as_the_compressed_file(client: TestClient) -> None:
    first_response = client.get(ASSET_PATH)

    response = client.get(ASSET_PATH, headers={"If-None-Match": first_response.headers["ETag"]})

    assert first_response.headers["Content-Encoding"] == "gzip"
    assert first_response.headers["Vary"] == "Accept-Encoding"
    assert response.status_code == 304
    assert response.headers["Vary"] == "Accept-Encoding"


def test_confirmation_of_an_asset_preserves_both_vary_fields_for_cross_origin_requests(app: FastAPI) -> None:
    origin = "https://example.test"
    app.add_middleware(CORSMiddleware, allow_origins=[origin])
    client = TestClient(app)
    first_response = client.get(ASSET_PATH, headers={"Origin": origin})

    response = client.get(ASSET_PATH, headers={"Origin": origin, "If-None-Match": first_response.headers["ETag"]})

    assert response.status_code == 304
    assert set(first_response.headers["Vary"].split(", ")) == {"Accept-Encoding", "Origin"}
    assert response.headers["Vary"] == first_response.headers["Vary"]


def test_browser_does_not_keep_the_response_for_a_missing_file(client: TestClient) -> None:
    response = client.get("/assets/index-removed1.js")

    assert response.status_code == 404
    assert "Cache-Control" not in response.headers


@pytest.mark.parametrize("path", ["/", "/objects/BuiltinTag"])
def test_browser_asks_before_it_reuses_the_page(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.status_code == 200
    assert response.text == PAGE
    assert response.headers["Cache-Control"] == "no-cache"


def test_browser_does_not_keep_a_file_without_a_hash_in_its_name_for_a_year(client: TestClient) -> None:
    response = client.get("/favicons/favicon.ico")

    assert response.status_code == 200
    assert "Cache-Control" not in response.headers


def test_page_is_served_when_the_build_has_no_other_files(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text(PAGE)
    app = FastAPI()
    add_web_interface(app=app, build_directory=tmp_path)

    response = TestClient(app).get("/")

    assert response.status_code == 200
