from collections.abc import Callable
from dataclasses import dataclass

import pytest

from infrahub.core.constants import HashableModelState, RelationshipDeleteBehavior, RelationshipKind
from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, SchemaRoot, internal_schema
from infrahub.core.schema.attribute_parameters import NumberAttributeParameters
from infrahub.core.schema.attribute_schema import NumberAttributeSchema
from infrahub.core.schema.cleared_fields import SchemaFieldClearer, SchemaFieldClears
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.applier import SchemaChangeApplier
from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
from infrahub.core.schema_change.schema_processor import SchemaBranchProcessor
from tests.constants import TestKind
from tests.unit.core.schema_change.equivalence_cases import (
    CHANGE_RELATIONSHIP_TO_COMPONENT,
    CHANGE_RELATIONSHIP_TO_COMPONENT_WITH_ON_DELETE,
    RENAME_ATTRIBUTE_ON_GENERIC_WITH_PROFILES,
    TURN_UNIQUE_OFF,
)
from tests.unit.core.schema_change.helpers import (
    DEVICE_SPARE_SFPS_RELATIONSHIP,
    CombinedLoad,
    SchemaLoadResult,
    base_generic_definition,
    build_direct_load_result,
    schema_element_id,
    summarize_load_result,
    validate_candidate_schema,
)

INTERFACES_IDENTIFIER = "interfaceholder__interfaces"
EXAMPLE_NAMESPACE = "Example"
EXAMPLE_EQUIPMENT_KIND = f"{EXAMPLE_NAMESPACE}Equipment"
EXAMPLE_AREA_KIND = f"{EXAMPLE_NAMESPACE}Area"
EXAMPLE_DEVICE_KIND = f"{EXAMPLE_NAMESPACE}Device"


def _load_through_operations(*, branch_schema: SchemaBranch, schema_root: SchemaRoot) -> SchemaLoadResult:
    build_result = SchemaOperationBuilder(clearer=SchemaFieldClearer()).build(
        branch_schema=branch_schema,
        schema_root=schema_root,
        default_branch_schema=branch_schema,
        clears=SchemaFieldClears(),
    )
    applied = SchemaChangeApplier(processor=SchemaBranchProcessor()).apply(
        target_schema=branch_schema, operations=build_result.operations, default_branch_schema=branch_schema
    )
    return validate_candidate_schema(branch_schema=branch_schema, candidate_schema=applied.schema)


@pytest.mark.xfail(
    strict=True,
    raises=pytest.RaisesExc(AssertionError, match=r"^the attribute is no longer unique after the load\n"),
    reason=(
        "processing makes an attribute unique again from the uniqueness constraint and the human friendly ID "
        "that were calculated from it, so the processed diff is empty and the load records no change"
    ),
)
def test_turning_unique_off_removes_the_calculated_uniqueness_constraint(combined_load: CombinedLoad) -> None:
    device_kind = TURN_UNIQUE_OFF.scope.kind(TestKind.DEVICE)
    device_before = combined_load.base.get(name=device_kind, duplicate=False)
    assert device_before.get_attribute(name="name").unique is True
    assert device_before.uniqueness_constraints == [["name__value"]]

    device_after = combined_load.actual.schema.get(name=device_kind, duplicate=False)
    assert device_after.get_attribute(name="name").unique is False, "the attribute is no longer unique after the load"
    assert (device_after.uniqueness_constraints or []) == []


@pytest.mark.xfail(
    strict=True,
    raises=pytest.RaisesExc(AssertionError, match=r"^the relationship changed to a component cascades its deletion\n"),
    reason=(
        "processing fills on_delete only when it is empty, and a relationship keeps the on_delete that was "
        "calculated for its earlier kind"
    ),
)
def test_a_relationship_changed_to_component_without_on_delete_cascades(combined_load: CombinedLoad) -> None:
    device_kind = CHANGE_RELATIONSHIP_TO_COMPONENT.scope.kind(TestKind.DEVICE)
    relationship_before = combined_load.base.get(name=device_kind, duplicate=False).get_relationship(
        name=DEVICE_SPARE_SFPS_RELATIONSHIP
    )
    assert relationship_before.kind == RelationshipKind.GENERIC
    assert relationship_before.on_delete == RelationshipDeleteBehavior.NO_ACTION

    relationship_after = combined_load.actual.schema.get(name=device_kind, duplicate=False).get_relationship(
        name=DEVICE_SPARE_SFPS_RELATIONSHIP
    )
    assert relationship_after.kind == RelationshipKind.COMPONENT
    assert relationship_after.on_delete == RelationshipDeleteBehavior.CASCADE, (
        "the relationship changed to a component cascades its deletion"
    )


def test_a_relationship_changed_to_component_keeps_the_on_delete_of_the_file(combined_load: CombinedLoad) -> None:
    device_kind = CHANGE_RELATIONSHIP_TO_COMPONENT_WITH_ON_DELETE.scope.kind(TestKind.DEVICE)

    relationship_after = combined_load.actual.schema.get(name=device_kind, duplicate=False).get_relationship(
        name=DEVICE_SPARE_SFPS_RELATIONSHIP
    )
    assert relationship_after.kind == RelationshipKind.COMPONENT
    assert relationship_after.on_delete == RelationshipDeleteBehavior.NO_ACTION


@pytest.mark.xfail(
    strict=True,
    raises=pytest.RaisesExc(AssertionError, match=r"^the profiles of the inheriting kinds get the rename migration\n"),
    reason=(
        "a rename on a generic creates its migration on the generic only, and the profile nodes of the kinds "
        "that inherit the generic do not carry the label of the generic's profile kind"
    ),
)
def test_a_rename_on_a_generic_migrates_the_profiles_of_the_inheriting_kinds(combined_load: CombinedLoad) -> None:
    case = RENAME_ATTRIBUTE_ON_GENERIC_WITH_PROFILES
    owned_kinds = case.owned_kinds(base_schema=combined_load.base, result_schema=combined_load.actual.schema)

    assert summarize_load_result(combined_load.actual, kinds=owned_kinds).migrations == [
        ("attribute.name.update", "schema/ProfileInheritedrenamePhysicalInterface/admin_enabled/name"),
        ("attribute.name.update", "schema/ProfileInheritedrenameVirtualInterface/admin_enabled/name"),
        ("attribute.name.update", "schema/InheritedrenameInterface/admin_enabled/name"),
    ], "the profiles of the inheriting kinds get the rename migration"


@pytest.mark.xfail(
    strict=True,
    raises=pytest.RaisesExc(
        ValueError,
        match=r'^TestingPhysicalInterface\.name inherited from TestingInterface must be the same kind \["TextArea", "Text"\]$',
    ),
    reason=(
        "the inheritance check compares the generic's new kind with the old kind of the copy on each "
        "inheriting kind, so a kind change written on the generic alone is refused"
    ),
)
def test_an_attribute_kind_change_on_a_generic_alone_reaches_the_inheriting_kinds(
    equivalence_base_schema: SchemaBranch,
) -> None:
    interface = base_generic_definition(TestKind.INTERFACE)
    interface.get_attribute(name="name").kind = "TextArea"

    result = _load_through_operations(
        branch_schema=equivalence_base_schema, schema_root=SchemaRoot(generics=[interface])
    )

    assert {
        kind: result.schema.get(name=kind, duplicate=False).get_attribute(name="name").kind
        for kind in (TestKind.INTERFACE, TestKind.PHYSICAL_INTERFACE, TestKind.VIRTUAL_INTERFACE)
    } == {
        TestKind.INTERFACE: "TextArea",
        TestKind.PHYSICAL_INTERFACE: "TextArea",
        TestKind.VIRTUAL_INTERFACE: "TextArea",
    }


@pytest.mark.xfail(
    strict=True,
    raises=pytest.RaisesExc(
        ValueError,
        match=r'^TestingPhysicalInterface\.name inherited from TestingInterface must be the same kind \["Number", "Text"\]$',
    ),
    reason=(
        "the inheritance check compares the generic's new kind with the old kind of the copy on each "
        "inheriting kind, so a kind change that also changes the class of the parameters, written on the generic "
        "alone, is refused"
    ),
)
def test_an_attribute_kind_change_with_other_parameters_on_a_generic_alone_reaches_the_inheriting_kinds(
    equivalence_base_schema: SchemaBranch,
) -> None:
    interface = base_generic_definition(TestKind.INTERFACE)
    interface.attributes = [
        NumberAttributeSchema(name="name", kind="Number") if attribute.name == "name" else attribute
        for attribute in interface.attributes
    ]

    result = build_direct_load_result(
        branch_schema=equivalence_base_schema,
        schema_root=SchemaRoot(generics=[interface]),
        default_branch_schema=equivalence_base_schema,
    )

    name_attributes = {
        kind: result.schema.get(name=kind, duplicate=False).get_attribute(name="name")
        for kind in (TestKind.INTERFACE, TestKind.PHYSICAL_INTERFACE, TestKind.VIRTUAL_INTERFACE)
    }
    assert {kind: (attribute.kind, type(attribute.parameters)) for kind, attribute in name_attributes.items()} == {
        TestKind.INTERFACE: ("Number", NumberAttributeParameters),
        TestKind.PHYSICAL_INTERFACE: ("Number", NumberAttributeParameters),
        TestKind.VIRTUAL_INTERFACE: ("Number", NumberAttributeParameters),
    }


@pytest.mark.xfail(
    strict=True,
    raises=pytest.RaisesExc(
        ValueError,
        match=(
            r"^TestingDevice: Identifier of relationships must be unique for a given direction "
            r"> 'interfaceholder__interfaces' : \[\('interfaces', 'bidirectional'\), \('ports', 'bidirectional'\)\]$"
        ),
    ),
    reason=(
        "an inheriting kind finds its copy of a generic's relationship by name, so a rename written on the generic "
        "alone keeps the copy under the old name beside a new copy with the same identifier, which is refused"
    ),
)
def test_a_relationship_rename_on_a_generic_alone_reaches_the_inheriting_kinds(
    equivalence_base_schema: SchemaBranch,
) -> None:
    interface_holder = base_generic_definition(TestKind.INTERFACE_HOLDER)
    interfaces = interface_holder.get_relationship(name="interfaces")
    interfaces.id = schema_element_id(equivalence_base_schema, TestKind.INTERFACE_HOLDER, "interfaces")
    interfaces.name = "ports"

    result = build_direct_load_result(
        branch_schema=equivalence_base_schema,
        schema_root=SchemaRoot(generics=[interface_holder]),
        default_branch_schema=equivalence_base_schema,
    )

    assert {
        kind: [
            relationship.name
            for relationship in result.schema.get(name=kind, duplicate=False).relationships
            if relationship.identifier == INTERFACES_IDENTIFIER
        ]
        for kind in (TestKind.INTERFACE_HOLDER, TestKind.DEVICE)
    } == {TestKind.INTERFACE_HOLDER: ["ports"], TestKind.DEVICE: ["ports"]}


def _equipment_generic(*, name_state: HashableModelState, human_friendly_id: list[str]) -> GenericSchema:
    return GenericSchema(
        name="Equipment",
        namespace=EXAMPLE_NAMESPACE,
        human_friendly_id=human_friendly_id,
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=True, state=name_state),
            AttributeSchema(name="serial", kind="Text"),
        ],
    )


def _device_node(*, inherit_from: list[str]) -> NodeSchema:
    return NodeSchema(name="Device", namespace=EXAMPLE_NAMESPACE, inherit_from=inherit_from)


def _process_with_the_internal_schema(schema_root: SchemaRoot) -> SchemaBranch:
    """Return the internal schema and the kinds of a schema file, processed, with an ID on every element."""
    schema = SchemaBranch(cache={}, name="main")
    for root in (SchemaRoot(**internal_schema), schema_root):
        root.generate_uuid()
        schema.load_schema(schema=root)
    schema.process()
    return schema


@pytest.fixture(scope="module")
def equipment_base_schema() -> SchemaBranch:
    """Return the processed internal schema with a generic whose human friendly ID names its unique attribute."""
    return _process_with_the_internal_schema(
        SchemaRoot(
            generics=[_equipment_generic(name_state=HashableModelState.PRESENT, human_friendly_id=["name__value"])],
            nodes=[_device_node(inherit_from=[EXAMPLE_EQUIPMENT_KIND])],
        )
    )


@dataclass(frozen=True)
class InheritedAttributeDroppedTestCase:
    name: str
    schema_file: Callable[[], SchemaRoot]
    expected_loaded_states: dict[str, HashableModelState]
    """The state of each attribute of the node after the load, before processing again."""

    expected_loaded_inherit_from: list[str]


INHERITED_ATTRIBUTE_DROPPED_TEST_CASES: list[InheritedAttributeDroppedTestCase] = [
    InheritedAttributeDroppedTestCase(
        name="attribute_removed_from_the_generic",
        schema_file=lambda: SchemaRoot(
            generics=[_equipment_generic(name_state=HashableModelState.ABSENT, human_friendly_id=[])]
        ),
        expected_loaded_states={"name": HashableModelState.ABSENT, "serial": HashableModelState.PRESENT},
        expected_loaded_inherit_from=[EXAMPLE_EQUIPMENT_KIND],
    ),
    InheritedAttributeDroppedTestCase(
        name="generic_removed_from_inherit_from",
        schema_file=lambda: SchemaRoot(nodes=[_device_node(inherit_from=[])]),
        expected_loaded_states={"name": HashableModelState.ABSENT, "serial": HashableModelState.ABSENT},
        expected_loaded_inherit_from=[],
    ),
]


@pytest.mark.xfail(
    strict=True,
    raises=pytest.RaisesExc(
        ValueError, match=r"^ExampleDevice: Requested unique constraint not found within node\. \(`name__value`\)$"
    ),
    reason=(
        "processing calculates the human friendly ID and the uniqueness constraint of the node again from the "
        "inherited attribute that the load marked absent, so the next processing run, which drops that attribute, "
        "refuses the constraint"
    ),
)
@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INHERITED_ATTRIBUTE_DROPPED_TEST_CASES])
def test_a_node_that_stops_inheriting_the_attribute_of_its_human_friendly_id_can_be_processed_again(
    equipment_base_schema: SchemaBranch, test_case: InheritedAttributeDroppedTestCase
) -> None:
    base_schema = equipment_base_schema.duplicate()
    result = _load_through_operations(branch_schema=base_schema, schema_root=test_case.schema_file())
    loaded_device = result.schema.get_node(name=EXAMPLE_DEVICE_KIND, duplicate=False)
    assert {attribute.name: attribute.state for attribute in loaded_device.attributes} == (
        test_case.expected_loaded_states
    )
    assert loaded_device.inherit_from == test_case.expected_loaded_inherit_from

    processed_again = result.schema.duplicate()
    processed_again.process()

    device = processed_again.get_node(name=EXAMPLE_DEVICE_KIND, duplicate=False)
    assert device.human_friendly_id == []
    assert device.uniqueness_constraints == []


@pytest.mark.xfail(
    strict=True,
    raises=pytest.RaisesExc(
        AssertionError, match=r"^the node inherits the attributes of the hierarchical generic in the same load\n"
    ),
    reason=(
        "processing adds the generic of the hierarchy to the generics that the node inherits from after the "
        "inheritance step has run, so the node gets the attributes of that generic only in the next processing run"
    ),
)
def test_a_node_that_joins_a_hierarchy_inherits_the_attributes_of_the_hierarchical_generic_in_the_same_load() -> None:
    base_schema = _process_with_the_internal_schema(
        SchemaRoot(
            generics=[
                GenericSchema(
                    name="Area",
                    namespace=EXAMPLE_NAMESPACE,
                    hierarchical=True,
                    attributes=[AttributeSchema(name="area_code", kind="Text", optional=True)],
                )
            ],
            nodes=[_device_node(inherit_from=[])],
        )
    )

    result = _load_through_operations(
        branch_schema=base_schema,
        schema_root=SchemaRoot(
            nodes=[NodeSchema(name="Device", namespace=EXAMPLE_NAMESPACE, hierarchy=EXAMPLE_AREA_KIND)]
        ),
    )

    assert result.schema.get(name=EXAMPLE_DEVICE_KIND, duplicate=False).attribute_names == ["area_code"], (
        "the node inherits the attributes of the hierarchical generic in the same load"
    )
