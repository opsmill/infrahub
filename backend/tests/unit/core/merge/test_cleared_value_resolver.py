from collections.abc import Callable
from dataclasses import dataclass

import pytest

from infrahub.core.merge.cleared_value_resolver import ClearedValueResolver
from infrahub.core.schema import AttributeSchema, MainSchemaTypes, NodeSchema, SchemaRoot, core_models, internal_schema
from infrahub.core.schema.attribute_parameters import NumberPoolParameters, TextAttributeParameters
from infrahub.core.schema.schema_branch import SchemaBranch
from tests.constants import TestKind
from tests.helpers.schema import DEVICE_SCHEMA
from tests.helpers.schema.device import LAG_INTERFACE

LAG_KIND = "TestingLinkAggegrationInterface"
PROFILE_KIND = f"Profile{TestKind.DEVICE}"
TEMPLATE_KIND = f"Template{TestKind.DEVICE}"
NAME_REGEX = "^[a-z]+$"
MANUFACTURER_PARAMETERS = {"regex": "^[A-Z]", "min_length": 2, "max_length": 50}
COUNTER_PARAMETERS = {"start_range": 1, "end_range": 10}
WEBSITE_REGEX = "^https://"

DeviceChange = Callable[[NodeSchema], None]


def _device(base: NodeSchema) -> NodeSchema:
    device = base.duplicate()
    device.generate_profile = True
    device.generate_template = True
    device.attributes = [
        AttributeSchema(name="name", kind="Text", description="Name of the device", parameters={"regex": NAME_REGEX}),
        AttributeSchema(name="manufacturer", kind="Text", parameters=MANUFACTURER_PARAMETERS),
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
        AttributeSchema(name="website", kind="URL", optional=True, regex=WEBSITE_REGEX),
    ]
    return device


def _build(*changes: DeviceChange) -> SchemaBranch:
    """Return a processed schema whose device node holds a value in every field a null can clear, after `changes`."""
    device = _device(next(node for node in DEVICE_SCHEMA.nodes if node.kind == TestKind.DEVICE))
    for change in changes:
        change(device)
    device_root = DEVICE_SCHEMA.duplicate()
    device_root.nodes = [device if node.kind == TestKind.DEVICE else node for node in device_root.nodes]
    device_root.nodes.append(LAG_INTERFACE.duplicate())
    schema = SchemaBranch(cache={}, name="main")
    for schema_root in (SchemaRoot(**internal_schema), SchemaRoot(**core_models), device_root):
        schema.load_schema(schema=schema_root)
    schema.process()
    return schema


def _clear_name_regex(device: NodeSchema) -> None:
    device.get_attribute(name="name").parameters = TextAttributeParameters()


@pytest.fixture(scope="module")
def ancestor() -> SchemaBranch:
    """Built once for the module, so tests duplicate it before any change."""
    return _build()


@pytest.fixture(scope="module")
def source_without_name_regex() -> SchemaBranch:
    """Built once for the module, so tests duplicate it before any change."""
    return _build(_clear_name_regex)


def _attribute(schema: SchemaBranch, name: str, kind: str = TestKind.DEVICE) -> AttributeSchema:
    return schema.get(name=kind, duplicate=False).get_attribute(name=name)


def _text_parameters(schema: SchemaBranch, name: str, kind: str = TestKind.DEVICE) -> TextAttributeParameters:
    parameters = _attribute(schema, name, kind=kind).parameters
    assert isinstance(parameters, TextAttributeParameters)
    return parameters


def _change_attribute(schema: SchemaBranch, name: str, change: Callable[[AttributeSchema], None]) -> SchemaBranch:
    """Return a copy of `schema` with one attribute of the device node changed."""
    changed = schema.duplicate()
    node = changed.get(name=TestKind.DEVICE)
    change(node.get_attribute(name=name))
    changed.set(name=TestKind.DEVICE, schema=node)
    return changed


def _resolve(source: SchemaBranch, destination: SchemaBranch, common_ancestor: SchemaBranch) -> SchemaBranch:
    candidate = destination.duplicate()
    candidate.update(schema=source.duplicate())
    ClearedValueResolver().resolve(
        candidate=candidate, source=source, destination=destination, common_ancestor=common_ancestor
    )
    return candidate


def test_a_regex_cleared_on_the_source_is_taken_when_the_destination_did_not_change_it(
    ancestor: SchemaBranch, source_without_name_regex: SchemaBranch
) -> None:
    candidate = _resolve(source=source_without_name_regex, destination=ancestor, common_ancestor=ancestor)

    assert _attribute(candidate, "name").parameters == _attribute(source_without_name_regex, "name").parameters
    assert _text_parameters(candidate, "name").regex is None


def test_parameters_changed_on_the_destination_after_branching_are_kept(
    ancestor: SchemaBranch, source_without_name_regex: SchemaBranch
) -> None:
    destination = _change_attribute(
        ancestor, "name", lambda attribute: setattr(attribute.parameters, "regex", "^[a-z0-9]+$")
    )

    candidate = _resolve(source=source_without_name_regex, destination=destination, common_ancestor=ancestor)

    assert _text_parameters(candidate, "name").regex == "^[a-z0-9]+$"


def test_a_deprecated_top_level_regex_cleared_on_the_source_is_taken(ancestor: SchemaBranch) -> None:
    assert _attribute(ancestor, "website").get_regex() == WEBSITE_REGEX
    source = _change_attribute(ancestor, "website", lambda attribute: setattr(attribute, "regex", None))

    candidate = _resolve(source=source, destination=ancestor, common_ancestor=ancestor)

    assert _attribute(candidate, "website").get_regex() is None


def _set_text_regex(attribute: AttributeSchema, regex: str | None) -> None:
    """Set the regex of a Text attribute and its deprecated top-level twin, as a load and processing both do."""
    attribute.parameters = TextAttributeParameters(regex=regex)
    attribute.regex = regex


def _text_regexes(attribute: AttributeSchema) -> tuple[str | None, str | None]:
    parameters = attribute.parameters
    assert isinstance(parameters, TextAttributeParameters)
    return parameters.regex, attribute.regex


@dataclass(frozen=True)
class DestinationChangeCase:
    name: str
    attribute: str
    change: Callable[[AttributeSchema], None]
    read_value: Callable[[AttributeSchema], object]
    expected: object


DESTINATION_CHANGE_CASES = [
    DestinationChangeCase(
        name="regex_cleared",
        attribute="name",
        change=lambda attribute: _set_text_regex(attribute, None),
        read_value=_text_regexes,
        expected=(None, None),
    ),
    DestinationChangeCase(
        name="regex_changed",
        attribute="name",
        change=lambda attribute: _set_text_regex(attribute, "^[a-z0-9]+$"),
        read_value=_text_regexes,
        expected=("^[a-z0-9]+$", "^[a-z0-9]+$"),
    ),
    DestinationChangeCase(
        name="default_value_cleared",
        attribute="height",
        change=lambda attribute: setattr(attribute, "default_value", None),
        read_value=lambda attribute: attribute.default_value,
        expected=None,
    ),
    DestinationChangeCase(
        name="deprecated_regex_cleared",
        attribute="website",
        change=lambda attribute: setattr(attribute, "regex", None),
        read_value=lambda attribute: attribute.get_regex(),
        expected=None,
    ),
]


@pytest.mark.parametrize("case", DESTINATION_CHANGE_CASES, ids=lambda case: case.name)
def test_a_field_changed_only_on_the_destination_keeps_the_destination_value(
    ancestor: SchemaBranch, case: DestinationChangeCase
) -> None:
    destination = _change_attribute(ancestor, case.attribute, case.change)

    candidate = _resolve(source=ancestor.duplicate(), destination=destination, common_ancestor=ancestor)

    assert case.read_value(_attribute(candidate, case.attribute)) == case.expected


def _clear_attribute_field(field_name: str) -> DeviceChange:
    def change(device: NodeSchema) -> None:
        attribute = device.get_attribute(name={"default_value": "height", "enum": "airflow"}.get(field_name, "label"))
        setattr(attribute, field_name, None)
        if field_name == "computed_attribute":
            attribute.read_only = False

    return change


@dataclass(frozen=True)
class ClearedFieldCase:
    name: str
    source_changes: tuple[DeviceChange, ...]
    kind: str
    read_value: Callable[[MainSchemaTypes], object]


CLEARED_FIELD_CASES = [
    ClearedFieldCase(
        name="default_value",
        source_changes=(_clear_attribute_field("default_value"),),
        kind=TestKind.DEVICE,
        read_value=lambda node: node.get_attribute(name="height").default_value,
    ),
    ClearedFieldCase(
        name="computed_attribute",
        source_changes=(_clear_attribute_field("computed_attribute"),),
        kind=TestKind.DEVICE,
        read_value=lambda node: node.get_attribute(name="label").computed_attribute,
    ),
    ClearedFieldCase(
        name="enum",
        source_changes=(_clear_attribute_field("enum"),),
        kind=TestKind.DEVICE,
        read_value=lambda node: node.get_attribute(name="airflow").enum,
    ),
    ClearedFieldCase(
        name="common_parent",
        source_changes=(),
        kind=LAG_KIND,
        read_value=lambda node: node.get_relationship(name="members").common_parent,
    ),
]


@pytest.mark.parametrize("case", CLEARED_FIELD_CASES, ids=lambda case: case.name)
def test_each_field_cleared_on_the_source_is_taken_when_the_destination_did_not_change_it(
    ancestor: SchemaBranch, case: ClearedFieldCase
) -> None:
    source = _build(*case.source_changes)
    if case.kind == LAG_KIND:
        lag = source.get(name=LAG_KIND)
        lag.get_relationship(name="members").common_parent = None
        source.set(name=LAG_KIND, schema=lag)
    assert case.read_value(ancestor.get(name=case.kind, duplicate=False)) is not None

    candidate = _resolve(source=source, destination=ancestor, common_ancestor=ancestor)

    assert case.read_value(candidate.get(name=case.kind, duplicate=False)) is None


def test_parameters_are_compared_as_one_value(ancestor: SchemaBranch) -> None:
    source = _change_attribute(ancestor, "manufacturer", lambda attribute: setattr(attribute.parameters, "regex", None))
    destination = _change_attribute(
        ancestor, "manufacturer", lambda attribute: setattr(attribute.parameters, "max_length", 60)
    )

    candidate = destination.duplicate()
    candidate.update(schema=source.duplicate())
    updated_parameters = _attribute(candidate, "manufacturer").parameters.model_copy()

    ClearedValueResolver().resolve(
        candidate=candidate, source=source, destination=destination, common_ancestor=ancestor
    )

    assert _attribute(candidate, "manufacturer").parameters == updated_parameters
    assert _text_parameters(candidate, "manufacturer").regex == MANUFACTURER_PARAMETERS["regex"]


def test_the_parameters_of_a_number_pool_attribute_are_never_changed(ancestor: SchemaBranch) -> None:
    source = _change_attribute(
        ancestor, "counter", lambda attribute: setattr(attribute, "parameters", NumberPoolParameters(end_range=20))
    )
    candidate = ancestor.duplicate()

    ClearedValueResolver().resolve(candidate=candidate, source=source, destination=ancestor, common_ancestor=ancestor)

    assert _attribute(candidate, "counter").parameters == _attribute(ancestor, "counter").parameters


@pytest.mark.parametrize("kind", [PROFILE_KIND, TEMPLATE_KIND])
def test_the_profile_and_template_kinds_take_the_cleared_regex_like_the_node(
    ancestor: SchemaBranch, source_without_name_regex: SchemaBranch, kind: str
) -> None:
    assert _text_parameters(ancestor, "name", kind=kind).regex == NAME_REGEX

    candidate = _resolve(source=source_without_name_regex, destination=ancestor, common_ancestor=ancestor)

    assert _text_parameters(candidate, "name", kind=kind).regex is None


@pytest.mark.parametrize("missing_from", ["source", "destination", "common_ancestor"])
def test_a_kind_missing_from_one_of_the_three_schemas_is_skipped(
    ancestor: SchemaBranch, source_without_name_regex: SchemaBranch, missing_from: str
) -> None:
    schemas = {
        "source": source_without_name_regex.duplicate(),
        "destination": ancestor.duplicate(),
        "common_ancestor": ancestor.duplicate(),
    }
    schemas[missing_from].delete(name=TestKind.DEVICE)
    candidate = schemas["destination"].duplicate()
    candidate.update(schema=schemas["source"].duplicate())
    candidate_device_hash = candidate.get(name=TestKind.DEVICE, duplicate=False).get_hash()

    ClearedValueResolver().resolve(candidate=candidate, **schemas)

    assert candidate.get(name=TestKind.DEVICE, duplicate=False).get_hash() == candidate_device_hash


def test_a_field_off_the_allow_list_is_never_changed(ancestor: SchemaBranch) -> None:
    source = _change_attribute(ancestor, "name", lambda attribute: setattr(attribute, "description", None))

    candidate = _resolve(source=source, destination=ancestor, common_ancestor=ancestor)

    assert _attribute(candidate, "name").description == "Name of the device"
