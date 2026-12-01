from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.schema.derivation import (
    SchemaDerivation,
    SchemaValueRef,
    inherit_from_entry,
    uniqueness_constraint_entry,
)


@dataclass
class UniquenessConstraintEntryTestCase:
    name: str
    paths: list[str]
    expected: str


UNIQUENESS_CONSTRAINT_ENTRY_TEST_CASES: list[UniquenessConstraintEntryTestCase] = [
    UniquenessConstraintEntryTestCase(
        name="one_path_is_the_entry",
        paths=["name__value"],
        expected="name__value",
    ),
    UniquenessConstraintEntryTestCase(
        name="paths_are_sorted_and_joined_by_a_comma",
        paths=["name__value", "manufacturer__name", "color__value"],
        expected="color__value,manufacturer__name,name__value",
    ),
    UniquenessConstraintEntryTestCase(
        name="same_paths_in_another_order_give_the_same_entry",
        paths=["color__value", "name__value", "manufacturer__name"],
        expected="color__value,manufacturer__name,name__value",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in UNIQUENESS_CONSTRAINT_ENTRY_TEST_CASES])
def test_uniqueness_constraint_entry(test_case: UniquenessConstraintEntryTestCase) -> None:
    assert uniqueness_constraint_entry(paths=test_case.paths) == test_case.expected


def test_inherit_from_entry_is_the_kind_of_the_generic() -> None:
    assert inherit_from_entry(generic_kind="TestingVehicle") == "TestingVehicle"


@dataclass
class InvalidValueRefTestCase:
    name: str
    path_type: SchemaPathType
    element_name: str | None
    property_name: str | None
    entry: str | None
    error: str


INVALID_VALUE_REF_TEST_CASES: list[InvalidValueRefTestCase] = [
    InvalidValueRefTestCase(
        name="kind_with_an_element",
        path_type=SchemaPathType.NODE,
        element_name="name",
        property_name=None,
        entry=None,
        error=r"^A reference to the kind 'TestingCar' names no element$",
    ),
    InvalidValueRefTestCase(
        name="attribute_without_an_element",
        path_type=SchemaPathType.ATTRIBUTE,
        element_name=None,
        property_name="unique",
        entry=None,
        error=r"^A reference of the type 'attribute' names an element$",
    ),
    InvalidValueRefTestCase(
        name="relationship_without_an_element",
        path_type=SchemaPathType.RELATIONSHIP,
        element_name=None,
        property_name=None,
        entry=None,
        error=r"^A reference of the type 'relationship' names an element$",
    ),
    InvalidValueRefTestCase(
        name="entry_without_a_property",
        path_type=SchemaPathType.NODE,
        element_name=None,
        property_name=None,
        entry="name__value",
        error=r"^Only a reference to a list property of a kind names an entry$",
    ),
    InvalidValueRefTestCase(
        name="entry_of_an_attribute_property",
        path_type=SchemaPathType.ATTRIBUTE,
        element_name="name",
        property_name="unique",
        entry="name__value",
        error=r"^Only a reference to a list property of a kind names an entry$",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INVALID_VALUE_REF_TEST_CASES])
def test_value_ref_refuses_a_form_that_names_no_value(test_case: InvalidValueRefTestCase) -> None:
    with pytest.raises(ValueError, match=test_case.error):
        SchemaValueRef(
            kind="TestingCar",
            path_type=test_case.path_type,
            element_name=test_case.element_name,
            property_name=test_case.property_name,
            entry=test_case.entry,
        )


def test_derivation_refuses_no_source() -> None:
    derived = SchemaValueRef(
        kind="TestingCar", path_type=SchemaPathType.ATTRIBUTE, element_name="name", property_name="unique"
    )

    with pytest.raises(ValueError, match=r"^A derivation names at least one source$"):
        SchemaDerivation(derived=derived, sources=())
