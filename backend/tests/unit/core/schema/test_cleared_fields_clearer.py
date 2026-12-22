from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.path import SchemaPath
from infrahub.core.schema import (
    AttributeSchema,
    NodeSchema,
    SchemaRoot,
    SchemaWarning,
    SchemaWarningKind,
    SchemaWarningType,
    core_models,
    internal_schema,
)
from infrahub.core.schema.attribute_parameters import NumberPoolParameters, TextAttributeParameters
from infrahub.core.schema.cleared_fields import (
    CLEARABLE_FIELDS,
    MIGRATE_FIELD,
    SchemaFieldClearer,
    SchemaFieldClears,
    SchemaFieldClearsReader,
)
from infrahub.core.schema.migrate_entry import ElementMigrateEntry, KindMigrateEntry
from infrahub.core.schema.schema_branch import SchemaBranch
from tests.constants import TestKind
from tests.helpers.schema import DEVICE_SCHEMA
from tests.helpers.schema.device import LAG_INTERFACE

LAG_KIND = "TestingLinkAggegrationInterface"
NAME_REGEX = "^[a-z]+$"
SERIAL_REGEX = "^S"
COUNTER_PARAMETERS = {"start_range": 1, "end_range": 10}


def _device(base: NodeSchema) -> NodeSchema:
    device = base.duplicate()
    device.attributes = [
        AttributeSchema(name="name", kind="Text", unique=True, parameters={"regex": NAME_REGEX}),
        AttributeSchema(
            name="manufacturer",
            kind="Text",
            parameters={"regex": "^[A-Z]", "min_length": 2, "max_length": 50},
        ),
        AttributeSchema(name="height", kind="Number", default_value=1),
        AttributeSchema(name="airflow", kind="Text", enum=["Front to rear", "Rear to front"]),
        AttributeSchema(
            name="label",
            kind="Text",
            read_only=True,
            optional=True,
            computed_attribute={"kind": "Jinja2", "jinja2_template": "{{ name__value }}"},
        ),
        AttributeSchema(name="counter", kind="NumberPool", read_only=True, parameters=COUNTER_PARAMETERS),
        AttributeSchema(name="part_number", kind="Text", optional=True),
    ]
    return device


def _sfp(base: NodeSchema) -> NodeSchema:
    sfp = base.duplicate()
    for attribute in sfp.attributes:
        if attribute.name == "serial_number":
            attribute.parameters = TextAttributeParameters(regex=SERIAL_REGEX)
    return sfp


@pytest.fixture(scope="module")
def before() -> SchemaBranch:
    """A processed schema that stores a value in every field that a null can clear.

    Built once for the module, so no test may change it.
    """
    device_root = DEVICE_SCHEMA.duplicate()
    device_root.nodes = [
        _device(node) if node.kind == TestKind.DEVICE else _sfp(node) if node.kind == TestKind.SFP else node
        for node in device_root.nodes
    ]
    device_root.nodes.append(LAG_INTERFACE.duplicate())
    schema = SchemaBranch(cache={}, name="main")
    for schema_root in (SchemaRoot(**internal_schema), SchemaRoot(**core_models), device_root):
        schema.load_schema(schema=schema_root)
    schema.process()
    return schema


def _read(*payloads: dict[str, Any]) -> SchemaFieldClears:
    return SchemaFieldClearsReader().read(payloads=list(payloads))


def _file(nodes: list[dict[str, Any]]) -> SchemaFieldClears:
    return _read({"version": "1.0", "nodes": nodes})


def _device_payload(*attributes: dict[str, Any]) -> dict[str, Any]:
    return {"version": "1.0", "nodes": [{"name": "Device", "namespace": "Testing", "attributes": list(attributes)}]}


def _device_file(*attributes: dict[str, Any]) -> SchemaFieldClears:
    return _read(_device_payload(*attributes))


def _attribute_path(field_name: str, property_name: str, kind: str = TestKind.DEVICE) -> SchemaPath:
    return SchemaPath(
        path_type=SchemaPathType.ATTRIBUTE, schema_kind=kind, field_name=field_name, property_name=property_name
    )


def _relationship_path(field_name: str, property_name: str, kind: str) -> SchemaPath:
    return SchemaPath(
        path_type=SchemaPathType.RELATIONSHIP, schema_kind=kind, field_name=field_name, property_name=property_name
    )


def _attribute(schema: SchemaBranch, name: str, kind: str = TestKind.DEVICE) -> AttributeSchema:
    return schema.get(name=kind, duplicate=False).get_attribute(name=name)


def _kept_value(field_path: str, *kinds: tuple[str, str]) -> SchemaWarning:
    return SchemaWarning(
        type=SchemaWarningType.KEPT_VALUE,
        kinds=[SchemaWarningKind(kind=kind, field=field) for kind, field in kinds],
        message=f"'{field_path}' is not in the file and keeps its stored value, set it to null to remove it",
    )


@dataclass(frozen=True)
class ClearedFieldCase:
    name: str
    clears: SchemaFieldClears
    read_value: Callable[[SchemaBranch], object]
    never_set_value: object
    cleared: frozenset[SchemaPath]


CLEARED_FIELD_CASES: list[ClearedFieldCase] = [
    ClearedFieldCase(
        name="parameters",
        clears=_device_file({"name": "name", "kind": "Text", "parameters": None}),
        read_value=lambda schema: _attribute(schema, "name").parameters,
        never_set_value=TextAttributeParameters(),
        cleared=frozenset(
            {
                _attribute_path("name", "parameters"),
                _attribute_path("name", "parameters.regex"),
                _attribute_path("name", "parameters.min_length"),
                _attribute_path("name", "parameters.max_length"),
                _attribute_path("name", "regex"),
                _attribute_path("name", "min_length"),
                _attribute_path("name", "max_length"),
            }
        ),
    ),
    ClearedFieldCase(
        name="field_inside_parameters",
        clears=_file(
            [
                {
                    "name": "Sfp",
                    "namespace": "Testing",
                    "attributes": [{"name": "serial_number", "kind": "Text", "parameters": {"regex": None}}],
                }
            ]
        ),
        read_value=lambda schema: _attribute(schema, "serial_number", kind=TestKind.SFP).parameters.model_dump(
            include={"regex", "min_length", "max_length"}
        ),
        never_set_value={"regex": None, "min_length": None, "max_length": None},
        cleared=frozenset(
            {
                _attribute_path("serial_number", "parameters.regex", kind=TestKind.SFP),
                _attribute_path("serial_number", "regex", kind=TestKind.SFP),
            }
        ),
    ),
    ClearedFieldCase(
        name="default_value",
        clears=_device_file({"name": "height", "kind": "Number", "default_value": None}),
        read_value=lambda schema: _attribute(schema, "height").default_value,
        never_set_value=None,
        cleared=frozenset({_attribute_path("height", "default_value")}),
    ),
    ClearedFieldCase(
        name="computed_attribute",
        clears=_device_file({"name": "label", "kind": "Text", "computed_attribute": None}),
        read_value=lambda schema: _attribute(schema, "label").computed_attribute,
        never_set_value=None,
        cleared=frozenset({_attribute_path("label", "computed_attribute")}),
    ),
    ClearedFieldCase(
        name="enum",
        clears=_device_file({"name": "airflow", "kind": "Text", "enum": None}),
        read_value=lambda schema: _attribute(schema, "airflow").enum,
        never_set_value=None,
        cleared=frozenset({_attribute_path("airflow", "enum")}),
    ),
    ClearedFieldCase(
        name="common_parent",
        clears=_file(
            [
                {
                    "name": "LinkAggegrationInterface",
                    "namespace": "Testing",
                    "relationships": [{"name": "members", "peer": TestKind.PHYSICAL_INTERFACE, "common_parent": None}],
                }
            ]
        ),
        read_value=lambda schema: (
            schema.get(name=LAG_KIND, duplicate=False).get_relationship(name="members").common_parent
        ),
        never_set_value=None,
        cleared=frozenset({_relationship_path("members", "common_parent", kind=LAG_KIND)}),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in CLEARED_FIELD_CASES])
def test_each_cleared_field_gets_its_never_set_value(test_case: ClearedFieldCase, before: SchemaBranch) -> None:
    candidate = before.duplicate()
    value_before = test_case.read_value(before)

    result = SchemaFieldClearer().apply(before=before, candidate=candidate, clears=test_case.clears)

    assert test_case.read_value(candidate) == test_case.never_set_value
    assert result.cleared == test_case.cleared
    assert result.warnings == []
    assert test_case.read_value(before) == value_before
    assert value_before != test_case.never_set_value


@pytest.mark.parametrize(
    ("parameter", "attribute_name"),
    [("regex", "name"), ("min_length", "manufacturer"), ("max_length", "manufacturer")],
)
def test_a_cleared_parameter_also_clears_its_deprecated_top_level_field(
    parameter: str, attribute_name: str, before: SchemaBranch
) -> None:
    candidate = before.duplicate()
    assert getattr(_attribute(before, attribute_name), parameter) is not None
    clears = _device_file({"name": attribute_name, "kind": "Text", "parameters": {parameter: None}})

    result = SchemaFieldClearer().apply(before=before, candidate=candidate, clears=clears)

    attribute = _attribute(candidate, attribute_name)
    assert getattr(attribute.parameters, parameter) is None
    assert getattr(attribute, parameter) is None
    assert result.cleared == frozenset(
        {_attribute_path(attribute_name, f"parameters.{parameter}"), _attribute_path(attribute_name, parameter)}
    )


def test_cleared_parameters_also_clear_every_deprecated_top_level_field(before: SchemaBranch) -> None:
    candidate = before.duplicate()
    manufacturer_before = _attribute(before, "manufacturer")
    assert (manufacturer_before.regex, manufacturer_before.min_length, manufacturer_before.max_length) == (
        "^[A-Z]",
        2,
        50,
    )

    result = SchemaFieldClearer().apply(
        before=before,
        candidate=candidate,
        clears=_device_file({"name": "manufacturer", "kind": "Text", "parameters": None}),
    )

    manufacturer = _attribute(candidate, "manufacturer")
    assert manufacturer.parameters == TextAttributeParameters()
    assert (manufacturer.regex, manufacturer.min_length, manufacturer.max_length) == (None, None, None)
    assert result.cleared == frozenset(
        {
            _attribute_path("manufacturer", "parameters"),
            _attribute_path("manufacturer", "parameters.regex"),
            _attribute_path("manufacturer", "parameters.min_length"),
            _attribute_path("manufacturer", "parameters.max_length"),
            _attribute_path("manufacturer", "regex"),
            _attribute_path("manufacturer", "min_length"),
            _attribute_path("manufacturer", "max_length"),
        }
    )


NUMBER_POOL_WARNING = SchemaWarning(
    type=SchemaWarningType.IGNORED_VALUE,
    kinds=[SchemaWarningKind(kind=TestKind.DEVICE, field="counter")],
    message="The parameters of the NumberPool attribute 'counter' cannot be cleared, the submitted value is ignored",
)


@pytest.mark.parametrize(
    "clears",
    [
        pytest.param(_device_file({"name": "counter", "kind": "NumberPool", "parameters": None}), id="parameters"),
        pytest.param(
            _device_file({"name": "counter", "kind": "NumberPool", "parameters": {"ranges": None}}), id="ranges"
        ),
        pytest.param(
            _read(
                _device_payload({"name": "counter", "kind": "NumberPool", "parameters": None}),
                _device_payload({"name": "counter", "kind": "NumberPool", "parameters": {"ranges": None}}),
            ),
            id="parameters_and_ranges",
        ),
    ],
)
def test_parameters_of_a_number_pool_attribute_are_not_cleared(clears: SchemaFieldClears, before: SchemaBranch) -> None:
    candidate = before.duplicate()
    parameters_before = _attribute(before, "counter").parameters
    assert isinstance(parameters_before, NumberPoolParameters)

    result = SchemaFieldClearer().apply(before=before, candidate=candidate, clears=clears)

    assert _attribute(candidate, "counter").parameters == parameters_before
    assert result.cleared == frozenset()
    assert result.warnings == [NUMBER_POOL_WARNING]


@pytest.mark.parametrize(
    "clears",
    [
        pytest.param(
            _file([{"name": "Missing", "namespace": "Testing", "attributes": [{"name": "name", "enum": None}]}]),
            id="node",
        ),
        pytest.param(
            _read(
                {
                    "version": "1.0",
                    "generics": [
                        {
                            "name": "Interface",
                            "namespace": "Nowhere",
                            "relationships": [{"name": "device", "common_parent": None}],
                        }
                    ],
                }
            ),
            id="generic",
        ),
        pytest.param(_device_file({"name": "serial", "kind": "Text", "default_value": None}), id="attribute"),
        pytest.param(
            _file(
                [{"name": "Device", "namespace": "Testing", "relationships": [{"name": "rack", "common_parent": None}]}]
            ),
            id="relationship",
        ),
    ],
)
def test_a_clear_of_a_missing_element_is_skipped(clears: SchemaFieldClears, before: SchemaBranch) -> None:
    candidate = before.duplicate()

    result = SchemaFieldClearer().apply(before=before, candidate=candidate, clears=clears)

    assert result.cleared == frozenset()
    assert result.warnings == []
    assert candidate.get_hash() == before.get_hash()


def test_the_optional_key_of_the_file_sets_optional(before: SchemaBranch) -> None:
    candidate = before.duplicate()
    assert _attribute(before, "part_number").optional is True
    assert _attribute(before, "name").optional is False

    result = SchemaFieldClearer().apply(
        before=before,
        candidate=candidate,
        clears=_device_file(
            {"name": "part_number", "kind": "Text", "optional": False},
            {"name": "name", "kind": "Text", "optional": True, "regex": NAME_REGEX},
        ),
    )

    assert _attribute(candidate, "part_number").optional is False
    assert _attribute(candidate, "name").optional is True
    assert result.cleared == frozenset()


def test_a_missing_optional_key_keeps_the_stored_value_of_an_existing_attribute(before: SchemaBranch) -> None:
    candidate = before.duplicate()
    device = candidate.get(name=TestKind.DEVICE)
    device.get_attribute(name="part_number").optional = False
    device.attributes.append(AttributeSchema(name="serial", kind="Text", optional=False))
    candidate.set(name=TestKind.DEVICE, schema=device)

    result = SchemaFieldClearer().apply(
        before=before,
        candidate=candidate,
        clears=_device_file({"name": "part_number", "kind": "Text"}, {"name": "serial", "kind": "Text"}),
    )

    assert _attribute(candidate, "part_number").optional is True
    assert _attribute(candidate, "serial").optional is False
    assert result.cleared == frozenset()
    assert result.warnings == []


DEVICE_ID = "device-id"
NAME_ID = "name-id"
PART_NUMBER_ID = "part-number-id"
MACHINE_KIND = "TestingMachine"


def _with_ids(before: SchemaBranch) -> SchemaBranch:
    """Return a copy of `before` whose device and two of its attributes have a stored ID."""
    stored = before.duplicate()
    device = stored.get(name=TestKind.DEVICE)
    device.id = DEVICE_ID
    device.get_attribute(name="name").id = NAME_ID
    device.get_attribute(name="part_number").id = PART_NUMBER_ID
    stored.set(name=TestKind.DEVICE, schema=device)
    return stored


def test_a_missing_optional_key_keeps_the_stored_value_of_an_attribute_renamed_by_id(before: SchemaBranch) -> None:
    stored = _with_ids(before)
    candidate = stored.duplicate()
    device = candidate.get(name=TestKind.DEVICE)
    renamed = device.get_attribute(name="part_number")
    renamed.name = "part_code"
    renamed.optional = False
    candidate.set(name=TestKind.DEVICE, schema=device)

    result = SchemaFieldClearer().apply(
        before=stored,
        candidate=candidate,
        clears=_device_file({"id": PART_NUMBER_ID, "name": "part_code", "kind": "Text"}),
    )

    assert _attribute(candidate, "part_code").optional is True
    assert result.warnings == []


def test_a_missing_optional_key_keeps_the_stored_value_on_a_node_renamed_by_id(before: SchemaBranch) -> None:
    stored = _with_ids(before)
    candidate = stored.duplicate()
    machine = candidate.get(name=TestKind.DEVICE)
    machine.name = "Machine"
    machine.get_attribute(name="part_number").optional = False
    candidate.set(name=MACHINE_KIND, schema=machine)

    SchemaFieldClearer().apply(
        before=stored,
        candidate=candidate,
        clears=_file(
            [
                {
                    "id": DEVICE_ID,
                    "name": "Machine",
                    "namespace": "Testing",
                    "attributes": [{"name": "part_number", "kind": "Text"}],
                }
            ]
        ),
    )

    assert _attribute(candidate, "part_number", kind=MACHINE_KIND).optional is True


def test_an_attribute_renamed_by_id_gets_a_kept_value_warning(before: SchemaBranch) -> None:
    stored = _with_ids(before)
    candidate = stored.duplicate()
    device = candidate.get(name=TestKind.DEVICE)
    device.get_attribute(name="name").name = "hostname"
    candidate.set(name=TestKind.DEVICE, schema=device)

    result = SchemaFieldClearer().apply(
        before=stored,
        candidate=candidate,
        clears=_device_file({"id": NAME_ID, "name": "hostname", "kind": "Text", "unique": True}),
    )

    assert result.warnings == [_kept_value("parameters.regex", (TestKind.DEVICE, "hostname"))]


def _with_resolved_id(clears: SchemaFieldClears, field_name: str, stored_id: str) -> SchemaFieldClears:
    """Return the clears with the `id` that a `migrate` entry resolved to for a device attribute."""
    path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=TestKind.DEVICE, field_name=field_name)
    return replace(clears, stored_ids=(*clears.stored_ids, (path, stored_id)))


def test_a_missing_optional_key_keeps_the_stored_value_of_an_attribute_renamed_by_migrate(
    before: SchemaBranch,
) -> None:
    stored = _with_ids(before)
    by_migrate = _with_resolved_id(
        clears=_device_file({"name": "part_code", "kind": "Text", "migrate": [{"name": "part_number"}]}),
        field_name="part_code",
        stored_id=PART_NUMBER_ID,
    )
    by_id = _device_file({"id": PART_NUMBER_ID, "name": "part_code", "kind": "Text"})

    results = []
    for clears in (by_migrate, by_id):
        candidate = stored.duplicate()
        device = candidate.get(name=TestKind.DEVICE)
        renamed = device.get_attribute(name="part_number")
        renamed.name = "part_code"
        renamed.optional = False
        candidate.set(name=TestKind.DEVICE, schema=device)

        result = SchemaFieldClearer().apply(before=stored, candidate=candidate, clears=clears)

        assert _attribute(candidate, "part_code").optional is True
        results.append(result)

    assert results[0] == results[1]
    assert results[0].warnings == []


def test_an_attribute_renamed_by_migrate_gets_the_kept_value_warning_of_a_rename_by_id(
    before: SchemaBranch,
) -> None:
    stored = _with_ids(before)
    by_migrate = _with_resolved_id(
        clears=_device_file({"name": "hostname", "kind": "Text", "unique": True, "migrate": [{"name": "name"}]}),
        field_name="hostname",
        stored_id=NAME_ID,
    )
    by_id = _device_file({"id": NAME_ID, "name": "hostname", "kind": "Text", "unique": True})

    warnings = []
    for clears in (by_migrate, by_id):
        candidate = stored.duplicate()
        device = candidate.get(name=TestKind.DEVICE)
        device.get_attribute(name="name").name = "hostname"
        candidate.set(name=TestKind.DEVICE, schema=device)

        warnings.append(SchemaFieldClearer().apply(before=stored, candidate=candidate, clears=clears).warnings)

    assert warnings[0] == [_kept_value("parameters.regex", (TestKind.DEVICE, "hostname"))]
    assert warnings[0] == warnings[1]


def test_ignored_nulls_give_one_warning_per_field_name(before: SchemaBranch) -> None:
    candidate = before.duplicate()
    clears = _file(
        [
            {
                "name": "Device",
                "namespace": "Testing",
                "human_friendly_id": None,
                "attributes": [{"name": "name", "kind": "Text", "branch": None, "regex": NAME_REGEX}],
            },
            {
                "name": "Sfp",
                "namespace": "Testing",
                "attributes": [{"name": "serial_number", "kind": "Text", "branch": None, "regex": SERIAL_REGEX}],
            },
        ]
    )

    result = SchemaFieldClearer().apply(before=before, candidate=candidate, clears=clears)

    assert result.warnings == [
        SchemaWarning(
            type=SchemaWarningType.IGNORED_VALUE,
            kinds=[SchemaWarningKind(kind=TestKind.DEVICE, field=None)],
            message="'human_friendly_id' cannot be cleared with null, the submitted value is ignored",
        ),
        SchemaWarning(
            type=SchemaWarningType.IGNORED_VALUE,
            kinds=[
                SchemaWarningKind(kind=TestKind.DEVICE, field="name"),
                SchemaWarningKind(kind=TestKind.SFP, field="serial_number"),
            ],
            message="'branch' cannot be cleared with null, the submitted value is ignored",
        ),
    ]
    assert result.cleared == frozenset()
    assert candidate.get_hash() == before.get_hash()


@dataclass(frozen=True)
class KeptValueCase:
    name: str
    clears: SchemaFieldClears
    warnings: list[SchemaWarning]


KEPT_VALUE_CASES: list[KeptValueCase] = [
    KeptValueCase(
        name="listed_attribute_without_its_regex",
        clears=_device_file({"name": "name", "kind": "Text"}),
        warnings=[_kept_value("parameters.regex", (TestKind.DEVICE, "name"))],
    ),
    KeptValueCase(
        name="listed_attributes_of_two_kinds_without_their_regex",
        clears=_file(
            [
                {"name": "Sfp", "namespace": "Testing", "attributes": [{"name": "serial_number", "kind": "Text"}]},
                {"name": "Device", "namespace": "Testing", "attributes": [{"name": "name", "kind": "Text"}]},
            ]
        ),
        warnings=[_kept_value("parameters.regex", (TestKind.DEVICE, "name"), (TestKind.SFP, "serial_number"))],
    ),
    KeptValueCase(
        name="another_parameter_set_without_the_regex",
        clears=_device_file({"name": "name", "kind": "Text", "parameters": {"max_length": 10}}),
        warnings=[_kept_value("parameters.regex", (TestKind.DEVICE, "name"))],
    ),
    KeptValueCase(
        name="deprecated_top_level_regex_states_the_parameter",
        clears=_device_file({"name": "name", "kind": "Text", "regex": NAME_REGEX}),
        warnings=[],
    ),
    KeptValueCase(
        name="listed_attribute_without_its_default_value",
        clears=_device_file({"name": "height", "kind": "Number"}),
        warnings=[_kept_value("default_value", (TestKind.DEVICE, "height"))],
    ),
    KeptValueCase(
        name="listed_attribute_without_its_computed_attribute",
        clears=_device_file({"name": "label", "kind": "Text", "read_only": True, "optional": True}),
        warnings=[_kept_value("computed_attribute", (TestKind.DEVICE, "label"))],
    ),
    KeptValueCase(
        name="listed_attribute_without_its_enum",
        clears=_device_file({"name": "airflow", "kind": "Text"}),
        warnings=[_kept_value("enum", (TestKind.DEVICE, "airflow"))],
    ),
    KeptValueCase(
        name="listed_relationship_without_its_common_parent",
        clears=_file(
            [
                {
                    "name": "LinkAggegrationInterface",
                    "namespace": "Testing",
                    "relationships": [{"name": "members", "peer": TestKind.PHYSICAL_INTERFACE}],
                }
            ]
        ),
        warnings=[_kept_value("common_parent", (LAG_KIND, "members"))],
    ),
    KeptValueCase(
        name="key_stated_with_a_value",
        clears=_device_file({"name": "height", "kind": "Number", "default_value": 2}),
        warnings=[],
    ),
    KeptValueCase(
        name="key_stated_with_null",
        clears=_device_file({"name": "name", "kind": "Text", "parameters": {"regex": None}}),
        warnings=[],
    ),
    KeptValueCase(
        name="attribute_not_listed",
        clears=_device_file({"name": "part_number", "kind": "Text"}),
        warnings=[],
    ),
    KeptValueCase(
        name="parameters_of_a_number_pool_attribute",
        clears=_device_file({"name": "counter", "kind": "NumberPool"}),
        warnings=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in KEPT_VALUE_CASES])
def test_a_listed_element_that_keeps_a_stored_value_gets_a_warning(
    test_case: KeptValueCase, before: SchemaBranch
) -> None:
    candidate = before.duplicate()

    result = SchemaFieldClearer().apply(before=before, candidate=candidate, clears=test_case.clears)

    assert result.warnings == test_case.warnings


def test_a_new_attribute_gets_no_kept_value_warning(before: SchemaBranch) -> None:
    candidate = before.duplicate()
    device = candidate.get(name=TestKind.DEVICE)
    device.attributes.append(AttributeSchema(name="serial", kind="Text", default_value="S0", optional=True))
    candidate.set(name=TestKind.DEVICE, schema=device)

    result = SchemaFieldClearer().apply(
        before=before, candidate=candidate, clears=_device_file({"name": "serial", "kind": "Text"})
    )

    assert result.warnings == []


def test_a_value_removed_by_a_clear_gets_no_kept_value_warning(before: SchemaBranch) -> None:
    candidate = before.duplicate()

    result = SchemaFieldClearer().apply(
        before=before,
        candidate=candidate,
        clears=_device_file({"name": "manufacturer", "kind": "Text", "parameters": None}),
    )

    assert result.warnings == []


def _with_migrate_entries(before: SchemaBranch) -> SchemaBranch:
    """Return a copy of `before` that stores previous names on a node, a generic, an attribute and a relationship."""
    schema = before.duplicate()
    device = schema.get_node(name=TestKind.DEVICE)
    device.migrate = [KindMigrateEntry(name="Router")]
    device.get_attribute(name="name").migrate = [ElementMigrateEntry(name="hostname")]
    schema.set(name=TestKind.DEVICE, schema=device)
    interface = schema.get_generic(name=TestKind.INTERFACE)
    interface.migrate = [KindMigrateEntry(namespace="Dcim")]
    schema.set(name=TestKind.INTERFACE, schema=interface)
    lag = schema.get(name=LAG_KIND)
    lag.get_relationship(name="members").migrate = [ElementMigrateEntry(name="interfaces")]
    schema.set(name=LAG_KIND, schema=lag)
    return schema


def _node_migrate_path(kind: str) -> SchemaPath:
    return SchemaPath(path_type=SchemaPathType.NODE, schema_kind=kind, property_name="migrate")


def _migrate_payload(value: list[Any] | None) -> dict[str, Any]:
    """Return a file that sets `migrate` on the device, the interface generic, a device attribute and a relationship.

    The file also states the other stored values of the attribute and the relationship, so it keeps none of them.
    """
    return {
        "version": "1.0",
        "generics": [{"name": "Interface", "namespace": "Testing", "migrate": value}],
        "nodes": [
            {
                "name": "Device",
                "namespace": "Testing",
                "migrate": value,
                "attributes": [{"name": "name", "kind": "Text", "regex": NAME_REGEX, "migrate": value}],
            },
            {
                "name": "LinkAggegrationInterface",
                "namespace": "Testing",
                "relationships": [
                    {
                        "name": "members",
                        "peer": TestKind.PHYSICAL_INTERFACE,
                        "common_parent": "device",
                        "migrate": value,
                    }
                ],
            },
        ],
    }


def _migrate_values(schema: SchemaBranch) -> list[object]:
    return [
        schema.get_node(name=TestKind.DEVICE, duplicate=False).migrate,
        schema.get_generic(name=TestKind.INTERFACE, duplicate=False).migrate,
        _attribute(schema, "name").migrate,
        schema.get(name=LAG_KIND, duplicate=False).get_relationship(name="members").migrate,
    ]


MIGRATE_CLEARED_PATHS = frozenset(
    {
        _node_migrate_path(TestKind.DEVICE),
        _node_migrate_path(TestKind.INTERFACE),
        _attribute_path("name", "migrate"),
        _relationship_path("members", "migrate", kind=LAG_KIND),
    }
)


@pytest.mark.parametrize("value", [pytest.param(None, id="null"), pytest.param([], id="empty_list")])
def test_an_empty_migrate_clears_the_stored_entries_of_every_holder(
    before: SchemaBranch, value: list[Any] | None
) -> None:
    stored = _with_migrate_entries(before)
    candidate = stored.duplicate()

    result = SchemaFieldClearer().apply(before=stored, candidate=candidate, clears=_read(_migrate_payload(value)))

    assert _migrate_values(candidate) == [None, None, None, None]
    assert result.cleared == MIGRATE_CLEARED_PATHS
    assert result.warnings == []
    assert _migrate_values(stored) != [None, None, None, None]


def test_an_empty_list_loaded_over_stored_entries_is_stored_as_none(before: SchemaBranch) -> None:
    stored = _with_migrate_entries(before)
    candidate = stored.duplicate()
    # Loading a file replaces a stored list with the list of the file, so the candidate holds the empty lists.
    device = candidate.get_node(name=TestKind.DEVICE)
    device.migrate = []
    device.get_attribute(name="name").migrate = []
    candidate.set(name=TestKind.DEVICE, schema=device)
    interface = candidate.get_generic(name=TestKind.INTERFACE)
    interface.migrate = []
    candidate.set(name=TestKind.INTERFACE, schema=interface)
    lag = candidate.get(name=LAG_KIND)
    lag.get_relationship(name="members").migrate = []
    candidate.set(name=LAG_KIND, schema=lag)

    SchemaFieldClearer().apply(before=stored, candidate=candidate, clears=_read(_migrate_payload([])))

    assert _migrate_values(candidate) == [None, None, None, None]


def test_a_file_without_migrate_keeps_the_stored_entries_without_a_warning(before: SchemaBranch) -> None:
    stored = _with_migrate_entries(before)
    candidate = stored.duplicate()
    clears = _file(
        [
            {"name": "Device", "namespace": "Testing", "attributes": [{"name": "name", "kind": "Text", "regex": "^a"}]},
            {
                "name": "LinkAggegrationInterface",
                "namespace": "Testing",
                "relationships": [{"name": "members", "peer": TestKind.PHYSICAL_INTERFACE, "common_parent": "device"}],
            },
        ]
    )

    result = SchemaFieldClearer().apply(before=stored, candidate=candidate, clears=clears)

    assert result.warnings == []
    assert result.cleared == frozenset()
    assert _migrate_values(candidate) == _migrate_values(stored)


def test_migrate_is_not_a_field_that_a_null_clears() -> None:
    assert all(MIGRATE_FIELD not in fields for fields in CLEARABLE_FIELDS.values())
