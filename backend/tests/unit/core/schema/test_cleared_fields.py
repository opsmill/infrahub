from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.path import SchemaPath
from infrahub.core.schema.cleared_fields import SchemaFieldClears, SchemaFieldClearsReader

DEVICE_KIND = "InfraDevice"
INTERFACE_KIND = "InfraInterface"


def _attribute_path(field_name: str, property_name: str | None = None, kind: str = DEVICE_KIND) -> SchemaPath:
    return SchemaPath(
        path_type=SchemaPathType.ATTRIBUTE, schema_kind=kind, field_name=field_name, property_name=property_name
    )


def _relationship_path(field_name: str, property_name: str | None = None, kind: str = DEVICE_KIND) -> SchemaPath:
    return SchemaPath(
        path_type=SchemaPathType.RELATIONSHIP, schema_kind=kind, field_name=field_name, property_name=property_name
    )


def _node_path(name: str, kind: str = DEVICE_KIND) -> SchemaPath:
    return SchemaPath(path_type=SchemaPathType.NODE, schema_kind=kind, field_name=name, property_name=name)


def _read(*payloads: dict[str, Any]) -> SchemaFieldClears:
    return SchemaFieldClearsReader().read(payloads=list(payloads))


def _device_file(
    attributes: list[dict[str, Any]] | None = None,
    relationships: list[dict[str, Any]] | None = None,
    **node_fields: Any,
) -> dict[str, Any]:
    node: dict[str, Any] = {"name": "Device", "namespace": "Infra", **node_fields}
    if attributes is not None:
        node["attributes"] = attributes
    if relationships is not None:
        node["relationships"] = relationships
    return {"version": "1.0", "nodes": [node]}


@dataclass(frozen=True)
class NullRecordCase:
    name: str
    payload: dict[str, Any]
    clears: tuple[SchemaPath, ...] = ()
    ignored: tuple[SchemaPath, ...] = ()


NULL_RECORD_CASES: list[NullRecordCase] = [
    NullRecordCase(
        name="null_inside_parameters_clears_that_parameter",
        payload=_device_file(attributes=[{"name": "name", "kind": "Text", "parameters": {"regex": None}}]),
        clears=(_attribute_path("name", "parameters.regex"),),
    ),
    NullRecordCase(
        name="null_parameters_clears_the_parameters",
        payload=_device_file(attributes=[{"name": "name", "kind": "Text", "parameters": None}]),
        clears=(_attribute_path("name", "parameters"),),
    ),
    NullRecordCase(
        name="empty_parameters_clear_nothing",
        payload=_device_file(attributes=[{"name": "name", "kind": "Text", "parameters": {}}]),
    ),
    NullRecordCase(
        name="null_default_value_clears_it",
        payload=_device_file(attributes=[{"name": "status", "kind": "Text", "default_value": None}]),
        clears=(_attribute_path("status", "default_value"),),
    ),
    NullRecordCase(
        name="null_computed_attribute_clears_it",
        payload=_device_file(attributes=[{"name": "label", "kind": "Text", "computed_attribute": None}]),
        clears=(_attribute_path("label", "computed_attribute"),),
    ),
    NullRecordCase(
        name="null_enum_clears_it",
        payload=_device_file(attributes=[{"name": "airflow", "kind": "Text", "enum": None}]),
        clears=(_attribute_path("airflow", "enum"),),
    ),
    NullRecordCase(
        name="null_common_parent_on_a_relationship_clears_it",
        payload=_device_file(
            relationships=[{"name": "members", "peer": INTERFACE_KIND, "common_parent": None}],
        ),
        clears=(_relationship_path("members", "common_parent"),),
    ),
    NullRecordCase(
        name="nulls_on_a_generic_are_recorded_under_its_kind",
        payload={
            "version": "1.0",
            "generics": [
                {
                    "name": "Interface",
                    "namespace": "Infra",
                    "attributes": [{"name": "speed", "kind": "Number", "default_value": None}],
                    "relationships": [{"name": "lags", "peer": INTERFACE_KIND, "common_parent": None}],
                }
            ],
        },
        clears=(
            _attribute_path("speed", "default_value", kind=INTERFACE_KIND),
            _relationship_path("lags", "common_parent", kind=INTERFACE_KIND),
        ),
    ),
    NullRecordCase(
        name="nulls_in_a_node_extension_are_recorded_under_its_kind",
        payload={
            "version": "1.0",
            "extensions": {
                "nodes": [
                    {
                        "kind": DEVICE_KIND,
                        "attributes": [{"name": "rack_unit", "kind": "Number", "parameters": {"min_value": None}}],
                        "relationships": [{"name": "members", "peer": INTERFACE_KIND, "common_parent": None}],
                    }
                ]
            },
        },
        clears=(
            _attribute_path("rack_unit", "parameters.min_value"),
            _relationship_path("members", "common_parent"),
        ),
    ),
    NullRecordCase(
        name="null_on_migrate_of_a_node_extension_field_is_ignored",
        payload={
            "version": "1.0",
            "extensions": {
                "nodes": [
                    {
                        "kind": DEVICE_KIND,
                        "attributes": [{"name": "rack_unit", "kind": "Number", "migrate": None}],
                        "relationships": [{"name": "members", "peer": INTERFACE_KIND, "migrate": None}],
                    }
                ]
            },
        },
        ignored=(_attribute_path("rack_unit", "migrate"), _relationship_path("members", "migrate")),
    ),
    NullRecordCase(
        name="null_on_an_attribute_field_off_the_list_is_ignored",
        payload=_device_file(attributes=[{"name": "name", "kind": "Text", "branch": None}]),
        ignored=(_attribute_path("name", "branch"),),
    ),
    NullRecordCase(
        name="null_on_the_deprecated_top_level_regex_is_ignored",
        payload=_device_file(attributes=[{"name": "name", "kind": "Text", "regex": None}]),
        ignored=(_attribute_path("name", "regex"),),
    ),
    NullRecordCase(
        name="null_on_a_relationship_field_off_the_list_is_ignored",
        payload=_device_file(relationships=[{"name": "members", "peer": INTERFACE_KIND, "identifier": None}]),
        ignored=(_relationship_path("members", "identifier"),),
    ),
    NullRecordCase(
        name="null_on_a_node_field_is_ignored",
        payload=_device_file(human_friendly_id=None),
        ignored=(_node_path("human_friendly_id"),),
    ),
    NullRecordCase(
        name="null_on_read_only_fields_is_not_recorded",
        payload=_device_file(
            attributes=[{"name": "name", "kind": "Text", "inherited": None, "parameters": {"id": None, "state": None}}],
            relationships=[{"name": "members", "peer": INTERFACE_KIND, "hierarchical": None, "inherited": None}],
            hash=None,
        ),
    ),
    NullRecordCase(
        name="null_on_read_only_fields_of_a_node_extension_is_not_recorded",
        payload={"version": "1.0", "extensions": {"nodes": [{"kind": DEVICE_KIND, "id": None, "state": None}]}},
    ),
    NullRecordCase(
        name="null_inside_a_number_pool_range_is_not_recorded",
        payload=_device_file(
            attributes=[
                {"name": "counter", "kind": "NumberPool", "parameters": {"ranges": [{"start": None, "end": 9}]}}
            ]
        ),
    ),
    NullRecordCase(
        name="null_inside_a_computed_attribute_is_not_recorded",
        payload=_device_file(
            attributes=[
                {
                    "name": "label",
                    "kind": "Text",
                    "computed_attribute": {"kind": "Jinja2", "jinja2_template": "{{ name__value }}", "transform": None},
                }
            ]
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in NULL_RECORD_CASES])
def test_read_records_each_null(test_case: NullRecordCase) -> None:
    clears = _read(test_case.payload)

    assert clears.clears == test_case.clears
    assert clears.ignored == test_case.ignored


@dataclass(frozen=True)
class ValueRecordCase:
    name: str
    attribute: dict[str, Any]
    values_set: frozenset[SchemaPath]


VALUE_RECORD_CASES: list[ValueRecordCase] = [
    ValueRecordCase(
        name="default_value",
        attribute={"name": "status", "kind": "Text", "default_value": "up"},
        values_set=frozenset({_attribute_path("status", "default_value")}),
    ),
    ValueRecordCase(
        name="false_default_value",
        attribute={"name": "enabled", "kind": "Boolean", "default_value": False},
        values_set=frozenset({_attribute_path("enabled", "default_value")}),
    ),
    ValueRecordCase(
        name="field_inside_parameters",
        attribute={"name": "name", "kind": "Text", "parameters": {"regex": "^a"}},
        values_set=frozenset({_attribute_path("name", "parameters.regex")}),
    ),
    ValueRecordCase(
        name="enum_and_computed_attribute",
        attribute={
            "name": "label",
            "kind": "Text",
            "enum": ["a", "b"],
            "computed_attribute": {"kind": "Jinja2", "jinja2_template": "{{ name__value }}"},
        },
        values_set=frozenset({_attribute_path("label", "enum"), _attribute_path("label", "computed_attribute")}),
    ),
    ValueRecordCase(
        name="deprecated_top_level_fields_count_as_their_parameters",
        attribute={"name": "name", "kind": "Text", "regex": "^a", "min_length": 1, "max_length": 9},
        values_set=frozenset(
            {
                _attribute_path("name", "parameters.regex"),
                _attribute_path("name", "parameters.min_length"),
                _attribute_path("name", "parameters.max_length"),
            }
        ),
    ),
    ValueRecordCase(
        name="fields_off_the_list_are_not_recorded",
        attribute={"name": "name", "kind": "Text", "label": "Name", "branch": "aware", "optional": True},
        values_set=frozenset(),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in VALUE_RECORD_CASES])
def test_read_records_each_value_on_the_list(test_case: ValueRecordCase) -> None:
    clears = _read(_device_file(attributes=[test_case.attribute]))

    assert clears.values_set == test_case.values_set
    assert clears.clears == ()


def test_read_records_a_value_on_a_relationship() -> None:
    clears = _read(_device_file(relationships=[{"name": "members", "peer": INTERFACE_KIND, "common_parent": "device"}]))

    assert clears.values_set == frozenset({_relationship_path("members", "common_parent")})


def test_read_lists_every_attribute_and_relationship_of_the_file() -> None:
    payload = {
        "version": "1.0",
        "nodes": [
            {
                "name": "Device",
                "namespace": "Infra",
                "attributes": [{"name": "name", "kind": "Text"}],
                "relationships": [{"name": "members", "peer": INTERFACE_KIND}],
            }
        ],
        "generics": [{"name": "Interface", "namespace": "Infra", "attributes": [{"name": "speed", "kind": "Number"}]}],
        "extensions": {"nodes": [{"kind": "InfraRack", "relationships": [{"name": "devices", "peer": DEVICE_KIND}]}]},
    }

    clears = _read(payload)

    assert clears.listed_elements == frozenset(
        {
            _attribute_path("name"),
            _relationship_path("members"),
            _attribute_path("speed", kind=INTERFACE_KIND),
            _relationship_path("devices", kind="InfraRack"),
        }
    )


def test_read_records_the_optional_key_of_each_attribute() -> None:
    payload = _device_file(
        attributes=[
            {"name": "name", "kind": "Text", "optional": True},
            {"name": "serial", "kind": "Text", "optional": False},
            {"name": "label", "kind": "Text"},
        ],
        relationships=[{"name": "members", "peer": INTERFACE_KIND, "optional": False}],
    )

    clears = _read(payload)

    assert clears.optional_keys == (
        (DEVICE_KIND, "name", True),
        (DEVICE_KIND, "serial", False),
        (DEVICE_KIND, "label", None),
    )


@dataclass(frozen=True)
class OptionalValueCase:
    name: str
    written: Any
    recorded: bool


@pytest.mark.parametrize(
    "test_case",
    [
        OptionalValueCase(name="quoted-false", written="false", recorded=False),
        OptionalValueCase(name="no", written="no", recorded=False),
        OptionalValueCase(name="zero", written=0, recorded=False),
        OptionalValueCase(name="quoted-true", written="true", recorded=True),
    ],
    ids=lambda test_case: test_case.name,
)
def test_read_records_the_optional_value_the_load_converts_it_to(test_case: OptionalValueCase) -> None:
    payload = _device_file(attributes=[{"name": "name", "kind": "Text", "optional": test_case.written}])

    clears = _read(payload)

    assert clears.optional_keys == ((DEVICE_KIND, "name", test_case.recorded),)


def test_read_records_nothing_for_a_removed_attribute_or_relationship() -> None:
    payload = _device_file(
        attributes=[{"name": "serial", "kind": "Text", "state": "absent", "default_value": None}],
        relationships=[{"name": "members", "peer": INTERFACE_KIND, "state": "absent", "common_parent": None}],
    )

    clears = _read(payload)

    assert clears == SchemaFieldClears()


def test_read_builds_paths_for_kinds_that_no_schema_holds() -> None:
    payload = {
        "version": "1.0",
        "nodes": [
            {
                "name": "Unknown",
                "namespace": "Nowhere",
                "attributes": [{"name": "missing", "kind": "Text", "default_value": None}],
            }
        ],
    }

    clears = _read(payload)

    assert clears.clears == (_attribute_path("missing", "default_value", kind="NowhereUnknown"),)
    assert all(path.schema_id is None for path in clears.clears)


def test_read_of_a_file_without_nodes_records_nothing() -> None:
    clears = _read({"version": "1.0"})

    assert clears == SchemaFieldClears()


@dataclass(frozen=True)
class MergeCase:
    name: str
    earlier: dict[str, Any]
    later: dict[str, Any]
    clears: tuple[SchemaPath, ...]
    ignored: tuple[SchemaPath, ...] = field(default=())


MERGE_CASES: list[MergeCase] = [
    MergeCase(
        name="later_value_drops_an_earlier_clear_of_the_same_field",
        earlier=_device_file(attributes=[{"name": "status", "kind": "Text", "default_value": None}]),
        later=_device_file(attributes=[{"name": "status", "kind": "Text", "default_value": "up"}]),
        clears=(),
    ),
    MergeCase(
        name="later_value_on_another_field_keeps_the_earlier_clear",
        earlier=_device_file(attributes=[{"name": "status", "kind": "Text", "default_value": None}]),
        later=_device_file(attributes=[{"name": "status", "kind": "Text", "enum": ["up"]}]),
        clears=(_attribute_path("status", "default_value"),),
    ),
    MergeCase(
        name="later_value_inside_parameters_drops_an_earlier_parameters_clear",
        earlier=_device_file(attributes=[{"name": "name", "kind": "Text", "parameters": None}]),
        later=_device_file(attributes=[{"name": "name", "kind": "Text", "parameters": {"max_length": 10}}]),
        clears=(),
    ),
    MergeCase(
        name="later_value_inside_parameters_keeps_an_earlier_clear_of_another_parameter",
        earlier=_device_file(attributes=[{"name": "name", "kind": "Text", "parameters": {"regex": None}}]),
        later=_device_file(attributes=[{"name": "name", "kind": "Text", "parameters": {"max_length": 10}}]),
        clears=(_attribute_path("name", "parameters.regex"),),
    ),
    MergeCase(
        name="later_deprecated_top_level_value_drops_an_earlier_clear_of_its_parameter",
        earlier=_device_file(attributes=[{"name": "name", "kind": "Text", "parameters": {"regex": None}}]),
        later=_device_file(attributes=[{"name": "name", "kind": "Text", "regex": "^a"}]),
        clears=(),
    ),
    MergeCase(
        name="later_value_on_another_attribute_keeps_the_earlier_clear",
        earlier=_device_file(attributes=[{"name": "status", "kind": "Text", "default_value": None}]),
        later=_device_file(attributes=[{"name": "role", "kind": "Text", "default_value": "leaf"}]),
        clears=(_attribute_path("status", "default_value"),),
    ),
    MergeCase(
        name="later_clear_of_a_field_the_earlier_file_sets_is_kept",
        earlier=_device_file(attributes=[{"name": "status", "kind": "Text", "default_value": "up"}]),
        later=_device_file(attributes=[{"name": "status", "kind": "Text", "default_value": None}]),
        clears=(_attribute_path("status", "default_value"),),
    ),
    MergeCase(
        name="ignored_nulls_of_both_files_are_kept",
        earlier=_device_file(attributes=[{"name": "name", "kind": "Text", "branch": None}]),
        later=_device_file(human_friendly_id=None),
        clears=(),
        ignored=(_attribute_path("name", "branch"), _node_path("human_friendly_id")),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in MERGE_CASES])
def test_read_of_two_files_combines_the_nulls_in_load_order(test_case: MergeCase) -> None:
    merged = _read(test_case.earlier, test_case.later)

    assert merged.clears == test_case.clears
    assert merged.ignored == test_case.ignored


def test_read_of_two_files_joins_the_values_and_the_listed_elements_of_both_files() -> None:
    earlier = _device_file(attributes=[{"name": "name", "kind": "Text", "parameters": {"regex": "^a"}}])
    later = _device_file(
        attributes=[{"name": "name", "kind": "Text", "parameters": {"max_length": 10}}],
        relationships=[{"name": "members", "peer": INTERFACE_KIND, "common_parent": "device"}],
    )

    merged = _read(earlier, later)

    assert merged.values_set == frozenset(
        {
            _attribute_path("name", "parameters.regex"),
            _attribute_path("name", "parameters.max_length"),
            _relationship_path("members", "common_parent"),
        }
    )
    assert merged.listed_elements == frozenset({_attribute_path("name"), _relationship_path("members")})


def test_read_of_two_files_keeps_the_last_optional_key_that_a_file_states() -> None:
    earlier = _device_file(
        attributes=[
            {"name": "name", "kind": "Text", "optional": True},
            {"name": "serial", "kind": "Text", "optional": True},
            {"name": "label", "kind": "Text"},
        ]
    )
    later = _device_file(
        attributes=[
            {"name": "name", "kind": "Text", "optional": False},
            {"name": "serial", "kind": "Text"},
            {"name": "role", "kind": "Text"},
        ]
    )

    merged = _read(earlier, later)

    assert merged.optional_keys == (
        (DEVICE_KIND, "name", False),
        (DEVICE_KIND, "serial", True),
        (DEVICE_KIND, "label", None),
        (DEVICE_KIND, "role", None),
    )


def _generic_file(**generic_fields: Any) -> dict[str, Any]:
    return {"version": "1.0", "generics": [{"name": "Endpoint", "namespace": "Infra", **generic_fields}]}


@dataclass(frozen=True)
class MigrateHolderCase:
    name: str
    file_with_migrate: Callable[..., dict[str, Any]]
    path: SchemaPath
    entries: list[dict[str, str]]


MIGRATE_HOLDER_CASES: list[MigrateHolderCase] = [
    MigrateHolderCase(
        name="node",
        file_with_migrate=_device_file,
        path=SchemaPath(path_type=SchemaPathType.NODE, schema_kind=DEVICE_KIND, property_name="migrate"),
        entries=[{"name": "Router"}],
    ),
    MigrateHolderCase(
        name="generic",
        file_with_migrate=_generic_file,
        path=SchemaPath(path_type=SchemaPathType.NODE, schema_kind="InfraEndpoint", property_name="migrate"),
        entries=[{"namespace": "Dcim"}],
    ),
    MigrateHolderCase(
        name="attribute",
        file_with_migrate=lambda **migrate: _device_file(attributes=[{"name": "hostname", "kind": "Text", **migrate}]),
        path=_attribute_path("hostname", "migrate"),
        entries=[{"name": "name"}],
    ),
    MigrateHolderCase(
        name="relationship",
        file_with_migrate=lambda **migrate: _device_file(
            relationships=[{"name": "members", "peer": INTERFACE_KIND, **migrate}]
        ),
        path=_relationship_path("members", "migrate"),
        entries=[{"name": "interfaces"}],
    ),
]


@pytest.mark.parametrize("value", [pytest.param(None, id="null"), pytest.param([], id="empty_list")])
@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in MIGRATE_HOLDER_CASES])
def test_read_records_an_empty_migrate_as_a_clear(test_case: MigrateHolderCase, value: list[Any] | None) -> None:
    clears = _read(test_case.file_with_migrate(migrate=value))

    assert clears.clears == (test_case.path,)
    assert test_case.path not in clears.values_set
    assert clears.ignored == ()


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in MIGRATE_HOLDER_CASES])
def test_read_records_a_migrate_list_as_a_value(test_case: MigrateHolderCase) -> None:
    clears = _read(test_case.file_with_migrate(migrate=test_case.entries))

    assert test_case.path in clears.values_set
    assert clears.clears == ()
    assert clears.ignored == ()


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in MIGRATE_HOLDER_CASES])
def test_read_records_nothing_for_an_absent_migrate(test_case: MigrateHolderCase) -> None:
    clears = _read(test_case.file_with_migrate())

    assert test_case.path not in clears.values_set
    assert clears.clears == ()
    assert clears.ignored == ()


def test_read_files_keeps_a_null_of_one_file_that_a_later_file_overrides_with_a_list() -> None:
    migrate_path = _attribute_path("hostname", "migrate")
    earlier = _device_file(attributes=[{"name": "hostname", "kind": "Text", "migrate": None}])
    later = _device_file(attributes=[{"name": "hostname", "kind": "Text", "migrate": [{"name": "name"}]}])

    per_file = SchemaFieldClearsReader().read_files(payloads=[earlier, later])

    assert [(file_clears.clears, file_clears.values_set) for file_clears in per_file] == [
        ((migrate_path,), frozenset()),
        ((), frozenset({migrate_path})),
    ]
    assert _read(earlier, later).clears == ()
