from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants.schema import (
    SCHEMA_KIND_PROPERTIES_NAMING_KINDS,
    SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS,
)
from infrahub.core.schema.basenode_schema import SCHEMA_PATH_PROPERTIES
from infrahub.core.schema.definitions.internal import generic_schema, node_schema, relationship_schema
from infrahub.core.schema_change.enums import SchemaOperationNodeType, SchemaOperationType
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.replay.name_mover import OwnSideNames, SchemaOperationNameMover
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    RELATIONSHIPS,
    add_element,
    add_kind,
    build_lineage,
    remove_element,
    remove_kind,
    rename_element,
    rename_kind,
    set_element_property,
    set_kind_property,
)

if TYPE_CHECKING:
    from pydantic import JsonValue

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineage

DEVICE = "TestingDevice"
INTERFACE = "TestingInterface"
INTERFACE_HOLDER = "TestingInterfaceHolder"
CHASSIS = "TestingChassis"
PHYSICAL_INTERFACE = "TestingPhysicalInterface"
VIRTUAL_INTERFACE = "TestingVirtualInterface"
SFP = "TestingSfp"
TRANSCEIVER = "TestingTransceiver"
TAG = "TestingTag"
BLADE = "TestingBlade"


def _renames_of_the_other_side() -> SchemaNameLineage:
    """Return a lineage that renamed two kinds, an attribute of a node, and an attribute and a relationship of a generic."""
    return build_lineage(
        [
            rename_kind(kind=INTERFACE_HOLDER, namespace="Testing", name="Chassis"),
            rename_kind(kind=SFP, namespace="Testing", name="Transceiver"),
            rename_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="vendor"),
        ],
        [
            rename_element(kind=INTERFACE, section=ATTRIBUTES, name="enabled", new_name="is_enabled"),
            rename_element(kind=INTERFACE, section=RELATIONSHIPS, name="device", new_name="holder"),
        ],
    )


def _move(operation: SchemaOperation, ancestor_schema: SchemaBranch) -> SchemaOperation:
    moved = SchemaOperationNameMover().move(
        operations=[operation], lineage=_renames_of_the_other_side(), ancestor_schema=ancestor_schema
    )
    assert len(moved) == 1
    return moved[0]


@dataclass
class MovedOperationCase:
    name: str
    operation: SchemaOperation
    expected: SchemaOperation


TARGET_CASES: list[MovedOperationCase] = [
    MovedOperationCase(
        name="property_of_a_renamed_kind",
        operation=set_kind_property(kind=SFP, property_name="label", value="Pluggable"),
        expected=set_kind_property(kind=TRANSCEIVER, property_name="label", value="Pluggable"),
    ),
    MovedOperationCase(
        name="removal_of_a_renamed_kind",
        operation=remove_kind(kind=SFP),
        expected=remove_kind(kind=TRANSCEIVER),
    ),
    MovedOperationCase(
        name="property_of_an_element_of_a_renamed_kind",
        operation=set_element_property(
            kind=SFP, section=ATTRIBUTES, name="serial_number", property_name="label", value="Serial"
        ),
        expected=set_element_property(
            kind=TRANSCEIVER, section=ATTRIBUTES, name="serial_number", property_name="label", value="Serial"
        ),
    ),
    MovedOperationCase(
        name="element_added_to_a_renamed_kind",
        operation=add_element(kind=SFP, section=ATTRIBUTES, definition={"name": "vendor", "kind": "Text"}),
        expected=add_element(kind=TRANSCEIVER, section=ATTRIBUTES, definition={"name": "vendor", "kind": "Text"}),
    ),
    MovedOperationCase(
        name="property_of_a_renamed_attribute",
        operation=set_element_property(
            kind=DEVICE, section=ATTRIBUTES, name="manufacturer", property_name="optional", value=True
        ),
        expected=set_element_property(
            kind=DEVICE, section=ATTRIBUTES, name="vendor", property_name="optional", value=True
        ),
    ),
    MovedOperationCase(
        name="removal_of_a_renamed_attribute",
        operation=remove_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer"),
        expected=remove_element(kind=DEVICE, section=ATTRIBUTES, name="vendor"),
    ),
    MovedOperationCase(
        name="property_of_a_renamed_relationship",
        operation=set_element_property(
            kind=INTERFACE, section=RELATIONSHIPS, name="device", property_name="label", value="Holder"
        ),
        expected=set_element_property(
            kind=INTERFACE, section=RELATIONSHIPS, name="holder", property_name="label", value="Holder"
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in TARGET_CASES])
def test_an_operation_is_moved_to_the_kind_and_the_element_that_the_other_side_renamed(
    test_case: MovedOperationCase, equivalence_base_schema: SchemaBranch
) -> None:
    assert _move(operation=test_case.operation, ancestor_schema=equivalence_base_schema) == test_case.expected


def test_an_operation_on_a_renamed_element_of_a_renamed_kind_takes_both_names(
    equivalence_base_schema: SchemaBranch,
) -> None:
    lineage = build_lineage(
        [rename_kind(kind=SFP, namespace="Testing", name="Transceiver")],
        [rename_element(kind=TRANSCEIVER, section=ATTRIBUTES, name="serial_number", new_name="serial")],
    )
    operation = set_element_property(
        kind=SFP, section=ATTRIBUTES, name="serial_number", property_name="label", value="Serial"
    )

    moved = SchemaOperationNameMover().move(
        operations=[operation], lineage=lineage, ancestor_schema=equivalence_base_schema
    )

    assert moved == [
        set_element_property(kind=TRANSCEIVER, section=ATTRIBUTES, name="serial", property_name="label", value="Serial")
    ]


def test_an_added_element_keeps_its_name_when_the_other_side_renamed_an_element_of_that_name(
    equivalence_base_schema: SchemaBranch,
) -> None:
    operation = add_element(kind=DEVICE, section=ATTRIBUTES, definition={"name": "manufacturer", "kind": "Text"})

    assert _move(operation=operation, ancestor_schema=equivalence_base_schema) is operation


def test_the_operations_are_returned_in_their_order(equivalence_base_schema: SchemaBranch) -> None:
    operations = [
        set_kind_property(kind=TAG, property_name="label", value="Label"),
        remove_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer"),
        remove_kind(kind=SFP),
    ]

    moved = SchemaOperationNameMover().move(
        operations=operations, lineage=_renames_of_the_other_side(), ancestor_schema=equivalence_base_schema
    )

    assert moved == [
        set_kind_property(kind=TAG, property_name="label", value="Label"),
        remove_element(kind=DEVICE, section=ATTRIBUTES, name="vendor"),
        remove_kind(kind=TRANSCEIVER),
    ]


@dataclass
class KindReferenceCase:
    name: str
    property_name: str
    operation: SchemaOperation
    expected: SchemaOperation


def _kind_property(*, kind: str, property_name: str, value: JsonValue, previous_value: JsonValue) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.NODE_PROPERTY,
        kind=kind,
        property_name=property_name,
        value=value,
        previous_value=previous_value,
    )


def _relationship_property(*, property_name: str, value: JsonValue, previous_value: JsonValue) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind=DEVICE,
        section=RELATIONSHIPS,
        element_name="spare_sfps",
        property_name=property_name,
        value=value,
        previous_value=previous_value,
    )


KIND_PROPERTY_CASES: list[KindReferenceCase] = [
    KindReferenceCase(
        name="inherit_from",
        property_name="inherit_from",
        operation=_kind_property(
            kind=DEVICE,
            property_name="inherit_from",
            value=[INTERFACE_HOLDER, INTERFACE],
            previous_value=[INTERFACE_HOLDER],
        ),
        expected=_kind_property(
            kind=DEVICE, property_name="inherit_from", value=[CHASSIS, INTERFACE], previous_value=[CHASSIS]
        ),
    ),
    KindReferenceCase(
        name="hierarchy",
        property_name="hierarchy",
        operation=_kind_property(kind=DEVICE, property_name="hierarchy", value=INTERFACE_HOLDER, previous_value=None),
        expected=_kind_property(kind=DEVICE, property_name="hierarchy", value=CHASSIS, previous_value=None),
    ),
    KindReferenceCase(
        name="parent",
        property_name="parent",
        operation=_kind_property(kind=DEVICE, property_name="parent", value=INTERFACE_HOLDER, previous_value=SFP),
        expected=_kind_property(kind=DEVICE, property_name="parent", value=CHASSIS, previous_value=TRANSCEIVER),
    ),
    KindReferenceCase(
        name="children",
        property_name="children",
        operation=_kind_property(kind=DEVICE, property_name="children", value=SFP, previous_value=TAG),
        expected=_kind_property(kind=DEVICE, property_name="children", value=TRANSCEIVER, previous_value=TAG),
    ),
    KindReferenceCase(
        name="used_by",
        property_name="used_by",
        operation=_kind_property(kind=INTERFACE, property_name="used_by", value=[SFP, TAG], previous_value=[TAG]),
        expected=_kind_property(
            kind=INTERFACE, property_name="used_by", value=[TRANSCEIVER, TAG], previous_value=[TAG]
        ),
    ),
]

RELATIONSHIP_PROPERTY_CASES: list[KindReferenceCase] = [
    KindReferenceCase(
        name="peer",
        property_name="peer",
        operation=_relationship_property(property_name="peer", value=INTERFACE_HOLDER, previous_value=SFP),
        expected=_relationship_property(property_name="peer", value=CHASSIS, previous_value=TRANSCEIVER),
    ),
    KindReferenceCase(
        name="hierarchical",
        property_name="hierarchical",
        operation=_relationship_property(property_name="hierarchical", value=INTERFACE_HOLDER, previous_value=None),
        expected=_relationship_property(property_name="hierarchical", value=CHASSIS, previous_value=None),
    ),
]


@pytest.mark.parametrize(
    "test_case", [pytest.param(tc, id=tc.name) for tc in [*KIND_PROPERTY_CASES, *RELATIONSHIP_PROPERTY_CASES]]
)
def test_a_value_that_names_a_kind_takes_the_name_that_the_other_side_gave_the_kind(
    test_case: KindReferenceCase, equivalence_base_schema: SchemaBranch
) -> None:
    assert _move(operation=test_case.operation, ancestor_schema=equivalence_base_schema) == test_case.expected


def test_every_property_listed_as_naming_a_kind_has_a_case() -> None:
    assert sorted(SCHEMA_KIND_PROPERTIES_NAMING_KINDS) == sorted(case.property_name for case in KIND_PROPERTY_CASES)
    assert sorted(SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS) == sorted(
        case.property_name for case in RELATIONSHIP_PROPERTY_CASES
    )


def test_every_property_listed_as_naming_a_kind_is_a_property_of_the_schema_definitions() -> None:
    kind_properties = {attribute.name for schema in (node_schema, generic_schema) for attribute in schema.attributes}
    relationship_properties = {attribute.name for attribute in relationship_schema.attributes}

    assert [name for name in SCHEMA_KIND_PROPERTIES_NAMING_KINDS if name not in kind_properties] == []
    assert [name for name in SCHEMA_RELATIONSHIP_PROPERTIES_NAMING_KINDS if name not in relationship_properties] == []


@dataclass
class KeptOperationCase:
    name: str
    operation: SchemaOperation


VALUES_KEPT_AS_STORED: list[KeptOperationCase] = [
    KeptOperationCase(
        name="boolean_property_of_a_generic_named_as_a_relationship_property",
        operation=set_kind_property(kind=INTERFACE, property_name="hierarchical", value=True),
    ),
    KeptOperationCase(
        name="label_of_a_kind", operation=set_kind_property(kind=DEVICE, property_name="label", value=SFP)
    ),
    KeptOperationCase(
        name="kind_property_set_to_no_kind",
        operation=set_kind_property(kind=DEVICE, property_name="parent", value=None),
    ),
    KeptOperationCase(
        name="label_of_an_attribute",
        operation=set_element_property(kind=DEVICE, section=ATTRIBUTES, name="name", property_name="label", value=SFP),
    ),
    KeptOperationCase(
        name="attribute_property_named_as_a_relationship_property",
        operation=set_element_property(kind=DEVICE, section=ATTRIBUTES, name="name", property_name="peer", value=SFP),
    ),
    KeptOperationCase(
        name="label_of_a_relationship",
        operation=set_element_property(
            kind=DEVICE, section=RELATIONSHIPS, name="spare_sfps", property_name="label", value=SFP
        ),
    ),
    KeptOperationCase(
        name="definition_of_an_added_attribute",
        operation=add_element(
            kind=DEVICE, section=ATTRIBUTES, definition={"name": "slot", "kind": "Text", "label": SFP, "peer": SFP}
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in VALUES_KEPT_AS_STORED])
def test_a_value_of_a_property_that_names_no_kind_is_kept_as_stored(
    test_case: KeptOperationCase, equivalence_base_schema: SchemaBranch
) -> None:
    assert _move(operation=test_case.operation, ancestor_schema=equivalence_base_schema) is test_case.operation


@dataclass
class PathPropertyCase:
    name: str
    kind: str
    property_name: str
    value: JsonValue
    expected: JsonValue


PATH_PROPERTY_CASES: list[PathPropertyCase] = [
    PathPropertyCase(
        name="uniqueness_constraints",
        kind=DEVICE,
        property_name="uniqueness_constraints",
        value=[["manufacturer__value", "name__value"], ["part_number__value"]],
        expected=[["vendor__value", "name__value"], ["part_number__value"]],
    ),
    PathPropertyCase(
        name="human_friendly_id",
        kind=DEVICE,
        property_name="human_friendly_id",
        value=["manufacturer__value", "name__value"],
        expected=["vendor__value", "name__value"],
    ),
    PathPropertyCase(
        name="display_labels",
        kind=DEVICE,
        property_name="display_labels",
        value=["name__value", "manufacturer__value"],
        expected=["name__value", "vendor__value"],
    ),
    PathPropertyCase(
        name="order_by",
        kind=DEVICE,
        property_name="order_by",
        value=["manufacturer__value", "manufacturer_code__value"],
        expected=["vendor__value", "manufacturer_code__value"],
    ),
    PathPropertyCase(
        name="default_filter",
        kind=DEVICE,
        property_name="default_filter",
        value="manufacturer__value",
        expected="vendor__value",
    ),
    PathPropertyCase(
        name="relationship_without_an_attribute",
        kind=INTERFACE,
        property_name="uniqueness_constraints",
        value=[["device", "name__value"]],
        expected=[["holder", "name__value"]],
    ),
    PathPropertyCase(
        name="attribute_of_the_peer_of_a_relationship",
        kind=INTERFACE,
        property_name="order_by",
        value=["device__name__value"],
        expected=["holder__name__value"],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PATH_PROPERTY_CASES])
def test_a_path_takes_the_name_that_the_other_side_gave_the_attribute_or_relationship_it_starts_with(
    test_case: PathPropertyCase, equivalence_base_schema: SchemaBranch
) -> None:
    operation = SchemaOperation(
        operation_type=SchemaOperationType.NODE_PROPERTY,
        kind=test_case.kind,
        property_name=test_case.property_name,
        value=test_case.value,
        previous_value=test_case.value,
    )

    assert _move(operation=operation, ancestor_schema=equivalence_base_schema) == SchemaOperation(
        operation_type=SchemaOperationType.NODE_PROPERTY,
        kind=test_case.kind,
        property_name=test_case.property_name,
        value=test_case.expected,
        previous_value=test_case.expected,
    )


def test_every_path_property_has_a_case() -> None:
    assert set(SCHEMA_PATH_PROPERTIES) == {case.property_name for case in PATH_PROPERTY_CASES}


def test_a_path_of_another_kind_keeps_a_name_that_the_other_side_renamed_on_one_kind(
    equivalence_base_schema: SchemaBranch,
) -> None:
    operation = set_kind_property(kind=SFP, property_name="order_by", value=["manufacturer__value"])

    moved = _move(operation=operation, ancestor_schema=equivalence_base_schema)

    assert moved == set_kind_property(kind=TRANSCEIVER, property_name="order_by", value=["manufacturer__value"])


def test_the_full_definition_of_an_added_kind_takes_the_names_of_the_other_side(
    equivalence_base_schema: SchemaBranch,
) -> None:
    operation = add_kind(
        kind=BLADE,
        definition={
            "name": "Blade",
            "namespace": "Testing",
            "label": SFP,
            "inherit_from": [INTERFACE_HOLDER, INTERFACE],
            "hierarchy": INTERFACE_HOLDER,
            "parent": INTERFACE_HOLDER,
            "children": SFP,
            "human_friendly_id": ["enabled__value", "slot__value"],
            "uniqueness_constraints": [["device", "slot__value"], ["manufacturer__value"]],
            "display_labels": ["enabled__value"],
            "order_by": ["device__name__value"],
            "default_filter": "enabled__value",
            "attributes": [
                {"name": "slot", "kind": "Number"},
                {"name": "manufacturer", "kind": "Text", "label": SFP},
            ],
            "relationships": [
                {"name": "spares", "peer": SFP, "cardinality": "many", "optional": True},
                {"name": "tags", "peer": TAG, "cardinality": "many", "optional": True},
                {"name": "enclosure", "peer": INTERFACE_HOLDER, "hierarchical": INTERFACE_HOLDER},
            ],
        },
    )

    moved = _move(operation=operation, ancestor_schema=equivalence_base_schema)

    assert moved == add_kind(
        kind=BLADE,
        definition={
            "name": "Blade",
            "namespace": "Testing",
            "label": SFP,
            "inherit_from": [CHASSIS, INTERFACE],
            "hierarchy": CHASSIS,
            "parent": CHASSIS,
            "children": TRANSCEIVER,
            "human_friendly_id": ["is_enabled__value", "slot__value"],
            "uniqueness_constraints": [["holder", "slot__value"], ["manufacturer__value"]],
            "display_labels": ["is_enabled__value"],
            "order_by": ["holder__name__value"],
            "default_filter": "is_enabled__value",
            "attributes": [
                {"name": "slot", "kind": "Number"},
                {"name": "manufacturer", "kind": "Text", "label": SFP},
            ],
            "relationships": [
                {"name": "spares", "peer": TRANSCEIVER, "cardinality": "many", "optional": True},
                {"name": "tags", "peer": TAG, "cardinality": "many", "optional": True},
                {"name": "enclosure", "peer": CHASSIS, "hierarchical": CHASSIS},
            ],
        },
    )


def test_an_added_kind_keeps_its_kind_when_the_other_side_renamed_a_kind_of_that_name(
    equivalence_base_schema: SchemaBranch,
) -> None:
    operation = add_kind(
        kind=SFP, node_type=SchemaOperationNodeType.GENERIC, definition={"name": "Sfp", "namespace": "Testing"}
    )

    assert _move(operation=operation, ancestor_schema=equivalence_base_schema) is operation


def test_the_definition_of_an_added_relationship_takes_the_name_that_the_other_side_gave_its_peer(
    equivalence_base_schema: SchemaBranch,
) -> None:
    operation = add_element(
        kind=DEVICE,
        section=RELATIONSHIPS,
        definition={"name": "uplink_sfp", "peer": SFP, "cardinality": "one", "optional": True, "label": SFP},
    )

    moved = _move(operation=operation, ancestor_schema=equivalence_base_schema)

    assert moved == add_element(
        kind=DEVICE,
        section=RELATIONSHIPS,
        definition={"name": "uplink_sfp", "peer": TRANSCEIVER, "cardinality": "one", "optional": True, "label": SFP},
    )


INHERITED_ELEMENT_CASES: list[MovedOperationCase] = [
    MovedOperationCase(
        name="attribute_inherited_by_a_node",
        operation=set_element_property(
            kind=PHYSICAL_INTERFACE, section=ATTRIBUTES, name="enabled", property_name="label", value="Up"
        ),
        expected=set_element_property(
            kind=PHYSICAL_INTERFACE, section=ATTRIBUTES, name="is_enabled", property_name="label", value="Up"
        ),
    ),
    MovedOperationCase(
        name="relationship_inherited_by_a_node",
        operation=set_element_property(
            kind=VIRTUAL_INTERFACE, section=RELATIONSHIPS, name="device", property_name="label", value="Host"
        ),
        expected=set_element_property(
            kind=VIRTUAL_INTERFACE, section=RELATIONSHIPS, name="holder", property_name="label", value="Host"
        ),
    ),
    MovedOperationCase(
        name="path_that_starts_with_an_inherited_attribute",
        operation=set_kind_property(
            kind=PHYSICAL_INTERFACE, property_name="order_by", value=["enabled__value", "phys_type__value"]
        ),
        expected=set_kind_property(
            kind=PHYSICAL_INTERFACE, property_name="order_by", value=["is_enabled__value", "phys_type__value"]
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INHERITED_ELEMENT_CASES])
def test_an_element_that_a_kind_inherits_takes_the_name_that_the_other_side_gave_it_on_the_generic(
    test_case: MovedOperationCase, equivalence_base_schema: SchemaBranch
) -> None:
    assert _move(operation=test_case.operation, ancestor_schema=equivalence_base_schema) == test_case.expected


def test_an_element_of_a_kind_that_does_not_inherit_the_generic_keeps_its_name(
    equivalence_base_schema: SchemaBranch,
) -> None:
    lineage = build_lineage([rename_element(kind=INTERFACE, section=ATTRIBUTES, name="name", new_name="port_name")])
    operations = [
        set_element_property(kind=DEVICE, section=ATTRIBUTES, name="name", property_name="label", value="Hostname"),
        set_element_property(
            kind=PHYSICAL_INTERFACE, section=ATTRIBUTES, name="name", property_name="label", value="Port"
        ),
    ]

    moved = SchemaOperationNameMover().move(
        operations=operations, lineage=lineage, ancestor_schema=equivalence_base_schema
    )

    assert moved == [
        set_element_property(kind=DEVICE, section=ATTRIBUTES, name="name", property_name="label", value="Hostname"),
        set_element_property(
            kind=PHYSICAL_INTERFACE, section=ATTRIBUTES, name="port_name", property_name="label", value="Port"
        ),
    ]


def test_an_operation_that_no_rename_touches_is_returned_unchanged(equivalence_base_schema: SchemaBranch) -> None:
    operations = [
        set_kind_property(kind=TAG, property_name="label", value="Label"),
        set_kind_property(kind=DEVICE, property_name="human_friendly_id", value=["name__value"]),
        set_element_property(kind=DEVICE, section=ATTRIBUTES, name="height", property_name="optional", value=True),
        set_element_property(kind=TAG, section=ATTRIBUTES, name="manufacturer", property_name="label", value="Maker"),
        add_element(
            kind=DEVICE, section=RELATIONSHIPS, definition={"name": "tags", "peer": TAG, "cardinality": "many"}
        ),
        remove_element(kind=PHYSICAL_INTERFACE, section=RELATIONSHIPS, name="sfp"),
        rename_kind(kind=TAG, namespace="Testing", name="Label"),
    ]

    moved = SchemaOperationNameMover().move(
        operations=operations, lineage=_renames_of_the_other_side(), ancestor_schema=equivalence_base_schema
    )

    assert len(moved) == len(operations)
    assert all(after is before for after, before in zip(moved, operations, strict=True))


def test_an_operation_on_a_kind_or_an_element_that_the_other_side_removed_is_returned_unchanged(
    equivalence_base_schema: SchemaBranch,
) -> None:
    lineage = build_lineage(
        [remove_kind(kind=TAG), remove_element(kind=DEVICE, section=ATTRIBUTES, name="weight")],
    )
    operations = [
        set_kind_property(kind=TAG, property_name="label", value="Label"),
        set_element_property(kind=DEVICE, section=ATTRIBUTES, name="weight", property_name="optional", value=True),
        add_element(kind=DEVICE, section=RELATIONSHIPS, definition={"name": "tags", "peer": TAG}),
    ]

    moved = SchemaOperationNameMover().move(
        operations=operations, lineage=lineage, ancestor_schema=equivalence_base_schema
    )

    assert all(after is before for after, before in zip(moved, operations, strict=True))
    assert len(moved) == len(operations)


def test_a_moved_operation_without_a_value_still_has_no_value(equivalence_base_schema: SchemaBranch) -> None:
    moved = _move(
        operation=remove_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer"),
        ancestor_schema=equivalence_base_schema,
    )

    assert moved.element_name == "vendor"
    assert moved.has_value is False
    assert moved.has_previous_value is False


OPTIC = "TestingOptic"


@dataclass
class BothSidesRenamedCase:
    name: str
    own_schema_changes: list[list[SchemaOperation]]
    schema_change_version: int
    """The version of the schema change of the own side that holds the operation."""

    other_schema_changes: list[list[SchemaOperation]]
    operation: SchemaOperation
    expected: SchemaOperation


BOTH_SIDES_RENAMED_CASES: list[BothSidesRenamedCase] = [
    BothSidesRenamedCase(
        name="own_side_renamed_the_kind_and_the_other_side_renamed_its_attribute",
        own_schema_changes=[
            [rename_kind(kind=SFP, namespace="Testing", name="Optic")],
            [
                set_element_property(
                    kind=OPTIC, section=ATTRIBUTES, name="serial_number", property_name="label", value="Serial"
                )
            ],
        ],
        schema_change_version=2,
        other_schema_changes=[[rename_element(kind=SFP, section=ATTRIBUTES, name="serial_number", new_name="serial")]],
        operation=set_element_property(
            kind=OPTIC, section=ATTRIBUTES, name="serial_number", property_name="label", value="Serial"
        ),
        expected=set_element_property(
            kind=OPTIC, section=ATTRIBUTES, name="serial", property_name="label", value="Serial"
        ),
    ),
    BothSidesRenamedCase(
        name="own_side_renamed_the_attribute_and_the_other_side_renamed_its_kind",
        own_schema_changes=[
            [rename_element(kind=SFP, section=ATTRIBUTES, name="serial_number", new_name="serial")],
            [set_element_property(kind=SFP, section=ATTRIBUTES, name="serial", property_name="label", value="Serial")],
        ],
        schema_change_version=2,
        other_schema_changes=[[rename_kind(kind=SFP, namespace="Testing", name="Transceiver")]],
        operation=set_element_property(
            kind=SFP, section=ATTRIBUTES, name="serial", property_name="label", value="Serial"
        ),
        expected=set_element_property(
            kind=TRANSCEIVER, section=ATTRIBUTES, name="serial", property_name="label", value="Serial"
        ),
    ),
    BothSidesRenamedCase(
        name="removal_of_an_attribute_that_the_other_side_renamed_on_a_kind_that_the_own_side_renamed",
        own_schema_changes=[
            [rename_kind(kind=SFP, namespace="Testing", name="Optic")],
            [remove_element(kind=OPTIC, section=ATTRIBUTES, name="serial_number")],
        ],
        schema_change_version=2,
        other_schema_changes=[[rename_element(kind=SFP, section=ATTRIBUTES, name="serial_number", new_name="serial")]],
        operation=remove_element(kind=OPTIC, section=ATTRIBUTES, name="serial_number"),
        expected=remove_element(kind=OPTIC, section=ATTRIBUTES, name="serial"),
    ),
    BothSidesRenamedCase(
        name="value_that_names_a_kind_by_the_name_that_its_own_schema_change_gave_it",
        own_schema_changes=[
            [
                rename_kind(kind=SFP, namespace="Testing", name="Optic"),
                set_element_property(
                    kind=PHYSICAL_INTERFACE, section=RELATIONSHIPS, name="sfp", property_name="peer", value=OPTIC
                ),
            ],
        ],
        schema_change_version=1,
        other_schema_changes=[[rename_kind(kind=SFP, namespace="Testing", name="Transceiver")]],
        operation=set_element_property(
            kind=PHYSICAL_INTERFACE, section=RELATIONSHIPS, name="sfp", property_name="peer", value=OPTIC
        ),
        expected=set_element_property(
            kind=PHYSICAL_INTERFACE, section=RELATIONSHIPS, name="sfp", property_name="peer", value=TRANSCEIVER
        ),
    ),
    BothSidesRenamedCase(
        name="path_that_names_an_attribute_by_the_name_that_its_own_schema_change_gave_it",
        own_schema_changes=[
            [
                rename_element(kind=SFP, section=ATTRIBUTES, name="serial_number", new_name="serial"),
                set_kind_property(
                    kind=SFP, property_name="human_friendly_id", value=["phys_type__value", "serial__value"]
                ),
            ],
        ],
        schema_change_version=1,
        other_schema_changes=[[rename_element(kind=SFP, section=ATTRIBUTES, name="serial_number", new_name="sn")]],
        operation=set_kind_property(
            kind=SFP, property_name="human_friendly_id", value=["phys_type__value", "serial__value"]
        ),
        expected=set_kind_property(
            kind=SFP, property_name="human_friendly_id", value=["phys_type__value", "sn__value"]
        ),
    ),
    BothSidesRenamedCase(
        name="element_that_the_own_side_added_under_a_name_that_the_other_side_renamed",
        own_schema_changes=[
            [remove_element(kind=SFP, section=ATTRIBUTES, name="serial_number")],
            [add_element(kind=SFP, section=ATTRIBUTES, definition={"name": "serial_number", "kind": "Number"})],
            [
                set_element_property(
                    kind=SFP, section=ATTRIBUTES, name="serial_number", property_name="label", value="Serial"
                )
            ],
        ],
        schema_change_version=3,
        other_schema_changes=[[rename_element(kind=SFP, section=ATTRIBUTES, name="serial_number", new_name="serial")]],
        operation=set_element_property(
            kind=SFP, section=ATTRIBUTES, name="serial_number", property_name="label", value="Serial"
        ),
        expected=set_element_property(
            kind=SFP, section=ATTRIBUTES, name="serial_number", property_name="label", value="Serial"
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in BOTH_SIDES_RENAMED_CASES])
def test_an_operation_named_by_its_own_side_takes_the_other_side_name_of_each_part_that_the_other_side_renamed(
    test_case: BothSidesRenamedCase, equivalence_base_schema: SchemaBranch
) -> None:
    own_lineage = build_lineage(*test_case.own_schema_changes)
    schema_change_id = f"schema-change-{test_case.schema_change_version}"
    is_last = test_case.schema_change_version == len(test_case.own_schema_changes)
    own_names = OwnSideNames(
        before=own_lineage.before(schema_change_id=schema_change_id),
        after=own_lineage
        if is_last
        else own_lineage.before(schema_change_id=f"schema-change-{test_case.schema_change_version + 1}"),
    )

    moved = SchemaOperationNameMover().move(
        operations=[test_case.operation],
        lineage=build_lineage(*test_case.other_schema_changes),
        ancestor_schema=equivalence_base_schema,
        own_names=own_names,
    )

    assert moved == [test_case.expected]
