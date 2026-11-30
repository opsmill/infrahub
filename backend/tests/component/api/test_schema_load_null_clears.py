from typing import Any

import pytest
from fastapi.testclient import TestClient

from infrahub.core.branch import Branch
from infrahub.core.node import Node
from infrahub.database import InfrahubDatabase
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution

WIDGET_KIND = "TestWidget"
STORED_REGEX = "^[a-z]+$"


def _widget_file(*, name_attribute: dict[str, Any], **node_fields: Any) -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [
            {
                "name": "Widget",
                "namespace": "Test",
                "attributes": [name_attribute, {"name": "status", "kind": "Text", "optional": True}],
                **node_fields,
            }
        ],
    }


def _load(client: TestClient, headers: dict[str, str], *schemas: dict[str, Any]) -> dict[str, Any]:
    response = client.post("/api/schema/load", headers=headers, json={"schemas": list(schemas)})
    assert response.status_code == 200, response.text
    return response.json()


def _read_widget(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    response = client.get(f"/api/schema/{WIDGET_KIND}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _attribute(schema: dict[str, Any], name: str) -> dict[str, Any]:
    return next(attribute for attribute in schema["attributes"] if attribute["name"] == name)


def _warnings_of_type(body: dict[str, Any], warning_type: str) -> list[dict[str, Any]]:
    return [warning for warning in body["warnings"] if warning["type"] == warning_type]


@pytest.fixture
def load_client(
    db: InfrahubDatabase,
    client: TestClient,
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
) -> TestClient:
    return client


async def test_a_file_without_the_regex_key_keeps_the_stored_regex_and_warns(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with_regex = _widget_file(name_attribute={"name": "name", "kind": "Text", "parameters": {"regex": STORED_REGEX}})
    without_regex = _widget_file(name_attribute={"name": "name", "kind": "Text"})

    with load_client:
        _load(load_client, admin_headers, with_regex)
        without_regex_body = _load(load_client, admin_headers, without_regex)
        widget = _read_widget(load_client, admin_headers)
        with_regex_body = _load(load_client, admin_headers, with_regex)

    assert without_regex_body["schema_updated"] is False
    assert _warnings_of_type(without_regex_body, "kept_value") == [
        {
            "type": "kept_value",
            "kinds": [{"kind": WIDGET_KIND, "field": "name"}],
            "message": "'parameters.regex' is not in the file and keeps its stored value, set it to null to remove it",
        }
    ]
    assert _attribute(widget, "name")["parameters"]["regex"] == STORED_REGEX
    assert _warnings_of_type(with_regex_body, "kept_value") == []


async def test_a_default_value_set_by_an_earlier_file_of_the_same_load_gives_no_kept_value_warning(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    stored = _widget_file(name_attribute={"name": "name", "kind": "Text", "default_value": "first"})
    sets_default = _widget_file(name_attribute={"name": "name", "kind": "Text", "default_value": "second"})
    lists_without_default = _widget_file(name_attribute={"name": "name", "kind": "Text"})

    with load_client:
        _load(load_client, admin_headers, stored)
        body = _load(load_client, admin_headers, sets_default, lists_without_default)
        widget = _read_widget(load_client, admin_headers)

    assert _warnings_of_type(body, "kept_value") == []
    assert _attribute(widget, "name")["default_value"] == "second"


async def test_a_null_branch_on_an_attribute_is_ignored_with_a_warning(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(load_client, admin_headers, _widget_file(name_attribute={"name": "name", "kind": "Text"}))
        before = _read_widget(load_client, admin_headers)
        body = _load(
            load_client,
            admin_headers,
            _widget_file(name_attribute={"name": "name", "kind": "Text", "branch": None}),
        )
        after = _read_widget(load_client, admin_headers)

    assert body["schema_updated"] is False
    assert _warnings_of_type(body, "ignored_value") == [
        {
            "type": "ignored_value",
            "kinds": [{"kind": WIDGET_KIND, "field": "name"}],
            "message": "'branch' cannot be cleared with null, the submitted value is ignored",
        }
    ]
    assert after == before


async def test_a_null_human_friendly_id_on_a_node_is_ignored_with_a_warning(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    name_attribute = {"name": "name", "kind": "Text", "unique": True}

    with load_client:
        _load(
            load_client,
            admin_headers,
            _widget_file(name_attribute=name_attribute, human_friendly_id=["name__value"]),
        )
        before = _read_widget(load_client, admin_headers)
        body = _load(load_client, admin_headers, _widget_file(name_attribute=name_attribute, human_friendly_id=None))
        after = _read_widget(load_client, admin_headers)

    assert body["schema_updated"] is False
    assert _warnings_of_type(body, "ignored_value") == [
        {
            "type": "ignored_value",
            "kinds": [{"kind": WIDGET_KIND, "field": None}],
            "message": "'human_friendly_id' cannot be cleared with null, the submitted value is ignored",
        }
    ]
    assert after == before
    assert after["human_friendly_id"] == ["name__value"]


def _post_load(client: TestClient, headers: dict[str, str], name_attribute: dict[str, Any]) -> dict[str, Any]:
    response = client.post(
        "/api/schema/load", headers=headers, json={"schemas": [_widget_file(name_attribute=name_attribute)]}
    )
    assert response.status_code == 422, response.text
    return response.json()


async def test_a_null_on_a_misspelled_key_fails_as_an_unknown_field(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        body = _post_load(load_client, admin_headers, {"name": "name", "kind": "Text", "defualt_value": None})

    assert [(error["loc"], error["msg"]) for error in body["detail"]] == [
        (
            ["body", "schemas", 0, "nodes", 0, "attributes", 0, "defualt_value"],
            "Unknown field, it is not part of the schema",
        )
    ]


async def test_a_null_kind_on_an_attribute_fails_validation(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        body = _post_load(load_client, admin_headers, {"name": "name", "kind": None})

    assert [error["loc"] for error in body["detail"]] == [["body", "schemas", 0, "nodes", 0, "attributes", 0]]
    # The rest of the message lists every attribute kind.
    assert body["detail"][0]["msg"].startswith(
        "Input tag 'None' found using 'kind' does not match any of the expected tags"
    )


async def test_a_check_with_a_null_regex_reports_the_change_and_changes_nothing(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(
            load_client,
            admin_headers,
            _widget_file(name_attribute={"name": "name", "kind": "Text", "parameters": {"regex": STORED_REGEX}}),
        )
        response = load_client.post(
            "/api/schema/check",
            headers=admin_headers,
            json={
                "schemas": [
                    _widget_file(name_attribute={"name": "name", "kind": "Text", "parameters": {"regex": None}})
                ]
            },
        )
        widget = _read_widget(load_client, admin_headers)

    assert response.status_code == 202, response.text
    assert response.json()["diff"] == {
        "added": {},
        "changed": {
            WIDGET_KIND: {
                "added": {},
                "changed": {
                    "attributes": {
                        "added": {},
                        "changed": {
                            "name": {
                                "added": {},
                                "changed": {
                                    "parameters": {"added": {}, "changed": {"regex": None}, "removed": {}},
                                    "regex": None,
                                },
                                "removed": {},
                            }
                        },
                        "removed": {},
                    }
                },
                "removed": {},
            }
        },
        "removed": {},
    }
    assert _attribute(widget, "name")["parameters"]["regex"] == STORED_REGEX
