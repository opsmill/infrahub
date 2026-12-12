from typing import Any

import pytest
from fastapi.testclient import TestClient

from infrahub import lock
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.database import InfrahubDatabase
from infrahub.lock import InfrahubLockRegistry
from infrahub.pools.number_pool_repository import NumberPoolRepository
from infrahub.schema.export.models import SchemaExportMode
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from tests.helpers.number_pool import provision_schema_number_pools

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


VLAN_KIND = "TestVlan"
VLAN_RANGES = [{"start": 100, "end": 199}]

SCHEMA_CHANGE_OPERATIONS_QUERY = """
query {
  InfrahubSchemaChange(limit: 1, offset: 0) {
    edges {
      node {
        operations(limit: 50) {
          edges { node { operation_type kind element_name property_name value previous_value } }
        }
      }
    }
  }
}
"""


def _name(**fields: Any) -> dict[str, Any]:
    return {"name": "name", "kind": "Text", **fields}


def _read(client: TestClient, headers: dict[str, str], kind: str, branch: str | None = None) -> dict[str, Any]:
    url = f"/api/schema/{kind}" + (f"?branch={branch}" if branch else "")
    response = client.get(url, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _load_on(client: TestClient, headers: dict[str, str], branch: str, *schemas: dict[str, Any]) -> dict[str, Any]:
    response = client.post(f"/api/schema/load?branch={branch}", headers=headers, json={"schemas": list(schemas)})
    assert response.status_code == 200, response.text
    return response.json()


def _name_parameters(client: TestClient, headers: dict[str, str], branch: str | None = None) -> Any:
    return _attribute(_read(client, headers, WIDGET_KIND, branch=branch), "name")["parameters"]


async def test_a_null_regex_clears_the_regex_on_a_branch_and_on_main(
    db: InfrahubDatabase, load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    clear_regex = _widget_file(name_attribute=_name(parameters={"regex": None}))

    with load_client:
        _load(load_client, admin_headers, _widget_file(name_attribute=_name(parameters={"regex": STORED_REGEX})))
        branch = await create_branch(branch_name="clear-regex", db=db)
        branch_body = _load_on(load_client, admin_headers, branch.name, clear_regex)
        branch_regex = _name_parameters(load_client, admin_headers, branch=branch.name)["regex"]
        main_regex_after_branch_load = _name_parameters(load_client, admin_headers)["regex"]
        branch_reload_body = _load_on(load_client, admin_headers, branch.name, clear_regex)
        main_body = _load(load_client, admin_headers, clear_regex)
        main_regex = _name_parameters(load_client, admin_headers)["regex"]
        main_reload_body = _load(load_client, admin_headers, clear_regex)

    assert branch_body["schema_updated"] is True
    assert branch_regex is None
    assert main_regex_after_branch_load == STORED_REGEX
    assert branch_reload_body["schema_updated"] is False
    assert main_body["schema_updated"] is True
    assert main_body["diff"]["changed"] == {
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
    }
    assert main_regex is None
    assert main_reload_body["schema_updated"] is False


async def test_the_schema_change_of_a_branch_records_the_cleared_regex(
    db: InfrahubDatabase, load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(load_client, admin_headers, _widget_file(name_attribute=_name(parameters={"regex": STORED_REGEX})))
        branch = await create_branch(branch_name="schema-change-clear", db=db)
        _load_on(
            load_client, admin_headers, branch.name, _widget_file(name_attribute=_name(parameters={"regex": None}))
        )
        response = load_client.post(
            f"/graphql/{branch.name}", headers=admin_headers, json={"query": SCHEMA_CHANGE_OPERATIONS_QUERY}
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert "errors" not in body, body
    operations = [
        edge["node"] for edge in body["data"]["InfrahubSchemaChange"]["edges"][0]["node"]["operations"]["edges"]
    ]
    assert [operation for operation in operations if operation["element_name"] == "name"] == [
        {
            "operation_type": "ELEMENT_PROPERTY",
            "kind": WIDGET_KIND,
            "element_name": "name",
            "property_name": "parameters.regex",
            "value": None,
            "previous_value": STORED_REGEX,
        },
        {
            "operation_type": "ELEMENT_PROPERTY",
            "kind": WIDGET_KIND,
            "element_name": "name",
            "property_name": "regex",
            "value": None,
            "previous_value": STORED_REGEX,
        },
    ]


BUNDLE_KIND = "TestBundle"
STORED_PARAMETERS = {"regex": STORED_REGEX, "min_length": 2, "max_length": 50}
STORED_COMPUTED_ATTRIBUTE = {"kind": "Jinja2", "jinja2_template": "{{ name__value }}"}


def _every_clearable_field_file(*, cleared: bool) -> dict[str, Any]:
    """Return a schema file that sets every field a null can clear, or that clears each of them with a null."""

    def stored(value: Any) -> Any:
        return None if cleared else value

    def rack_relationship() -> dict[str, Any]:
        return {"name": "rack", "peer": "TestRack", "kind": "Parent", "cardinality": "one", "optional": False}

    return {
        "version": "1.0",
        "nodes": [
            {"name": "Rack", "namespace": "Test", "attributes": [_name(unique=True)]},
            {"name": "Port", "namespace": "Test", "attributes": [_name()], "relationships": [rack_relationship()]},
            {
                "name": "Bundle",
                "namespace": "Test",
                "attributes": [
                    _name(parameters=stored(STORED_PARAMETERS)),
                    {"name": "status", "kind": "Text", "default_value": stored("up")},
                    {"name": "state", "kind": "Text", "optional": True, "enum": stored(["up", "down"])},
                    {
                        "name": "label",
                        "kind": "Text",
                        "optional": True,
                        "read_only": not cleared,
                        "computed_attribute": stored(STORED_COMPUTED_ATTRIBUTE),
                    },
                ],
                "relationships": [
                    rack_relationship(),
                    {"name": "members", "peer": "TestPort", "cardinality": "many", "common_parent": stored("rack")},
                ],
            },
        ],
    }


def _clearable_fields(schema: dict[str, Any]) -> dict[str, Any]:
    name = _attribute(schema, "name")
    status = _attribute(schema, "status")
    members = next(relationship for relationship in schema["relationships"] if relationship["name"] == "members")
    return {
        "parameters": name["parameters"],
        "deprecated_parameters": (name["regex"], name["min_length"], name["max_length"]),
        "default_value": (status["default_value"], status["optional"]),
        "enum": _attribute(schema, "state")["enum"],
        "computed_attribute": _attribute(schema, "label")["computed_attribute"],
        "common_parent": members["common_parent"],
    }


async def test_a_load_that_clears_every_clearable_field_stores_none_and_a_second_load_changes_nothing(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(load_client, admin_headers, _every_clearable_field_file(cleared=False))
        before = _clearable_fields(_read(load_client, admin_headers, BUNDLE_KIND))
        first_body = _load(load_client, admin_headers, _every_clearable_field_file(cleared=True))
        after = _clearable_fields(_read(load_client, admin_headers, BUNDLE_KIND))
        second_body = _load(load_client, admin_headers, _every_clearable_field_file(cleared=True))

    assert before == {
        "parameters": STORED_PARAMETERS,
        "deprecated_parameters": (STORED_REGEX, 2, 50),
        "default_value": ("up", True),
        "enum": ["up", "down"],
        "computed_attribute": {"kind": "Jinja2", "jinja2_template": "{{ name__value }}"},
        "common_parent": "rack",
    }
    assert first_body["schema_updated"] is True
    assert after == {
        "parameters": {"regex": None, "min_length": None, "max_length": None},
        "deprecated_parameters": (None, None, None),
        "default_value": (None, True),
        "enum": None,
        "computed_attribute": None,
        "common_parent": None,
    }
    assert second_body["schema_updated"] is False


def _vlan_file(parameters: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [
            {
                "name": "Vlan",
                "namespace": "Test",
                "attributes": [
                    {"name": "vlan_id", "kind": "NumberPool", "read_only": True, "parameters": parameters},
                ],
            }
        ],
    }


async def _provision_number_pools(db: InfrahubDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
    # The lock registry of the closed test client is bound to that client's event loop.
    with monkeypatch.context() as patch:
        patch.setattr(lock, "registry", InfrahubLockRegistry(local_only=True))
        await provision_schema_number_pools(db=db)


async def _pool_ranges(db: InfrahubDatabase) -> list[tuple[int | None, int | None]]:
    pools = await NodeManager.query(
        db=db,
        schema=InfrahubKind.NUMBERPOOL,
        filters={"node__value": VLAN_KIND, "node_attribute__value": "vlan_id"},
        branch_agnostic=True,
    )
    assert len(pools) == 1
    ranges = await NumberPoolRepository(db=db).get_ranges(pool_id=pools[0].get_id())
    return [(item.start.value, item.end.value) for item in ranges]


async def test_a_null_on_number_pool_parameters_keeps_the_stored_pool_ranges(
    db: InfrahubDatabase, load_client: TestClient, admin_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    with load_client:
        _load(load_client, admin_headers, _vlan_file(parameters={"ranges": VLAN_RANGES}))
    await _provision_number_pools(db=db, monkeypatch=monkeypatch)
    ranges_before = await _pool_ranges(db=db)
    with load_client:
        _load(load_client, admin_headers, _vlan_file(parameters=None))
    await _provision_number_pools(db=db, monkeypatch=monkeypatch)
    ranges_after = await _pool_ranges(db=db)

    assert ranges_before == [(100, 199)]
    assert ranges_after == [(100, 199)]


def _status_file(**status_fields: Any) -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [
            {
                "name": "Widget",
                "namespace": "Test",
                "attributes": [_name(unique=True), {"name": "status", "kind": "Text", **status_fields}],
            }
        ],
    }


def _graphql(client: TestClient, headers: dict[str, str], query: str) -> dict[str, Any]:
    response = client.post("/graphql", headers=headers, json={"query": query})
    assert response.status_code == 200, response.text
    body = response.json()
    assert "errors" not in body, body
    return body["data"]


def _create_widget(client: TestClient, headers: dict[str, str]) -> None:
    data = _graphql(client, headers, 'mutation { TestWidgetCreate(data: {name: {value: "w1"}}) { ok } }')
    assert data["TestWidgetCreate"]["ok"] is True


def _widget_statuses(client: TestClient, headers: dict[str, str]) -> list[Any]:
    data = _graphql(client, headers, "query { TestWidget { edges { node { status { value } } } } }")
    return [edge["node"]["status"]["value"] for edge in data["TestWidget"]["edges"]]


async def test_a_node_created_before_the_default_value_is_cleared_keeps_the_default(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(load_client, admin_headers, _status_file(default_value="up"))
        _create_widget(load_client, admin_headers)
        _load(load_client, admin_headers, _status_file(default_value=None))
        statuses = _widget_statuses(load_client, admin_headers)

    assert statuses == ["up"]


def _export(client: TestClient, headers: dict[str, str], mode: SchemaExportMode) -> dict[str, Any]:
    response = client.get("/api/schema/export", headers=headers, params={"mode": mode.value, "namespaces": ["Test"]})
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_full_export_of_a_required_attribute_makes_it_required_where_the_export_is_loaded(
    db: InfrahubDatabase, load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(load_client, admin_headers, _status_file(optional=False))
        export = _export(load_client, admin_headers, mode=SchemaExportMode.FULL)
        branch = await create_branch(branch_name="load-export", db=db)
        _load_on(load_client, admin_headers, branch.name, _status_file(optional=True))
        optional_before = _attribute(_read(load_client, admin_headers, WIDGET_KIND, branch=branch.name), "status")[
            "optional"
        ]
        _load_on(load_client, admin_headers, branch.name, export)
        optional_after = _attribute(_read(load_client, admin_headers, WIDGET_KIND, branch=branch.name), "status")[
            "optional"
        ]

    exported_widget = next(node for node in export["nodes"] if node["name"] == "Widget")
    assert _attribute(exported_widget, "status")["optional"] is False
    assert optional_before is True
    assert optional_after is False
