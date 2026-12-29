from typing import Any

import pytest
from fastapi.testclient import TestClient

from infrahub.core.branch import Branch
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase


def get_labels(schema: dict[str, Any], kind: str) -> dict[str, str]:
    node = next(node for node in schema["nodes"] if node["kind"] == kind)
    return {attribute["name"]: attribute["label"] for attribute in node["attributes"]}


async def test_unchanged_schema_is_confirmed_without_being_sent_again(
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

    assert first_response.status_code == 200
    assert first_response.headers["Content-Encoding"] == "gzip"
    assert first_response.headers["Cache-Control"] == "private, no-cache"
    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["ETag"] == first_response.headers["ETag"]
    assert response.headers["Cache-Control"] == "private, no-cache"


async def test_copy_of_the_schema_of_one_branch_does_not_replace_the_schema_of_another_branch(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    car_person_schema_generics: SchemaRoot,
) -> None:
    branch = await create_branch(branch_name="branch1", db=db)
    schema_branch = registry.schema.get_schema_branch(name=default_branch.name).duplicate(name=branch.name)
    person = schema_branch.get_node(name="TestPerson")
    person.get_attribute(name="name").label = "Full name"
    schema_branch.set(name="TestPerson", schema=person)
    schema_branch.process()
    registry.schema.set_schema_branch(name=branch.name, schema=schema_branch)
    branch.update_schema_hash()
    await branch.save(db=db)

    with client:
        main_response = client.get("/api/schema", headers=client_headers)
        headers_with_main_tag = {**client_headers, "If-None-Match": main_response.headers["ETag"]}
        branch_response = client.get(f"/api/schema?branch={branch.name}", headers=headers_with_main_tag)
        main_response_again = client.get("/api/schema", headers=headers_with_main_tag)

    assert get_labels(main_response.json(), kind="TestPerson")["name"] == "Name"
    assert branch_response.status_code == 200
    assert get_labels(branch_response.json(), kind="TestPerson")["name"] == "Full name"
    assert main_response_again.status_code == 304


@pytest.mark.parametrize(
    "invalid_credentials",
    [
        pytest.param({"X-INFRAHUB-KEY": "not-a-token"}, id="api_key"),
        pytest.param({"Authorization": "Bearer not-a-token"}, id="access_token"),
    ],
)
async def test_schema_is_not_confirmed_to_a_client_with_invalid_credentials(
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    invalid_credentials: dict[str, str],
) -> None:
    with client:
        entity_tag = client.get("/api/schema", headers=client_headers).headers["ETag"]
        response = client.get("/api/schema", headers={**invalid_credentials, "If-None-Match": entity_tag})

    assert response.status_code == 401
