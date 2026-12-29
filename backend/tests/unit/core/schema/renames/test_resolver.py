from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.api.schema import SchemaLoadAPI
from infrahub.core.constants import SchemaPathType
from infrahub.core.path import SchemaPath
from infrahub.core.schema import (
    AttributeSchema,
    GenericSchema,
    NodeSchema,
    RelationshipSchema,
    SchemaRoot,
    SchemaWarning,
    SchemaWarningKind,
    SchemaWarningType,
)
from infrahub.core.schema.cleared_fields import SchemaFieldClearsReader
from infrahub.core.schema.migrate_entry import ElementMigrateEntry, KindMigrateEntry
from infrahub.core.schema.renames.resolver import SchemaRenameResolution, SchemaRenameResolver
from infrahub.core.schema.schema_branch import SchemaBranch

NOT_FOUND_MESSAGE = (
    "No previous name in 'migrate' was found, so the elements are created. This is expected on a new environment; "
    "on an environment that has the previous names, check the entries for a typo"
)


def _branch_schema(
    *, nodes: list[NodeSchema] | None = None, generics: list[GenericSchema] | None = None
) -> SchemaBranch:
    schema_branch = SchemaBranch(cache={}, name="main")
    schema_branch.load_schema(schema=SchemaRoot(nodes=nodes or [], generics=generics or []))
    return schema_branch


def _stored_infra_device() -> NodeSchema:
    return NodeSchema(
        id="stored-infra-device",
        name="Device",
        namespace="Infra",
        attributes=[AttributeSchema(id="stored-infra-device-name", name="name", kind="Text")],
        relationships=[RelationshipSchema(id="stored-infra-device-location", name="location", peer="InfraSite")],
    )


def _stored_dcim_device() -> NodeSchema:
    return NodeSchema(
        id="stored-dcim-device",
        name="Device",
        namespace="Dcim",
        attributes=[AttributeSchema(id="stored-dcim-device-hostname", name="hostname", kind="Text")],
    )


def _stored_infra_endpoint() -> GenericSchema:
    return GenericSchema(
        id="stored-infra-endpoint",
        name="Endpoint",
        namespace="Infra",
        attributes=[AttributeSchema(id="stored-infra-endpoint-name", name="name", kind="Text")],
        relationships=[RelationshipSchema(id="stored-infra-endpoint-location", name="location", peer="InfraSite")],
    )


def _schemas(*payloads: dict[str, Any]) -> list[SchemaRoot]:
    return [SchemaLoadAPI.model_validate(payload).internal_schema for payload in payloads]


def _resolve(branch_schema: SchemaBranch, *payloads: dict[str, Any]) -> SchemaRenameResolution:
    return SchemaRenameResolver().resolve(branch_schema=branch_schema, schemas=_schemas(*payloads))


def _file(nodes: list[dict[str, Any]] | None = None, generics: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"version": "1.0", "nodes": nodes or [], "generics": generics or []}


def _dcim_device(
    migrate: list[dict[str, Any]] | None = None, attribute_migrate: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    attribute: dict[str, Any] = {"name": "hostname", "kind": "Text"}
    if attribute_migrate is not None:
        attribute["migrate"] = attribute_migrate
    node: dict[str, Any] = {"name": "Device", "namespace": "Dcim", "attributes": [attribute]}
    if migrate is not None:
        node["migrate"] = migrate
    return node


def _renamed(kind: str, previous: str, field: str | None = None) -> SchemaWarning:
    return SchemaWarning(
        type=SchemaWarningType.RENAMED,
        kinds=[SchemaWarningKind(kind=kind, field=field)],
        message=f"Renamed from '{previous}' through 'migrate'",
    )


@dataclass
class KindEntryTestCase:
    name: str
    entry: dict[str, Any]
    stored: NodeSchema


KIND_ENTRY_TEST_CASES: list[KindEntryTestCase] = [
    KindEntryTestCase(
        name="namespace_only_takes_the_name_of_the_definition",
        entry={"namespace": "Infra"},
        stored=NodeSchema(id="stored-node", name="Device", namespace="Infra"),
    ),
    KindEntryTestCase(
        name="name_only_takes_the_namespace_of_the_definition",
        entry={"name": "Equipment"},
        stored=NodeSchema(id="stored-node", name="Equipment", namespace="Dcim"),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in KIND_ENTRY_TEST_CASES])
def test_node_entry_defaults_the_left_out_field_from_the_definition(test_case: KindEntryTestCase) -> None:
    resolution = _resolve(
        _branch_schema(nodes=[test_case.stored]), _file(nodes=[_dcim_device(migrate=[test_case.entry])])
    )

    assert resolution.errors == []
    assert resolution.schemas[0].nodes[0].id == "stored-node"
    assert resolution.warnings == [_renamed(kind="DcimDevice", previous=test_case.stored.kind)]


def test_generic_is_renamed_by_kind() -> None:
    resolution = _resolve(
        _branch_schema(generics=[_stored_infra_endpoint()]),
        _file(generics=[{"name": "Endpoint", "namespace": "Dcim", "migrate": [{"namespace": "Infra"}]}]),
    )

    assert resolution.errors == []
    assert resolution.schemas[0].generics[0].id == "stored-infra-endpoint"
    assert resolution.resolved_ids == {
        SchemaPath(path_type=SchemaPathType.NODE, schema_kind="DcimEndpoint"): "stored-infra-endpoint"
    }
    assert resolution.warnings == [_renamed(kind="DcimEndpoint", previous="InfraEndpoint")]


def test_node_and_attribute_renamed_when_only_the_previous_names_exist() -> None:
    resolution = _resolve(
        _branch_schema(nodes=[_stored_infra_device()]),
        _file(nodes=[_dcim_device(migrate=[{"namespace": "Infra"}], attribute_migrate=[{"name": "name"}])]),
    )

    node = resolution.schemas[0].nodes[0]
    assert resolution.errors == []
    assert node.id == "stored-infra-device"
    assert node.attributes[0].id == "stored-infra-device-name"
    assert resolution.warnings == [
        _renamed(kind="DcimDevice", previous="InfraDevice"),
        _renamed(kind="DcimDevice", field="hostname", previous="name"),
    ]


def test_nothing_is_set_or_reported_when_only_the_new_names_exist() -> None:
    resolution = _resolve(
        _branch_schema(nodes=[_stored_dcim_device()]),
        _file(nodes=[_dcim_device(migrate=[{"namespace": "Infra"}], attribute_migrate=[{"name": "name"}])]),
    )

    node = resolution.schemas[0].nodes[0]
    assert node.id is None
    assert node.attributes[0].id is None
    assert resolution.resolved_ids == {}
    assert resolution.warnings == []
    assert resolution.errors == []


def test_one_not_found_warning_names_every_element_when_no_name_exists() -> None:
    resolution = _resolve(
        _branch_schema(),
        _file(nodes=[_dcim_device(migrate=[{"namespace": "Infra"}], attribute_migrate=[{"name": "name"}])]),
    )

    assert resolution.schemas[0].nodes[0].id is None
    assert resolution.resolved_ids == {}
    assert resolution.errors == []
    assert resolution.warnings == [
        SchemaWarning(
            type=SchemaWarningType.MIGRATE_NOT_FOUND,
            kinds=[SchemaWarningKind(kind="DcimDevice"), SchemaWarningKind(kind="DcimDevice", field="hostname")],
            message=NOT_FOUND_MESSAGE,
        )
    ]


def test_previous_and_new_kind_both_existing_is_an_error() -> None:
    resolution = _resolve(
        _branch_schema(nodes=[_stored_infra_device(), _stored_dcim_device()]),
        _file(nodes=[_dcim_device(migrate=[{"namespace": "Infra"}])]),
    )

    assert resolution.errors == [
        "DcimDevice: both 'InfraDevice' and 'DcimDevice' exist, remove one of them or the 'migrate' entry"
    ]
    assert resolution.schemas[0].nodes[0].id is None
    assert resolution.warnings == []


def test_two_existing_previous_kinds_are_an_error() -> None:
    resolution = _resolve(
        _branch_schema(
            nodes=[_stored_infra_device(), NodeSchema(id="stored-legacy-device", name="Device", namespace="Legacy")]
        ),
        _file(nodes=[_dcim_device(migrate=[{"namespace": "Infra"}, {"namespace": "Legacy"}])]),
    )

    assert resolution.errors == [
        "DcimDevice: 'migrate' matches both 'InfraDevice' and 'LegacyDevice', keep only the entry of the element to rename"
    ]
    assert resolution.schemas[0].nodes[0].id is None
    assert resolution.warnings == []


def test_previous_kind_held_by_a_generic_does_not_match_a_node() -> None:
    resolution = _resolve(
        _branch_schema(generics=[GenericSchema(id="stored-generic", name="Device", namespace="Infra")]),
        _file(nodes=[_dcim_device(migrate=[{"namespace": "Infra"}])]),
    )

    assert resolution.schemas[0].nodes[0].id is None
    assert resolution.errors == []
    assert resolution.warnings == [
        SchemaWarning(
            type=SchemaWarningType.MIGRATE_NOT_FOUND,
            kinds=[SchemaWarningKind(kind="DcimDevice")],
            message=NOT_FOUND_MESSAGE,
        )
    ]


def test_attribute_of_a_node_renamed_in_the_same_load_is_found_under_the_previous_kind() -> None:
    node = _dcim_device(migrate=[{"namespace": "Infra"}], attribute_migrate=[{"name": "name"}])
    node["relationships"] = [{"name": "site", "peer": "InfraSite", "migrate": [{"name": "location"}]}]

    resolution = _resolve(_branch_schema(nodes=[_stored_infra_device()]), _file(nodes=[node]))

    resolved = resolution.schemas[0].nodes[0]
    assert resolution.errors == []
    assert resolved.attributes[0].id == "stored-infra-device-name"
    assert resolved.relationships[0].id == "stored-infra-device-location"
    assert resolution.resolved_ids == {
        SchemaPath(path_type=SchemaPathType.NODE, schema_kind="DcimDevice"): "stored-infra-device",
        SchemaPath(
            path_type=SchemaPathType.ATTRIBUTE, schema_kind="DcimDevice", field_name="hostname"
        ): "stored-infra-device-name",
        SchemaPath(
            path_type=SchemaPathType.RELATIONSHIP, schema_kind="DcimDevice", field_name="site"
        ): "stored-infra-device-location",
    }


def test_attribute_and_relationship_of_a_generic_are_renamed() -> None:
    generic = {
        "name": "Endpoint",
        "namespace": "Infra",
        "attributes": [{"name": "hostname", "kind": "Text", "migrate": [{"name": "name"}]}],
        "relationships": [{"name": "site", "peer": "InfraSite", "migrate": [{"name": "location"}]}],
    }

    resolution = _resolve(_branch_schema(generics=[_stored_infra_endpoint()]), _file(generics=[generic]))

    resolved = resolution.schemas[0].generics[0]
    assert resolution.errors == []
    assert resolved.id is None
    assert resolved.attributes[0].id == "stored-infra-endpoint-name"
    assert resolved.relationships[0].id == "stored-infra-endpoint-location"
    assert resolution.warnings == [
        _renamed(kind="InfraEndpoint", field="hostname", previous="name"),
        _renamed(kind="InfraEndpoint", field="site", previous="location"),
    ]


@dataclass
class FileOrderTestCase:
    name: str
    with_entries_first: bool


FILE_ORDER_TEST_CASES: list[FileOrderTestCase] = [
    FileOrderTestCase(name="file_with_entries_first", with_entries_first=True),
    FileOrderTestCase(name="file_with_entries_last", with_entries_first=False),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in FILE_ORDER_TEST_CASES])
def test_same_kind_in_two_files_gets_the_same_id_in_both(test_case: FileOrderTestCase) -> None:
    with_entries = _file(nodes=[_dcim_device(migrate=[{"namespace": "Infra"}], attribute_migrate=[{"name": "name"}])])
    without_entries = _file(nodes=[_dcim_device()])
    payloads = [with_entries, without_entries] if test_case.with_entries_first else [without_entries, with_entries]

    resolution = _resolve(_branch_schema(nodes=[_stored_infra_device()]), *payloads)

    assert [schema.nodes[0].id for schema in resolution.schemas] == ["stored-infra-device", "stored-infra-device"]
    assert [schema.nodes[0].attributes[0].id for schema in resolution.schemas] == [
        "stored-infra-device-name",
        "stored-infra-device-name",
    ]
    assert resolution.warnings == [
        _renamed(kind="DcimDevice", previous="InfraDevice"),
        _renamed(kind="DcimDevice", field="hostname", previous="name"),
    ]


def test_resolved_ids_are_keyed_as_the_payload_walk_keys_an_id() -> None:
    generic = {
        "name": "Endpoint",
        "namespace": "Dcim",
        "migrate": [{"namespace": "Infra"}],
        "attributes": [{"name": "hostname", "kind": "Text", "migrate": [{"name": "name"}]}],
        "relationships": [{"name": "site", "peer": "InfraSite", "migrate": [{"name": "location"}]}],
    }
    with_ids = {
        "name": "Endpoint",
        "namespace": "Dcim",
        "id": "stored-infra-endpoint",
        "attributes": [{"name": "hostname", "kind": "Text", "id": "stored-infra-endpoint-name"}],
        "relationships": [{"name": "site", "peer": "InfraSite", "id": "stored-infra-endpoint-location"}],
    }

    resolution = _resolve(_branch_schema(generics=[_stored_infra_endpoint()]), _file(generics=[generic]))
    clears = SchemaFieldClearsReader().read(payloads=[_file(generics=[with_ids])])

    assert resolution.resolved_ids == dict(clears.stored_ids)


def test_input_files_and_migrate_lists_are_not_changed() -> None:
    schemas = _schemas(
        _file(nodes=[_dcim_device(migrate=[{"namespace": "Infra"}], attribute_migrate=[{"name": "name"}])])
    )
    before = [schema.model_copy(deep=True) for schema in schemas]

    resolution = SchemaRenameResolver().resolve(
        branch_schema=_branch_schema(nodes=[_stored_infra_device()]), schemas=schemas
    )

    assert schemas == before
    assert schemas[0].nodes[0].id is None
    resolved = resolution.schemas[0].nodes[0]
    assert resolved.migrate == [KindMigrateEntry(namespace="Infra")]
    assert resolved.attributes[0].migrate == [ElementMigrateEntry(name="name")]
    assert resolved.migrate == schemas[0].nodes[0].migrate
    assert resolved.attributes[0].migrate == schemas[0].nodes[0].attributes[0].migrate


def test_entries_stored_on_the_branch_are_not_read() -> None:
    stored_dcim_device = NodeSchema(
        id="stored-dcim-device",
        name="Device",
        namespace="Dcim",
        migrate=[KindMigrateEntry(namespace="Infra")],
        attributes=[
            AttributeSchema(
                id="stored-dcim-device-hostname",
                name="hostname",
                kind="Text",
                migrate=[ElementMigrateEntry(name="name")],
            ),
            AttributeSchema(id="stored-dcim-device-name", name="name", kind="Text"),
        ],
    )

    resolution = _resolve(
        _branch_schema(nodes=[_stored_infra_device(), stored_dcim_device]), _file(nodes=[_dcim_device()])
    )

    assert resolution.errors == []
    assert resolution.warnings == []
    assert resolution.resolved_ids == {}
    assert resolution.schemas[0].nodes[0].id is None
    assert resolution.schemas[0].nodes[0].attributes[0].id is None


@dataclass
class FieldMatchErrorTestCase:
    name: str
    stored_fields: dict[str, list[str]]
    field_payload: dict[str, Any]
    expected_error: str


def _stored_dcim_device_with(fields: dict[str, list[str]]) -> NodeSchema:
    return NodeSchema(
        id="stored-dcim-device",
        name="Device",
        namespace="Dcim",
        attributes=[
            AttributeSchema(id=f"stored-{name}", name=name, kind="Text") for name in fields.get("attributes", [])
        ],
        relationships=[
            RelationshipSchema(id=f"stored-{name}", name=name, peer="InfraSite")
            for name in fields.get("relationships", [])
        ],
    )


FIELD_MATCH_ERROR_TEST_CASES: list[FieldMatchErrorTestCase] = [
    FieldMatchErrorTestCase(
        name="attribute_matches_two_previous_names",
        stored_fields={"attributes": ["name", "label"]},
        field_payload={
            "attributes": [{"name": "hostname", "kind": "Text", "migrate": [{"name": "name"}, {"name": "label"}]}]
        },
        expected_error="DcimDevice.hostname: 'migrate' matches both 'name' and 'label', keep only the entry of the element to rename",
    ),
    FieldMatchErrorTestCase(
        name="attribute_previous_and_new_name_both_exist",
        stored_fields={"attributes": ["name", "hostname"]},
        field_payload={"attributes": [{"name": "hostname", "kind": "Text", "migrate": [{"name": "name"}]}]},
        expected_error=(
            "DcimDevice.hostname: both 'name' and 'hostname' exist, remove one of them or the 'migrate' entry"
        ),
    ),
    FieldMatchErrorTestCase(
        name="relationship_matches_two_previous_names",
        stored_fields={"relationships": ["location", "place"]},
        field_payload={
            "relationships": [
                {"name": "site", "peer": "InfraSite", "migrate": [{"name": "location"}, {"name": "place"}]}
            ]
        },
        expected_error="DcimDevice.site: 'migrate' matches both 'location' and 'place', keep only the entry of the element to rename",
    ),
    FieldMatchErrorTestCase(
        name="relationship_previous_and_new_name_both_exist",
        stored_fields={"relationships": ["location", "site"]},
        field_payload={"relationships": [{"name": "site", "peer": "InfraSite", "migrate": [{"name": "location"}]}]},
        expected_error="DcimDevice.site: both 'location' and 'site' exist, remove one of them or the 'migrate' entry",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in FIELD_MATCH_ERROR_TEST_CASES])
def test_field_entry_matching_more_than_one_stored_field_is_an_error(test_case: FieldMatchErrorTestCase) -> None:
    node = {"name": "Device", "namespace": "Dcim", **test_case.field_payload}

    resolution = _resolve(
        _branch_schema(nodes=[_stored_dcim_device_with(fields=test_case.stored_fields)]), _file(nodes=[node])
    )

    resolved = resolution.schemas[0].nodes[0]
    assert resolution.errors == [test_case.expected_error]
    assert resolution.warnings == []
    assert resolution.resolved_ids == {}
    assert [field.id for field in [*resolved.attributes, *resolved.relationships]] == [None]


def test_attribute_of_a_node_renamed_by_id_is_found_under_the_kind_of_that_id() -> None:
    node = _dcim_device(attribute_migrate=[{"name": "name"}])
    node["id"] = "stored-infra-device"

    resolution = _resolve(_branch_schema(nodes=[_stored_infra_device()]), _file(nodes=[node]))

    assert resolution.errors == []
    assert resolution.schemas[0].nodes[0].attributes[0].id == "stored-infra-device-name"
    assert resolution.resolved_ids == {
        SchemaPath(
            path_type=SchemaPathType.ATTRIBUTE, schema_kind="DcimDevice", field_name="hostname"
        ): "stored-infra-device-name"
    }
    assert resolution.warnings == [_renamed(kind="DcimDevice", field="hostname", previous="name")]


@dataclass
class OwnerIdFallbackTestCase:
    name: str
    owner_id: str


OWNER_ID_FALLBACK_TEST_CASES: list[OwnerIdFallbackTestCase] = [
    OwnerIdFallbackTestCase(name="unknown_id", owner_id="unknown-id"),
    OwnerIdFallbackTestCase(name="id_of_a_generic_on_a_node", owner_id="stored-infra-endpoint"),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in OWNER_ID_FALLBACK_TEST_CASES])
def test_attribute_is_looked_up_under_the_kind_in_the_file_when_the_owner_id_names_no_stored_node(
    test_case: OwnerIdFallbackTestCase,
) -> None:
    node = _dcim_device(attribute_migrate=[{"name": "name"}])
    node["id"] = test_case.owner_id

    resolution = _resolve(
        _branch_schema(nodes=[_stored_infra_device()], generics=[_stored_infra_endpoint()]), _file(nodes=[node])
    )

    assert resolution.errors == []
    assert resolution.schemas[0].nodes[0].attributes[0].id is None
    assert resolution.resolved_ids == {}
    assert resolution.warnings == [
        SchemaWarning(
            type=SchemaWarningType.MIGRATE_NOT_FOUND,
            kinds=[SchemaWarningKind(kind="DcimDevice", field="hostname")],
            message=NOT_FOUND_MESSAGE,
        )
    ]


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        pytest.param(
            {"attributes": [{"name": "hostname", "kind": "Text", "migrate": [{"name": "name"}]}]},
            "DcimDevice.hostname: 'name' is inherited from 'InfraEndpoint', and 'migrate' cannot move a field "
            "from a generic to a node, remove the entry",
            id="attribute",
        ),
        pytest.param(
            {"relationships": [{"name": "site", "peer": "InfraSite", "migrate": [{"name": "location"}]}]},
            "DcimDevice.site: 'location' is inherited from 'InfraEndpoint', and 'migrate' cannot move a field "
            "from a generic to a node, remove the entry",
            id="relationship",
        ),
    ],
)
def test_field_entry_naming_a_field_the_stored_node_inherits_is_an_error(field: dict[str, Any], expected: str) -> None:
    stored_device = NodeSchema(
        id="stored-dcim-device",
        name="Device",
        namespace="Dcim",
        inherit_from=["InfraEndpoint"],
        attributes=[AttributeSchema(name="name", kind="Text", inherited=True)],
        relationships=[RelationshipSchema(name="location", peer="InfraSite", inherited=True)],
    )
    branch_schema = _branch_schema(nodes=[stored_device], generics=[_stored_infra_endpoint()])

    resolution = _resolve(
        branch_schema,
        _file(nodes=[{"name": "Device", "namespace": "Dcim", "inherit_from": ["InfraEndpoint"], **field}]),
    )

    assert resolution.errors == [expected]
    assert resolution.warnings == []


def test_field_entry_naming_an_inherited_field_is_ignored_when_the_new_name_exists() -> None:
    stored_device = NodeSchema(
        id="stored-dcim-device",
        name="Device",
        namespace="Dcim",
        inherit_from=["InfraEndpoint"],
        attributes=[
            AttributeSchema(id="stored-dcim-device-hostname", name="hostname", kind="Text"),
            AttributeSchema(name="name", kind="Text", inherited=True),
        ],
    )
    branch_schema = _branch_schema(nodes=[stored_device], generics=[_stored_infra_endpoint()])

    resolution = _resolve(
        branch_schema,
        _file(nodes=[{**_dcim_device(attribute_migrate=[{"name": "name"}]), "inherit_from": ["InfraEndpoint"]}]),
    )

    assert resolution.errors == []
    assert resolution.warnings == []
