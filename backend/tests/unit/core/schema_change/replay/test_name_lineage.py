from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey, SchemaNameLineageBuilder
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    RELATIONSHIPS,
    add_element,
    add_kind,
    attribute_key,
    build_lineage,
    kind_key,
    operation_key,
    relationship_key,
    remove_element,
    remove_kind,
    rename_element,
    rename_kind,
    set_element_property,
    stored_schema_change,
)

if TYPE_CHECKING:
    from infrahub.core.schema_change.enums import SchemaOperationSection

CAR = "TestCar"
AUTOMOBILE = "TestAutomobile"
PERSON = "TestPerson"
TRUCK = "TestTruck"


def test_a_renamed_kind_has_its_new_name_and_keeps_its_first_name_as_origin() -> None:
    lineage = build_lineage([rename_kind(kind=CAR, namespace="Test", name="Automobile")])

    assert lineage.current(origin=kind_key(CAR)) == kind_key(AUTOMOBILE)
    assert lineage.origin(current=kind_key(AUTOMOBILE)) == kind_key(CAR)
    assert lineage.origin(current=kind_key(CAR)) is None


def test_an_element_of_a_renamed_kind_is_under_the_new_kind() -> None:
    lineage = build_lineage([rename_kind(kind=CAR, namespace="Test", name="Automobile")])

    assert lineage.current(origin=attribute_key(CAR, "model")) == attribute_key(AUTOMOBILE, "model")
    assert lineage.origin(current=attribute_key(AUTOMOBILE, "model")) == attribute_key(CAR, "model")


def test_a_renamed_attribute_and_a_renamed_relationship_have_their_new_names() -> None:
    lineage = build_lineage(
        [
            rename_element(kind=CAR, section=ATTRIBUTES, name="model", new_name="hw_model"),
            rename_element(kind=CAR, section=RELATIONSHIPS, name="owner", new_name="keeper"),
        ]
    )

    assert lineage.current(origin=attribute_key(CAR, "model")) == attribute_key(CAR, "hw_model")
    assert lineage.origin(current=attribute_key(CAR, "hw_model")) == attribute_key(CAR, "model")
    assert lineage.current(origin=relationship_key(CAR, "owner")) == relationship_key(CAR, "keeper")
    assert lineage.origin(current=relationship_key(CAR, "keeper")) == relationship_key(CAR, "owner")


def test_a_rename_of_an_attribute_leaves_a_relationship_of_the_same_name_alone() -> None:
    lineage = build_lineage([rename_element(kind=CAR, section=ATTRIBUTES, name="owner", new_name="owner_name")])

    assert lineage.current(origin=relationship_key(CAR, "owner")) == relationship_key(CAR, "owner")
    assert lineage.current(origin=attribute_key(PERSON, "owner")) == attribute_key(PERSON, "owner")


def test_two_renames_in_two_schema_changes_give_the_last_name() -> None:
    lineage = build_lineage(
        [rename_element(kind=CAR, section=ATTRIBUTES, name="model", new_name="hw_model")],
        [rename_element(kind=CAR, section=ATTRIBUTES, name="hw_model", new_name="hardware_model")],
    )

    assert lineage.current(origin=attribute_key(CAR, "model")) == attribute_key(CAR, "hardware_model")
    assert lineage.origin(current=attribute_key(CAR, "hardware_model")) == attribute_key(CAR, "model")
    assert lineage.renamed() == {attribute_key(CAR, "model"): attribute_key(CAR, "hardware_model")}


def test_a_kind_renamed_twice_in_two_schema_changes_has_its_last_name() -> None:
    lineage = build_lineage(
        [rename_kind(kind=CAR, namespace="Test", name="Automobile")],
        [rename_kind(kind=AUTOMOBILE, namespace="Test", name="Truck")],
    )

    assert lineage.current(origin=kind_key(CAR)) == kind_key(TRUCK)
    assert lineage.origin(current=kind_key(TRUCK)) == kind_key(CAR)
    assert lineage.renamed() == {kind_key(CAR): kind_key(TRUCK)}


def test_an_element_renamed_after_its_kind_was_renamed_is_found_by_its_first_names() -> None:
    lineage = build_lineage(
        [rename_kind(kind=CAR, namespace="Test", name="Automobile")],
        [rename_element(kind=AUTOMOBILE, section=ATTRIBUTES, name="model", new_name="hw_model")],
    )

    assert lineage.current(origin=attribute_key(CAR, "model")) == attribute_key(AUTOMOBILE, "hw_model")
    assert lineage.origin(current=attribute_key(AUTOMOBILE, "hw_model")) == attribute_key(CAR, "model")
    assert lineage.renamed() == {
        kind_key(CAR): kind_key(AUTOMOBILE),
        attribute_key(CAR, "model"): attribute_key(AUTOMOBILE, "hw_model"),
    }


def test_a_removed_element_has_no_current_name() -> None:
    lineage = build_lineage([remove_element(kind=CAR, section=ATTRIBUTES, name="model")])

    assert lineage.current(origin=attribute_key(CAR, "model")) is None
    assert lineage.origin(current=attribute_key(CAR, "model")) is None
    assert lineage.current(origin=attribute_key(CAR, "serial")) == attribute_key(CAR, "serial")


def test_a_removed_kind_and_its_elements_have_no_current_name() -> None:
    lineage = build_lineage([remove_kind(kind=CAR)])

    assert lineage.current(origin=kind_key(CAR)) is None
    assert lineage.current(origin=attribute_key(CAR, "model")) is None
    assert lineage.origin(current=kind_key(CAR)) is None


def test_an_element_renamed_and_then_removed_has_no_current_name() -> None:
    lineage = build_lineage(
        [rename_element(kind=CAR, section=ATTRIBUTES, name="model", new_name="hw_model")],
        [remove_element(kind=CAR, section=ATTRIBUTES, name="hw_model")],
    )

    assert lineage.current(origin=attribute_key(CAR, "model")) is None
    assert lineage.renamed() == {}


def test_an_added_element_has_no_origin() -> None:
    lineage = build_lineage(
        [add_element(kind=CAR, section=ATTRIBUTES, definition={"name": "asset_tag", "kind": "Text"})]
    )

    assert lineage.origin(current=attribute_key(CAR, "asset_tag")) is None
    assert lineage.origin(current=attribute_key(CAR, "model")) == attribute_key(CAR, "model")


def test_an_added_kind_and_its_elements_have_no_origin() -> None:
    lineage = build_lineage([add_kind(kind=TRUCK, definition={"name": "Truck", "namespace": "Test"})])

    assert lineage.origin(current=kind_key(TRUCK)) is None
    assert lineage.origin(current=attribute_key(TRUCK, "payload")) is None


def test_an_added_element_that_is_renamed_later_has_no_origin_and_is_not_renamed() -> None:
    lineage = build_lineage(
        [add_element(kind=CAR, section=ATTRIBUTES, definition={"name": "asset_tag", "kind": "Text"})],
        [rename_element(kind=CAR, section=ATTRIBUTES, name="asset_tag", new_name="tag")],
    )

    assert lineage.origin(current=attribute_key(CAR, "tag")) is None
    assert lineage.current(origin=attribute_key(CAR, "asset_tag")) == attribute_key(CAR, "asset_tag")
    assert lineage.renamed() == {}


def test_an_element_added_with_the_name_that_a_rename_freed_is_apart_from_the_renamed_element() -> None:
    lineage = build_lineage(
        [
            rename_element(kind=CAR, section=ATTRIBUTES, name="serial", new_name="serial_no"),
            add_element(kind=CAR, section=ATTRIBUTES, definition={"name": "serial", "kind": "Text"}),
        ]
    )

    assert lineage.current(origin=attribute_key(CAR, "serial")) == attribute_key(CAR, "serial_no")
    assert lineage.origin(current=attribute_key(CAR, "serial_no")) == attribute_key(CAR, "serial")
    assert lineage.origin(current=attribute_key(CAR, "serial")) is None


def test_an_element_removed_and_added_again_is_removed_and_the_new_one_has_no_origin() -> None:
    lineage = build_lineage(
        [remove_element(kind=CAR, section=ATTRIBUTES, name="serial")],
        [add_element(kind=CAR, section=ATTRIBUTES, definition={"name": "serial", "kind": "Number"})],
    )

    assert lineage.current(origin=attribute_key(CAR, "serial")) is None
    assert lineage.origin(current=attribute_key(CAR, "serial")) is None


def test_two_elements_that_swap_their_names_in_one_schema_change_each_have_the_name_of_the_other() -> None:
    lineage = build_lineage(
        [
            rename_element(kind=CAR, section=ATTRIBUTES, name="alpha", new_name="beta"),
            rename_element(kind=CAR, section=ATTRIBUTES, name="beta", new_name="alpha"),
        ]
    )

    assert lineage.current(origin=attribute_key(CAR, "alpha")) == attribute_key(CAR, "beta")
    assert lineage.current(origin=attribute_key(CAR, "beta")) == attribute_key(CAR, "alpha")
    assert lineage.origin(current=attribute_key(CAR, "beta")) == attribute_key(CAR, "alpha")
    assert lineage.origin(current=attribute_key(CAR, "alpha")) == attribute_key(CAR, "beta")


def test_renamed_lists_each_kind_and_element_whose_name_changed_and_is_kept() -> None:
    lineage = build_lineage(
        [
            rename_kind(kind=CAR, namespace="Test", name="Automobile"),
            rename_element(kind=CAR, section=ATTRIBUTES, name="model", new_name="hw_model"),
            rename_element(kind=CAR, section=ATTRIBUTES, name="colour", new_name="color"),
            remove_element(kind=CAR, section=ATTRIBUTES, name="serial"),
            add_element(kind=CAR, section=ATTRIBUTES, definition={"name": "asset_tag", "kind": "Text"}),
            set_element_property(
                kind=CAR, section=ATTRIBUTES, name="seats", property_name="label", value="Number of seats"
            ),
        ],
        [
            rename_element(kind=PERSON, section=RELATIONSHIPS, name="cars", new_name="automobiles"),
            remove_element(kind=AUTOMOBILE, section=ATTRIBUTES, name="color"),
            rename_element(kind=PERSON, section=ATTRIBUTES, name="height", new_name="size"),
        ],
        [rename_element(kind=PERSON, section=ATTRIBUTES, name="size", new_name="height")],
    )

    assert lineage.renamed() == {
        kind_key(CAR): kind_key(AUTOMOBILE),
        attribute_key(CAR, "model"): attribute_key(AUTOMOBILE, "hw_model"),
        relationship_key(PERSON, "cars"): relationship_key(PERSON, "automobiles"),
    }


def test_a_rename_and_a_label_change_of_one_attribute_in_one_schema_change_both_reach_the_new_name() -> None:
    operations = [
        set_element_property(kind=CAR, section=ATTRIBUTES, name="model", property_name="label", value="Hardware"),
        rename_element(kind=CAR, section=ATTRIBUTES, name="model", new_name="hw_model"),
    ]
    schema_change = stored_schema_change(version=1, operations=operations)
    lineage = SchemaNameLineageBuilder().build(schema_changes=[schema_change])
    before = lineage.before(schema_change_id=schema_change.schema_change_id)

    current_keys = []
    for operation in operations:
        origin = before.origin(current=operation_key(operation))
        assert origin is not None
        current_keys.append(lineage.current(origin=origin))

    assert current_keys == [attribute_key(CAR, "hw_model"), attribute_key(CAR, "hw_model")]


def test_before_holds_the_names_that_the_operations_of_a_schema_change_use() -> None:
    first = stored_schema_change(
        version=1,
        operations=[
            rename_kind(kind=CAR, namespace="Test", name="Automobile"),
            rename_element(kind=CAR, section=ATTRIBUTES, name="model", new_name="hw_model"),
        ],
    )
    second = stored_schema_change(
        version=2,
        operations=[
            rename_element(kind=AUTOMOBILE, section=ATTRIBUTES, name="hw_model", new_name="hardware_model"),
            set_element_property(
                kind=AUTOMOBILE, section=ATTRIBUTES, name="hw_model", property_name="label", value="Hardware"
            ),
        ],
    )
    lineage = SchemaNameLineageBuilder().build(schema_changes=[first, second])

    before_first = lineage.before(schema_change_id=first.schema_change_id)
    before_second = lineage.before(schema_change_id=second.schema_change_id)

    assert before_first.renamed() == {}
    assert before_first.current(origin=attribute_key(CAR, "model")) == attribute_key(CAR, "model")
    assert before_first.origin(current=operation_key(first.operations[1])) == attribute_key(CAR, "model")
    assert before_second.current(origin=attribute_key(CAR, "model")) == attribute_key(AUTOMOBILE, "hw_model")
    assert [before_second.origin(current=operation_key(operation)) for operation in second.operations] == [
        attribute_key(CAR, "model"),
        attribute_key(CAR, "model"),
    ]
    assert lineage.current(origin=attribute_key(CAR, "model")) == attribute_key(AUTOMOBILE, "hardware_model")


def test_before_of_a_lineage_returned_by_before_holds_the_names_of_an_earlier_schema_change() -> None:
    schema_changes = [
        stored_schema_change(
            version=version,
            operations=[rename_element(kind=CAR, section=ATTRIBUTES, name=name, new_name=new_name)],
        )
        for version, (name, new_name) in enumerate([("a", "b"), ("b", "c"), ("c", "d")], start=1)
    ]
    lineage = SchemaNameLineageBuilder().build(schema_changes=schema_changes)

    before_third = lineage.before(schema_change_id=schema_changes[2].schema_change_id)
    before_second = before_third.before(schema_change_id=schema_changes[1].schema_change_id)

    assert before_third.current(origin=attribute_key(CAR, "a")) == attribute_key(CAR, "c")
    assert before_second.current(origin=attribute_key(CAR, "a")) == attribute_key(CAR, "b")


def test_before_refuses_a_schema_change_that_the_lineage_does_not_hold() -> None:
    lineage = build_lineage([rename_kind(kind=CAR, namespace="Test", name="Automobile")])

    with pytest.raises(ValueError, match=r"^The schema change 'schema-change-7' is not part of this name lineage$"):
        lineage.before(schema_change_id="schema-change-7")


def test_schema_changes_with_no_version_are_read_in_the_order_given() -> None:
    first = stored_schema_change(
        version=1, operations=[rename_element(kind=CAR, section=ATTRIBUTES, name="model", new_name="hw_model")]
    )
    second = stored_schema_change(
        version=2,
        operations=[rename_element(kind=CAR, section=ATTRIBUTES, name="hw_model", new_name="hardware_model")],
    )

    lineage = SchemaNameLineageBuilder().build(
        schema_changes=[replace(schema_change, version=None) for schema_change in (first, second)]
    )

    assert lineage.current(origin=attribute_key(CAR, "model")) == attribute_key(CAR, "hardware_model")
    assert lineage.before(schema_change_id=second.schema_change_id).current(
        origin=attribute_key(CAR, "model")
    ) == attribute_key(CAR, "hw_model")


def test_a_side_without_a_schema_change_keeps_every_name() -> None:
    lineage = SchemaNameLineageBuilder().build(schema_changes=[])

    assert lineage.current(origin=attribute_key(CAR, "model")) == attribute_key(CAR, "model")
    assert lineage.origin(current=kind_key(CAR)) == kind_key(CAR)
    assert lineage.renamed() == {}


@dataclass
class IncompleteKeyCase:
    name: str
    section: SchemaOperationSection | None
    element_name: str | None


INCOMPLETE_KEY_CASES: list[IncompleteKeyCase] = [
    IncompleteKeyCase(name="section_without_name", section=ATTRIBUTES, element_name=None),
    IncompleteKeyCase(name="name_without_section", section=None, element_name="model"),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INCOMPLETE_KEY_CASES])
def test_a_key_names_a_kind_or_an_element_with_its_section(test_case: IncompleteKeyCase) -> None:
    with pytest.raises(ValueError, match=r"^A schema element key needs both a section and a name, or neither$"):
        SchemaElementKey(kind=CAR, section=test_case.section, name=test_case.element_name)
