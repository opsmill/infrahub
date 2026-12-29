from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from structlog.testing import capture_logs

from infrahub.core.constants import SchemaPathType
from infrahub.core.models import SchemaItemCause, SchemaUpdateConstraintInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.enums import SchemaOperationNodeType, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.validation_refusal import ValidationRefusalRenderer
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData
from tests.unit.core.schema_change.helpers import derived, stated

if TYPE_CHECKING:
    from pydantic import JsonValue

DEVICE = "InfraDevice"
SWITCH = "InfraSwitch"
CIRCUIT = "InfraCircuit"
GENERIC = "InfraGeneric"

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
RELATIONSHIPS = SchemaOperationSection.RELATIONSHIPS

UNIQUE_ATTRIBUTE = "attribute.unique.update"
UNIQUENESS_CONSTRAINTS = "node.uniqueness_constraints.update"

FIRST_MESSAGE = "Node sw1 (InfraDevice: 17d2) is not compliant."
SECOND_MESSAGE = "Node sw2 (InfraDevice: 17d3) is not compliant."


def node_path(kind: str, property_name: str) -> SchemaPath:
    return SchemaPath(
        schema_kind=kind, path_type=SchemaPathType.NODE, field_name=property_name, property_name=property_name
    )


def attribute_path(kind: str, name: str, property_name: str) -> SchemaPath:
    return SchemaPath(
        schema_kind=kind, path_type=SchemaPathType.ATTRIBUTE, field_name=name, property_name=property_name
    )


def relationship_path(kind: str, name: str, property_name: str) -> SchemaPath:
    return SchemaPath(
        schema_kind=kind, path_type=SchemaPathType.RELATIONSHIP, field_name=name, property_name=property_name
    )


def constraint(name: str, path: SchemaPath, causes: list[SchemaItemCause]) -> SchemaUpdateConstraintInfo:
    return SchemaUpdateConstraintInfo(constraint_name=name, path=path, causes=causes)


def response(name: str, path: SchemaPath, messages: list[str]) -> SchemaValidatorPathResponseData:
    return SchemaValidatorPathResponseData(
        constraint_name=name,
        schema_path=path,
        violations=[
            SchemaViolation(
                node_id=f"node-{index}",
                node_kind=path.schema_kind,
                display_label=f"node {index}",
                full_display_label=f"node {index}",
                message=message,
            )
            for index, message in enumerate(messages)
        ],
    )


def node_property(kind: str, property_name: str, value: JsonValue) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.NODE_PROPERTY, kind=kind, property_name=property_name, value=value
    )


def element_property(
    kind: str, section: SchemaOperationSection, element_name: str, property_name: str, value: JsonValue
) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind=kind,
        section=section,
        element_name=element_name,
        property_name=property_name,
        value=value,
    )


def element_add(kind: str, section: SchemaOperationSection, element_name: str) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_ADD,
        kind=kind,
        section=section,
        element_name=element_name,
        value={"name": element_name},
    )


def element_remove(kind: str, section: SchemaOperationSection, element_name: str) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_REMOVE, kind=kind, section=section, element_name=element_name
    )


SERIAL_UNIQUE = element_property(
    kind=DEVICE, section=ATTRIBUTES, element_name="serial", property_name="unique", value=True
)
ROLE_UNIQUE = element_property(kind=DEVICE, section=ATTRIBUTES, element_name="role", property_name="unique", value=True)
NAME_CONSTRAINT = node_property(kind=DEVICE, property_name="uniqueness_constraints", value=[["name__value"]])
DEVICE_RENAMED = SchemaOperation(
    operation_type=SchemaOperationType.NODE_RENAME,
    kind=DEVICE,
    value={"name": "Switch", "namespace": "Infra"},
    previous_value={"name": "Device", "namespace": "Infra"},
)
SERIAL_RENAMED = element_property(
    kind=DEVICE, section=ATTRIBUTES, element_name="serial", property_name="name", value="sn"
)


def render_one(*, operations: list[SchemaOperation], validation: SchemaUpdateConstraintInfo) -> str | None:
    return ValidationRefusalRenderer().render(
        responses=[response(name=validation.constraint_name, path=validation.path, messages=[FIRST_MESSAGE])],
        constraints=[validation],
        operations=operations,
    )


@dataclass(frozen=True)
class RefusalLineTestCase:
    name: str
    operations: list[SchemaOperation]
    validation: SchemaUpdateConstraintInfo
    expected_line: str


REFUSAL_LINE_TEST_CASES: list[RefusalLineTestCase] = [
    RefusalLineTestCase(
        name="one_stated_cause_on_the_field_of_an_attribute",
        operations=[SERIAL_UNIQUE],
        validation=constraint(
            name=UNIQUE_ATTRIBUTE,
            path=attribute_path(kind=DEVICE, name="serial", property_name="unique"),
            causes=[stated(position=0)],
        ),
        expected_line=(
            "attribute.unique.update on InfraDevice.serial failed. "
            "Cause: the change of 'unique' on the attribute 'serial' of InfraDevice."
        ),
    ),
    RefusalLineTestCase(
        name="one_derived_cause_on_a_property_of_a_kind",
        operations=[SERIAL_UNIQUE],
        validation=constraint(
            name=UNIQUENESS_CONSTRAINTS,
            path=node_path(kind=DEVICE, property_name="uniqueness_constraints"),
            causes=[derived(position=0)],
        ),
        expected_line=(
            "node.uniqueness_constraints.update on InfraDevice failed. "
            "Cause: the change of 'unique' on the attribute 'serial' of InfraDevice (derived by schema processing)."
        ),
    ),
    RefusalLineTestCase(
        name="several_causes_in_the_order_that_the_validation_holds_them",
        operations=[NAME_CONSTRAINT, ROLE_UNIQUE],
        validation=constraint(
            name=UNIQUENESS_CONSTRAINTS,
            path=node_path(kind=DEVICE, property_name="uniqueness_constraints"),
            causes=[derived(position=1), stated(position=0)],
        ),
        expected_line=(
            "node.uniqueness_constraints.update on InfraDevice failed. "
            "Causes: the change of 'unique' on the attribute 'role' of InfraDevice (derived by schema processing); "
            "the change of 'uniqueness_constraints' on InfraDevice."
        ),
    ),
    RefusalLineTestCase(
        name="no_cause",
        operations=[node_property(kind=DEVICE, property_name="label", value="Device")],
        validation=constraint(
            name=UNIQUENESS_CONSTRAINTS, path=node_path(kind=DEVICE, property_name="uniqueness_constraints"), causes=[]
        ),
        expected_line=(
            "node.uniqueness_constraints.update on InfraDevice failed. No cause is recorded for this validation."
        ),
    ),
    RefusalLineTestCase(
        name="inherit_from_target_whose_path_names_only_the_kind",
        operations=[node_property(kind=DEVICE, property_name="inherit_from", value=["InfraGeneric"])],
        validation=constraint(
            name="node.inherit_from.update",
            path=SchemaPath(schema_kind=DEVICE, path_type=SchemaPathType.NODE),
            causes=[stated(position=0)],
        ),
        expected_line=(
            "node.inherit_from.update on InfraDevice failed. Cause: the change of 'inherit_from' on InfraDevice."
        ),
    ),
    RefusalLineTestCase(
        name="target_of_the_field_of_a_relationship",
        operations=[
            element_property(
                kind=DEVICE, section=RELATIONSHIPS, element_name="site", property_name="optional", value=False
            )
        ],
        validation=constraint(
            name="relationship.optional.update",
            path=relationship_path(kind=DEVICE, name="site", property_name="optional"),
            causes=[stated(position=0)],
        ),
        expected_line=(
            "relationship.optional.update on InfraDevice.site failed. "
            "Cause: the change of 'optional' on the relationship 'site' of InfraDevice."
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in REFUSAL_LINE_TEST_CASES])
def test_the_line_of_a_failed_validation_names_its_target_and_its_causes(test_case: RefusalLineTestCase) -> None:
    refusal = render_one(operations=test_case.operations, validation=test_case.validation)

    assert refusal == f"{test_case.expected_line}\n{FIRST_MESSAGE}"


NAMES_AFTER_THE_LOAD_TEST_CASES: list[RefusalLineTestCase] = [
    RefusalLineTestCase(
        name="attribute_renamed_and_another_property_of_it_changed",
        operations=[
            SERIAL_RENAMED,
            element_property(
                kind=DEVICE, section=ATTRIBUTES, element_name="serial", property_name="optional", value=False
            ),
        ],
        validation=constraint(
            name="attribute.optional.update",
            path=attribute_path(kind=DEVICE, name="sn", property_name="optional"),
            causes=[stated(position=1)],
        ),
        expected_line=(
            "attribute.optional.update on InfraDevice.sn failed. "
            "Cause: the change of 'optional' on the attribute 'sn' of InfraDevice."
        ),
    ),
    RefusalLineTestCase(
        name="kind_renamed_and_its_uniqueness_constraints_changed",
        operations=[DEVICE_RENAMED, NAME_CONSTRAINT],
        validation=constraint(
            name=UNIQUENESS_CONSTRAINTS,
            path=node_path(kind=SWITCH, property_name="uniqueness_constraints"),
            causes=[stated(position=1)],
        ),
        expected_line=(
            "node.uniqueness_constraints.update on InfraSwitch failed. "
            "Cause: the change of 'uniqueness_constraints' on InfraSwitch."
        ),
    ),
    RefusalLineTestCase(
        name="kind_rename_names_the_kind_before_and_after",
        operations=[DEVICE_RENAMED],
        validation=constraint(
            name="node.name.update", path=node_path(kind=SWITCH, property_name="name"), causes=[stated(position=0)]
        ),
        expected_line="node.name.update on InfraSwitch failed. Cause: the rename of InfraDevice to InfraSwitch.",
    ),
    RefusalLineTestCase(
        name="attribute_rename_names_the_attribute_before_and_after",
        operations=[SERIAL_RENAMED],
        validation=constraint(
            name="attribute.name.update",
            path=attribute_path(kind=DEVICE, name="sn", property_name="name"),
            causes=[stated(position=0)],
        ),
        expected_line=(
            "attribute.name.update on InfraDevice.sn failed. "
            "Cause: the rename of the attribute 'serial' of InfraDevice to 'sn'."
        ),
    ),
    RefusalLineTestCase(
        name="attribute_rename_on_a_renamed_kind_names_the_kind_after",
        operations=[DEVICE_RENAMED, SERIAL_RENAMED],
        validation=constraint(
            name="attribute.name.update",
            path=attribute_path(kind=SWITCH, name="sn", property_name="name"),
            causes=[stated(position=1)],
        ),
        expected_line=(
            "attribute.name.update on InfraSwitch.sn failed. "
            "Cause: the rename of the attribute 'serial' of InfraSwitch to 'sn'."
        ),
    ),
    RefusalLineTestCase(
        name="attribute_added_to_a_renamed_kind",
        operations=[DEVICE_RENAMED, element_add(kind=DEVICE, section=ATTRIBUTES, element_name="serial")],
        validation=constraint(
            name="node.attribute.add",
            path=SchemaPath(schema_kind=SWITCH, path_type=SchemaPathType.ATTRIBUTE, field_name="serial"),
            causes=[stated(position=1)],
        ),
        expected_line=(
            "node.attribute.add on InfraSwitch.serial failed. Cause: the added attribute 'serial' of InfraSwitch."
        ),
    ),
    RefusalLineTestCase(
        name="removed_relationship_of_a_renamed_kind_keeps_its_name",
        operations=[DEVICE_RENAMED, element_remove(kind=DEVICE, section=RELATIONSHIPS, element_name="site")],
        validation=constraint(
            name="node.relationship.remove",
            path=SchemaPath(schema_kind=SWITCH, path_type=SchemaPathType.RELATIONSHIP, field_name="site"),
            causes=[stated(position=1)],
        ),
        expected_line=(
            "node.relationship.remove on InfraSwitch.site failed. "
            "Cause: the removed relationship 'site' of InfraSwitch."
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in NAMES_AFTER_THE_LOAD_TEST_CASES])
def test_the_causes_name_each_kind_and_element_by_its_name_after_the_load(test_case: RefusalLineTestCase) -> None:
    refusal = render_one(operations=test_case.operations, validation=test_case.validation)

    assert refusal == f"{test_case.expected_line}\n{FIRST_MESSAGE}"


@dataclass(frozen=True)
class OperationPhraseTestCase:
    name: str
    operation: SchemaOperation
    expected_phrase: str


OPERATION_PHRASE_TEST_CASES: list[OperationPhraseTestCase] = [
    OperationPhraseTestCase(
        name="node_add_of_a_node",
        operation=SchemaOperation(
            operation_type=SchemaOperationType.NODE_ADD,
            kind=DEVICE,
            node_type=SchemaOperationNodeType.NODE,
            value={"name": "Device", "namespace": "Infra"},
        ),
        expected_phrase="the added node InfraDevice",
    ),
    OperationPhraseTestCase(
        name="node_add_of_a_generic",
        operation=SchemaOperation(
            operation_type=SchemaOperationType.NODE_ADD,
            kind=GENERIC,
            node_type=SchemaOperationNodeType.GENERIC,
            value={"name": "Generic", "namespace": "Infra"},
        ),
        expected_phrase="the added generic InfraGeneric",
    ),
    OperationPhraseTestCase(
        name="node_remove",
        operation=SchemaOperation(operation_type=SchemaOperationType.NODE_REMOVE, kind=DEVICE),
        expected_phrase="the removal of InfraDevice",
    ),
    OperationPhraseTestCase(
        name="node_rename",
        operation=DEVICE_RENAMED,
        expected_phrase="the rename of InfraDevice to InfraSwitch",
    ),
    OperationPhraseTestCase(
        name="node_property",
        operation=node_property(kind=DEVICE, property_name="human_friendly_id", value=["serial__value"]),
        expected_phrase="the change of 'human_friendly_id' on InfraDevice",
    ),
    OperationPhraseTestCase(
        name="element_add_of_an_attribute",
        operation=element_add(kind=DEVICE, section=ATTRIBUTES, element_name="serial"),
        expected_phrase="the added attribute 'serial' of InfraDevice",
    ),
    OperationPhraseTestCase(
        name="element_add_of_a_relationship",
        operation=element_add(kind=DEVICE, section=RELATIONSHIPS, element_name="site"),
        expected_phrase="the added relationship 'site' of InfraDevice",
    ),
    OperationPhraseTestCase(
        name="element_remove_of_an_attribute",
        operation=element_remove(kind=DEVICE, section=ATTRIBUTES, element_name="serial"),
        expected_phrase="the removed attribute 'serial' of InfraDevice",
    ),
    OperationPhraseTestCase(
        name="element_remove_of_a_relationship",
        operation=element_remove(kind=DEVICE, section=RELATIONSHIPS, element_name="site"),
        expected_phrase="the removed relationship 'site' of InfraDevice",
    ),
    OperationPhraseTestCase(
        name="element_property_of_an_attribute",
        operation=SERIAL_UNIQUE,
        expected_phrase="the change of 'unique' on the attribute 'serial' of InfraDevice",
    ),
    OperationPhraseTestCase(
        name="element_property_of_a_relationship",
        operation=element_property(
            kind=DEVICE, section=RELATIONSHIPS, element_name="site", property_name="cardinality", value="many"
        ),
        expected_phrase="the change of 'cardinality' on the relationship 'site' of InfraDevice",
    ),
    OperationPhraseTestCase(
        name="element_property_on_the_name_of_an_attribute",
        operation=SERIAL_RENAMED,
        expected_phrase="the rename of the attribute 'serial' of InfraDevice to 'sn'",
    ),
    OperationPhraseTestCase(
        name="element_property_on_the_name_of_a_relationship",
        operation=element_property(
            kind=DEVICE, section=RELATIONSHIPS, element_name="site", property_name="name", value="location"
        ),
        expected_phrase="the rename of the relationship 'site' of InfraDevice to 'location'",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in OPERATION_PHRASE_TEST_CASES])
def test_the_line_names_each_type_of_operation_by_its_phrase(test_case: OperationPhraseTestCase) -> None:
    refusal = render_one(
        operations=[test_case.operation],
        validation=constraint(
            name=UNIQUENESS_CONSTRAINTS,
            path=node_path(kind=DEVICE, property_name="uniqueness_constraints"),
            causes=[stated(position=0)],
        ),
    )

    assert refusal == (
        f"node.uniqueness_constraints.update on InfraDevice failed. Cause: {test_case.expected_phrase}.\n"
        f"{FIRST_MESSAGE}"
    )


SERIAL_UNIQUE_PATH = attribute_path(kind=DEVICE, name="serial", property_name="unique")
DEVICE_CONSTRAINTS_PATH = node_path(kind=DEVICE, property_name="uniqueness_constraints")
CIRCUIT_CONSTRAINTS_PATH = node_path(kind=CIRCUIT, property_name="uniqueness_constraints")
CODE_MIN_LENGTH_PATH = attribute_path(kind=DEVICE, name="code", property_name="min_length")
CODE_MAX_LENGTH_PATH = attribute_path(kind=DEVICE, name="code", property_name="max_length")
SERIAL_PATH = SchemaPath(schema_kind=DEVICE, path_type=SchemaPathType.ATTRIBUTE, field_name="serial")

LENGTH_VALIDATION = "attribute.length.update"
"""One validation name for two properties, so that only the property name orders their blocks."""

ATTRIBUTE_ADD = "node.attribute.add"
ATTRIBUTE_REMOVE = "node.attribute.remove"

BLOCK_OPERATIONS = [
    SERIAL_UNIQUE,
    element_property(kind=DEVICE, section=ATTRIBUTES, element_name="code", property_name="min_length", value=3),
    element_property(kind=DEVICE, section=ATTRIBUTES, element_name="code", property_name="max_length", value=32),
    element_remove(kind=DEVICE, section=ATTRIBUTES, element_name="serial"),
    element_add(kind=DEVICE, section=ATTRIBUTES, element_name="serial"),
]
"""A load that removes `serial` and adds an attribute with the same name, which gives two validations one path."""

BLOCK_CONSTRAINTS = [
    constraint(name=UNIQUE_ATTRIBUTE, path=SERIAL_UNIQUE_PATH, causes=[stated(position=0)]),
    constraint(name=UNIQUENESS_CONSTRAINTS, path=DEVICE_CONSTRAINTS_PATH, causes=[derived(position=0)]),
    constraint(name=UNIQUENESS_CONSTRAINTS, path=CIRCUIT_CONSTRAINTS_PATH, causes=[]),
    constraint(name=LENGTH_VALIDATION, path=CODE_MIN_LENGTH_PATH, causes=[stated(position=1)]),
    constraint(name=LENGTH_VALIDATION, path=CODE_MAX_LENGTH_PATH, causes=[stated(position=2)]),
    constraint(name=ATTRIBUTE_REMOVE, path=SERIAL_PATH, causes=[stated(position=3)]),
    constraint(name=ATTRIBUTE_ADD, path=SERIAL_PATH, causes=[stated(position=4)]),
]


@dataclass(frozen=True)
class RefusalBlocksTestCase:
    name: str
    responses: list[SchemaValidatorPathResponseData]
    expected_refusal: str | None


REFUSAL_BLOCKS_TEST_CASES: list[RefusalBlocksTestCase] = [
    RefusalBlocksTestCase(
        name="two_failed_validations_ordered_by_field_name",
        responses=[
            response(
                name=UNIQUENESS_CONSTRAINTS, path=DEVICE_CONSTRAINTS_PATH, messages=[FIRST_MESSAGE, SECOND_MESSAGE]
            ),
            response(name=UNIQUE_ATTRIBUTE, path=SERIAL_UNIQUE_PATH, messages=[FIRST_MESSAGE, SECOND_MESSAGE]),
        ],
        expected_refusal=(
            "attribute.unique.update on InfraDevice.serial failed. "
            "Cause: the change of 'unique' on the attribute 'serial' of InfraDevice.\n"
            "Node sw1 (InfraDevice: 17d2) is not compliant.,\n"
            "Node sw2 (InfraDevice: 17d3) is not compliant.\n"
            "node.uniqueness_constraints.update on InfraDevice failed. "
            "Cause: the change of 'unique' on the attribute 'serial' of InfraDevice (derived by schema processing).\n"
            "Node sw1 (InfraDevice: 17d2) is not compliant.,\n"
            "Node sw2 (InfraDevice: 17d3) is not compliant."
        ),
    ),
    RefusalBlocksTestCase(
        name="failed_validations_ordered_by_kind_first",
        responses=[
            response(name=UNIQUE_ATTRIBUTE, path=SERIAL_UNIQUE_PATH, messages=[FIRST_MESSAGE]),
            response(name=UNIQUENESS_CONSTRAINTS, path=CIRCUIT_CONSTRAINTS_PATH, messages=[SECOND_MESSAGE]),
        ],
        expected_refusal=(
            "node.uniqueness_constraints.update on InfraCircuit failed. No cause is recorded for this validation.\n"
            "Node sw2 (InfraDevice: 17d3) is not compliant.\n"
            "attribute.unique.update on InfraDevice.serial failed. "
            "Cause: the change of 'unique' on the attribute 'serial' of InfraDevice.\n"
            "Node sw1 (InfraDevice: 17d2) is not compliant."
        ),
    ),
    RefusalBlocksTestCase(
        name="failed_validations_of_one_field_ordered_by_property_name",
        responses=[
            response(name=LENGTH_VALIDATION, path=CODE_MIN_LENGTH_PATH, messages=[FIRST_MESSAGE]),
            response(name=LENGTH_VALIDATION, path=CODE_MAX_LENGTH_PATH, messages=[SECOND_MESSAGE]),
        ],
        expected_refusal=(
            "attribute.length.update on InfraDevice.code failed. "
            "Cause: the change of 'max_length' on the attribute 'code' of InfraDevice.\n"
            "Node sw2 (InfraDevice: 17d3) is not compliant.\n"
            "attribute.length.update on InfraDevice.code failed. "
            "Cause: the change of 'min_length' on the attribute 'code' of InfraDevice.\n"
            "Node sw1 (InfraDevice: 17d2) is not compliant."
        ),
    ),
    RefusalBlocksTestCase(
        name="failed_validations_of_one_path_ordered_by_validation_name",
        responses=[
            response(name=ATTRIBUTE_REMOVE, path=SERIAL_PATH, messages=[FIRST_MESSAGE]),
            response(name=ATTRIBUTE_ADD, path=SERIAL_PATH, messages=[SECOND_MESSAGE]),
        ],
        expected_refusal=(
            "node.attribute.add on InfraDevice.serial failed. Cause: the added attribute 'serial' of InfraDevice.\n"
            "Node sw2 (InfraDevice: 17d3) is not compliant.\n"
            "node.attribute.remove on InfraDevice.serial failed. "
            "Cause: the removed attribute 'serial' of InfraDevice.\n"
            "Node sw1 (InfraDevice: 17d2) is not compliant."
        ),
    ),
    RefusalBlocksTestCase(
        name="a_response_with_no_violation_gives_no_block",
        responses=[
            response(name=UNIQUE_ATTRIBUTE, path=SERIAL_UNIQUE_PATH, messages=[]),
            response(name=UNIQUENESS_CONSTRAINTS, path=DEVICE_CONSTRAINTS_PATH, messages=[FIRST_MESSAGE]),
        ],
        expected_refusal=(
            "node.uniqueness_constraints.update on InfraDevice failed. "
            "Cause: the change of 'unique' on the attribute 'serial' of InfraDevice (derived by schema processing).\n"
            "Node sw1 (InfraDevice: 17d2) is not compliant."
        ),
    ),
    RefusalBlocksTestCase(
        name="a_response_with_an_error_and_no_violation_gives_its_line_and_the_error",
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name=UNIQUE_ATTRIBUTE,
                schema_path=SERIAL_UNIQUE_PATH,
                error="The checker could not read the nodes",
            ),
            response(name=UNIQUENESS_CONSTRAINTS, path=DEVICE_CONSTRAINTS_PATH, messages=[]),
        ],
        expected_refusal=(
            "attribute.unique.update on InfraDevice.serial failed. "
            "Cause: the change of 'unique' on the attribute 'serial' of InfraDevice.\n"
            "The checker could not read the nodes"
        ),
    ),
    RefusalBlocksTestCase(
        name="no_refusal_when_no_response_holds_a_violation",
        responses=[
            response(name=UNIQUE_ATTRIBUTE, path=SERIAL_UNIQUE_PATH, messages=[]),
            response(name=UNIQUENESS_CONSTRAINTS, path=DEVICE_CONSTRAINTS_PATH, messages=[]),
        ],
        expected_refusal=None,
    ),
    RefusalBlocksTestCase(name="no_refusal_without_a_response", responses=[], expected_refusal=None),
]


@pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in REFUSAL_BLOCKS_TEST_CASES])
def test_each_failed_validation_is_a_block_of_its_line_and_its_messages(test_case: RefusalBlocksTestCase) -> None:
    refusal = ValidationRefusalRenderer().render(
        responses=test_case.responses, constraints=BLOCK_CONSTRAINTS, operations=BLOCK_OPERATIONS
    )

    assert refusal == test_case.expected_refusal


def test_a_response_takes_the_causes_of_the_validation_with_its_name_and_its_schema_path() -> None:
    role_unique_path = attribute_path(kind=DEVICE, name="role", property_name="unique")
    serial_optional_path = attribute_path(kind=DEVICE, name="serial", property_name="optional")
    serial_optional = element_property(
        kind=DEVICE, section=ATTRIBUTES, element_name="serial", property_name="optional", value=False
    )

    refusal = ValidationRefusalRenderer().render(
        responses=[response(name=UNIQUE_ATTRIBUTE, path=role_unique_path, messages=[FIRST_MESSAGE])],
        constraints=[
            constraint(name=UNIQUE_ATTRIBUTE, path=SERIAL_UNIQUE_PATH, causes=[stated(position=0)]),
            constraint(name="attribute.optional.update", path=serial_optional_path, causes=[stated(position=2)]),
            constraint(name=UNIQUE_ATTRIBUTE, path=role_unique_path, causes=[stated(position=1)]),
        ],
        operations=[SERIAL_UNIQUE, ROLE_UNIQUE, serial_optional],
    )

    assert refusal == (
        "attribute.unique.update on InfraDevice.role failed. "
        "Cause: the change of 'unique' on the attribute 'role' of InfraDevice.\n"
        "Node sw1 (InfraDevice: 17d2) is not compliant."
    )


UNMATCHED_RESPONSE_EVENT = "A failed validation matches no validation of the schema candidate"


def test_a_failed_response_that_matches_no_validation_has_no_cause_and_logs_a_warning() -> None:
    with capture_logs() as logs:
        refusal = ValidationRefusalRenderer().render(
            responses=[
                response(name=UNIQUENESS_CONSTRAINTS, path=CIRCUIT_CONSTRAINTS_PATH, messages=[FIRST_MESSAGE]),
                response(name=UNIQUENESS_CONSTRAINTS, path=DEVICE_CONSTRAINTS_PATH, messages=[SECOND_MESSAGE]),
            ],
            constraints=[constraint(name=UNIQUENESS_CONSTRAINTS, path=DEVICE_CONSTRAINTS_PATH, causes=[])],
            operations=[SERIAL_UNIQUE],
        )

    assert refusal == (
        "node.uniqueness_constraints.update on InfraCircuit failed. No cause is recorded for this validation.\n"
        "Node sw1 (InfraDevice: 17d2) is not compliant.\n"
        "node.uniqueness_constraints.update on InfraDevice failed. No cause is recorded for this validation.\n"
        "Node sw2 (InfraDevice: 17d3) is not compliant."
    )
    assert logs == [
        {
            "event": UNMATCHED_RESPONSE_EVENT,
            "log_level": "warning",
            "validation_name": "node.uniqueness_constraints.update",
            "schema_path": "schema/InfraCircuit/uniqueness_constraints",
        }
    ]
