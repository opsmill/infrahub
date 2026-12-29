from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from infrahub.http_caching import HashedStaticFiles, matches_entity_tag

if TYPE_CHECKING:
    from pathlib import Path

ASSET_NAME = "index-PUVkmycS.js"


@pytest.fixture
def assets_client(tmp_path: Path) -> TestClient:
    (tmp_path / ASSET_NAME).write_text("console.log('infrahub')")
    app = FastAPI()
    app.mount("/assets", HashedStaticFiles(directory=tmp_path))
    return TestClient(app)


def test_browser_can_keep_a_hashed_file_for_a_year_without_asking_again(assets_client: TestClient) -> None:
    response = assets_client.get(f"/assets/{ASSET_NAME}")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"


def test_unchanged_hashed_file_is_confirmed_without_being_sent_again(assets_client: TestClient) -> None:
    entity_tag = assets_client.get(f"/assets/{ASSET_NAME}").headers["ETag"]

    response = assets_client.get(f"/assets/{ASSET_NAME}", headers={"If-None-Match": entity_tag})

    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"


def test_browser_does_not_keep_the_answer_for_a_missing_file(assets_client: TestClient) -> None:
    response = assets_client.get("/assets/index-removed1.js")

    assert response.status_code == 404
    assert "Cache-Control" not in response.headers


@dataclass
class EntityTagTestCase:
    name: str
    if_none_match: str | None
    expected: bool


ENTITY_TAG_TEST_CASES: list[EntityTagTestCase] = [
    EntityTagTestCase(name="no_header", if_none_match=None, expected=False),
    EntityTagTestCase(name="empty_header", if_none_match="", expected=False),
    EntityTagTestCase(name="same_tag", if_none_match='W/"abc"', expected=True),
    EntityTagTestCase(name="same_tag_in_strong_form", if_none_match='"abc"', expected=True),
    EntityTagTestCase(name="one_of_several_tags", if_none_match='W/"old", W/"abc"', expected=True),
    EntityTagTestCase(name="other_tag", if_none_match='W/"old"', expected=False),
    EntityTagTestCase(name="tag_that_starts_the_same", if_none_match='W/"abcd"', expected=False),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in ENTITY_TAG_TEST_CASES])
def test_matches_entity_tag(test_case: EntityTagTestCase) -> None:
    assert matches_entity_tag(if_none_match=test_case.if_none_match, entity_tag='W/"abc"') is test_case.expected
