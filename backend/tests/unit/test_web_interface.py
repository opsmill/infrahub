from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from infrahub.web_interface import add_web_interface

if TYPE_CHECKING:
    from pathlib import Path

ASSET_PATH = "/assets/index-PUVkmycS.js"
PAGE = f'<script type="module" src="{ASSET_PATH}"></script>'


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    for directory in ("assets", "favicons"):
        (tmp_path / directory).mkdir()
    (tmp_path / "index.html").write_text(PAGE)
    (tmp_path / ASSET_PATH.removeprefix("/")).write_text("console.log('infrahub')")
    (tmp_path / "favicons" / "favicon.ico").write_text("icon")
    app = FastAPI()
    add_web_interface(app=app, build_directory=tmp_path)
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


def test_browser_does_not_keep_the_response_for_a_missing_file(client: TestClient) -> None:
    response = client.get("/assets/index-removed1.js")

    assert response.status_code == 404
    assert "Cache-Control" not in response.headers


@pytest.mark.parametrize("path", ["/", "/objects/BuiltinTag"])
def test_browser_asks_for_the_page_on_every_visit(client: TestClient, path: str) -> None:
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
