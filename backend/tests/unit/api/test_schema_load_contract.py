from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from infrahub_sdk.schema import validate_schema
from infrahub_sdk.schema.generated.contract import READ_ONLY_FIELDS
from infrahub_sdk.schema.generated.write import InfrahubSchemaWrite
from pydantic import ValidationError as PydanticValidationError

from infrahub.api.schema import SchemaLoadAPI, SchemaReadAPI, SchemasLoadAPI
from infrahub.core.constants import ComputedAttributeKind, HashableModelState
from infrahub.core.schema import SchemaRoot, SchemaWarningType
from infrahub.core.schema.attribute_parameters import NumberPoolParameters
from tests.helpers.schema.snow import SNOW_INCIDENT, SNOW_REQUEST, SNOW_TASK
from tests.helpers.schema_errors import error_paths


def _full_internal_dump() -> dict[str, Any]:
    """A full internal SchemaRoot dump, carrying read-only/internal fields (ids, state, ...)."""
    return SchemaRoot(version="1.0", generics=[SNOW_TASK], nodes=[SNOW_INCIDENT, SNOW_REQUEST]).model_dump()


@dataclass
class LoadContractCase:
    name: str
    payload: dict[str, Any] = field(default_factory=dict)
    accepted: bool = True
    use_full_dump: bool = False
    warning_messages: list[str] | None = None
    """Exact contract warnings an accepted payload must produce; None leaves them unchecked."""


def _node_with_containers(containers: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [
            {
                "namespace": "Test",
                "name": "Widget",
                "containers": containers,
                "attributes": [
                    {"name": "field_one", "kind": "Text", "container": "lacp"},
                    {"name": "field_two", "kind": "Text", "optional": True, "container": "layer2"},
                ],
                "relationships": [
                    {"name": "gadgets", "peer": "TestGadget", "cardinality": "many", "container": "layer2"}
                ],
            }
        ],
    }


LOAD_CONTRACT_CASES = [
    LoadContractCase(name="full-internal-dump-accepted", use_full_dump=True, accepted=True),
    LoadContractCase(
        name="minimal-write-payload",
        payload={
            "version": "1.0",
            "nodes": [{"namespace": "Test", "name": "Widget", "attributes": [{"name": "field_one", "kind": "Text"}]}],
        },
        accepted=True,
    ),
    LoadContractCase(
        name="unknown-field-on-extension-rejected",
        payload={"version": "1.0", "extensions": {"nodes": [{"kind": "BuiltinTag", "namespace": "Dropped"}]}},
        accepted=False,
    ),
    LoadContractCase(
        name="unknown-field-on-node-rejected",
        payload={"version": "1.0", "nodes": [{"namespace": "Test", "name": "Widget", "not_a_field": 1}]},
        accepted=False,
    ),
    LoadContractCase(
        name="read-only-field-on-attribute-accepted",
        payload={
            "version": "1.0",
            "nodes": [
                {
                    "namespace": "Test",
                    "name": "Widget",
                    "attributes": [{"name": "field_one", "kind": "Text", "inherited": True, "state": "present"}],
                }
            ],
        },
        accepted=True,
    ),
    LoadContractCase(
        name="unknown-field-on-attribute-rejected",
        payload={
            "version": "1.0",
            "nodes": [
                {
                    "namespace": "Test",
                    "name": "Widget",
                    "attributes": [{"name": "field_one", "kind": "Text", "not_a_field": 1}],
                }
            ],
        },
        accepted=False,
    ),
    LoadContractCase(
        name="read-only-field-on-relationship-accepted",
        payload={
            "version": "1.0",
            "nodes": [
                {
                    "namespace": "Test",
                    "name": "Widget",
                    "relationships": [
                        {"name": "gadgets", "peer": "TestGadget", "cardinality": "many", "inherited": True}
                    ],
                }
            ],
        },
        accepted=True,
    ),
    LoadContractCase(
        name="unknown-field-on-relationship-rejected",
        payload={
            "version": "1.0",
            "nodes": [
                {
                    "namespace": "Test",
                    "name": "Widget",
                    "relationships": [
                        {"name": "gadgets", "peer": "TestGadget", "cardinality": "many", "not_a_field": 1}
                    ],
                }
            ],
        },
        accepted=False,
    ),
    LoadContractCase(
        name="computed-attribute-accepted",
        payload={
            "version": "1.0",
            "nodes": [
                {
                    "namespace": "Test",
                    "name": "Widget",
                    "attributes": [
                        {
                            "name": "field_one",
                            "kind": "Text",
                            "optional": True,
                            "read_only": True,
                            "computed_attribute": {
                                "kind": "Jinja2",
                                "jinja2_template": "{{ name__value }}",
                            },
                        }
                    ],
                }
            ],
        },
        accepted=True,
    ),
    LoadContractCase(
        name="unknown-field-on-computed-attribute-rejected",
        payload={
            "version": "1.0",
            "nodes": [
                {
                    "namespace": "Test",
                    "name": "Widget",
                    "attributes": [
                        {
                            "name": "field_one",
                            "kind": "Text",
                            "computed_attribute": {
                                "kind": "Jinja2",
                                "jinja2_template": "{{ name__value }}",
                                "not_a_field": 1,
                            },
                        }
                    ],
                }
            ],
        },
        accepted=False,
    ),
    LoadContractCase(
        name="computed-attribute-unknown-kind-rejected",
        payload={
            "version": "1.0",
            "nodes": [
                {
                    "namespace": "Test",
                    "name": "Widget",
                    "attributes": [{"name": "field_one", "kind": "Text", "computed_attribute": {"kind": "Nope"}}],
                }
            ],
        },
        accepted=False,
    ),
    LoadContractCase(name="null-extensions-tolerated", payload={"version": "1.0", "extensions": None}, accepted=True),
    LoadContractCase(
        name="out-of-range-attribute-name-rejected",
        payload={
            "version": "1.0",
            "nodes": [{"namespace": "Test", "name": "Widget", "attributes": [{"name": "ab", "kind": "Text"}]}],
        },
        accepted=False,
    ),
    LoadContractCase(
        name="missing-version-rejected",
        payload={
            "nodes": [{"namespace": "Test", "name": "Widget", "attributes": [{"name": "field_one", "kind": "Text"}]}],
        },
        accepted=False,
    ),
    LoadContractCase(
        name="containers-and-container-accepted",
        payload=_node_with_containers(
            [
                {"name": "lacp", "label": "LACP", "order_weight": 100},
                {"name": "layer2", "label": "Layer 2", "description": "Switching settings", "collapsed": True},
            ]
        ),
        accepted=True,
        warning_messages=[],
    ),
    LoadContractCase(
        name="unknown-field-inside-container-rejected",
        payload=_node_with_containers(
            [{"name": "lacp", "label": "LACP", "not_a_field": 1}, {"name": "layer2", "label": "Layer 2"}]
        ),
        accepted=False,
    ),
    LoadContractCase(
        name="container-missing-label-rejected",
        payload=_node_with_containers([{"name": "lacp"}, {"name": "layer2", "label": "Layer 2"}]),
        accepted=False,
    ),
    LoadContractCase(
        name="container-name-outside-format-rejected",
        payload=_node_with_containers([{"name": "lacp", "label": "LACP"}, {"name": "Layer-2", "label": "Layer 2"}]),
        accepted=False,
    ),
    LoadContractCase(
        name="container-state-absent-accepted-without-warning",
        payload=_node_with_containers(
            [{"name": "lacp", "label": "LACP"}, {"name": "layer2", "label": "Layer 2", "state": "absent"}]
        ),
        accepted=True,
        warning_messages=[],
    ),
    LoadContractCase(
        name="null-container-on-a-field-accepted",
        payload={
            "version": "1.0",
            "nodes": [
                {
                    "namespace": "Test",
                    "name": "Widget",
                    "attributes": [{"name": "field_one", "kind": "Text", "container": None}],
                    "relationships": [
                        {"name": "gadgets", "peer": "TestGadget", "cardinality": "many", "container": None}
                    ],
                }
            ],
        },
        accepted=True,
        warning_messages=[],
    ),
    LoadContractCase(
        name="inherited-flag-inside-container-is-read-only",
        payload=_node_with_containers(
            [{"name": "lacp", "label": "LACP", "inherited": True}, {"name": "layer2", "label": "Layer 2"}]
        ),
        accepted=True,
        warning_messages=["'containers.inherited' is a read-only field, the submitted value is ignored"],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(tc, id=tc.name) for tc in LOAD_CONTRACT_CASES])
def test_schema_load_contract(case: LoadContractCase) -> None:
    payload = _full_internal_dump() if case.use_full_dump else case.payload
    if case.accepted:
        loaded = SchemaLoadAPI.model_validate(payload)
        assert loaded.internal_schema is not None
        if case.warning_messages is not None:
            assert [warning.message for warning in loaded.contract_warnings] == case.warning_messages
    else:
        with pytest.raises(ValueError, match=r"validation errors? for SchemaLoadAPI"):
            SchemaLoadAPI.model_validate(payload)


@pytest.mark.parametrize("case", [pytest.param(tc, id=tc.name) for tc in LOAD_CONTRACT_CASES])
def test_offline_validation_matches_load_contract_verdict(case: LoadContractCase) -> None:
    # The published write contract is only useful if a payload can be checked before submission:
    # the SDK's offline validator must reach the same accept/reject verdict as the load endpoint.
    payload = _full_internal_dump() if case.use_full_dump else case.payload

    result = validate_schema(schema=payload)

    assert result.valid is case.accepted, result.messages


def _read_only_payload() -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [
            {
                "namespace": "Test",
                "name": "Widget",
                "hierarchy": "TestThing",
                "attributes": [{"name": "field_one", "kind": "Text", "inherited": True, "state": "absent"}],
                "relationships": [{"name": "gadgets", "peer": "TestGadget", "cardinality": "many", "inherited": True}],
            }
        ],
    }


def test_read_only_fields_do_not_reach_the_internal_schema() -> None:
    # A read-only field is accepted so a schema read back from Infrahub still loads, but the
    # submitted value must never win over the server-owned one: ``inherited`` stays False.
    loaded = SchemaLoadAPI.model_validate(_read_only_payload())

    node = loaded.internal_schema.nodes[0]
    assert node.attributes[0].inherited is False
    assert node.relationships[0].inherited is False
    # ``state`` is settable, so the submitted value must survive where ``inherited`` did not
    assert node.attributes[0].state is HashableModelState.ABSENT
    assert loaded.internal_schema.nodes[0].hierarchy is None


def test_inherited_flag_inside_container_does_not_reach_the_internal_schema() -> None:
    payload = _node_with_containers(
        [{"name": "lacp", "label": "LACP", "inherited": True}, {"name": "layer2", "label": "Layer 2"}]
    )

    loaded = SchemaLoadAPI.model_validate(payload)

    assert [(container.name, container.inherited) for container in loaded.internal_schema.nodes[0].containers] == [
        ("lacp", False),
        ("layer2", False),
    ]


def test_read_only_fields_are_reported_as_warnings_grouped_by_field() -> None:
    # The load response carries these back to the user, so each distinct read-only field is one
    # warning naming every kind and element that set it, not one warning per occurrence.
    loaded = SchemaLoadAPI.model_validate(_read_only_payload())

    assert [warning.type for warning in loaded.contract_warnings] == [
        SchemaWarningType.DEPRECATION,
        SchemaWarningType.DEPRECATION,
    ]
    reported = {
        warning.message: sorted((kind.kind, kind.field) for kind in warning.kinds)
        for warning in loaded.contract_warnings
    }
    assert reported == {
        "'hierarchy' is a read-only field, the submitted value is ignored": [("TestWidget", None)],
        "'inherited' is a read-only field, the submitted value is ignored": [
            ("TestWidget", "field_one"),
            ("TestWidget", "gadgets"),
        ],
    }


def test_a_payload_without_read_only_fields_reports_no_warning() -> None:
    payload = {
        "version": "1.0",
        "nodes": [{"namespace": "Test", "name": "Widget", "attributes": [{"name": "field_one", "kind": "Text"}]}],
    }

    assert SchemaLoadAPI.model_validate(payload).contract_warnings == []


def test_root_read_only_fields_cover_the_read_api_response() -> None:
    # A raw GET /api/schema body resubmitted to the load endpoint must warn rather than fail, so
    # every top-level key the read response adds over the write root is classified as read-only.
    read_only = READ_ONLY_FIELDS[InfrahubSchemaWrite.__name__]

    assert set(SchemaReadAPI.model_fields) - set(InfrahubSchemaWrite.model_fields) == read_only


@dataclass(frozen=True)
class UnknownFieldCase:
    name: str
    field_name: str
    value: Any


@pytest.mark.parametrize(
    "case",
    [
        UnknownFieldCase(name="value", field_name="inheritd", value=True),
        UnknownFieldCase(name="null", field_name="defualt_value", value=None),
    ],
    ids=lambda case: case.name,
)
def test_unknown_field_is_rejected_naming_the_field(case: UnknownFieldCase) -> None:
    payload = {
        "version": "1.0",
        "nodes": [
            {
                "namespace": "Test",
                "name": "Widget",
                "attributes": [{"name": "field_one", "kind": "Text", case.field_name: case.value}],
            }
        ],
    }

    with pytest.raises(PydanticValidationError, match=r"^1 validation error for SchemaLoadAPI") as exc_info:
        SchemaLoadAPI.model_validate(payload)

    assert [(error["loc"], error["input"], error["msg"]) for error in exc_info.value.errors()] == [
        (("nodes", 0, "attributes", 0, case.field_name), case.value, "Unknown field, it is not part of the schema")
    ]


def test_computed_attribute_survives_its_discriminated_union() -> None:
    # Each attribute kind and computed-attribute kind is a separate variant of a discriminated
    # union; dropping the fields of a sibling variant must not collapse a variant onto the wrong
    # one. ``transform`` belongs to the TransformPython variant, so setting it on a Jinja2 one is
    # tolerated with a warning rather than switching the variant.
    payload = {
        "version": "1.0",
        "nodes": [
            {
                "namespace": "Test",
                "name": "Widget",
                "attributes": [
                    {
                        "name": "field_one",
                        "kind": "Text",
                        "optional": True,
                        "read_only": True,
                        "computed_attribute": {
                            "kind": "Jinja2",
                            "jinja2_template": "{{ name__value }}",
                            "transform": "my_transform",
                        },
                    }
                ],
            }
        ],
    }

    loaded = SchemaLoadAPI.model_validate(payload)

    computed = loaded.internal_schema.nodes[0].attributes[0].computed_attribute
    assert computed is not None
    assert computed.kind is ComputedAttributeKind.JINJA2
    assert computed.jinja2_template == "{{ name__value }}"
    assert computed.transform is None
    assert "transform" not in loaded.model_dump()["nodes"][0]["attributes"][0]["computed_attribute"]
    # Named relative to its owner: `transform` is settable on a TransformPython computed
    # attribute, so the warning has to say which block the ignored value sat in.
    assert [warning.message for warning in loaded.contract_warnings] == [
        "'computed_attribute.transform' is a read-only field, the submitted value is ignored"
    ]


@dataclass(frozen=True)
class InvalidKindCase:
    name: str
    kind: str | None
    tag: str


@pytest.mark.parametrize(
    "case",
    [
        InvalidKindCase(name="out_of_enum", kind="NotAKind", tag="NotAKind"),
        InvalidKindCase(name="null", kind=None, tag="None"),
    ],
    ids=lambda case: case.name,
)
def test_invalid_attribute_kind_is_rejected_naming_the_value(case: InvalidKindCase) -> None:
    payload = {
        "version": "1.0",
        "nodes": [{"namespace": "Test", "name": "Widget", "attributes": [{"name": "field_one", "kind": case.kind}]}],
    }

    with pytest.raises(PydanticValidationError, match=r"^1 validation error for SchemaLoadAPI") as exc_info:
        SchemaLoadAPI.model_validate(payload)

    errors = exc_info.value.errors()
    assert len(errors) == 1, errors
    # The invalid kind fails the attribute discriminator, so the location stops at the attribute.
    assert errors[0]["loc"] == ("nodes", 0, "attributes", 0)
    assert errors[0]["input"] == {"name": "field_one", "kind": case.kind}
    assert errors[0]["msg"].startswith(
        f"Input tag '{case.tag}' found using 'kind' does not match any of the expected tags:"
    )


def _schema_load_client() -> TestClient:
    app = FastAPI()

    @app.post("/schema/load")
    def load(schemas: SchemasLoadAPI) -> dict[str, int]:
        return {"schemas": len(schemas.schemas)}

    return TestClient(app)


def test_load_request_reports_one_error_per_violation_located_on_the_field() -> None:
    payload = {
        "schemas": [
            {
                "version": "1.0",
                "extensions": {
                    "nodes": [
                        {
                            "kind": "BuiltinTag",
                            "namespace": "Forbidden",
                            "attributes": [{"name": "speed", "kind": "Number", "made_up": True}],
                        }
                    ]
                },
            }
        ]
    }

    response = _schema_load_client().post("/schema/load", json=payload)

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert {item["type"] for item in detail} == {"value_error"}
    assert error_paths(detail) == [
        ("body.schemas[0].extensions.nodes[0].namespace", "Forbidden", "Unknown field, it is not part of the schema"),
        (
            "body.schemas[0].extensions.nodes[0].attributes[0].made_up",
            True,
            "Unknown field, it is not part of the schema",
        ),
    ]


def test_number_pool_allocation_scope_reaches_the_internal_schema() -> None:
    payload = {
        "version": "1.0",
        "nodes": [
            {
                "namespace": "Test",
                "name": "Widget",
                "attributes": [
                    {"name": "site", "kind": "Text"},
                    {
                        "name": "site_index",
                        "kind": "NumberPool",
                        "optional": True,
                        "parameters": {"start_range": 1, "end_range": 100, "allocation_scope": ["site"]},
                    },
                ],
            }
        ],
    }

    loaded = SchemaLoadAPI.model_validate(payload)

    parameters = loaded.internal_schema.nodes[0].attributes[1].parameters
    assert isinstance(parameters, NumberPoolParameters)
    assert parameters.allocation_scope == ["site"]


def test_dropdown_choice_state_reaches_the_internal_schema() -> None:
    # ``state: absent`` is how a schema file removes a single choice, so it must survive the load.
    payload = {
        "version": "1.0",
        "generics": [
            {
                "name": "Resource",
                "namespace": "Testing",
                "attributes": [
                    {
                        "name": "criticality",
                        "kind": "Dropdown",
                        "optional": True,
                        "choices": [{"name": "tier_1"}, {"name": "tier_2", "state": "absent"}, {"name": "tier_3"}],
                    }
                ],
            }
        ],
    }

    loaded = SchemaLoadAPI.model_validate(payload)

    choices = loaded.internal_schema.generics[0].attributes[0].choices
    assert choices is not None
    assert [(choice.name, choice.state) for choice in choices] == [
        ("tier_1", HashableModelState.PRESENT),
        ("tier_2", HashableModelState.ABSENT),
        ("tier_3", HashableModelState.PRESENT),
    ]
    assert loaded.contract_warnings == []


@pytest.mark.parametrize(
    "value",
    [
        pytest.param([{"namespace": "Infra"}], id="list"),
        pytest.param([], id="empty_list"),
        pytest.param(None, id="null"),
    ],
)
def test_migrate_on_a_node_extension_is_rejected(value: list[dict[str, str]] | None) -> None:
    payload = {"version": "1.0", "extensions": {"nodes": [{"kind": "BuiltinTag", "migrate": value}]}}

    with pytest.raises(PydanticValidationError, match=r"^1 validation error for SchemaLoadAPI") as exc_info:
        SchemaLoadAPI.model_validate(payload)

    assert [(error["loc"], error["input"], error["msg"]) for error in exc_info.value.errors()] == [
        (("extensions", "nodes", 0, "migrate"), value, "Unknown field, it is not part of the schema")
    ]


def test_unknown_key_in_a_migrate_entry_is_rejected() -> None:
    payload = {
        "version": "1.0",
        "nodes": [
            {
                "namespace": "Dcim",
                "name": "Device",
                "migrate": [{"namspace": "Infra"}],
                "attributes": [{"name": "hostname", "kind": "Text", "migrate": [{"name": "name", "nmae": "label"}]}],
            }
        ],
    }

    with pytest.raises(PydanticValidationError, match=r"^2 validation errors for SchemaLoadAPI") as exc_info:
        SchemaLoadAPI.model_validate(payload)

    assert [(error["loc"], error["input"], error["msg"]) for error in exc_info.value.errors()] == [
        (("nodes", 0, "attributes", 0, "migrate", 0, "nmae"), "label", "Unknown field, it is not part of the schema"),
        (("nodes", 0, "migrate", 0, "namspace"), "Infra", "Unknown field, it is not part of the schema"),
    ]


def test_empty_name_in_a_migrate_entry_is_rejected() -> None:
    payload = {
        "version": "1.0",
        "nodes": [
            {
                "namespace": "Dcim",
                "name": "Device",
                "migrate": [{"name": ""}],
                "attributes": [{"name": "hostname", "kind": "Text", "migrate": [{"name": ""}]}],
            }
        ],
    }

    with pytest.raises(PydanticValidationError, match=r"^2 validation errors for SchemaLoadAPI") as exc_info:
        SchemaLoadAPI.model_validate(payload)

    assert [(error["loc"], error["msg"]) for error in exc_info.value.errors()] == [
        (("nodes", 0, "attributes", 0, "Text", "migrate", 0, "name"), r"String should match pattern '^[a-z0-9\_]+$'"),
        (("nodes", 0, "migrate", 0, "name"), "String should match pattern '^[A-Z][a-zA-Z0-9]+$'"),
    ]
