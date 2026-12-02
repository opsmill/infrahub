from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.constants import (
    BranchSupportType,
    HashableModelState,
    RelationshipCardinality,
    RelationshipKind,
    SchemaPathType,
)
from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema.derivation import (
    SchemaDerivation,
    SchemaValueRef,
    inherit_from_entry,
    uniqueness_constraint_entry,
)
from infrahub.core.schema.schema_branch import SchemaBranch

CAR_KIND = "TestingCar"
PERSON_KIND = "TestingPerson"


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


@dataclass
class StepDerivationsTestCase:
    name: str
    nodes: list[NodeSchema]
    expected: list[SchemaDerivation]


PROCESS_DEFAULT_VALUES_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="required_attribute_with_a_default_value_becomes_optional",
        nodes=[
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
                derived=_attribute_value("color", "optional"), sources=(_attribute_value("color", "default_value"),)
            )
        ],
    ),
    StepDerivationsTestCase(
        name="optional_attribute_with_a_default_value_is_left_as_it_is",
        nodes=[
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
        nodes=[NodeSchema(name="Car", namespace="Testing", attributes=[AttributeSchema(name="color", kind="Text")])],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_DEFAULT_VALUES_TEST_CASES])
def test_process_default_values_returns_the_optional_it_derives(test_case: StepDerivationsTestCase) -> None:
    schema = _load(nodes=test_case.nodes)

    assert schema.process_default_values() == test_case.expected


PROCESS_DEPRECATIONS_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="required_deprecated_attribute_and_relationship_become_optional",
        nodes=[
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
                derived=_attribute_value("color", "optional"), sources=(_attribute_value("color", "deprecation"),)
            ),
            SchemaDerivation(
                derived=_relationship_value("owner", "optional"),
                sources=(_relationship_value("owner", "deprecation"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="optional_deprecated_attribute_is_left_as_it_is",
        nodes=[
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
        nodes=[NodeSchema(name="Car", namespace="Testing", attributes=[AttributeSchema(name="color", kind="Text")])],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_DEPRECATIONS_TEST_CASES])
def test_process_deprecations_returns_the_optional_it_derives(test_case: StepDerivationsTestCase) -> None:
    schema = _load(nodes=test_case.nodes)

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
        nodes=[_car_with_owner(optional=False, cardinality=RelationshipCardinality.ONE, min_count=0, max_count=0)],
        expected=[
            SchemaDerivation(
                derived=_relationship_value("owner", "min_count"),
                sources=(_relationship_value("owner", "cardinality"), _relationship_value("owner", "optional")),
            ),
            SchemaDerivation(
                derived=_relationship_value("owner", "max_count"),
                sources=(_relationship_value("owner", "cardinality"), _relationship_value("owner", "optional")),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="optional_relationship_of_cardinality_one_gets_its_maximum",
        nodes=[_car_with_owner(optional=True, cardinality=RelationshipCardinality.ONE, min_count=0, max_count=0)],
        expected=[
            SchemaDerivation(
                derived=_relationship_value("owner", "max_count"),
                sources=(_relationship_value("owner", "cardinality"), _relationship_value("owner", "optional")),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="relationship_made_optional_loses_its_minimum",
        nodes=[_car_with_owner(optional=True, cardinality=RelationshipCardinality.ONE, min_count=1, max_count=1)],
        expected=[
            SchemaDerivation(
                derived=_relationship_value("owner", "min_count"),
                sources=(_relationship_value("owner", "cardinality"), _relationship_value("owner", "optional")),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="relationship_of_cardinality_one_with_matching_counts_is_left_as_it_is",
        nodes=[_car_with_owner(optional=False, cardinality=RelationshipCardinality.ONE, min_count=1, max_count=1)],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="relationship_of_cardinality_many_is_left_as_it_is",
        nodes=[_car_with_owner(optional=False, cardinality=RelationshipCardinality.MANY, min_count=0, max_count=0)],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_CARDINALITY_COUNTS_TEST_CASES])
def test_process_cardinality_counts_returns_the_counts_it_derives(test_case: StepDerivationsTestCase) -> None:
    schema = _load(nodes=test_case.nodes)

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


PERSON = NodeSchema(
    name="Person", namespace="Testing", attributes=[AttributeSchema(name="name", kind="Text", unique=True)]
)


PROCESS_HUMAN_FRIENDLY_ID_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="human_friendly_id_from_the_first_unique_attribute_then_its_constraint",
        nodes=[_car(unique_attributes=("serial", "color"))],
        expected=[
            SchemaDerivation(derived=_node_value("human_friendly_id"), sources=(_attribute_value("color", "unique"),)),
            SchemaDerivation(
                derived=_node_value("uniqueness_constraints", entry="color__value"),
                sources=(_node_value("human_friendly_id"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="human_friendly_id_from_a_constraint_of_one_attribute",
        nodes=[_car(uniqueness_constraints=[["color__value", "name__value"], ["serial__value"]])],
        expected=[
            SchemaDerivation(
                derived=_node_value("human_friendly_id"),
                sources=(_node_value("uniqueness_constraints", entry="serial__value"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="constraint_of_the_attributes_of_a_human_friendly_id_without_constraints",
        nodes=[_car(human_friendly_id=["name__value", "color__value"])],
        expected=[
            SchemaDerivation(
                derived=_node_value("uniqueness_constraints", entry="color__value,name__value"),
                sources=(_node_value("human_friendly_id"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="constraint_of_a_human_friendly_id_that_names_a_relationship_added_to_other_constraints",
        nodes=[
            _car(
                human_friendly_id=["owner__name__value", "name__value"],
                uniqueness_constraints=[["serial__value"]],
            ),
            PERSON,
        ],
        expected=[
            SchemaDerivation(
                derived=_node_value("uniqueness_constraints", entry="name__value,owner"),
                sources=(_node_value("human_friendly_id"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="human_friendly_id_with_its_constraint_in_another_order_is_left_as_it_is",
        nodes=[
            _car(
                human_friendly_id=["name__value", "color__value"],
                uniqueness_constraints=[["color__value", "name__value"]],
            )
        ],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="kind_without_unique_attribute_or_constraint_is_left_as_it_is",
        nodes=[_car()],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_HUMAN_FRIENDLY_ID_TEST_CASES])
def test_process_human_friendly_id_returns_the_human_friendly_id_and_the_constraint_it_derives(
    test_case: StepDerivationsTestCase,
) -> None:
    schema = _load(nodes=test_case.nodes)

    assert schema.process_human_friendly_id(kinds=[CAR_KIND]) == test_case.expected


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
        nodes=[_car(uniqueness_constraints=[["serial__value"], ["name__value"]])],
        expected=[
            SchemaDerivation(
                derived=_attribute_value("name", "unique"),
                sources=(_node_value("uniqueness_constraints", entry="name__value"),),
            ),
            SchemaDerivation(
                derived=_attribute_value("serial", "unique"),
                sources=(_node_value("uniqueness_constraints", entry="serial__value"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="unique_attribute_gets_a_constraint",
        nodes=[_car(unique_attributes=("serial", "color"))],
        expected=[
            SchemaDerivation(
                derived=_node_value("uniqueness_constraints", entry="color__value"),
                sources=(_attribute_value("color", "unique"),),
            ),
            SchemaDerivation(
                derived=_node_value("uniqueness_constraints", entry="serial__value"),
                sources=(_attribute_value("serial", "unique"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="inherited_attribute_that_a_constraint_names_becomes_unique",
        nodes=[_car_with_inherited_name(unique=False)],
        expected=[
            SchemaDerivation(
                derived=_attribute_value("name", "unique"),
                sources=(_node_value("uniqueness_constraints", entry="name__value"),),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="unique_inherited_attribute_that_a_constraint_names_is_left_as_it_is",
        nodes=[_car_with_inherited_name(unique=True)],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="unique_attribute_with_its_constraint_is_left_as_it_is",
        nodes=[_car(unique_attributes=("serial",), uniqueness_constraints=[["serial__value"]])],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="constraint_of_two_attributes_is_left_as_it_is",
        nodes=[_car(uniqueness_constraints=[["color__value", "name__value"]])],
        expected=[],
    ),
]


@pytest.mark.parametrize(
    "test_case", [pytest.param(tc, id=tc.name) for tc in SYNC_UNIQUENESS_CONSTRAINTS_AND_UNIQUE_ATTRIBUTES_TEST_CASES]
)
def test_sync_uniqueness_constraints_and_unique_attributes_returns_the_values_it_derives(
    test_case: StepDerivationsTestCase,
) -> None:
    schema = _load(nodes=test_case.nodes)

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


@dataclass
class StepWithGenericsDerivationsTestCase:
    name: str
    generics: list[GenericSchema]
    nodes: list[NodeSchema]
    expected: list[SchemaDerivation]


PROCESS_INHERITANCE_TEST_CASES: list[StepWithGenericsDerivationsTestCase] = [
    StepWithGenericsDerivationsTestCase(
        name="node_takes_the_hierarchy_of_its_hierarchical_generic",
        generics=[_location(hierarchical=True)],
        nodes=[_site(inherit_from=[LOCATION_KIND])],
        expected=[
            SchemaDerivation(
                derived=_site_value("hierarchy"),
                sources=(
                    SchemaValueRef(kind=LOCATION_KIND, path_type=SchemaPathType.NODE, property_name="hierarchical"),
                    _site_value("inherit_from", entry=LOCATION_KIND),
                ),
            )
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="node_with_a_hierarchy_keeps_it",
        generics=[_location(hierarchical=True)],
        nodes=[_site(inherit_from=[LOCATION_KIND], hierarchy=LOCATION_KIND)],
        expected=[],
    ),
    StepWithGenericsDerivationsTestCase(
        name="attribute_of_the_generic_added_to_the_node",
        generics=[_location(hierarchical=False, attributes=[AttributeSchema(name="shortname", kind="Text")])],
        nodes=[_site(inherit_from=[LOCATION_KIND])],
        expected=[
            SchemaDerivation(
                derived=SchemaValueRef(kind=SITE_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="shortname"),
                sources=(
                    SchemaValueRef(kind=LOCATION_KIND, path_type=SchemaPathType.ATTRIBUTE, element_name="shortname"),
                    _site_value("inherit_from", entry=LOCATION_KIND),
                ),
            )
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="node_that_inherits_from_no_generic_is_left_as_it_is",
        generics=[_location(hierarchical=True)],
        nodes=[_site(inherit_from=[])],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_INHERITANCE_TEST_CASES])
def test_process_inheritance_returns_the_values_it_changes_on_the_nodes(
    test_case: StepWithGenericsDerivationsTestCase,
) -> None:
    schema = _load(generics=test_case.generics, nodes=test_case.nodes)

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
        generics=[_location(hierarchical=True)],
        nodes=[_hierarchical_site(inherit_from=[])],
        expected=[
            SchemaDerivation(
                derived=_site_value("inherit_from", entry=LOCATION_KIND), sources=(_site_value("hierarchy"),)
            ),
            SchemaDerivation(derived=_site_value("parent"), sources=(_site_value("hierarchy"),)),
            SchemaDerivation(derived=_site_value("children"), sources=(_site_value("hierarchy"),)),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="parent_and_children_that_the_node_states_are_kept",
        generics=[_location(hierarchical=True)],
        nodes=[_hierarchical_site(inherit_from=[LOCATION_KIND], parent="", children=SITE_KIND)],
        expected=[],
    ),
    StepWithGenericsDerivationsTestCase(
        name="node_without_a_hierarchy_is_left_as_it_is",
        generics=[_location(hierarchical=True)],
        nodes=[_site(inherit_from=[LOCATION_KIND])],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PROCESS_HIERARCHY_TEST_CASES])
def test_process_hierarchy_returns_the_values_it_derives_from_the_hierarchy(
    test_case: StepWithGenericsDerivationsTestCase,
) -> None:
    schema = _load(generics=test_case.generics, nodes=test_case.nodes)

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
) -> NodeSchema:
    return NodeSchema(
        name="Car",
        namespace="Testing",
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
        nodes=[_car_with_template(generate_template=True)],
        expected=[
            SchemaDerivation(derived=OBJECT_TEMPLATE_RELATIONSHIP, sources=(_node_value("generate_template"),)),
        ],
    ),
    StepDerivationsTestCase(
        name="relationship_of_a_renamed_node_gets_the_new_template_as_peer",
        nodes=[
            _car_with_template(
                generate_template=True, template_relationship=_car_template_relationship(peer="TemplateTestingAuto")
            )
        ],
        expected=[
            SchemaDerivation(
                derived=_relationship_value("object_template", "peer"),
                sources=(_node_value("name"), _node_value("namespace")),
            ),
        ],
    ),
    StepDerivationsTestCase(
        name="setting_reset_to_its_constant_gives_no_record",
        nodes=[
            _car_with_template(
                generate_template=True,
                template_relationship=_car_template_relationship(peer="TemplateTestingCar", order_weight=5),
            )
        ],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="relationship_that_matches_the_node_is_left_as_it_is",
        nodes=[
            _car_with_template(
                generate_template=True, template_relationship=_car_template_relationship(peer="TemplateTestingCar")
            )
        ],
        expected=[],
    ),
    StepDerivationsTestCase(
        name="node_that_generates_no_template_is_left_as_it_is",
        nodes=[_car_with_template(generate_template=False)],
        expected=[],
    ),
]


@pytest.mark.parametrize(
    "test_case", [pytest.param(tc, id=tc.name) for tc in MANAGE_OBJECT_TEMPLATE_RELATIONSHIPS_TEST_CASES]
)
def test_manage_object_template_relationships_returns_the_relationship_and_the_peer_it_derives(
    test_case: StepDerivationsTestCase,
) -> None:
    schema = _load(nodes=test_case.nodes)

    assert schema.manage_object_template_relationships() == test_case.expected


MANAGE_OBJECT_TEMPLATE_SCHEMAS_TEST_CASES: list[StepDerivationsTestCase] = [
    StepDerivationsTestCase(
        name="relationship_of_a_node_that_stops_generating_a_template_is_removed",
        nodes=[
            _car_with_template(
                generate_template=False, template_relationship=_car_template_relationship(peer="TemplateTestingCar")
            )
        ],
        expected=[
            SchemaDerivation(derived=OBJECT_TEMPLATE_RELATIONSHIP, sources=(_node_value("generate_template"),)),
        ],
    ),
    StepDerivationsTestCase(
        name="relationship_of_a_removed_node_is_removed",
        nodes=[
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
        name="node_without_the_relationship_is_left_as_it_is",
        nodes=[_car_with_template(generate_template=False)],
        expected=[],
    ),
]


@pytest.mark.parametrize(
    "test_case", [pytest.param(tc, id=tc.name) for tc in MANAGE_OBJECT_TEMPLATE_SCHEMAS_TEST_CASES]
)
def test_manage_object_template_schemas_returns_the_relationship_it_removes(
    test_case: StepDerivationsTestCase,
) -> None:
    schema = _load(nodes=test_case.nodes)

    assert schema.manage_object_template_schemas() == test_case.expected


def _hierarchy_relationship(*, name: str, peer: str) -> RelationshipSchema:
    cardinality = RelationshipCardinality.ONE if name == "parent" else RelationshipCardinality.MANY
    return RelationshipSchema(name=name, peer=peer, kind=RelationshipKind.HIERARCHY, cardinality=cardinality)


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
        generics=[_location(hierarchical=True)],
        nodes=[],
        expected=[
            SchemaDerivation(derived=_location_relationship("parent"), sources=(LOCATION_HIERARCHICAL,)),
            SchemaDerivation(derived=_location_relationship("children"), sources=(LOCATION_HIERARCHICAL,)),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="hierarchical_generic_with_parent_and_children_is_left_as_it_is",
        generics=[_location_with_hierarchy_relationships()],
        nodes=[],
        expected=[],
    ),
    StepWithGenericsDerivationsTestCase(
        name="generic_that_is_not_hierarchical_is_left_as_it_is",
        generics=[_location(hierarchical=False)],
        nodes=[],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in ADD_HIERARCHY_GENERIC_TEST_CASES])
def test_add_hierarchy_generic_returns_the_relationships_it_adds(
    test_case: StepWithGenericsDerivationsTestCase,
) -> None:
    schema = _load(generics=test_case.generics, nodes=test_case.nodes)

    assert schema.add_hierarchy_generic() == test_case.expected


def _site_in_hierarchy(*, parent: str, children: str, relationships: list[RelationshipSchema]) -> NodeSchema:
    site = _hierarchical_site(inherit_from=[LOCATION_KIND], parent=parent, children=children)
    site.relationships = relationships
    return site


ADD_HIERARCHY_NODE_TEST_CASES: list[StepWithGenericsDerivationsTestCase] = [
    StepWithGenericsDerivationsTestCase(
        name="node_in_a_hierarchy_gets_parent_and_children",
        generics=[_location(hierarchical=True)],
        nodes=[_site_in_hierarchy(parent=LOCATION_KIND, children=SITE_KIND, relationships=[])],
        expected=[
            SchemaDerivation(
                derived=_site_relationship("parent"), sources=(_site_value("parent"), _site_value("hierarchy"))
            ),
            SchemaDerivation(
                derived=_site_relationship("children"), sources=(_site_value("children"), _site_value("hierarchy"))
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="parent_and_children_of_the_node_become_the_peers_of_its_relationships",
        generics=[_location(hierarchical=True)],
        nodes=[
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
                derived=_site_relationship("parent", "peer"), sources=(_site_value("parent"), _site_value("hierarchy"))
            ),
            SchemaDerivation(
                derived=_site_relationship("children", "peer"),
                sources=(_site_value("children"), _site_value("hierarchy")),
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="empty_children_of_the_node_give_the_hierarchy_as_peer",
        generics=[_location(hierarchical=True)],
        nodes=[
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
                derived=_site_relationship("children", "peer"),
                sources=(_site_value("children"), _site_value("hierarchy")),
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="relationships_that_match_the_node_are_left_as_they_are",
        generics=[_location(hierarchical=True)],
        nodes=[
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
        generics=[_location(hierarchical=True)],
        nodes=[_site(inherit_from=[LOCATION_KIND])],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in ADD_HIERARCHY_NODE_TEST_CASES])
def test_add_hierarchy_node_returns_the_relationships_and_the_peers_it_derives(
    test_case: StepWithGenericsDerivationsTestCase,
) -> None:
    schema = _load(generics=test_case.generics, nodes=test_case.nodes)

    assert schema.add_hierarchy_node() == test_case.expected


SITE_INHERIT_FROM = _site_value("inherit_from")


def _location_without(*, attribute: str | None = None, relationship: str | None = None) -> GenericSchema:
    location = _location(
        hierarchical=False,
        attributes=[
            AttributeSchema(
                name=attribute_name,
                kind="Text",
                state=HashableModelState.ABSENT if attribute_name == attribute else HashableModelState.PRESENT,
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
        generics=[_location_without(attribute="name")],
        nodes=[_site_with_every_path_property_on_name()],
        expected=[
            SchemaDerivation(
                derived=_site_value("uniqueness_constraints", entry="name__value"), sources=NAME_REMOVED_ON_LOCATION
            ),
            SchemaDerivation(
                derived=_site_value("uniqueness_constraints", entry="name__value,shortname__value"),
                sources=NAME_REMOVED_ON_LOCATION,
            ),
            SchemaDerivation(
                derived=_site_value("uniqueness_constraints", entry="shortname__value"),
                sources=NAME_REMOVED_ON_LOCATION,
            ),
            SchemaDerivation(derived=_site_value("human_friendly_id"), sources=NAME_REMOVED_ON_LOCATION),
            SchemaDerivation(derived=_site_value("display_labels"), sources=NAME_REMOVED_ON_LOCATION),
            SchemaDerivation(derived=_site_value("order_by"), sources=NAME_REMOVED_ON_LOCATION),
            SchemaDerivation(derived=_site_value("default_filter"), sources=NAME_REMOVED_ON_LOCATION),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="path_properties_lose_a_relationship_removed_from_the_generic",
        generics=[_location_without(relationship="owner")],
        nodes=[_site_with_inherited_elements(inherit_from=[LOCATION_KIND], order_by=["owner__name__value"])],
        expected=[
            SchemaDerivation(
                derived=_site_value("order_by"),
                sources=(
                    SchemaValueRef(kind=LOCATION_KIND, path_type=SchemaPathType.RELATIONSHIP, element_name="owner"),
                    SITE_INHERIT_FROM,
                ),
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="path_properties_lose_an_attribute_that_the_load_deleted_from_the_generic",
        generics=[_location_after_a_load_removed_name(), _place()],
        nodes=[_site_with_a_constraint_on_name_and_shortname(inherit_from=[LOCATION_KIND, PLACE_KIND])],
        expected=[
            SchemaDerivation(
                derived=_site_value("uniqueness_constraints", entry="name__value,shortname__value"),
                sources=NAME_REMOVED_ON_EVERY_GENERIC,
            ),
            SchemaDerivation(
                derived=_site_value("uniqueness_constraints", entry="shortname__value"),
                sources=NAME_REMOVED_ON_EVERY_GENERIC,
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="each_path_property_and_constraint_takes_the_removed_elements_that_it_named",
        generics=[_location_without(attribute="name", relationship="owner")],
        nodes=[_site_with_path_properties_on_name_and_on_owner()],
        expected=[
            SchemaDerivation(
                derived=_site_value("uniqueness_constraints", entry="name__value,shortname__value"),
                sources=NAME_REMOVED_ON_LOCATION,
            ),
            SchemaDerivation(
                derived=_site_value("uniqueness_constraints", entry="owner__name__value"),
                sources=OWNER_REMOVED_ON_LOCATION,
            ),
            SchemaDerivation(
                derived=_site_value("uniqueness_constraints", entry="shortname__value"),
                sources=NAME_REMOVED_ON_LOCATION,
            ),
            SchemaDerivation(derived=_site_value("human_friendly_id"), sources=NAME_REMOVED_ON_LOCATION),
            SchemaDerivation(derived=_site_value("order_by"), sources=OWNER_REMOVED_ON_LOCATION),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="path_properties_lose_the_elements_of_a_generic_taken_out_of_inherit_from",
        generics=[_location_without()],
        nodes=[_site_with_inherited_elements(inherit_from=[], uniqueness_constraints=[["name__value"]])],
        expected=[
            SchemaDerivation(
                derived=_site_value("uniqueness_constraints", entry="name__value"), sources=(SITE_INHERIT_FROM,)
            ),
        ],
    ),
    StepWithGenericsDerivationsTestCase(
        name="path_properties_that_name_no_removed_element_are_left_as_they_are",
        generics=[_location_without(attribute="name")],
        nodes=[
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
        generics=[_location_without()],
        nodes=[_site_with_inherited_elements(inherit_from=[LOCATION_KIND], uniqueness_constraints=[["name__value"]])],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in CLEANUP_INHERITED_ELEMENTS_TEST_CASES])
def test_cleanup_inherited_elements_returns_the_path_properties_it_changes(
    test_case: StepWithGenericsDerivationsTestCase,
) -> None:
    schema = _load(generics=test_case.generics, nodes=test_case.nodes)

    assert schema.cleanup_inherited_elements() == test_case.expected
