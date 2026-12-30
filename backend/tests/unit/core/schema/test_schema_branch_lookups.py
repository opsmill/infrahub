from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

import pytest

from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.enums import SchemaOperationSection
from tests.helpers.schema.car import CAR
from tests.helpers.schema.device import INTERFACE

CAR_ID = "car-id"
INTERFACE_ID = "interface-id"
TEMPLATE_GENERIC_ID = "template-generic-id"
INHERITING_KINDS = ["TestingPhysicalInterface", "TestingVirtualInterface"]
ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
RELATIONSHIPS = SchemaOperationSection.RELATIONSHIPS


def _schema_branch() -> SchemaBranch:
    car = deepcopy(CAR)
    car.id = CAR_ID
    interface = deepcopy(INTERFACE)
    interface.id = INTERFACE_ID
    interface.used_by = INHERITING_KINDS
    branch = SchemaBranch(cache={}, name="test")
    branch.set(name=car.kind, schema=car)
    branch.set(name=interface.kind, schema=interface)
    template_generic = deepcopy(INTERFACE)
    template_generic.namespace = "Template"
    template_generic.id = TEMPLATE_GENERIC_ID
    branch.set(name=template_generic.kind, schema=template_generic)
    return branch


@dataclass(frozen=True, kw_only=True)
class HasNodeOrGenericCase:
    name: str
    kind: str
    section: SchemaOperationSection | None = None
    field_name: str | None = None
    expected: bool


HAS_NODE_OR_GENERIC_CASES: list[HasNodeOrGenericCase] = [
    HasNodeOrGenericCase(name="node", kind="TestingCar", expected=True),
    HasNodeOrGenericCase(name="generic", kind="TestingInterface", expected=True),
    HasNodeOrGenericCase(name="missing_kind", kind="TestingMissing", expected=False),
    HasNodeOrGenericCase(name="attribute", kind="TestingCar", section=ATTRIBUTES, field_name="color", expected=True),
    HasNodeOrGenericCase(
        name="relationship", kind="TestingCar", section=RELATIONSHIPS, field_name="owner", expected=True
    ),
    HasNodeOrGenericCase(
        name="relationship_name_in_the_attributes",
        kind="TestingCar",
        section=ATTRIBUTES,
        field_name="owner",
        expected=False,
    ),
    HasNodeOrGenericCase(
        name="attribute_of_a_missing_kind",
        kind="TestingMissing",
        section=ATTRIBUTES,
        field_name="color",
        expected=False,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in HAS_NODE_OR_GENERIC_CASES])
def test_has_node_or_generic(case: HasNodeOrGenericCase) -> None:
    assert (
        _schema_branch().has_node_or_generic(name=case.kind, section=case.section, field_name=case.field_name)
        is case.expected
    )


def test_has_node_or_generic_is_false_for_a_profile() -> None:
    branch = _schema_branch()
    branch.manage_profile_schemas()

    assert branch.has(name="ProfileTestingCar")
    assert not branch.has_node_or_generic(name="ProfileTestingCar")


@pytest.mark.parametrize("kind", ["TestingCar", "TestingInterface", "ProfileTestingCar", "TemplateInterface"])
def test_get_stored_hash(kind: str) -> None:
    branch = _schema_branch()
    branch.manage_profile_schemas()
    schema = branch.get(name=kind, duplicate=False)

    assert branch.get_stored_hash(schema=schema) == schema.get_hash()


def test_get_stored_hash_is_none_for_another_object_of_a_stored_kind() -> None:
    branch = _schema_branch()
    other_car = branch.get(name="TestingCar")
    other_car.description = "Another description"

    assert branch.get_stored_hash(schema=other_car) is None


def test_get_stored_hash_is_none_for_a_kind_that_is_not_stored() -> None:
    assert SchemaBranch(cache={}, name="test").get_stored_hash(schema=CAR) is None


@dataclass(frozen=True, kw_only=True)
class KindByIdCase:
    name: str
    kind_id: str
    expected_kind: str | None


KIND_BY_ID_CASES: list[KindByIdCase] = [
    KindByIdCase(name="node", kind_id=CAR_ID, expected_kind="TestingCar"),
    KindByIdCase(name="generic", kind_id=INTERFACE_ID, expected_kind="TestingInterface"),
    KindByIdCase(name="missing_id", kind_id="missing-id", expected_kind=None),
    KindByIdCase(name="template_generic", kind_id=TEMPLATE_GENERIC_ID, expected_kind=None),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in KIND_BY_ID_CASES])
def test_get_node_or_generic_by_id_or_none(case: KindByIdCase) -> None:
    node = _schema_branch().get_node_or_generic_by_id_or_none(id=case.kind_id)

    assert (node.kind if node is not None else None) == case.expected_kind


def test_get_node_or_generic_by_id_or_none_returns_a_copy_unless_asked_not_to() -> None:
    branch = _schema_branch()

    copy = branch.get_node_or_generic_by_id_or_none(id=CAR_ID)
    held = branch.get_node_or_generic_by_id_or_none(id=CAR_ID, duplicate=False)

    assert copy is not branch.get(name="TestingCar", duplicate=False)
    assert held is branch.get(name="TestingCar", duplicate=False)


@dataclass(frozen=True, kw_only=True)
class KindsInheritingCase:
    name: str
    kind: str
    expected: list[str]


KINDS_INHERITING_CASES: list[KindsInheritingCase] = [
    KindsInheritingCase(name="generic", kind="TestingInterface", expected=INHERITING_KINDS),
    KindsInheritingCase(name="node", kind="TestingCar", expected=[]),
    KindsInheritingCase(name="missing_kind", kind="TestingMissing", expected=[]),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in KINDS_INHERITING_CASES])
def test_get_kinds_inheriting(case: KindsInheritingCase) -> None:
    assert _schema_branch().get_kinds_inheriting(name=case.kind) == case.expected


def test_get_node_or_generic_definition_of_a_kind() -> None:
    definition = _schema_branch().get_node_or_generic_definition(name="TestingCar")

    assert definition["id"] == CAR_ID
    attributes = definition[ATTRIBUTES.value]
    assert isinstance(attributes, list)
    assert [attribute["name"] for attribute in attributes if isinstance(attribute, dict)] == [
        "name",
        "description",
        "color",
    ]


def test_get_node_or_generic_definition_gives_an_attribute_the_parameters_of_its_kind() -> None:
    branch = _schema_branch()
    car = branch.get(name="TestingCar")
    color = car.get_attribute(name="color")
    color.kind = "Number"
    branch.set(name=car.kind, schema=car)

    definition = branch.get_node_or_generic_definition(name="TestingCar")

    attributes = definition[ATTRIBUTES.value]
    assert isinstance(attributes, list)
    [color_definition] = [
        attribute for attribute in attributes if isinstance(attribute, dict) and attribute["name"] == "color"
    ]
    assert color_definition["parameters"] == {
        "id": None,
        "state": "present",
        "min_value": None,
        "max_value": None,
        "excluded_values": None,
    }


@dataclass(frozen=True, kw_only=True)
class FieldDefinitionCase:
    name: str
    section: SchemaOperationSection
    field_name: str
    expected_name: str | None


FIELD_DEFINITION_CASES: list[FieldDefinitionCase] = [
    FieldDefinitionCase(name="attribute", section=ATTRIBUTES, field_name="color", expected_name="color"),
    FieldDefinitionCase(name="relationship", section=RELATIONSHIPS, field_name="owner", expected_name="owner"),
    FieldDefinitionCase(name="missing_attribute", section=ATTRIBUTES, field_name="missing", expected_name=None),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FIELD_DEFINITION_CASES])
def test_get_node_or_generic_definition_of_a_field(case: FieldDefinitionCase) -> None:
    definition = _schema_branch().get_node_or_generic_definition(
        name="TestingCar", section=case.section, field_name=case.field_name
    )

    assert definition.get("name") == case.expected_name


def test_get_node_or_generic_definition_of_a_missing_kind_is_empty() -> None:
    assert _schema_branch().get_node_or_generic_definition(name="TestingMissing") == {}


def test_get_by_id_finds_a_template_generic() -> None:
    assert _schema_branch().get_by_id(id=TEMPLATE_GENERIC_ID).kind == "TemplateInterface"
