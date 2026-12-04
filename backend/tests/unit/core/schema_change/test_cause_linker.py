from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import SchemaPathType, UpdateValidationErrorType
from infrahub.core.models import (
    HashableModelDiff,
    SchemaDiff,
    SchemaItemCause,
    SchemaUpdateConstraintInfo,
    SchemaUpdateMigrationInfo,
    SchemaUpdateValidationError,
    SchemaUpdateValidationResult,
)
from infrahub.core.path import SchemaPath
from infrahub.core.schema.derivation import SchemaDerivation, SchemaValueRef
from infrahub.core.schema_change.cause_linker import SchemaCauseLinker
from infrahub.core.schema_change.enums import SchemaOperationNodeType, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operations import SchemaOperation
from tests.unit.core.schema_change.helpers import derived, stated

if TYPE_CHECKING:
    from pydantic import JsonValue

CAR = "TestingCar"
AUTOMOBILE = "TestingAutomobile"
FLEET_AUTOMOBILE = "FleetAutomobile"
VEHICLE = "TestingVehicle"
MACHINE = "TestingMachine"

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
RELATIONSHIPS = SchemaOperationSection.RELATIONSHIPS


def node_add(kind: str, node_type: SchemaOperationNodeType, value: dict[str, JsonValue]) -> SchemaOperation:
    return SchemaOperation(operation_type=SchemaOperationType.NODE_ADD, kind=kind, node_type=node_type, value=value)


def node_remove(kind: str) -> SchemaOperation:
    return SchemaOperation(operation_type=SchemaOperationType.NODE_REMOVE, kind=kind)


def car_rename(name: str, namespace: str) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.NODE_RENAME,
        kind=CAR,
        value={"name": name, "namespace": namespace},
        previous_value={"name": "Car", "namespace": "Testing"},
    )


def node_property(kind: str, property_name: str, value: JsonValue, previous_value: JsonValue) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.NODE_PROPERTY,
        kind=kind,
        property_name=property_name,
        value=value,
        previous_value=previous_value,
    )


def element_add(
    kind: str, section: SchemaOperationSection, element_name: str, value: dict[str, JsonValue]
) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_ADD,
        kind=kind,
        section=section,
        element_name=element_name,
        value=value,
    )


def element_remove(kind: str, section: SchemaOperationSection, element_name: str) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_REMOVE, kind=kind, section=section, element_name=element_name
    )


def attribute_property(
    kind: str, element_name: str, property_name: str, value: JsonValue, previous_value: JsonValue
) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind=kind,
        section=ATTRIBUTES,
        element_name=element_name,
        property_name=property_name,
        value=value,
        previous_value=previous_value,
    )


def relationship_property(
    kind: str, element_name: str, property_name: str, value: JsonValue, previous_value: JsonValue
) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind=kind,
        section=RELATIONSHIPS,
        element_name=element_name,
        property_name=property_name,
        value=value,
        previous_value=previous_value,
    )


def kind_path(kind: str) -> SchemaPath:
    return SchemaPath(schema_kind=kind, path_type=SchemaPathType.NODE)


def node_path(kind: str, property_name: str) -> SchemaPath:
    return SchemaPath(
        schema_kind=kind, path_type=SchemaPathType.NODE, field_name=property_name, property_name=property_name
    )


def attribute_path(kind: str, name: str, property_name: str | None = None) -> SchemaPath:
    return SchemaPath(
        schema_kind=kind, path_type=SchemaPathType.ATTRIBUTE, field_name=name, property_name=property_name
    )


def relationship_path(kind: str, name: str, property_name: str | None = None) -> SchemaPath:
    return SchemaPath(
        schema_kind=kind, path_type=SchemaPathType.RELATIONSHIP, field_name=name, property_name=property_name
    )


def kind_ref(kind: str, property_name: str, entry: str | None = None) -> SchemaValueRef:
    return SchemaValueRef(kind=kind, path_type=SchemaPathType.NODE, property_name=property_name, entry=entry)


def attribute_ref(kind: str, name: str, property_name: str | None = None) -> SchemaValueRef:
    return SchemaValueRef(kind=kind, path_type=SchemaPathType.ATTRIBUTE, element_name=name, property_name=property_name)


def migration(name: str, path: SchemaPath) -> SchemaUpdateMigrationInfo:
    return SchemaUpdateMigrationInfo(migration_name=name, path=path)


def constraint(name: str, path: SchemaPath) -> SchemaUpdateConstraintInfo:
    return SchemaUpdateConstraintInfo(constraint_name=name, path=path)


NAME_UNIQUE = attribute_ref(kind=CAR, name="name", property_name="unique")
SERIAL_UNIQUE = attribute_ref(kind=CAR, name="serial", property_name="unique")
COLOR_UNIQUE = attribute_ref(kind=CAR, name="color", property_name="unique")
NAME_CONSTRAINT = kind_ref(kind=CAR, property_name="uniqueness_constraints", entry="name__value")
SERIAL_CONSTRAINT = kind_ref(kind=CAR, property_name="uniqueness_constraints", entry="serial__value")
COLOR_CONSTRAINT = kind_ref(kind=CAR, property_name="uniqueness_constraints", entry="color__value")
CAR_CONSTRAINTS = kind_ref(kind=CAR, property_name="uniqueness_constraints")
CAR_HUMAN_FRIENDLY_ID = kind_ref(kind=CAR, property_name="human_friendly_id")
CAR_INHERIT_FROM = kind_ref(kind=CAR, property_name="inherit_from")

NAME_UNIQUE_UPDATE = migration(
    name="attribute.unique.update", path=attribute_path(kind=CAR, name="name", property_name="unique")
)
SERIAL_UNIQUE_UPDATE = migration(
    name="attribute.unique.update", path=attribute_path(kind=CAR, name="serial", property_name="unique")
)
COLOR_UNIQUE_UPDATE = migration(
    name="attribute.unique.update", path=attribute_path(kind=CAR, name="color", property_name="unique")
)
CAR_CONSTRAINTS_UPDATE = constraint(
    name="node.uniqueness_constraints.update", path=node_path(kind=CAR, property_name="uniqueness_constraints")
)
CAR_INHERIT_FROM_UPDATE = migration(name="node.inherit_from.update", path=kind_path(CAR))

SERIAL_DEFINITION: dict[str, JsonValue] = {"name": "serial", "kind": "Text", "unique": True}
OWNER_DEFINITION: dict[str, JsonValue] = {"name": "owner", "peer": "TestingPerson"}
VEHICLE_DEFINITION: dict[str, JsonValue] = {
    "name": "Vehicle",
    "namespace": "Testing",
    "attributes": [{"name": "wheels", "kind": "Number"}],
}
CAR_DEFINITION: dict[str, JsonValue] = {"name": "Car", "namespace": "Testing", "attributes": [SERIAL_DEFINITION]}
SERIAL_UNIQUE_SET = attribute_property(
    kind=CAR, element_name="serial", property_name="unique", value=True, previous_value=False
)
COLOR_UNIQUE_SET = attribute_property(
    kind=CAR, element_name="color", property_name="unique", value=True, previous_value=False
)
COLOR_LABEL_SET = attribute_property(
    kind=CAR, element_name="color", property_name="label", value="Colour", previous_value="Color"
)
COLOR_OPTIONAL_SET = attribute_property(
    kind=CAR, element_name="color", property_name="optional", value=False, previous_value=True
)
SERIAL_PARAMETERS_SET = attribute_property(
    kind=CAR,
    element_name="serial",
    property_name="parameters",
    value={"regex": "^[A-Z0-9]+$", "min_length": 4, "max_length": None},
    previous_value={"min_value": None, "max_value": None, "excluded_values": None},
)
MACHINE_PART_LABEL_SETS = [
    attribute_property(
        kind=MACHINE, element_name=f"part_{index}", property_name="label", value=f"Part {index}", previous_value=None
    )
    for index in range(7)
]
"""Operations that cause no item of the cases that use them, so that the causes of a case lie far apart in its load."""

VEHICLE_ADOPTED = node_property(kind=CAR, property_name="inherit_from", value=[VEHICLE], previous_value=[])
VEHICLE_ADDED = node_add(kind=VEHICLE, node_type=SchemaOperationNodeType.GENERIC, value=VEHICLE_DEFINITION)
CAR_RENAMED = car_rename(name="Automobile", namespace="Testing")


@dataclass(frozen=True)
class LinkedItem:
    """A migration or a validation that the linker receives, with the causes that it must give it."""

    item: SchemaUpdateMigrationInfo | SchemaUpdateConstraintInfo
    causes: list[SchemaItemCause]


@dataclass(frozen=True)
class CauseLinkerTestCase:
    name: str
    operations: list[SchemaOperation]
    items: list[LinkedItem]
    derivations: list[SchemaDerivation] = field(default_factory=list)


ITEM_TARGET_TEST_CASES: list[CauseLinkerTestCase] = [
    CauseLinkerTestCase(
        name="node_remove_states_the_removal_of_its_kind",
        operations=[COLOR_LABEL_SET, node_remove(CAR)],
        items=[LinkedItem(item=migration(name="node.remove", path=kind_path(CAR)), causes=[stated(1)])],
    ),
    CauseLinkerTestCase(
        name="operation_on_inherit_from_states_the_inherit_from_update_of_its_kind",
        operations=[
            VEHICLE_ADOPTED,
            node_property(kind=CAR, property_name="label", value="Automobile", previous_value="Car"),
        ],
        items=[
            LinkedItem(item=CAR_INHERIT_FROM_UPDATE, causes=[stated(0)]),
            LinkedItem(item=constraint(name="node.inherit_from.update", path=kind_path(CAR)), causes=[stated(0)]),
        ],
    ),
    CauseLinkerTestCase(
        name="element_add_states_the_add_of_its_relationship",
        operations=[element_add(kind=CAR, section=RELATIONSHIPS, element_name="owner", value=OWNER_DEFINITION)],
        items=[
            LinkedItem(
                item=constraint(name="node.relationship.add", path=relationship_path(kind=CAR, name="owner")),
                causes=[stated(0)],
            )
        ],
    ),
    CauseLinkerTestCase(
        name="element_remove_states_the_removal_of_its_attribute",
        operations=[element_remove(kind=CAR, section=ATTRIBUTES, element_name="color"), SERIAL_UNIQUE_SET],
        items=[
            LinkedItem(
                item=migration(name="node.attribute.remove", path=attribute_path(kind=CAR, name="color")),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=constraint(name="node.attribute.remove", path=attribute_path(kind=CAR, name="color")),
                causes=[stated(0)],
            ),
        ],
    ),
    CauseLinkerTestCase(
        name="update_of_a_property_that_the_linker_does_not_name_is_stated_by_the_operation_on_that_property",
        operations=[
            node_property(kind=CAR, property_name="description", value="A car", previous_value=None),
            COLOR_LABEL_SET,
        ],
        items=[
            LinkedItem(
                item=migration(name="node.description.update", path=node_path(kind=CAR, property_name="description")),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=constraint(
                    name="attribute.label.update",
                    path=attribute_path(kind=CAR, name="color", property_name="label"),
                ),
                causes=[stated(1)],
            ),
        ],
    ),
]


STATED_CAUSE_TEST_CASES: list[CauseLinkerTestCase] = [
    CauseLinkerTestCase(
        name="node_add_states_nothing",
        operations=[VEHICLE_ADDED],
        items=[
            LinkedItem(
                item=migration(
                    name="attribute.unique.update",
                    path=attribute_path(kind=VEHICLE, name="wheels", property_name="unique"),
                ),
                causes=[],
            )
        ],
    ),
    CauseLinkerTestCase(
        name="node_rename_states_the_name_and_the_namespace_of_its_kind",
        operations=[car_rename(name="Automobile", namespace="Fleet")],
        items=[
            LinkedItem(
                item=migration(name="node.name.update", path=node_path(kind=FLEET_AUTOMOBILE, property_name="name")),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=migration(
                    name="node.namespace.update", path=node_path(kind=FLEET_AUTOMOBILE, property_name="namespace")
                ),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=constraint(
                    name="node.generate_profile.update",
                    path=node_path(kind=FLEET_AUTOMOBILE, property_name="generate_profile"),
                ),
                causes=[],
            ),
        ],
    ),
    CauseLinkerTestCase(
        name="node_property_states_its_property",
        operations=[node_property(kind=CAR, property_name="generate_profile", value=False, previous_value=True)],
        items=[
            LinkedItem(
                item=constraint(
                    name="node.generate_profile.update", path=node_path(kind=CAR, property_name="generate_profile")
                ),
                causes=[stated(0)],
            )
        ],
    ),
    CauseLinkerTestCase(
        name="property_whose_name_extends_the_property_of_an_operation_is_not_nested_in_it",
        operations=[
            node_property(kind=CAR, property_name="display_label", value="{{ name__value }}", previous_value=None)
        ],
        items=[
            LinkedItem(
                item=constraint(
                    name="node.display_labels.update", path=node_path(kind=CAR, property_name="display_labels")
                ),
                causes=[],
            )
        ],
    ),
    CauseLinkerTestCase(
        name="element_property_states_its_property_of_its_element",
        operations=[COLOR_OPTIONAL_SET],
        items=[
            LinkedItem(
                item=migration(
                    name="attribute.optional.update",
                    path=attribute_path(kind=CAR, name="color", property_name="optional"),
                ),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=constraint(
                    name="attribute.optional.update",
                    path=attribute_path(kind=CAR, name="color", property_name="optional"),
                ),
                causes=[stated(0)],
            ),
            LinkedItem(item=COLOR_UNIQUE_UPDATE, causes=[]),
        ],
    ),
    CauseLinkerTestCase(
        name="element_property_on_parameters_states_each_parameter",
        operations=[SERIAL_PARAMETERS_SET],
        items=[
            LinkedItem(
                item=constraint(
                    name="attribute.parameters.regex.update",
                    path=attribute_path(kind=CAR, name="serial", property_name="parameters.regex"),
                ),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=constraint(
                    name="attribute.parameters.min_length.update",
                    path=attribute_path(kind=CAR, name="serial", property_name="parameters.min_length"),
                ),
                causes=[stated(0)],
            ),
        ],
    ),
    CauseLinkerTestCase(
        name="element_add_states_its_element_and_no_property_of_it",
        operations=[element_add(kind=CAR, section=ATTRIBUTES, element_name="serial", value=SERIAL_DEFINITION)],
        items=[
            LinkedItem(
                item=migration(name="node.attribute.add", path=attribute_path(kind=CAR, name="serial")),
                causes=[stated(0)],
            ),
            LinkedItem(item=SERIAL_UNIQUE_UPDATE, causes=[]),
        ],
    ),
    CauseLinkerTestCase(
        name="node_remove_states_its_kind_and_no_value_of_it",
        operations=[node_remove(CAR)],
        items=[
            LinkedItem(item=migration(name="node.remove", path=kind_path(CAR)), causes=[stated(0)]),
            LinkedItem(
                item=constraint(
                    name="node.generate_profile.update", path=node_path(kind=CAR, property_name="generate_profile")
                ),
                causes=[],
            ),
            LinkedItem(
                item=migration(name="node.attribute.remove", path=attribute_path(kind=CAR, name="color")),
                causes=[],
            ),
            LinkedItem(item=COLOR_UNIQUE_UPDATE, causes=[]),
        ],
    ),
    CauseLinkerTestCase(
        name="kind_property_and_element_property_of_the_same_name_state_only_their_own_value",
        operations=[
            node_property(kind=CAR, property_name="label", value="Automobile", previous_value="Car"),
            COLOR_LABEL_SET,
        ],
        items=[
            LinkedItem(
                item=constraint(name="node.label.update", path=node_path(kind=CAR, property_name="label")),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=constraint(
                    name="attribute.label.update", path=attribute_path(kind=CAR, name="color", property_name="label")
                ),
                causes=[stated(1)],
            ),
        ],
    ),
    CauseLinkerTestCase(
        name="attribute_and_relationship_of_the_same_name_state_only_their_own_values",
        operations=[
            attribute_property(
                kind=CAR, element_name="owner", property_name="optional", value=False, previous_value=True
            ),
            element_remove(kind=CAR, section=RELATIONSHIPS, element_name="owner"),
        ],
        items=[
            LinkedItem(
                item=constraint(
                    name="attribute.optional.update",
                    path=attribute_path(kind=CAR, name="owner", property_name="optional"),
                ),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=migration(name="node.relationship.remove", path=relationship_path(kind=CAR, name="owner")),
                causes=[stated(1)],
            ),
            LinkedItem(
                item=constraint(
                    name="relationship.optional.update",
                    path=relationship_path(kind=CAR, name="owner", property_name="optional"),
                ),
                causes=[],
            ),
            LinkedItem(
                item=migration(name="node.attribute.remove", path=attribute_path(kind=CAR, name="owner")),
                causes=[],
            ),
        ],
    ),
]


NAME_TRANSLATION_TEST_CASES: list[CauseLinkerTestCase] = [
    CauseLinkerTestCase(
        name="attribute_renamed_and_removed_in_one_load_keeps_its_name_before_the_load",
        operations=[
            attribute_property(
                kind=CAR, element_name="color", property_name="name", value="shade", previous_value="color"
            ),
            element_remove(kind=CAR, section=ATTRIBUTES, element_name="color"),
        ],
        items=[
            LinkedItem(
                item=migration(name="node.attribute.remove", path=attribute_path(kind=CAR, name="color")),
                causes=[stated(1)],
            ),
        ],
    ),
    CauseLinkerTestCase(
        name="relationship_renamed_and_a_new_relationship_added_under_the_freed_name",
        operations=[
            relationship_property(
                kind=CAR,
                element_name="owner",
                property_name="name",
                value="previous_owner",
                previous_value="owner",
            ),
            element_add(kind=CAR, section=RELATIONSHIPS, element_name="owner", value=OWNER_DEFINITION),
        ],
        items=[
            LinkedItem(
                item=constraint(
                    name="relationship.name.update",
                    path=relationship_path(kind=CAR, name="previous_owner", property_name="name"),
                ),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=constraint(name="node.relationship.add", path=relationship_path(kind=CAR, name="owner")),
                causes=[stated(1)],
            ),
        ],
    ),
    CauseLinkerTestCase(
        name="two_relationships_swap_their_names",
        operations=[
            relationship_property(
                kind=CAR,
                element_name="driver",
                property_name="optional",
                value=False,
                previous_value=True,
            ),
            relationship_property(
                kind=CAR,
                element_name="driver",
                property_name="name",
                value="owner",
                previous_value="driver",
            ),
            relationship_property(
                kind=CAR,
                element_name="owner",
                property_name="name",
                value="driver",
                previous_value="owner",
            ),
        ],
        items=[
            LinkedItem(
                item=constraint(
                    name="relationship.optional.update",
                    path=relationship_path(kind=CAR, name="owner", property_name="optional"),
                ),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=constraint(
                    name="relationship.name.update",
                    path=relationship_path(kind=CAR, name="owner", property_name="name"),
                ),
                causes=[stated(1)],
            ),
            LinkedItem(
                item=constraint(
                    name="relationship.name.update",
                    path=relationship_path(kind=CAR, name="driver", property_name="name"),
                ),
                causes=[stated(2)],
            ),
        ],
    ),
    CauseLinkerTestCase(
        name="relationship_removed_and_another_renamed_onto_its_name",
        operations=[
            element_remove(kind=CAR, section=RELATIONSHIPS, element_name="owner"),
            relationship_property(
                kind=CAR,
                element_name="driver",
                property_name="name",
                value="owner",
                previous_value="driver",
            ),
        ],
        items=[
            LinkedItem(
                item=migration(name="node.relationship.remove", path=relationship_path(kind=CAR, name="owner")),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=constraint(
                    name="relationship.name.update",
                    path=relationship_path(kind=CAR, name="owner", property_name="name"),
                ),
                causes=[stated(1)],
            ),
        ],
    ),
    CauseLinkerTestCase(
        name="kind_renamed_with_a_property_change_of_one_of_its_attributes",
        operations=[COLOR_OPTIONAL_SET, CAR_RENAMED],
        items=[
            LinkedItem(
                item=migration(
                    name="attribute.optional.update",
                    path=attribute_path(kind=AUTOMOBILE, name="color", property_name="optional"),
                ),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=migration(name="node.name.update", path=node_path(kind=AUTOMOBILE, property_name="name")),
                causes=[stated(1)],
            ),
        ],
    ),
    CauseLinkerTestCase(
        name="kind_and_one_of_its_attributes_renamed_in_one_load",
        operations=[
            COLOR_OPTIONAL_SET,
            attribute_property(
                kind=CAR,
                element_name="color",
                property_name="name",
                value="colour",
                previous_value="color",
            ),
            CAR_RENAMED,
        ],
        items=[
            LinkedItem(
                item=migration(
                    name="attribute.optional.update",
                    path=attribute_path(kind=AUTOMOBILE, name="colour", property_name="optional"),
                ),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=migration(
                    name="attribute.name.update",
                    path=attribute_path(kind=AUTOMOBILE, name="colour", property_name="name"),
                ),
                causes=[stated(1)],
            ),
            LinkedItem(
                item=migration(name="node.name.update", path=node_path(kind=AUTOMOBILE, property_name="name")),
                causes=[stated(2)],
            ),
        ],
    ),
    CauseLinkerTestCase(
        name="attribute_rename_keeps_the_name_of_the_relationship_of_the_same_name",
        operations=[
            attribute_property(
                kind=CAR, element_name="owner", property_name="name", value="keeper", previous_value="owner"
            ),
            relationship_property(
                kind=CAR, element_name="owner", property_name="optional", value=False, previous_value=True
            ),
        ],
        items=[
            LinkedItem(
                item=migration(
                    name="attribute.name.update", path=attribute_path(kind=CAR, name="keeper", property_name="name")
                ),
                causes=[stated(0)],
            ),
            LinkedItem(
                item=constraint(
                    name="relationship.optional.update",
                    path=relationship_path(kind=CAR, name="owner", property_name="optional"),
                ),
                causes=[stated(1)],
            ),
        ],
    ),
    CauseLinkerTestCase(
        name="kind_added_under_the_name_that_a_renamed_kind_freed",
        operations=[CAR_RENAMED, node_add(kind=CAR, node_type=SchemaOperationNodeType.NODE, value=CAR_DEFINITION)],
        derivations=[
            SchemaDerivation(
                derived=kind_ref(kind=CAR, property_name="human_friendly_id"),
                sources=(attribute_ref(kind=CAR, name="serial", property_name="unique"),),
            ),
            SchemaDerivation(
                derived=kind_ref(kind=AUTOMOBILE, property_name="human_friendly_id"),
                sources=(attribute_ref(kind=AUTOMOBILE, name="serial", property_name="unique"),),
            ),
        ],
        items=[
            LinkedItem(
                item=constraint(
                    name="node.human_friendly_id.update", path=node_path(kind=CAR, property_name="human_friendly_id")
                ),
                causes=[derived(1)],
            ),
            LinkedItem(
                item=constraint(
                    name="node.human_friendly_id.update",
                    path=node_path(kind=AUTOMOBILE, property_name="human_friendly_id"),
                ),
                causes=[],
            ),
        ],
    ),
]


DERIVED_CAUSE_TEST_CASES: list[CauseLinkerTestCase] = [
    CauseLinkerTestCase(
        name="derived_through_one_record",
        operations=[SERIAL_UNIQUE_SET],
        derivations=[SchemaDerivation(derived=SERIAL_CONSTRAINT, sources=(SERIAL_UNIQUE,))],
        items=[
            LinkedItem(item=SERIAL_UNIQUE_UPDATE, causes=[stated(0)]),
            LinkedItem(item=CAR_CONSTRAINTS_UPDATE, causes=[derived(0)]),
        ],
    ),
    CauseLinkerTestCase(
        name="derived_through_a_chain_of_two_records",
        operations=[SERIAL_UNIQUE_SET],
        derivations=[
            SchemaDerivation(derived=CAR_HUMAN_FRIENDLY_ID, sources=(SERIAL_UNIQUE,)),
            SchemaDerivation(derived=SERIAL_CONSTRAINT, sources=(CAR_HUMAN_FRIENDLY_ID,)),
        ],
        items=[LinkedItem(item=CAR_CONSTRAINTS_UPDATE, causes=[derived(0)])],
    ),
    CauseLinkerTestCase(
        name="derived_from_a_value_inside_an_added_attribute",
        operations=[element_add(kind=CAR, section=ATTRIBUTES, element_name="serial", value=SERIAL_DEFINITION)],
        derivations=[SchemaDerivation(derived=SERIAL_CONSTRAINT, sources=(SERIAL_UNIQUE,))],
        items=[
            LinkedItem(
                item=migration(name="node.attribute.add", path=attribute_path(kind=CAR, name="serial")),
                causes=[stated(0)],
            ),
            LinkedItem(item=CAR_CONSTRAINTS_UPDATE, causes=[derived(0)]),
        ],
    ),
    CauseLinkerTestCase(
        name="derived_from_a_value_inside_an_added_kind",
        operations=[VEHICLE_ADOPTED, VEHICLE_ADDED],
        derivations=[
            SchemaDerivation(
                derived=attribute_ref(kind=CAR, name="wheels"),
                sources=(
                    attribute_ref(kind=VEHICLE, name="wheels"),
                    kind_ref(kind=CAR, property_name="inherit_from", entry=VEHICLE),
                ),
            )
        ],
        items=[
            LinkedItem(
                item=migration(name="node.attribute.add", path=attribute_path(kind=CAR, name="wheels")),
                causes=[derived(0), derived(1)],
            ),
            LinkedItem(item=CAR_INHERIT_FROM_UPDATE, causes=[stated(0)]),
        ],
    ),
    CauseLinkerTestCase(
        name="derived_from_a_value_of_a_removed_kind",
        operations=[node_remove(VEHICLE)],
        derivations=[
            SchemaDerivation(
                derived=CAR_CONSTRAINTS, sources=(attribute_ref(kind=VEHICLE, name="serial"), CAR_INHERIT_FROM)
            )
        ],
        items=[LinkedItem(item=CAR_CONSTRAINTS_UPDATE, causes=[derived(0)])],
    ),
    CauseLinkerTestCase(
        name="derived_from_a_property_of_a_removed_attribute",
        operations=[element_remove(kind=VEHICLE, section=ATTRIBUTES, element_name="serial")],
        derivations=[
            SchemaDerivation(
                derived=CAR_CONSTRAINTS,
                sources=(attribute_ref(kind=VEHICLE, name="serial", property_name="unique"),),
            )
        ],
        items=[LinkedItem(item=CAR_CONSTRAINTS_UPDATE, causes=[derived(0)])],
    ),
    CauseLinkerTestCase(
        name="derived_from_the_name_of_a_renamed_kind",
        operations=[CAR_RENAMED],
        derivations=[
            SchemaDerivation(
                derived=SchemaValueRef(
                    kind=AUTOMOBILE,
                    path_type=SchemaPathType.RELATIONSHIP,
                    element_name="object_template",
                    property_name="peer",
                ),
                sources=(
                    kind_ref(kind=AUTOMOBILE, property_name="name"),
                    kind_ref(kind=AUTOMOBILE, property_name="namespace"),
                ),
            )
        ],
        items=[
            LinkedItem(
                item=constraint(
                    name="relationship.peer.update",
                    path=relationship_path(kind=AUTOMOBILE, name="object_template", property_name="peer"),
                ),
                causes=[derived(0)],
            )
        ],
    ),
    CauseLinkerTestCase(
        name="derived_from_an_element_property_that_a_kind_property_of_the_same_name_does_not_set",
        operations=[node_property(kind=CAR, property_name="label", value="Automobile", previous_value="Car")],
        derivations=[
            SchemaDerivation(
                derived=CAR_HUMAN_FRIENDLY_ID, sources=(attribute_ref(kind=CAR, name="color", property_name="label"),)
            )
        ],
        items=[
            LinkedItem(
                item=constraint(
                    name="node.human_friendly_id.update", path=node_path(kind=CAR, property_name="human_friendly_id")
                ),
                causes=[],
            )
        ],
    ),
    CauseLinkerTestCase(
        name="derived_from_a_parameter_that_an_operation_sets_with_its_parameters",
        operations=[SERIAL_PARAMETERS_SET],
        derivations=[
            SchemaDerivation(
                derived=attribute_ref(kind=CAR, name="serial", property_name="regex"),
                sources=(attribute_ref(kind=CAR, name="serial", property_name="parameters.regex"),),
            )
        ],
        items=[
            LinkedItem(
                item=constraint(
                    name="attribute.regex.update", path=attribute_path(kind=CAR, name="serial", property_name="regex")
                ),
                causes=[derived(0)],
            )
        ],
    ),
]


LIST_ENTRY_TEST_CASES: list[CauseLinkerTestCase] = [
    CauseLinkerTestCase(
        name="list_operation_sets_an_entry_in_its_value_only",
        operations=[
            node_property(
                kind=CAR,
                property_name="uniqueness_constraints",
                value=[["name__value"], ["serial__value"]],
                previous_value=[["name__value"]],
            )
        ],
        derivations=[SchemaDerivation(derived=SERIAL_UNIQUE, sources=(SERIAL_CONSTRAINT,))],
        items=[
            LinkedItem(item=SERIAL_UNIQUE_UPDATE, causes=[derived(0)]),
            LinkedItem(item=CAR_CONSTRAINTS_UPDATE, causes=[stated(0)]),
        ],
    ),
    CauseLinkerTestCase(
        name="list_operation_sets_an_entry_in_its_previous_value_only",
        operations=[
            node_property(
                kind=CAR,
                property_name="uniqueness_constraints",
                value=[["name__value"]],
                previous_value=[["name__value"], ["serial__value"]],
            )
        ],
        derivations=[SchemaDerivation(derived=SERIAL_UNIQUE, sources=(SERIAL_CONSTRAINT,))],
        items=[LinkedItem(item=SERIAL_UNIQUE_UPDATE, causes=[derived(0)])],
    ),
    CauseLinkerTestCase(
        name="list_operation_does_not_set_an_entry_in_both_of_its_values",
        operations=[
            node_property(
                kind=CAR,
                property_name="uniqueness_constraints",
                value=[["serial__value"], ["color__value"]],
                previous_value=[["serial__value"]],
            )
        ],
        derivations=[
            SchemaDerivation(derived=SERIAL_UNIQUE, sources=(SERIAL_CONSTRAINT,)),
            SchemaDerivation(derived=COLOR_UNIQUE, sources=(COLOR_CONSTRAINT,)),
        ],
        items=[
            LinkedItem(item=SERIAL_UNIQUE_UPDATE, causes=[]),
            LinkedItem(item=COLOR_UNIQUE_UPDATE, causes=[derived(0)]),
        ],
    ),
    CauseLinkerTestCase(
        name="list_operation_without_a_previous_value_sets_only_the_entries_of_its_value",
        operations=[
            node_property(kind=CAR, property_name="human_friendly_id", value=["name__value"], previous_value=None),
            node_property(
                kind=CAR, property_name="uniqueness_constraints", value=[["serial__value"]], previous_value=None
            ),
        ],
        derivations=[
            SchemaDerivation(derived=NAME_CONSTRAINT, sources=(CAR_HUMAN_FRIENDLY_ID,)),
            SchemaDerivation(derived=NAME_UNIQUE, sources=(NAME_CONSTRAINT,)),
            SchemaDerivation(derived=SERIAL_UNIQUE, sources=(SERIAL_CONSTRAINT,)),
        ],
        items=[
            LinkedItem(item=NAME_UNIQUE_UPDATE, causes=[derived(0)]),
            LinkedItem(item=SERIAL_UNIQUE_UPDATE, causes=[derived(1)]),
        ],
    ),
    CauseLinkerTestCase(
        name="list_operation_without_a_value_sets_only_the_entries_of_its_previous_value",
        operations=[
            node_property(
                kind=CAR, property_name="uniqueness_constraints", value=None, previous_value=[["serial__value"]]
            )
        ],
        derivations=[
            SchemaDerivation(derived=SERIAL_UNIQUE, sources=(SERIAL_CONSTRAINT,)),
            SchemaDerivation(derived=COLOR_UNIQUE, sources=(COLOR_CONSTRAINT,)),
        ],
        items=[
            LinkedItem(item=SERIAL_UNIQUE_UPDATE, causes=[derived(0)]),
            LinkedItem(item=COLOR_UNIQUE_UPDATE, causes=[]),
        ],
    ),
    CauseLinkerTestCase(
        name="list_operation_with_a_value_that_is_not_a_list_of_entries_sets_every_entry",
        operations=[
            node_property(
                kind=CAR,
                property_name="uniqueness_constraints",
                value=[["serial__value"]],
                previous_value=["color__value"],
            )
        ],
        derivations=[
            SchemaDerivation(derived=SERIAL_UNIQUE, sources=(SERIAL_CONSTRAINT,)),
            SchemaDerivation(derived=COLOR_UNIQUE, sources=(COLOR_CONSTRAINT,)),
        ],
        items=[
            LinkedItem(item=SERIAL_UNIQUE_UPDATE, causes=[derived(0)]),
            LinkedItem(item=COLOR_UNIQUE_UPDATE, causes=[derived(0)]),
        ],
    ),
    CauseLinkerTestCase(
        name="entry_of_a_constraint_is_read_whatever_the_order_of_its_paths",
        operations=[
            node_property(
                kind=CAR,
                property_name="uniqueness_constraints",
                value=[["serial__value", "name__value"]],
                previous_value=[],
            )
        ],
        derivations=[
            SchemaDerivation(
                derived=CAR_HUMAN_FRIENDLY_ID,
                sources=(
                    kind_ref(kind=CAR, property_name="uniqueness_constraints", entry="name__value,serial__value"),
                ),
            )
        ],
        items=[
            LinkedItem(
                item=constraint(
                    name="node.human_friendly_id.update", path=node_path(kind=CAR, property_name="human_friendly_id")
                ),
                causes=[derived(0)],
            )
        ],
    ),
    CauseLinkerTestCase(
        name="inherit_from_operation_sets_only_the_generics_that_it_adds_or_removes",
        operations=[
            node_property(kind=CAR, property_name="inherit_from", value=[VEHICLE, MACHINE], previous_value=[MACHINE])
        ],
        derivations=[
            SchemaDerivation(
                derived=attribute_ref(kind=CAR, name="wheels"),
                sources=(
                    attribute_ref(kind=VEHICLE, name="wheels"),
                    kind_ref(kind=CAR, property_name="inherit_from", entry=VEHICLE),
                ),
            ),
            SchemaDerivation(
                derived=attribute_ref(kind=CAR, name="power"),
                sources=(
                    attribute_ref(kind=MACHINE, name="power"),
                    kind_ref(kind=CAR, property_name="inherit_from", entry=MACHINE),
                ),
            ),
        ],
        items=[
            LinkedItem(
                item=migration(name="node.attribute.add", path=attribute_path(kind=CAR, name="wheels")),
                causes=[derived(0)],
            ),
            LinkedItem(
                item=migration(name="node.attribute.add", path=attribute_path(kind=CAR, name="power")), causes=[]
            ),
            LinkedItem(item=CAR_INHERIT_FROM_UPDATE, causes=[stated(0)]),
        ],
    ),
    CauseLinkerTestCase(
        name="source_without_an_entry_matches_a_record_of_one_entry",
        operations=[
            attribute_property(
                kind=VEHICLE,
                element_name="serial",
                property_name="unique",
                value=True,
                previous_value=False,
            )
        ],
        derivations=[
            SchemaDerivation(
                derived=kind_ref(kind=VEHICLE, property_name="uniqueness_constraints", entry="serial__value"),
                sources=(attribute_ref(kind=VEHICLE, name="serial", property_name="unique"),),
            ),
            SchemaDerivation(
                derived=CAR_CONSTRAINTS, sources=(kind_ref(kind=VEHICLE, property_name="uniqueness_constraints"),)
            ),
        ],
        items=[
            LinkedItem(item=CAR_CONSTRAINTS_UPDATE, causes=[derived(0)]),
            LinkedItem(
                item=constraint(
                    name="node.uniqueness_constraints.update",
                    path=node_path(kind=VEHICLE, property_name="uniqueness_constraints"),
                ),
                causes=[derived(0)],
            ),
        ],
    ),
    CauseLinkerTestCase(
        name="source_with_an_entry_matches_a_record_of_the_whole_list_and_no_record_of_another_entry",
        operations=[COLOR_UNIQUE_SET, VEHICLE_ADOPTED],
        derivations=[
            SchemaDerivation(derived=SERIAL_UNIQUE, sources=(SERIAL_CONSTRAINT,)),
            SchemaDerivation(derived=CAR_CONSTRAINTS, sources=(CAR_INHERIT_FROM,)),
            SchemaDerivation(derived=COLOR_CONSTRAINT, sources=(COLOR_UNIQUE,)),
        ],
        items=[LinkedItem(item=SERIAL_UNIQUE_UPDATE, causes=[derived(1)])],
    ),
]


SEARCH_TEST_CASES: list[CauseLinkerTestCase] = [
    CauseLinkerTestCase(
        name="loop_between_two_records_ends",
        operations=[
            node_property(kind=CAR, property_name="human_friendly_id", value=["serial__value"], previous_value=None)
        ],
        derivations=[
            SchemaDerivation(derived=CAR_HUMAN_FRIENDLY_ID, sources=(SERIAL_CONSTRAINT,)),
            SchemaDerivation(derived=SERIAL_CONSTRAINT, sources=(CAR_HUMAN_FRIENDLY_ID,)),
            SchemaDerivation(derived=COLOR_UNIQUE, sources=(COLOR_CONSTRAINT,)),
            SchemaDerivation(derived=COLOR_CONSTRAINT, sources=(COLOR_UNIQUE,)),
        ],
        items=[
            LinkedItem(item=CAR_CONSTRAINTS_UPDATE, causes=[derived(0)]),
            LinkedItem(item=COLOR_UNIQUE_UPDATE, causes=[]),
        ],
    ),
    CauseLinkerTestCase(
        name="operation_that_is_both_a_stated_and_a_derived_cause_is_kept_as_stated",
        operations=[SERIAL_UNIQUE_SET],
        derivations=[
            SchemaDerivation(derived=SERIAL_UNIQUE, sources=(SERIAL_CONSTRAINT,)),
            SchemaDerivation(derived=SERIAL_CONSTRAINT, sources=(SERIAL_UNIQUE,)),
        ],
        items=[LinkedItem(item=SERIAL_UNIQUE_UPDATE, causes=[stated(0)])],
    ),
    CauseLinkerTestCase(
        name="item_with_no_operation_and_no_record_has_no_cause",
        operations=[node_property(kind=VEHICLE, property_name="label", value="Vehicle", previous_value=None)],
        items=[
            LinkedItem(
                item=migration(
                    name="attribute.kind.update", path=attribute_path(kind=CAR, name="color", property_name="kind")
                ),
                causes=[],
            )
        ],
    ),
    CauseLinkerTestCase(
        name="causes_are_ordered_by_operation_position",
        operations=[
            node_property(kind=CAR, property_name="human_friendly_id", value=["serial__value"], previous_value=None),
            node_property(
                kind=CAR,
                property_name="uniqueness_constraints",
                value=[["name__value"], ["serial__value"]],
                previous_value=[["name__value"]],
            ),
            COLOR_UNIQUE_SET,
        ],
        derivations=[
            SchemaDerivation(derived=COLOR_CONSTRAINT, sources=(COLOR_UNIQUE,)),
            SchemaDerivation(derived=SERIAL_CONSTRAINT, sources=(CAR_HUMAN_FRIENDLY_ID,)),
        ],
        items=[LinkedItem(item=CAR_CONSTRAINTS_UPDATE, causes=[derived(0), stated(1), derived(2)])],
    ),
    CauseLinkerTestCase(
        name="causes_far_apart_in_a_long_load_are_ordered_by_operation_position",
        operations=[
            MACHINE_PART_LABEL_SETS[0],
            COLOR_UNIQUE_SET,
            *MACHINE_PART_LABEL_SETS[1:],
            node_property(
                kind=CAR,
                property_name="uniqueness_constraints",
                value=[["name__value"], ["serial__value"]],
                previous_value=[["name__value"]],
            ),
        ],
        derivations=[SchemaDerivation(derived=COLOR_CONSTRAINT, sources=(COLOR_UNIQUE,))],
        items=[LinkedItem(item=CAR_CONSTRAINTS_UPDATE, causes=[derived(position=1), stated(position=8)])],
    ),
]


def _assert_linked(test_case: CauseLinkerTestCase) -> None:
    validation = SchemaUpdateValidationResult(
        diff=SchemaDiff(),
        migrations=[entry.item for entry in test_case.items if isinstance(entry.item, SchemaUpdateMigrationInfo)],
        constraints=[entry.item for entry in test_case.items if isinstance(entry.item, SchemaUpdateConstraintInfo)],
    )

    result = SchemaCauseLinker().link(
        operations=test_case.operations, validation=validation, derivations=test_case.derivations
    )

    assert result.migrations == [
        entry.item.model_copy(update={"causes": entry.causes})
        for entry in test_case.items
        if isinstance(entry.item, SchemaUpdateMigrationInfo)
    ]
    assert result.constraints == [
        entry.item.model_copy(update={"causes": entry.causes})
        for entry in test_case.items
        if isinstance(entry.item, SchemaUpdateConstraintInfo)
    ]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in ITEM_TARGET_TEST_CASES])
def test_link_finds_the_value_that_each_item_acts_on(test_case: CauseLinkerTestCase) -> None:
    _assert_linked(test_case=test_case)


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in STATED_CAUSE_TEST_CASES])
def test_link_gives_the_operation_that_states_the_value_as_a_stated_cause(test_case: CauseLinkerTestCase) -> None:
    _assert_linked(test_case=test_case)


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in NAME_TRANSLATION_TEST_CASES])
def test_link_compares_the_names_after_the_load(test_case: CauseLinkerTestCase) -> None:
    _assert_linked(test_case=test_case)


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in DERIVED_CAUSE_TEST_CASES])
def test_link_gives_the_operation_that_sets_a_source_value_as_a_derived_cause(test_case: CauseLinkerTestCase) -> None:
    _assert_linked(test_case=test_case)


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in LIST_ENTRY_TEST_CASES])
def test_link_matches_one_entry_of_a_list_property(test_case: CauseLinkerTestCase) -> None:
    _assert_linked(test_case=test_case)


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in SEARCH_TEST_CASES])
def test_link_collects_each_operation_once_in_position_order(test_case: CauseLinkerTestCase) -> None:
    _assert_linked(test_case=test_case)


def test_link_returns_a_copy_that_keeps_the_other_fields_of_the_validation_result() -> None:
    serial_unique_path = attribute_path(kind=CAR, name="serial", property_name="unique")
    node_uuids = ["1b2c3d4e-0000-4000-8000-000000000001"]
    error = SchemaUpdateValidationError(
        path=attribute_path(kind=CAR, name="color", property_name="kind"),
        error=UpdateValidationErrorType.NOT_SUPPORTED,
    )
    diff = SchemaDiff(changed={CAR: HashableModelDiff()})
    validation = SchemaUpdateValidationResult(
        diff=diff,
        errors=[error],
        enforce_update_support=False,
        migrations=[SchemaUpdateMigrationInfo(migration_name="attribute.unique.update", path=serial_unique_path)],
        constraints=[
            SchemaUpdateConstraintInfo(
                constraint_name="attribute.unique.update", path=serial_unique_path, node_uuids=node_uuids
            )
        ],
    )

    result = SchemaCauseLinker().link(operations=[SERIAL_UNIQUE_SET], validation=validation, derivations=[])

    assert result.errors == [error]
    assert result.diff == diff
    assert result.enforce_update_support is False
    assert result.migrations == [
        SchemaUpdateMigrationInfo(migration_name="attribute.unique.update", path=serial_unique_path, causes=[stated(0)])
    ]
    assert result.constraints == [
        SchemaUpdateConstraintInfo(
            constraint_name="attribute.unique.update",
            path=serial_unique_path,
            node_uuids=node_uuids,
            causes=[stated(0)],
        )
    ]
    assert validation.migrations[0].causes == []
    assert validation.constraints[0].causes == []
