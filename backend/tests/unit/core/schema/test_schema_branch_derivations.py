from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import (
    BranchSupportType,
    HashableModelState,
    RelationshipCardinality,
    RelationshipKind,
    SchemaPathType,
)
from infrahub.core.schema import (
    AttributeSchema,
    DropdownChoice,
    GenericSchema,
    NodeSchema,
    RelationshipSchema,
    SchemaRoot,
)
from infrahub.core.schema.derivation import SchemaDerivation, SchemaValueRef, inherit_from_value
from infrahub.core.schema.schema_branch import SchemaBranch

if TYPE_CHECKING:
    from collections.abc import Callable

CAR_KIND = "TestingCar"
PERSON_KIND = "TestingPerson"
RESTRICTED_NAMESPACE = "Builtin"
RESTRICTED_CAR_KIND = f"{RESTRICTED_NAMESPACE}Car"


def _load(*, nodes: list[NodeSchema], generics: list[GenericSchema] | None = None) -> SchemaBranch:
    schema = SchemaBranch(cache={}, name="main")
    schema.load_schema(schema=SchemaRoot(generics=generics or [], nodes=nodes))
    return schema


def _attribute_value(element_name: str, property_name: str) -> SchemaValueRef:
    return SchemaValueRef(
        kind=CAR_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name=element_name, property_name=property_name
    )


def _relationship_value(element_name: str, property_name: str) -> SchemaValueRef:
    return SchemaValueRef(
        kind=CAR_KIND, path_type=SchemaPathType.RELATIONSHIP, element_name=element_name, property_name=property_name
    )


@dataclass(frozen=True)
class StepDerivationsTestCase:
    name: str
    nodes: Callable[[], list[NodeSchema]]
    expected: list[SchemaDerivation]


PROCESS_DEFAULT_VALUES_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="required_attribute_with_a_default_value_becomes_optional",
        nodes=lambda: [
            NodeSchema(
                name="Car",
                namespace="Testing",
                attributes=[
                    AttributeSchema(name="name", kind="Text"),
                    AttributeSchema(name="color", kind="Text", default_value="red"),
                ],
            )
        ],
        expected=[
            SchemaDerivation(
                derived=_attribute_value(element_name="color", property_name="optional"),
                sources=(_attribute_value(element_name="color", property_name="default_value"),),
            )
        ],
    ),
    StepDerivationsTestCase(
        name="optional_attribute_with_a_default_value_is_left_as_it_is",
        nodes=lambda: [
            NodeSchema(
                name="Car",
                namespace="Testing",
                attributes=[AttributeSchema(name="color", kind="Text", default_value="red", optional=True)],
            )
        ],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="required_attribute_without_a_default_value_is_left_as_it_is",
        nodes=lambda: [
            NodeSchema(name="Car", namespace="Testing", attributes=[AttributeSchema(name="color", kind="Text")])
        ],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_DEFAULT_VALUES_TEST_CASES])
def test_process_default_values_returns_the_optional_it_derives(test_case: StepDerivationsTestCase) -> None:
    schema = _load(nodes=test_case.nodes())

    assert schema.process_default_values() == test_case.expected


PROCESS_DEPRECATIONS_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="required_deprecated_attribute_and_relationship_become_optional",
        nodes=lambda: [
            NodeSchema(
                name="Car",
                namespace="Testing",
                attributes=[
                    AttributeSchema(name="name", kind="Text"),
                    AttributeSchema(name="color", kind="Text", deprecation="Use the paint code"),
                ],
                relationships=[
                    RelationshipSchema(
                        name="owner",
                        peer=PERSON_KIND,
                        cardinality=RelationshipCardinality.ONE,
                        optional=False,
                        deprecation="Use the registration",
                    )
                ],
            )
        ],
        expected=[
            SchemaDerivation(
                derived=_attribute_value(element_name="color", property_name="optional"),
                sources=(_attribute_value(element_name="color", property_name="deprecation"),),
            ),
            SchemaDerivation(
                derived=_relationship_value(element_name="owner", property_name="optional"),
                sources=(_relationship_value(element_name="owner", property_name="deprecation"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="optional_deprecated_attribute_is_left_as_it_is",
        nodes=lambda: [
            NodeSchema(
                name="Car",
                namespace="Testing",
                attributes=[
                    AttributeSchema(name="color", kind="Text", deprecation="Use the paint code", optional=True)
                ],
            )
        ],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="required_attribute_that_is_not_deprecated_is_left_as_it_is",
        nodes=lambda: [
            NodeSchema(name="Car", namespace="Testing", attributes=[AttributeSchema(name="color", kind="Text")])
        ],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_DEPRECATIONS_TEST_CASES])
def test_process_deprecations_returns_the_optional_it_derives(test_case: StepDerivationsTestCase) -> None:
    schema = _load(nodes=test_case.nodes())

    assert schema.process_deprecations() == test_case.expected


def _car_with_owner(
    *, optional: bool, cardinality: RelationshipCardinality, min_count: int, max_count: int
) -> NodeSchema:
    return NodeSchema(
        name="Car",
        namespace="Testing",
        attributes=[AttributeSchema(name="name", kind="Text")],
        relationships=[
            RelationshipSchema(
                name="owner",
                peer=PERSON_KIND,
                cardinality=cardinality,
                optional=optional,
                min_count=min_count,
                max_count=max_count,
            )
        ],
    )


PROCESS_CARDINALITY_COUNTS_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="required_relationship_of_cardinality_one_gets_both_counts",
        nodes=lambda: [
            _car_with_owner(optional=False, cardinality=RelationshipCardinality.ONE, min_count=0, max_count=0)
        ],
        expected=[
            SchemaDerivation(
                derived=_relationship_value(element_name="owner", property_name="min_count"),
                sources=(
                    _relationship_value(element_name="owner", property_name="cardinality"),
                    _relationship_value(element_name="owner", property_name="optional"),
                ),
            ),
            SchemaDerivation(
                derived=_relationship_value(element_name="owner", property_name="max_count"),
                sources=(
                    _relationship_value(element_name="owner", property_name="cardinality"),
                    _relationship_value(element_name="owner", property_name="optional"),
                ),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="optional_relationship_of_cardinality_one_gets_its_maximum",
        nodes=lambda: [
            _car_with_owner(optional=True, cardinality=RelationshipCardinality.ONE, min_count=0, max_count=0)
        ],
        expected=[
            SchemaDerivation(
                derived=_relationship_value(element_name="owner", property_name="max_count"),
                sources=(
                    _relationship_value(element_name="owner", property_name="cardinality"),
                    _relationship_value(element_name="owner", property_name="optional"),
                ),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="relationship_made_optional_loses_its_minimum",
        nodes=lambda: [
            _car_with_owner(optional=True, cardinality=RelationshipCardinality.ONE, min_count=1, max_count=1)
        ],
        expected=[
            SchemaDerivation(
                derived=_relationship_value(element_name="owner", property_name="min_count"),
                sources=(
                    _relationship_value(element_name="owner", property_name="cardinality"),
                    _relationship_value(element_name="owner", property_name="optional"),
                ),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="relationship_of_cardinality_one_with_matching_counts_is_left_as_it_is",
        nodes=lambda: [
            _car_with_owner(optional=False, cardinality=RelationshipCardinality.ONE, min_count=1, max_count=1)
        ],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="relationship_of_cardinality_many_is_left_as_it_is",
        nodes=lambda: [
            _car_with_owner(optional=False, cardinality=RelationshipCardinality.MANY, min_count=0, max_count=0)
        ],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_CARDINALITY_COUNTS_TEST_CASES])
def test_process_cardinality_counts_returns_the_counts_it_derives(test_case: StepDerivationsTestCase) -> None:
    schema = _load(nodes=test_case.nodes())

    assert schema.process_cardinality_counts() == test_case.expected


def _node_value(property_name: str, entry: str | None = None) -> SchemaValueRef:
    return SchemaValueRef(kind=CAR_KIND, path_type=SchemaPathType.NODE, property_name=property_name, entry=entry)


def _car(
    *,
    unique_attributes: tuple[str, ...] = (),
    human_friendly_id: list[str] | None = None,
    uniqueness_constraints: list[list[str]] | None = None,
) -> NodeSchema:
    return NodeSchema(
        name="Car",
        namespace="Testing",
        human_friendly_id=human_friendly_id,
        uniqueness_constraints=uniqueness_constraints,
        attributes=[
            AttributeSchema(name=attribute_name, kind="Text", unique=attribute_name in unique_attributes)
            for attribute_name in ("name", "color", "serial")
        ],
        relationships=[
            RelationshipSchema(name="owner", peer=PERSON_KIND, cardinality=RelationshipCardinality.ONE, optional=False)
        ],
    )


def _person() -> NodeSchema:
    return NodeSchema(
        name="Person", namespace="Testing", attributes=[AttributeSchema(name="name", kind="Text", unique=True)]
    )


def _complete_choice(name: str) -> DropdownChoice:
    return DropdownChoice(name=name, label=name.capitalize(), color="#ed6a5a", description="")


PROCESS_DROPDOWNS_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="choices_sorted_and_completed",
        nodes=lambda: [
            NodeSchema(
                name="Car",
                namespace="Testing",
                attributes=[
                    AttributeSchema(
                        name="status",
                        kind="Dropdown",
                        choices=[DropdownChoice(name="active"), DropdownChoice(name="planned")],
                    )
                ],
            )
        ],
        expected=[
            SchemaDerivation(
                derived=_attribute_value(element_name="status", property_name="choices"),
                sources=(_attribute_value(element_name="status", property_name="choices"),),
            )
        ],
    ),
    StepDerivationsTestCase(
        name="complete_choices_only_sorted",
        nodes=lambda: [
            NodeSchema(
                name="Car",
                namespace="Testing",
                attributes=[
                    AttributeSchema(
                        name="status",
                        kind="Dropdown",
                        choices=[_complete_choice(name="active"), _complete_choice(name="planned")],
                    )
                ],
            )
        ],
        expected=[
            SchemaDerivation(
                derived=_attribute_value(element_name="status", property_name="choices"),
                sources=(_attribute_value(element_name="status", property_name="choices"),),
            )
        ],
    ),
    StepDerivationsTestCase(
        name="sorted_complete_choices_are_left_as_they_are",
        nodes=lambda: [
            NodeSchema(
                name="Car",
                namespace="Testing",
                attributes=[
                    AttributeSchema(
                        name="status",
                        kind="Dropdown",
                        choices=[_complete_choice(name="planned"), _complete_choice(name="active")],
                    )
                ],
            )
        ],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_DROPDOWNS_TEST_CASES])
def test_process_dropdowns_returns_the_choices_it_changes(test_case: StepDerivationsTestCase) -> None:
    schema = _load(nodes=test_case.nodes())

    assert schema.process_dropdowns() == test_case.expected


PROCESS_HUMAN_FRIENDLY_ID_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="human_friendly_id_from_the_first_unique_attribute_then_its_constraint",
        nodes=lambda: [_car(unique_attributes=("serial", "color"))],
        expected=[
            SchemaDerivation(
                derived=_node_value(property_name="human_friendly_id"),
                sources=(_attribute_value(element_name="color", property_name="unique"),),
            ),
            SchemaDerivation(
                derived=_node_value(property_name="uniqueness_constraints", entry="color__value"),
                sources=(_node_value(property_name="human_friendly_id"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="human_friendly_id_from_a_constraint_of_one_attribute",
        nodes=lambda: [_car(uniqueness_constraints=[["color__value", "name__value"], ["serial__value"]])],
        expected=[
            SchemaDerivation(
                derived=_node_value(property_name="human_friendly_id"),
                sources=(_node_value(property_name="uniqueness_constraints", entry="serial__value"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="constraint_of_the_attributes_of_a_human_friendly_id_without_constraints",
        nodes=lambda: [_car(human_friendly_id=["name__value", "color__value"])],
        expected=[
            SchemaDerivation(
                derived=_node_value(property_name="uniqueness_constraints", entry="color__value,name__value"),
                sources=(_node_value(property_name="human_friendly_id"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="constraint_of_a_human_friendly_id_that_names_a_relationship_added_to_other_constraints",
        nodes=lambda: [
            _car(
                human_friendly_id=["owner__name__value", "name__value"],
                uniqueness_constraints=[["serial__value"]],
            ),
            _person(),
        ],
        expected=[
            SchemaDerivation(
                derived=_node_value(property_name="uniqueness_constraints", entry="name__value,owner"),
                sources=(_node_value(property_name="human_friendly_id"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="human_friendly_id_with_its_constraint_in_another_order_is_left_as_it_is",
        nodes=lambda: [
            _car(
                human_friendly_id=["name__value", "color__value"],
                uniqueness_constraints=[["color__value", "name__value"]],
            )
        ],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="kind_without_unique_attribute_or_constraint_is_left_as_it_is",
        nodes=lambda: [_car()],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_HUMAN_FRIENDLY_ID_TEST_CASES])
def test_process_human_friendly_id_returns_the_human_friendly_id_and_the_constraint_it_derives(
    test_case: StepDerivationsTestCase,
) -> None:
    schema = _load(nodes=test_case.nodes())

    assert schema.process_human_friendly_id(kinds=[CAR_KIND]) == test_case.expected


PROCESS_HUMAN_FRIENDLY_ID_WITHOUT_RAISING_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="constraint_path_that_cannot_be_parsed_gives_no_human_friendly_id",
        nodes=lambda: [_car(uniqueness_constraints=[["missing__value"]])],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="human_friendly_id_path_that_cannot_be_parsed_gives_no_constraint",
        nodes=lambda: [_car(human_friendly_id=["missing__value"])],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="constraint_path_that_cannot_be_parsed_is_skipped_for_the_next_constraint",
        nodes=lambda: [_car(uniqueness_constraints=[["missing__value"], ["serial__value"]])],
        expected=[
            SchemaDerivation(
                derived=_node_value(property_name="human_friendly_id"),
                sources=(_node_value(property_name="uniqueness_constraints", entry="serial__value"),),
            ),
        ],
    ),
]


@pytest.mark.parametrize(
    "test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_HUMAN_FRIENDLY_ID_WITHOUT_RAISING_TEST_CASES]
)
def test_process_human_friendly_id_without_raising_returns_no_record_for_a_path_it_cannot_parse(
    test_case: StepDerivationsTestCase,
) -> None:
    schema = _load(nodes=test_case.nodes())

    assert schema.process_human_friendly_id(kinds=[CAR_KIND], raise_parsing_errors=False) == test_case.expected


def _car_with_inherited_name(*, unique: bool) -> NodeSchema:
    return NodeSchema(
        name="Car",
        namespace="Testing",
        uniqueness_constraints=[["name__value"]],
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=unique, inherited=True),
            AttributeSchema(name="color", kind="Text"),
        ],
    )


SYNC_UNIQUENESS_CONSTRAINTS_AND_UNIQUE_ATTRIBUTES_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="attribute_that_a_constraint_names_becomes_unique",
        nodes=lambda: [_car(uniqueness_constraints=[["serial__value"], ["name__value"]])],
        expected=[
            SchemaDerivation(
                derived=_attribute_value(element_name="name", property_name="unique"),
                sources=(_node_value(property_name="uniqueness_constraints", entry="name__value"),),
            ),
            SchemaDerivation(
                derived=_attribute_value(element_name="serial", property_name="unique"),
                sources=(_node_value(property_name="uniqueness_constraints", entry="serial__value"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="unique_attribute_gets_a_constraint",
        nodes=lambda: [_car(unique_attributes=("serial", "color"))],
        expected=[
            SchemaDerivation(
                derived=_node_value(property_name="uniqueness_constraints", entry="color__value"),
                sources=(_attribute_value(element_name="color", property_name="unique"),),
            ),
            SchemaDerivation(
                derived=_node_value(property_name="uniqueness_constraints", entry="serial__value"),
                sources=(_attribute_value(element_name="serial", property_name="unique"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="inherited_attribute_that_a_constraint_names_becomes_unique",
        nodes=lambda: [_car_with_inherited_name(unique=False)],
        expected=[
            SchemaDerivation(
                derived=_attribute_value(element_name="name", property_name="unique"),
                sources=(_node_value(property_name="uniqueness_constraints", entry="name__value"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="unique_inherited_attribute_that_a_constraint_names_is_left_as_it_is",
        nodes=lambda: [_car_with_inherited_name(unique=True)],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="unique_attribute_with_its_constraint_is_left_as_it_is",
        nodes=lambda: [_car(unique_attributes=("serial",), uniqueness_constraints=[["serial__value"]])],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="constraint_of_two_attributes_is_left_as_it_is",
        nodes=lambda: [_car(uniqueness_constraints=[["color__value", "name__value"]])],
        expected=[],
    ),
]


@pytest.mark.parametrize(
    "test_case", [pytest.param(tc, id=tc.name) for tc in SYNC_UNIQUENESS_CONSTRAINTS_AND_UNIQUE_ATTRIBUTES_TEST_CASES]
)
def test_sync_uniqueness_constraints_and_unique_attributes_returns_the_values_it_derives(
    test_case: StepDerivationsTestCase,
) -> None:
    schema = _load(nodes=test_case.nodes())

    assert schema.sync_uniqueness_constraints_and_unique_attributes(kinds=[CAR_KIND]) == test_case.expected


LOCATION_KIND = "TestingLocation"
SITE_KIND = "TestingSite"


def _site_value(property_name: str, entry: str | None = None) -> SchemaValueRef:
    return SchemaValueRef(kind=SITE_KIND, path_type=SchemaPathType.NODE, property_name=property_name, entry=entry)


def _location(*, hierarchical: bool, attributes: list[AttributeSchema] | None = None) -> GenericSchema:
    return GenericSchema(name="Location", namespace="Testing", hierarchical=hierarchical, attributes=attributes or [])


def _site(*, inherit_from: list[str], hierarchy: str | None = None) -> NodeSchema:
    return NodeSchema(
        name="Site",
        namespace="Testing",
        inherit_from=inherit_from,
        hierarchy=hierarchy,
        attributes=[AttributeSchema(name="name", kind="Text")],
    )


@dataclass(frozen=True)
class StepWithGenericsDerivationsTestCase:
    name: str
    generics: Callable[[], list[GenericSchema]]
    nodes: Callable[[], list[NodeSchema]]
    expected: list[SchemaDerivation]


PROCESS_INHERITANCE_TEST_CASES: list[StepWithGenericsDerivationsTestCase] = [
    StepWithGenericsDerivationsTestCase(
        name="node_takes_the_hierarchy_of_its_hierarchical_generic",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [_site(inherit_from=[LOCATION_KIND])],
        expected=[
            SchemaDerivation(
                derived=_site_value(property_name="hierarchy"),
                sources=(
                    SchemaValueRef(kind=LOCATION_KIND, path_type=SchemaPathType.NODE, property_name="hierarchical"),
                    _site_value(property_name="inherit_from", entry=LOCATION_KIND),
                ),
            )
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="node_with_a_hierarchy_keeps_it",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [_site(inherit_from=[LOCATION_KIND], hierarchy=LOCATION_KIND)],
        expected=[],
    ),
    StepWithGenericsDerivationsTestCase(
        name="attribute_of_the_generic_added_to_the_node",
        generics=lambda: [_location(hierarchical=False, attributes=[AttributeSchema(name="shortname", kind="Text")])],
        nodes=lambda: [_site(inherit_from=[LOCATION_KIND])],
        expected=[
            SchemaDerivation(
                derived=SchemaValueRef(kind=SITE_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="shortname"),
                sources=(
                    SchemaValueRef(kind=LOCATION_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="shortname"),
                    _site_value(property_name="inherit_from", entry=LOCATION_KIND),
                ),
            )
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="node_that_inherits_from_no_generic_is_left_as_it_is",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [_site(inherit_from=[])],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_INHERITANCE_TEST_CASES])
def test_process_inheritance_returns_the_values_it_changes_on_the_nodes(
    test_case: StepWithGenericsDerivationsTestCase,
) -> None:
    schema = _load(generics=test_case.generics(), nodes=test_case.nodes())

    assert schema.process_inheritance() == test_case.expected


def _hierarchical_site(
    *, inherit_from: list[str], parent: str | None = None, children: str | None = None
) -> NodeSchema:
    return NodeSchema(
        name="Site",
        namespace="Testing",
        inherit_from=inherit_from,
        hierarchy=LOCATION_KIND,
        parent=parent,
        children=children,
        attributes=[AttributeSchema(name="name", kind="Text")],
    )


PROCESS_HIERARCHY_TEST_CASES: list[StepWithGenericsDerivationsTestCase] = [
    StepWithGenericsDerivationsTestCase(
        name="hierarchy_gives_its_generic_to_inherit_from_and_becomes_parent_and_children",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [_hierarchical_site(inherit_from=[])],
        expected=[
            SchemaDerivation(
                derived=_site_value(property_name="inherit_from", entry=LOCATION_KIND),
                sources=(_site_value(property_name="hierarchy"),),
            ),
            SchemaDerivation(
                derived=_site_value(property_name="parent"), sources=(_site_value(property_name="hierarchy"),)
            ),
            SchemaDerivation(
                derived=_site_value(property_name="children"), sources=(_site_value(property_name="hierarchy"),)
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="parent_and_children_that_the_node_states_are_kept",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [_hierarchical_site(inherit_from=[LOCATION_KIND], parent="", children=SITE_KIND)],
        expected=[],
    ),
    StepWithGenericsDerivationsTestCase(
        name="node_without_a_hierarchy_is_left_as_it_is",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [_site(inherit_from=[LOCATION_KIND])],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_HIERARCHY_TEST_CASES])
def test_process_hierarchy_returns_the_values_it_derives_from_the_hierarchy(
    test_case: StepWithGenericsDerivationsTestCase,
) -> None:
    schema = _load(generics=test_case.generics(), nodes=test_case.nodes())

    assert schema.process_hierarchy() == test_case.expected


def _car_template_relationship(*, peer: str, order_weight: int = 1) -> RelationshipSchema:
    return RelationshipSchema(
        name="object_template",
        identifier="node__objecttemplate",
        peer=peer,
        kind=RelationshipKind.TEMPLATE,
        cardinality=RelationshipCardinality.ONE,
        branch=BranchSupportType.AWARE,
        order_weight=order_weight,
        max_count=1,
        min_count=0,
    )


def _car_with_template(
    *,
    generate_template: bool,
    template_relationship: RelationshipSchema | None = None,
    state: HashableModelState = HashableModelState.PRESENT,
    namespace: str = "Testing",
) -> NodeSchema:
    return NodeSchema(
        name="Car",
        namespace=namespace,
        generate_template=generate_template,
        state=state,
        attributes=[AttributeSchema(name="name", kind="Text")],
        relationships=[template_relationship] if template_relationship else [],
    )


OBJECT_TEMPLATE_RELATIONSHIP = SchemaValueRef(
    kind=CAR_KIND, path_type=SchemaPathType.RELATIONSHIP, element_name="object_template"
)


MANAGE_OBJECT_TEMPLATE_RELATIONSHIPS_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="node_that_generates_a_template_gets_the_relationship",
        nodes=lambda: [_car_with_template(generate_template=True)],
        expected=[
            SchemaDerivation(
                derived=OBJECT_TEMPLATE_RELATIONSHIP, sources=(_node_value(property_name="generate_template"),)
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="relationship_of_a_renamed_node_gets_the_new_template_as_peer",
        nodes=lambda: [
            _car_with_template(
                generate_template=True, template_relationship=_car_template_relationship(peer="TemplateTestingAuto")
            )
        ],
        expected=[
            SchemaDerivation(
                derived=_relationship_value(element_name="object_template", property_name="peer"),
                sources=(_node_value(property_name="name"), _node_value(property_name="namespace")),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="setting_reset_to_its_constant_gives_no_record",
        nodes=lambda: [
            _car_with_template(
                generate_template=True,
                template_relationship=_car_template_relationship(peer="TemplateTestingCar", order_weight=5),
            )
        ],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="relationship_that_matches_the_node_is_left_as_it_is",
        nodes=lambda: [
            _car_with_template(
                generate_template=True, template_relationship=_car_template_relationship(peer="TemplateTestingCar")
            )
        ],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="node_that_generates_no_template_is_left_as_it_is",
        nodes=lambda: [_car_with_template(generate_template=False)],
        expected=[],
    ),
]


@pytest.mark.parametrize(
    "test_case", [pytest.param(tc, id=tc.name) for tc in MANAGE_OBJECT_TEMPLATE_RELATIONSHIPS_TEST_CASES]
)
def test_manage_object_template_relationships_returns_the_relationship_and_the_peer_it_derives(
    test_case: StepDerivationsTestCase,
) -> None:
    schema = _load(nodes=test_case.nodes())

    assert schema.manage_object_template_relationships() == test_case.expected


MANAGE_OBJECT_TEMPLATE_SCHEMAS_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="relationship_of_a_node_that_stops_generating_a_template_is_removed",
        nodes=lambda: [
            _car_with_template(
                generate_template=False, template_relationship=_car_template_relationship(peer="TemplateTestingCar")
            )
        ],
        expected=[
            SchemaDerivation(
                derived=OBJECT_TEMPLATE_RELATIONSHIP, sources=(_node_value(property_name="generate_template"),)
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="relationship_of_a_removed_node_is_removed",
        nodes=lambda: [
            _car_with_template(
                generate_template=True,
                template_relationship=_car_template_relationship(peer="TemplateTestingCar"),
                state=HashableModelState.ABSENT,
            )
        ],
        expected=[
            SchemaDerivation(
                derived=OBJECT_TEMPLATE_RELATIONSHIP,
                sources=(SchemaValueRef(kind=CAR_KIND, path_type=SchemaPathType.NODE),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="relationship_of_a_node_in_a_restricted_namespace_is_removed",
        nodes=lambda: [
            _car_with_template(
                generate_template=True,
                template_relationship=_car_template_relationship(peer=f"Template{RESTRICTED_CAR_KIND}"),
                namespace=RESTRICTED_NAMESPACE,
            )
        ],
        expected=[
            SchemaDerivation(
                derived=SchemaValueRef(
                    kind=RESTRICTED_CAR_KIND, path_type=SchemaPathType.RELATIONSHIP, element_name="object_template"
                ),
                sources=(
                    SchemaValueRef(kind=RESTRICTED_CAR_KIND, path_type=SchemaPathType.NODE, property_name="namespace"),
                ),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="relationship_removed_for_two_reasons_takes_both_as_sources",
        nodes=lambda: [
            _car_with_template(
                generate_template=False,
                template_relationship=_car_template_relationship(peer="TemplateTestingCar"),
                state=HashableModelState.ABSENT,
            )
        ],
        expected=[
            SchemaDerivation(
                derived=OBJECT_TEMPLATE_RELATIONSHIP,
                sources=(
                    _node_value(property_name="generate_template"),
                    SchemaValueRef(kind=CAR_KIND, path_type=SchemaPathType.NODE),
                ),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="node_without_the_relationship_is_left_as_it_is",
        nodes=lambda: [_car_with_template(generate_template=False)],
        expected=[],
    ),
]


@pytest.mark.parametrize(
    "test_case", [pytest.param(tc, id=tc.name) for tc in MANAGE_OBJECT_TEMPLATE_SCHEMAS_TEST_CASES]
)
def test_manage_object_template_schemas_returns_the_relationship_it_removes(
    test_case: StepDerivationsTestCase,
) -> None:
    schema = _load(nodes=test_case.nodes())

    assert schema.manage_object_template_schemas() == test_case.expected


def _hierarchy_relationship(
    *, name: str, peer: str, optional: bool = True, min_count: int = 0, inherited: bool = False
) -> RelationshipSchema:
    cardinality = RelationshipCardinality.ONE if name == "parent" else RelationshipCardinality.MANY
    return RelationshipSchema(
        name=name,
        peer=peer,
        kind=RelationshipKind.HIERARCHY,
        cardinality=cardinality,
        optional=optional,
        min_count=min_count,
        inherited=inherited,
    )


def _location_relationship(element_name: str, property_name: str | None = None) -> SchemaValueRef:
    return SchemaValueRef(
        kind=LOCATION_KIND,
        path_type=SchemaPathType.RELATIONSHIP,
        element_name=element_name,
        property_name=property_name,
    )


def _site_relationship(element_name: str, property_name: str | None = None) -> SchemaValueRef:
    return SchemaValueRef(
        kind=SITE_KIND, path_type=SchemaPathType.RELATIONSHIP, element_name=element_name, property_name=property_name
    )


LOCATION_HIERARCHICAL = SchemaValueRef(kind=LOCATION_KIND, path_type=SchemaPathType.NODE, property_name="hierarchical")


def _location_with_hierarchy_relationships() -> GenericSchema:
    location = _location(hierarchical=True)
    location.relationships = [
        _hierarchy_relationship(name="parent", peer=LOCATION_KIND),
        _hierarchy_relationship(name="children", peer=LOCATION_KIND),
    ]
    return location


ADD_HIERARCHY_GENERIC_TEST_CASES: list[StepWithGenericsDerivationsTestCase] = [
    StepWithGenericsDerivationsTestCase(
        name="hierarchical_generic_gets_parent_and_children",
        generics=lambda: [_location(hierarchical=True)],
        nodes=list,
        expected=[
            SchemaDerivation(derived=_location_relationship(element_name="parent"), sources=(LOCATION_HIERARCHICAL,)),
            SchemaDerivation(derived=_location_relationship(element_name="children"), sources=(LOCATION_HIERARCHICAL,)),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="hierarchical_generic_with_parent_and_children_is_left_as_it_is",
        generics=lambda: [_location_with_hierarchy_relationships()],
        nodes=list,
        expected=[],
    ),
    StepWithGenericsDerivationsTestCase(
        name="generic_that_is_not_hierarchical_is_left_as_it_is",
        generics=lambda: [_location(hierarchical=False)],
        nodes=list,
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in ADD_HIERARCHY_GENERIC_TEST_CASES])
def test_add_hierarchy_generic_returns_the_relationships_it_adds(
    test_case: StepWithGenericsDerivationsTestCase,
) -> None:
    schema = _load(generics=test_case.generics(), nodes=test_case.nodes())

    assert schema.add_hierarchy_generic() == test_case.expected


def _site_in_hierarchy(*, parent: str, children: str, relationships: list[RelationshipSchema]) -> NodeSchema:
    site = _hierarchical_site(inherit_from=[LOCATION_KIND], parent=parent, children=children)
    site.relationships = relationships
    return site


PARENT_SOURCES = (_site_value(property_name="parent"), _site_value(property_name="hierarchy"))
INHERITED_PARENT_OPTIONAL_SOURCES = (*PARENT_SOURCES, inherit_from_value(kind=SITE_KIND, generic_kind=LOCATION_KIND))
OTHER_KIND_PARENT_OPTIONAL_SOURCES = (*PARENT_SOURCES, _site_value(property_name="inherit_from"))


ADD_HIERARCHY_NODE_TEST_CASES: list[StepWithGenericsDerivationsTestCase] = [
    StepWithGenericsDerivationsTestCase(
        name="node_in_a_hierarchy_gets_parent_and_children",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [_site_in_hierarchy(parent=LOCATION_KIND, children=SITE_KIND, relationships=[])],
        expected=[
            SchemaDerivation(
                derived=_site_relationship(element_name="parent"),
                sources=INHERITED_PARENT_OPTIONAL_SOURCES,
            ),
            SchemaDerivation(
                derived=_site_relationship(element_name="children"),
                sources=(_site_value(property_name="children"), _site_value(property_name="hierarchy")),
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="parent_and_children_of_the_node_become_the_peers_of_its_relationships",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [
            _site_in_hierarchy(
                parent=SITE_KIND,
                children=SITE_KIND,
                relationships=[
                    _hierarchy_relationship(name="parent", peer=LOCATION_KIND),
                    _hierarchy_relationship(name="children", peer=LOCATION_KIND),
                ],
            )
        ],
        expected=[
            SchemaDerivation(
                derived=_site_relationship(element_name="parent", property_name="peer"),
                sources=(_site_value(property_name="parent"), _site_value(property_name="hierarchy")),
            ),
            SchemaDerivation(
                derived=_site_relationship(element_name="children", property_name="peer"),
                sources=(_site_value(property_name="children"), _site_value(property_name="hierarchy")),
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="empty_children_of_the_node_give_the_hierarchy_as_peer",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [
            _site_in_hierarchy(
                parent=LOCATION_KIND,
                children="",
                relationships=[
                    _hierarchy_relationship(name="parent", peer=LOCATION_KIND),
                    _hierarchy_relationship(name="children", peer=SITE_KIND),
                ],
            )
        ],
        expected=[
            SchemaDerivation(
                derived=_site_relationship(element_name="children", property_name="peer"),
                sources=(_site_value(property_name="children"), _site_value(property_name="hierarchy")),
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="relationships_that_match_the_node_are_left_as_they_are",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [
            _site_in_hierarchy(
                parent=LOCATION_KIND,
                children=SITE_KIND,
                relationships=[
                    _hierarchy_relationship(name="parent", peer=LOCATION_KIND),
                    _hierarchy_relationship(name="children", peer=SITE_KIND),
                ],
            )
        ],
        expected=[],
    ),
    StepWithGenericsDerivationsTestCase(
        name="node_without_parent_or_children_is_left_as_it_is",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [_site(inherit_from=[LOCATION_KIND])],
        expected=[],
    ),
    StepWithGenericsDerivationsTestCase(
        name="inherited_parent_of_another_kind_becomes_mandatory",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [
            _site_in_hierarchy(
                parent=PLACE_KIND,
                children=LOCATION_KIND,
                relationships=[
                    _hierarchy_relationship(name="parent", peer=PLACE_KIND, inherited=True),
                    _hierarchy_relationship(name="children", peer=LOCATION_KIND),
                ],
            )
        ],
        expected=[
            SchemaDerivation(
                derived=_site_relationship(element_name="parent", property_name="optional"),
                sources=OTHER_KIND_PARENT_OPTIONAL_SOURCES,
            ),
            SchemaDerivation(
                derived=_site_relationship(element_name="parent", property_name="min_count"),
                sources=OTHER_KIND_PARENT_OPTIONAL_SOURCES,
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="inherited_parent_of_the_hierarchy_becomes_optional",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [
            _site_in_hierarchy(
                parent=LOCATION_KIND,
                children=SITE_KIND,
                relationships=[
                    _hierarchy_relationship(
                        name="parent", peer=LOCATION_KIND, optional=False, min_count=1, inherited=True
                    ),
                    _hierarchy_relationship(name="children", peer=SITE_KIND),
                ],
            )
        ],
        expected=[
            SchemaDerivation(
                derived=_site_relationship(element_name="parent", property_name="optional"),
                sources=INHERITED_PARENT_OPTIONAL_SOURCES,
            ),
            SchemaDerivation(
                derived=_site_relationship(element_name="parent", property_name="min_count"),
                sources=INHERITED_PARENT_OPTIONAL_SOURCES,
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="retargeted_parent_takes_optional_from_the_hierarchy",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [
            _site_in_hierarchy(
                parent=PLACE_KIND,
                children=LOCATION_KIND,
                relationships=[
                    _hierarchy_relationship(name="parent", peer=LOCATION_KIND),
                    _hierarchy_relationship(name="children", peer=LOCATION_KIND),
                ],
            )
        ],
        expected=[
            SchemaDerivation(
                derived=_site_relationship(element_name="parent", property_name="peer"),
                sources=PARENT_SOURCES,
            ),
            SchemaDerivation(
                derived=_site_relationship(element_name="parent", property_name="optional"),
                sources=OTHER_KIND_PARENT_OPTIONAL_SOURCES,
            ),
            SchemaDerivation(
                derived=_site_relationship(element_name="parent", property_name="min_count"),
                sources=OTHER_KIND_PARENT_OPTIONAL_SOURCES,
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="parent_that_the_schema_owner_wrote_keeps_its_optional",
        generics=lambda: [_location(hierarchical=True)],
        nodes=lambda: [
            _site_in_hierarchy(
                parent=PLACE_KIND,
                children=LOCATION_KIND,
                relationships=[
                    _hierarchy_relationship(name="parent", peer=PLACE_KIND),
                    _hierarchy_relationship(name="children", peer=LOCATION_KIND),
                ],
            )
        ],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in ADD_HIERARCHY_NODE_TEST_CASES])
def test_add_hierarchy_node_returns_the_relationships_and_the_peers_it_derives(
    test_case: StepWithGenericsDerivationsTestCase,
) -> None:
    schema = _load(generics=test_case.generics(), nodes=test_case.nodes())

    assert schema.add_hierarchy_node() == test_case.expected


SITE_INHERIT_FROM = _site_value(property_name="inherit_from")


def _location_without(*, attributes: tuple[str, ...] = (), relationship: str | None = None) -> GenericSchema:
    location = _location(
        hierarchical=False,
        attributes=[
            AttributeSchema(
                name=attribute_name,
                kind="Text",
                state=HashableModelState.ABSENT if attribute_name in attributes else HashableModelState.PRESENT,
            )
            for attribute_name in ("name", "shortname")
        ],
    )
    location.relationships = [
        RelationshipSchema(
            name="owner",
            peer=PERSON_KIND,
            cardinality=RelationshipCardinality.ONE,
            state=HashableModelState.ABSENT if relationship == "owner" else HashableModelState.PRESENT,
        )
    ]
    return location


def _site_with_inherited_elements(
    *,
    inherit_from: list[str],
    uniqueness_constraints: list[list[str]] | None = None,
    order_by: list[str] | None = None,
) -> NodeSchema:
    return NodeSchema(
        name="Site",
        namespace="Testing",
        inherit_from=inherit_from,
        uniqueness_constraints=uniqueness_constraints,
        order_by=order_by,
        attributes=[
            AttributeSchema(name="name", kind="Text", inherited=True),
            AttributeSchema(name="shortname", kind="Text", inherited=True),
        ],
        relationships=[
            RelationshipSchema(name="owner", peer=PERSON_KIND, cardinality=RelationshipCardinality.ONE, inherited=True)
        ],
    )


def _site_with_every_path_property_on_name() -> NodeSchema:
    site = _site_with_inherited_elements(
        inherit_from=[LOCATION_KIND],
        uniqueness_constraints=[["name__value"], ["shortname__value", "name__value"]],
        order_by=["name__value", "shortname__value"],
    )
    site.human_friendly_id = ["name__value"]
    site.display_labels = ["name__value"]
    site.default_filter = "name__value"
    return site


PLACE_KIND = "TestingPlace"


def _location_after_a_load_removed_name() -> GenericSchema:
    location = _location_without()
    location.attributes = [attribute for attribute in location.attributes if attribute.name != "name"]
    return location


def _place() -> GenericSchema:
    return GenericSchema(name="Place", namespace="Testing")


def _site_with_a_constraint_on_name_and_shortname(*, inherit_from: list[str]) -> NodeSchema:
    return _site_with_inherited_elements(
        inherit_from=inherit_from, uniqueness_constraints=[["name__value", "shortname__value"]]
    )


def _site_with_path_properties_on_name_and_on_owner() -> NodeSchema:
    site = _site_with_inherited_elements(
        inherit_from=[LOCATION_KIND],
        uniqueness_constraints=[["name__value", "shortname__value"], ["owner__name__value"]],
        order_by=["owner__name__value"],
    )
    site.human_friendly_id = ["name__value"]
    return site


NAME_REMOVED_ON_LOCATION = (
    SchemaValueRef(kind=LOCATION_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="name"),
    SITE_INHERIT_FROM,
)
OWNER_REMOVED_ON_LOCATION = (
    SchemaValueRef(kind=LOCATION_KIND, path_type=SchemaPathType.RELATIONSHIP, element_name="owner"),
    SITE_INHERIT_FROM,
)
NAME_REMOVED_ON_EVERY_GENERIC = (
    SchemaValueRef(kind=LOCATION_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="name"),
    SchemaValueRef(kind=PLACE_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="name"),
    SITE_INHERIT_FROM,
)


CLEANUP_INHERITED_ELEMENTS_TEST_CASES: list[StepWithGenericsDerivationsTestCase] = [
    StepWithGenericsDerivationsTestCase(
        name="path_properties_lose_an_attribute_removed_from_the_generic",
        generics=lambda: [_location_without(attributes=("name",))],
        nodes=lambda: [_site_with_every_path_property_on_name()],
        expected=[
            SchemaDerivation(
                derived=_site_value(property_name="uniqueness_constraints", entry="name__value"),
                sources=NAME_REMOVED_ON_LOCATION,
            ),
            SchemaDerivation(
                derived=_site_value(property_name="uniqueness_constraints", entry="name__value,shortname__value"),
                sources=NAME_REMOVED_ON_LOCATION,
            ),
            SchemaDerivation(
                derived=_site_value(property_name="uniqueness_constraints", entry="shortname__value"),
                sources=NAME_REMOVED_ON_LOCATION,
            ),
            SchemaDerivation(derived=_site_value(property_name="human_friendly_id"), sources=NAME_REMOVED_ON_LOCATION),
            SchemaDerivation(derived=_site_value(property_name="display_labels"), sources=NAME_REMOVED_ON_LOCATION),
            SchemaDerivation(derived=_site_value(property_name="order_by"), sources=NAME_REMOVED_ON_LOCATION),
            SchemaDerivation(derived=_site_value(property_name="default_filter"), sources=NAME_REMOVED_ON_LOCATION),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="constraint_that_names_two_removed_attributes_takes_them_in_the_order_of_their_names",
        generics=lambda: [_location_without(attributes=("name", "shortname"))],
        nodes=lambda: [
            _site_with_inherited_elements(
                inherit_from=[LOCATION_KIND], uniqueness_constraints=[["shortname__value", "name__value"]]
            )
        ],
        expected=[
            SchemaDerivation(
                derived=_site_value(property_name="uniqueness_constraints", entry="name__value,shortname__value"),
                sources=(
                    SchemaValueRef(kind=LOCATION_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="name"),
                    SchemaValueRef(kind=LOCATION_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="shortname"),
                    SITE_INHERIT_FROM,
                ),
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="path_properties_lose_a_relationship_removed_from_the_generic",
        generics=lambda: [_location_without(relationship="owner")],
        nodes=lambda: [_site_with_inherited_elements(inherit_from=[LOCATION_KIND], order_by=["owner__name__value"])],
        expected=[
            SchemaDerivation(
                derived=_site_value(property_name="order_by"),
                sources=(
                    SchemaValueRef(kind=LOCATION_KIND, path_type=SchemaPathType.RELATIONSHIP, element_name="owner"),
                    SITE_INHERIT_FROM,
                ),
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="path_properties_lose_an_attribute_that_the_load_deleted_from_the_generic",
        generics=lambda: [_location_after_a_load_removed_name(), _place()],
        nodes=lambda: [_site_with_a_constraint_on_name_and_shortname(inherit_from=[LOCATION_KIND, PLACE_KIND])],
        expected=[
            SchemaDerivation(
                derived=_site_value(property_name="uniqueness_constraints", entry="name__value,shortname__value"),
                sources=NAME_REMOVED_ON_EVERY_GENERIC,
            ),
            SchemaDerivation(
                derived=_site_value(property_name="uniqueness_constraints", entry="shortname__value"),
                sources=NAME_REMOVED_ON_EVERY_GENERIC,
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="each_path_property_and_constraint_takes_the_removed_elements_that_it_named",
        generics=lambda: [_location_without(attributes=("name",), relationship="owner")],
        nodes=lambda: [_site_with_path_properties_on_name_and_on_owner()],
        expected=[
            SchemaDerivation(
                derived=_site_value(property_name="uniqueness_constraints", entry="name__value,shortname__value"),
                sources=NAME_REMOVED_ON_LOCATION,
            ),
            SchemaDerivation(
                derived=_site_value(property_name="uniqueness_constraints", entry="owner__name__value"),
                sources=OWNER_REMOVED_ON_LOCATION,
            ),
            SchemaDerivation(
                derived=_site_value(property_name="uniqueness_constraints", entry="shortname__value"),
                sources=NAME_REMOVED_ON_LOCATION,
            ),
            SchemaDerivation(derived=_site_value(property_name="human_friendly_id"), sources=NAME_REMOVED_ON_LOCATION),
            SchemaDerivation(derived=_site_value(property_name="order_by"), sources=OWNER_REMOVED_ON_LOCATION),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="path_properties_lose_the_elements_of_a_generic_taken_out_of_inherit_from",
        generics=lambda: [_location_without()],
        nodes=lambda: [_site_with_inherited_elements(inherit_from=[], uniqueness_constraints=[["name__value"]])],
        expected=[
            SchemaDerivation(
                derived=_site_value(property_name="uniqueness_constraints", entry="name__value"),
                sources=(SITE_INHERIT_FROM,),
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="path_properties_that_name_no_removed_element_are_left_as_they_are",
        generics=lambda: [_location_without(attributes=("name",))],
        nodes=lambda: [
            _site_with_inherited_elements(
                inherit_from=[LOCATION_KIND],
                uniqueness_constraints=[["shortname__value"]],
                order_by=["shortname__value"],
            )
        ],
        expected=[],
    ),
    StepWithGenericsDerivationsTestCase(
        name="node_whose_generic_holds_every_inherited_element_is_left_as_it_is",
        generics=lambda: [_location_without()],
        nodes=lambda: [
            _site_with_inherited_elements(inherit_from=[LOCATION_KIND], uniqueness_constraints=[["name__value"]])
        ],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in CLEANUP_INHERITED_ELEMENTS_TEST_CASES])
def test_cleanup_inherited_elements_returns_the_path_properties_it_changes(
    test_case: StepWithGenericsDerivationsTestCase,
) -> None:
    schema = _load(generics=test_case.generics(), nodes=test_case.nodes())

    assert schema.cleanup_inherited_elements() == test_case.expected
