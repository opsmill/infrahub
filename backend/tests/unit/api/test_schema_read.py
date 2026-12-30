from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from infrahub.api.dependencies import get_current_user, get_db
from infrahub.api.schema import router
from infrahub.core.branch import Branch
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot, core_models
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from tests.constants import TestKind
from tests.helpers.schema import DEVICE_SCHEMA

if TYPE_CHECKING:
    from collections.abc import Generator

BRANCH = "main"


@pytest.fixture
def schema_with_recognizable_hashes() -> Generator[None]:
    """Serve a schema that stores `stored-<kind>` as the hash of each kind, and put the registry content back."""
    processed = SchemaBranch(cache={}, name=BRANCH)
    for schema in (SchemaRoot(**core_models), DEVICE_SCHEMA.duplicate()):
        processed.load_schema(schema=schema)
    processed.process()
    original_schema, original_branches = registry._schema, registry.branch
    registry.branch = {BRANCH: Branch(name=BRANCH, is_default=True)}
    registry.schema = SchemaManager()
    registry.schema.set_schema_branch(
        name=BRANCH,
        schema=SchemaBranch(
            name=BRANCH,
            cache={f"stored-{kind}": schema for kind, schema in processed.get_all(duplicate=False).items()},
            data={
                section: {kind: f"stored-{kind}" for kind in kinds} for section, kinds in processed.to_dict().items()
            },
        ),
    )
    yield
    registry._schema, registry.branch = original_schema, original_branches


@pytest.fixture
def client(schema_with_recognizable_hashes: None) -> TestClient:
    app = FastAPI()
    app.state.service = None
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_current_user] = lambda: None
    return TestClient(app)


def test_the_complete_schema_carries_the_stored_hash_of_each_kind(client: TestClient) -> None:
    response = client.get("/schema", params={"branch": BRANCH})

    assert response.status_code == 200
    schema = response.json()
    hashes = {
        kind["kind"]: kind["hash"]
        for section in ("nodes", "generics", "profiles", "templates")
        for kind in schema[section]
    }
    assert hashes == {kind: f"stored-{kind}" for kind in hashes}
    assert hashes.keys() >= {
        TestKind.DEVICE,
        TestKind.INTERFACE,
        f"Profile{TestKind.DEVICE}",
        f"Template{TestKind.DEVICE}",
    }
