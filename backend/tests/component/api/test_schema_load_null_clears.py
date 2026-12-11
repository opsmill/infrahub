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


VLAN_KIND = "TestVlan"
VLAN_RANGES = [{"start": 100, "end": 199}]
INTERFACE_KIND = "TestInterface"
ETHERNET_KIND = "TestEthernet"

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


def _name_parameters(client: TestClient, headers: dict[str, str], kind: str = WIDGET_KIND, **kwargs: Any) -> Any:
    return _attribute(_read(client, headers, kind, **kwargs), "name")["parameters"]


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


async def test_null_parameters_clear_every_parameter_and_empty_parameters_change_nothing(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    stored = {"regex": STORED_REGEX, "min_length": 2, "max_length": 50}

    with load_client:
        _load(load_client, admin_headers, _widget_file(name_attribute=_name(parameters=stored)))
        empty_body = _load(load_client, admin_headers, _widget_file(name_attribute=_name(parameters={})))
        after_empty = _name_parameters(load_client, admin_headers)
        null_body = _load(load_client, admin_headers, _widget_file(name_attribute=_name(parameters=None)))
        widget = _read_widget(load_client, admin_headers)

    assert empty_body["schema_updated"] is False
    assert after_empty == stored
    assert null_body["schema_updated"] is True
    name = _attribute(widget, "name")
    assert name["parameters"] == {"regex": None, "min_length": None, "max_length": None}
    assert (name["regex"], name["min_length"], name["max_length"]) == (None, None, None)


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


@pytest.mark.parametrize("parameters", [None, {"ranges": None}], ids=["parameters", "ranges"])
async def test_a_null_on_number_pool_parameters_is_ignored_with_a_warning(
    db: InfrahubDatabase,
    load_client: TestClient,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    parameters: dict[str, Any] | None,
) -> None:
    with load_client:
        _load(load_client, admin_headers, _vlan_file(parameters={"ranges": VLAN_RANGES}))
    await _provision_number_pools(db=db, monkeypatch=monkeypatch)
    ranges_before = await _pool_ranges(db=db)
    with load_client:
        body = _load(load_client, admin_headers, _vlan_file(parameters=parameters))
        vlan = _read(load_client, admin_headers, VLAN_KIND)
    await _provision_number_pools(db=db, monkeypatch=monkeypatch)
    ranges_after = await _pool_ranges(db=db)

    assert _warnings_of_type(body, "ignored_value") == [
        {
            "type": "ignored_value",
            "kinds": [{"kind": VLAN_KIND, "field": "vlan_id"}],
            "message": "The parameters of the NumberPool attribute 'vlan_id' cannot be cleared, "
            "the submitted value is ignored",
        }
    ]
    assert body["schema_updated"] is False
    assert [(item["start"], item["end"]) for item in _attribute(vlan, "vlan_id")["parameters"]["ranges"]] == [
        (100, 199)
    ]
    assert ranges_before == [(100, 199)]
    assert ranges_after == [(100, 199)]


async def test_a_null_regex_parameter_also_clears_the_deprecated_regex(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(load_client, admin_headers, _widget_file(name_attribute=_name(regex=STORED_REGEX)))
        _load(load_client, admin_headers, _widget_file(name_attribute=_name(parameters={"regex": None})))
        name = _attribute(_read_widget(load_client, admin_headers), "name")

    assert (name["parameters"]["regex"], name["regex"]) == (None, None)


async def test_null_parameters_also_clear_the_deprecated_fields(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(
            load_client,
            admin_headers,
            _widget_file(name_attribute=_name(regex=STORED_REGEX, min_length=2, max_length=50)),
        )
        _load(load_client, admin_headers, _widget_file(name_attribute=_name(parameters=None)))
        name = _attribute(_read_widget(load_client, admin_headers), "name")

    assert name["parameters"] == {"regex": None, "min_length": None, "max_length": None}
    assert (name["regex"], name["min_length"], name["max_length"]) == (None, None, None)


async def test_a_null_on_the_deprecated_regex_keeps_the_stored_regex_and_warns(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(load_client, admin_headers, _widget_file(name_attribute=_name(parameters={"regex": STORED_REGEX})))
        body = _load(load_client, admin_headers, _widget_file(name_attribute=_name(regex=None)))
        name = _attribute(_read_widget(load_client, admin_headers), "name")

    assert body["schema_updated"] is False
    assert _warnings_of_type(body, "ignored_value") == [
        {
            "type": "ignored_value",
            "kinds": [{"kind": WIDGET_KIND, "field": "name"}],
            "message": "'regex' cannot be cleared with null, the submitted value is ignored",
        }
    ]
    assert name["parameters"]["regex"] == STORED_REGEX


def _interface_file(name_parameters: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": "1.0",
        "generics": [
            {"name": "Interface", "namespace": "Test", "attributes": [_name(parameters=name_parameters)]},
        ],
        "nodes": [{"name": "Ethernet", "namespace": "Test", "inherit_from": [INTERFACE_KIND]}],
    }


async def test_a_null_regex_on_a_generic_attribute_clears_it_on_every_inheriting_node(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(load_client, admin_headers, _interface_file(name_parameters={"regex": "^eth"}))
        ethernet_before = _name_parameters(load_client, admin_headers, kind=ETHERNET_KIND)["regex"]
        _load(load_client, admin_headers, _interface_file(name_parameters={"regex": None}))
        interface_regex = _name_parameters(load_client, admin_headers, kind=INTERFACE_KIND)["regex"]
        ethernet_regex = _name_parameters(load_client, admin_headers, kind=ETHERNET_KIND)["regex"]

    assert ethernet_before == "^eth"
    assert (interface_regex, ethernet_regex) == (None, None)


async def test_a_null_regex_also_clears_the_generated_profile_and_template(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    generated = {"generate_profile": True, "generate_template": True}

    with load_client:
        _load(
            load_client,
            admin_headers,
            _widget_file(name_attribute=_name(parameters={"regex": STORED_REGEX}), **generated),
        )
        before = [
            _name_parameters(load_client, admin_headers, kind=kind)["regex"]
            for kind in (f"Profile{WIDGET_KIND}", f"Template{WIDGET_KIND}")
        ]
        _load(load_client, admin_headers, _widget_file(name_attribute=_name(parameters={"regex": None}), **generated))
        after = [
            _name_parameters(load_client, admin_headers, kind=kind)["regex"]
            for kind in (f"Profile{WIDGET_KIND}", f"Template{WIDGET_KIND}")
        ]

    assert before == [STORED_REGEX, STORED_REGEX]
    assert after == [None, None]


async def test_a_later_file_of_the_same_load_wins_over_an_earlier_one(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    def regex_file(regex: str | None) -> dict[str, Any]:
        return _widget_file(name_attribute=_name(parameters={"regex": regex}))

    with load_client:
        _load(load_client, admin_headers, regex_file(STORED_REGEX))
        _load(load_client, admin_headers, regex_file(None), regex_file("^b"))
        set_after_null = _name_parameters(load_client, admin_headers)["regex"]
        _load(load_client, admin_headers, regex_file("^c"), regex_file(None))
        null_after_set = _name_parameters(load_client, admin_headers)["regex"]

    assert set_after_null == "^b"
    assert null_after_set is None


async def test_a_parameter_set_after_null_parameters_keeps_the_other_stored_parameters_and_warns(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(
            load_client,
            admin_headers,
            _widget_file(name_attribute=_name(parameters={"regex": STORED_REGEX, "min_length": 2, "max_length": 50})),
        )
        body = _load(
            load_client,
            admin_headers,
            _widget_file(name_attribute=_name(parameters=None)),
            _widget_file(name_attribute=_name(parameters={"max_length": 30})),
        )
        parameters = _name_parameters(load_client, admin_headers)

    assert parameters == {"regex": STORED_REGEX, "min_length": 2, "max_length": 30}
    assert _warnings_of_type(body, "kept_value") == [
        {
            "type": "kept_value",
            "kinds": [{"kind": WIDGET_KIND, "field": "name"}],
            "message": f"'{field_path}' is not in the file and keeps its stored value, set it to null to remove it",
        }
        for field_path in ("parameters.min_length", "parameters.regex")
    ]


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


async def test_a_null_default_value_removes_the_default_and_keeps_the_attribute_optional(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(load_client, admin_headers, _status_file(default_value="up"))
        status_before = _attribute(_read_widget(load_client, admin_headers), "status")
        first_body = _load(load_client, admin_headers, _status_file(default_value=None))
        status_after_first = _attribute(_read_widget(load_client, admin_headers), "status")
        second_body = _load(load_client, admin_headers, _status_file(default_value=None))
        status_after_second = _attribute(_read_widget(load_client, admin_headers), "status")

    assert (status_before["default_value"], status_before["optional"]) == ("up", True)
    assert first_body["schema_updated"] is True
    assert (status_after_first["default_value"], status_after_first["optional"]) == (None, True)
    assert second_body["schema_updated"] is False
    assert (status_after_second["default_value"], status_after_second["optional"]) == (None, True)


async def test_a_node_created_before_the_default_value_is_cleared_keeps_the_default(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(load_client, admin_headers, _status_file(default_value="up"))
        _create_widget(load_client, admin_headers)
        _load(load_client, admin_headers, _status_file(default_value=None))
        statuses = _widget_statuses(load_client, admin_headers)

    assert statuses == ["up"]


async def test_an_optional_attribute_stays_optional_when_the_file_has_no_optional_key(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(load_client, admin_headers, _status_file(optional=True))
        body = _load(load_client, admin_headers, _status_file())
        status = _attribute(_read_widget(load_client, admin_headers), "status")

    assert body["schema_updated"] is False
    assert (status["default_value"], status["optional"]) == (None, True)


async def test_an_optional_attribute_renamed_by_id_stays_optional_when_the_file_has_no_optional_key(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    def widget_with(attribute: dict[str, Any]) -> dict[str, Any]:
        return {
            "version": "1.0",
            "nodes": [
                {
                    "name": "Widget",
                    "namespace": "Test",
                    "attributes": [{"name": "name", "kind": "Text"}, attribute],
                }
            ],
        }

    with load_client:
        _load(load_client, admin_headers, widget_with({"name": "note", "kind": "Text", "optional": True}))
        note_id = _attribute(_read_widget(load_client, admin_headers), "note")["id"]
        body = _load(load_client, admin_headers, widget_with({"id": note_id, "name": "remark", "kind": "Text"}))
        widget = _read_widget(load_client, admin_headers)

    assert body["schema_updated"] is True
    assert {attribute["name"] for attribute in widget["attributes"]} == {"name", "remark"}
    assert (_attribute(widget, "remark")["id"], _attribute(widget, "remark")["optional"]) == (note_id, True)


async def test_an_optional_false_key_makes_an_optional_attribute_required(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    with load_client:
        _load(load_client, admin_headers, _status_file(optional=True))
        body = _load(load_client, admin_headers, _status_file(optional=False))
        status = _attribute(_read_widget(load_client, admin_headers), "status")

    assert body["schema_updated"] is True
    assert status["optional"] is False


async def test_a_null_enum_removes_the_enum(load_client: TestClient, admin_headers: dict[str, str]) -> None:
    with load_client:
        _load(load_client, admin_headers, _status_file(optional=True, enum=["up", "down"]))
        enum_before = _attribute(_read_widget(load_client, admin_headers), "status")["enum"]
        first_body = _load(load_client, admin_headers, _status_file(optional=True, enum=None))
        enum_after = _attribute(_read_widget(load_client, admin_headers), "status")["enum"]
        second_body = _load(load_client, admin_headers, _status_file(optional=True, enum=None))

    assert enum_before == ["up", "down"]
    assert first_body["schema_updated"] is True
    assert enum_after is None
    assert second_body["schema_updated"] is False


RACK_KIND = "TestRack"
BUNDLE_KIND = "TestBundle"


def _rack_file(common_parent: str | None) -> dict[str, Any]:
    def rack_relationship() -> dict[str, Any]:
        return {"name": "rack", "peer": RACK_KIND, "kind": "Parent", "cardinality": "one", "optional": False}

    return {
        "version": "1.0",
        "nodes": [
            {"name": "Rack", "namespace": "Test", "attributes": [_name(unique=True)]},
            {
                "name": "Port",
                "namespace": "Test",
                "attributes": [_name()],
                "relationships": [rack_relationship()],
            },
            {
                "name": "Bundle",
                "namespace": "Test",
                "attributes": [_name()],
                "relationships": [
                    rack_relationship(),
                    {"name": "members", "peer": "TestPort", "cardinality": "many", "common_parent": common_parent},
                ],
            },
        ],
    }


async def test_a_null_common_parent_removes_the_common_parent(
    load_client: TestClient, admin_headers: dict[str, str]
) -> None:
    def members(schema: dict[str, Any]) -> dict[str, Any]:
        return next(relationship for relationship in schema["relationships"] if relationship["name"] == "members")

    with load_client:
        _load(load_client, admin_headers, _rack_file(common_parent="rack"))
        common_parent_before = members(_read(load_client, admin_headers, BUNDLE_KIND))["common_parent"]
        first_body = _load(load_client, admin_headers, _rack_file(common_parent=None))
        common_parent_after = members(_read(load_client, admin_headers, BUNDLE_KIND))["common_parent"]
        second_body = _load(load_client, admin_headers, _rack_file(common_parent=None))

    assert common_parent_before == "rack"
    assert first_body["schema_updated"] is True
    assert common_parent_after is None
    assert second_body["schema_updated"] is False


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
