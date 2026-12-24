from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeInvalidOperationReason,
    SchemaChangeLeftOutReason,
    SchemaChangeMigrationCountUnknownReason,
    SchemaChangeMigrationStatus,
    SchemaChangeSource,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
    SchemaOperationNodeType,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.models import (
    SchemaChange,
    SchemaChangeApplication,
    SchemaChangeImpact,
    SchemaChangeMigration,
    SchemaChangeOperation,
    SchemaChangeStep,
    SchemaChangeValidation,
    SchemaChangeValidationSummary,
    StagedOperationProblem,
    StoredLeftOutOperation,
)
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.record_serializer import SchemaChangeRecordSerializer

if TYPE_CHECKING:
    from infrahub.core.query import CypherValue

UUID = "18a2cd5c-3f0b-4c41-9d3e-6a1d7c2b9e10"
SCHEMA_CHANGE_ID = "18a2cd5b-9c1e-4f7a-8b2d-5e6f7a8b9c0d"
CREATED_AT = "2026-11-18T10:00:00.000000Z"
UPDATED_AT = "2026-11-18T10:05:00.000000Z"
BRANCHED_FROM = "2026-11-17T08:00:00.000000Z"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
FIRST_FAILING_NODE_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
SECOND_FAILING_NODE_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
LEFT_OUT_OPERATIONS = (
    '[{"position": 1, "operation": {"operation_type": "element_remove", "kind": "TestCar", '
    '"section": "attributes", "element_name": "color"}, "reason": "already_removed_on_default_branch"}]'
)
LEFT_OUT_OPERATION_RECORDS = (
    StoredLeftOutOperation(
        position=1,
        operation=SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_REMOVE,
            kind="TestCar",
            section=SchemaOperationSection.ATTRIBUTES,
            element_name="color",
        ),
        reason=SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_DEFAULT_BRANCH,
    ),
)

RUNNING_SCHEMA_CHANGE = SchemaChange(
    uuid=UUID,
    branch="main",
    status=SchemaChangeStatus.RUNNING,
    source=SchemaChangeSource.USER,
    summary="testcar_color_update",
    format_version=1,
    created_at=CREATED_AT,
    created_by=USER_ID,
    updated_at=UPDATED_AT,
    updated_by=USER_ID,
)
RUNNING_SCHEMA_CHANGE_PROPERTIES: dict[str, CypherValue] = {
    "uuid": UUID,
    "branch": "main",
    "status": "running",
    "source": "user",
    "summary": "testcar_color_update",
    "format_version": 1,
    "created_at": CREATED_AT,
    "created_by": USER_ID,
    "updated_at": UPDATED_AT,
    "updated_by": USER_ID,
}


def _element_property(**values: object) -> SchemaOperation:
    return SchemaOperation.model_validate(
        {
            "operation_type": SchemaOperationType.ELEMENT_PROPERTY,
            "kind": "TestCar",
            "section": SchemaOperationSection.ATTRIBUTES,
            "element_name": "color",
            "property_name": "label",
            **values,
        }
    )


def test_schema_change_without_version_has_no_version_and_no_applied_at_property() -> None:
    serializer = SchemaChangeRecordSerializer()

    assert serializer.schema_change_to_properties(record=RUNNING_SCHEMA_CHANGE) == RUNNING_SCHEMA_CHANGE_PROPERTIES
    assert (
        serializer.schema_change_from_properties(properties=RUNNING_SCHEMA_CHANGE_PROPERTIES) == RUNNING_SCHEMA_CHANGE
    )


def test_schema_change_without_source_property_reads_as_user() -> None:
    serializer = SchemaChangeRecordSerializer()
    properties = {key: value for key, value in RUNNING_SCHEMA_CHANGE_PROPERTIES.items() if key != "source"}

    assert serializer.schema_change_from_properties(properties=properties).source == SchemaChangeSource.USER


def test_core_schema_update_source_round_trips() -> None:
    serializer = SchemaChangeRecordSerializer()
    record = replace(RUNNING_SCHEMA_CHANGE, source=SchemaChangeSource.CORE_SCHEMA_UPDATE)
    properties: dict[str, CypherValue] = {**RUNNING_SCHEMA_CHANGE_PROPERTIES, "source": "core_schema_update"}

    assert serializer.schema_change_to_properties(record=record) == properties
    assert serializer.schema_change_from_properties(properties=properties) == record


def test_applied_schema_change_keeps_its_version_and_applied_at() -> None:
    serializer = SchemaChangeRecordSerializer()
    properties: dict[str, CypherValue] = {
        **RUNNING_SCHEMA_CHANGE_PROPERTIES,
        "status": "applied",
        "version": 3,
        "applied_at": UPDATED_AT,
    }

    record = serializer.schema_change_from_properties(properties=properties)

    assert record == SchemaChange(
        uuid=UUID,
        branch="main",
        status=SchemaChangeStatus.APPLIED,
        source=SchemaChangeSource.USER,
        summary="testcar_color_update",
        format_version=1,
        created_at=CREATED_AT,
        created_by=USER_ID,
        updated_at=UPDATED_AT,
        updated_by=USER_ID,
        version=3,
        applied_at=UPDATED_AT,
    )
    assert serializer.schema_change_to_properties(record=record) == properties


@dataclass(frozen=True)
class OperationValueCase:
    name: str
    operation: SchemaOperation
    expected_properties: dict[str, CypherValue]
    """The properties of the value and the previous value only."""


OPERATION_VALUE_CASES = [
    OperationValueCase(
        name="json_null_value_and_no_previous_value",
        operation=_element_property(value=None),
        expected_properties={"value": "null"},
    ),
    OperationValueCase(
        name="no_value_and_json_null_previous_value",
        operation=_element_property(previous_value=None),
        expected_properties={"previous_value": "null"},
    ),
    OperationValueCase(name="neither_value_is_set", operation=_element_property(), expected_properties={}),
    OperationValueCase(
        name="the_text_null_is_a_json_text",
        operation=_element_property(value="NULL", previous_value="Color"),
        expected_properties={"value": '"NULL"', "previous_value": '"Color"'},
    ),
    OperationValueCase(
        name="list_and_object_values",
        operation=_element_property(value=["red", "blue"], previous_value={"regex": "^[a-z]+$"}),
        expected_properties={"value": '["red", "blue"]', "previous_value": '{"regex": "^[a-z]+$"}'},
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in OPERATION_VALUE_CASES])
def test_operation_value_is_json_text_and_a_value_not_set_is_a_missing_property(test_case: OperationValueCase) -> None:
    serializer = SchemaChangeRecordSerializer()
    record = serializer.operation_to_record(
        uuid=UUID, position=2, operation=test_case.operation, created_at=CREATED_AT, created_by=USER_ID
    )

    expected: dict[str, CypherValue] = {
        "uuid": UUID,
        "position": 2,
        "operation_type": "element_property",
        "kind": "TestCar",
        "section": "attributes",
        "element_name": "color",
        "property_name": "label",
        "created_at": CREATED_AT,
        "created_by": USER_ID,
        **test_case.expected_properties,
    }
    assert serializer.operation_to_properties(record=record) == expected
    read_back = serializer.operation_from_properties(properties=expected)
    assert read_back == record
    operation = serializer.record_to_operation(record=read_back)
    assert operation == test_case.operation
    assert (operation.has_value, operation.has_previous_value) == (
        test_case.operation.has_value,
        test_case.operation.has_previous_value,
    )


def test_node_add_operation_keeps_its_node_type_and_has_no_section_property() -> None:
    serializer = SchemaChangeRecordSerializer()
    operation = SchemaOperation(
        operation_type=SchemaOperationType.NODE_ADD,
        kind="TestBoat",
        node_type=SchemaOperationNodeType.GENERIC,
        value={"name": "Boat", "namespace": "Test"},
    )
    record = serializer.operation_to_record(
        uuid=UUID, position=0, operation=operation, created_at=CREATED_AT, created_by=USER_ID
    )

    expected: dict[str, CypherValue] = {
        "uuid": UUID,
        "position": 0,
        "operation_type": "node_add",
        "kind": "TestBoat",
        "node_type": "generic",
        "value": '{"name": "Boat", "namespace": "Test"}',
        "created_at": CREATED_AT,
        "created_by": USER_ID,
    }
    assert serializer.operation_to_properties(record=record) == expected
    assert serializer.record_to_operation(record=serializer.operation_from_properties(properties=expected)) == operation


def _removal_properties(position: int, element_name: str) -> dict[str, CypherValue]:
    return {
        "uuid": UUID,
        "position": position,
        "operation_type": "element_remove",
        "kind": "TestCar",
        "section": "attributes",
        "element_name": element_name,
        "created_at": CREATED_AT,
        "created_by": USER_ID,
    }


def _removal(element_name: str) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_REMOVE,
        kind="TestCar",
        section=SchemaOperationSection.ATTRIBUTES,
        element_name=element_name,
    )


def test_operations_of_a_schema_change_are_read_in_the_order_of_their_positions() -> None:
    operations = SchemaChangeRecordSerializer().operations_from_properties(
        schema_change_id=UUID,
        properties=[
            _removal_properties(position=0, element_name="color"),
            _removal_properties(position=1, element_name="name"),
        ],
    )

    assert operations == (_removal(element_name="color"), _removal(element_name="name"))


@dataclass(frozen=True)
class OperationPositionsCase:
    name: str
    positions: tuple[int, ...]
    message: str


OPERATION_POSITIONS_CASES: list[OperationPositionsCase] = [
    OperationPositionsCase(
        name="positions_out_of_order",
        positions=(1, 0),
        message=f"The operations of the schema change {UUID} are at the positions [1, 0], not 0 to 1 in order",
    ),
    OperationPositionsCase(
        name="position_missing",
        positions=(0, 2),
        message=f"The operations of the schema change {UUID} are at the positions [0, 2], not 0 to 1 in order",
    ),
    OperationPositionsCase(
        name="position_repeated",
        positions=(0, 0),
        message=f"The operations of the schema change {UUID} are at the positions [0, 0], not 0 to 1 in order",
    ),
    OperationPositionsCase(
        name="first_position_is_not_0",
        positions=(1,),
        message=f"The operations of the schema change {UUID} are at the positions [1], not 0 to 0 in order",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in OPERATION_POSITIONS_CASES])
def test_operations_of_a_schema_change_that_are_not_at_the_positions_0_to_their_number_in_order_raise(
    test_case: OperationPositionsCase,
) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(test_case.message)}$"):
        SchemaChangeRecordSerializer().operations_from_properties(
            schema_change_id=UUID,
            properties=[
                _removal_properties(position=position, element_name=f"field{index}")
                for index, position in enumerate(test_case.positions)
            ],
        )


@dataclass(frozen=True)
class ApplicationCase:
    name: str
    record: SchemaChangeApplication
    properties: dict[str, CypherValue]


APPLICATION_PROPERTIES: dict[str, CypherValue] = {
    "uuid": UUID,
    "target_branch": "branch1",
    "at": CREATED_AT,
    "created_at": CREATED_AT,
    "created_by": USER_ID,
    "updated_at": UPDATED_AT,
    "updated_by": USER_ID,
}

APPLICATION_CASES = [
    ApplicationCase(
        name="without_error",
        record=SchemaChangeApplication(
            uuid=UUID,
            target_branch="branch1",
            application_type=SchemaChangeApplicationType.LOAD,
            status=SchemaChangeApplicationStatus.APPLIED,
            at=CREATED_AT,
            created_at=CREATED_AT,
            created_by=USER_ID,
            updated_at=UPDATED_AT,
            updated_by=USER_ID,
        ),
        properties={**APPLICATION_PROPERTIES, "application_type": "load", "status": "applied"},
    ),
    ApplicationCase(
        name="with_the_text_null_as_error",
        record=SchemaChangeApplication(
            uuid=UUID,
            target_branch="branch1",
            application_type=SchemaChangeApplicationType.LOAD,
            status=SchemaChangeApplicationStatus.FAILED,
            at=CREATED_AT,
            created_at=CREATED_AT,
            created_by=USER_ID,
            updated_at=UPDATED_AT,
            updated_by=USER_ID,
            error="NULL",
        ),
        properties={**APPLICATION_PROPERTIES, "application_type": "load", "status": "failed", "error": "NULL"},
    ),
    ApplicationCase(
        name="refused_merge_with_its_source_branch",
        record=SchemaChangeApplication(
            uuid=UUID,
            target_branch="main",
            application_type=SchemaChangeApplicationType.MERGE,
            source_branch="branch1",
            status=SchemaChangeApplicationStatus.REFUSED,
            at=CREATED_AT,
            created_at=CREATED_AT,
            created_by=USER_ID,
            updated_at=UPDATED_AT,
            updated_by=USER_ID,
            error="The schema change 00002_testcar_color_update cannot be applied",
        ),
        properties={
            **APPLICATION_PROPERTIES,
            "target_branch": "main",
            "application_type": "merge",
            "source_branch": "branch1",
            "status": "refused",
            "error": "The schema change 00002_testcar_color_update cannot be applied",
        },
    ),
    ApplicationCase(
        name="rebase_with_the_branched_from_before_it",
        record=SchemaChangeApplication(
            uuid=UUID,
            target_branch="branch1",
            application_type=SchemaChangeApplicationType.REBASE,
            branched_from=BRANCHED_FROM,
            status=SchemaChangeApplicationStatus.RUNNING,
            at=CREATED_AT,
            created_at=CREATED_AT,
            created_by=USER_ID,
            updated_at=UPDATED_AT,
            updated_by=USER_ID,
        ),
        properties={
            **APPLICATION_PROPERTIES,
            "application_type": "rebase",
            "branched_from": BRANCHED_FROM,
            "status": "running",
        },
    ),
    ApplicationCase(
        name="apply_with_the_time_the_schema_of_the_branch_last_changed_before_it",
        record=SchemaChangeApplication(
            uuid=UUID,
            target_branch="branch1",
            application_type=SchemaChangeApplicationType.APPLY,
            status=SchemaChangeApplicationStatus.RUNNING,
            at=CREATED_AT,
            created_at=CREATED_AT,
            created_by=USER_ID,
            updated_at=UPDATED_AT,
            updated_by=USER_ID,
            branch_schema_changed_at=BRANCHED_FROM,
        ),
        properties={
            **APPLICATION_PROPERTIES,
            "application_type": "apply",
            "status": "running",
            "branch_schema_changed_at": BRANCHED_FROM,
        },
    ),
    ApplicationCase(
        name="apply_without_the_time_the_schema_of_the_branch_last_changed",
        record=SchemaChangeApplication(
            uuid=UUID,
            target_branch="branch1",
            application_type=SchemaChangeApplicationType.APPLY,
            status=SchemaChangeApplicationStatus.REFUSED,
            at=CREATED_AT,
            created_at=CREATED_AT,
            created_by=USER_ID,
            updated_at=UPDATED_AT,
            updated_by=USER_ID,
            error="The staged schema change holds an operation that is not valid",
        ),
        properties={
            **APPLICATION_PROPERTIES,
            "application_type": "apply",
            "status": "refused",
            "error": "The staged schema change holds an operation that is not valid",
        },
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in APPLICATION_CASES])
def test_application_round_trips_through_its_properties(test_case: ApplicationCase) -> None:
    serializer = SchemaChangeRecordSerializer()

    assert serializer.application_to_properties(record=test_case.record) == test_case.properties
    assert serializer.application_from_properties(properties=test_case.properties) == test_case.record


@dataclass(frozen=True)
class InvalidPropertiesCase:
    name: str
    properties: dict[str, CypherValue]
    error: str


@dataclass(frozen=True)
class StepCase:
    name: str
    record: SchemaChangeStep
    properties: dict[str, CypherValue]


STEP_PROPERTIES: dict[str, CypherValue] = {
    "uuid": UUID,
    "summary": "testcar_color_update",
    "source_schema_change_id": SCHEMA_CHANGE_ID,
    "created_at": CREATED_AT,
    "updated_at": UPDATED_AT,
}

STEP_CASES: list[StepCase] = [
    StepCase(
        name="running_step_of_a_load_with_its_timestamp",
        record=SchemaChangeStep(
            uuid=UUID,
            position=0,
            direction=SchemaChangeStepDirection.DIRECT,
            status=SchemaChangeStepStatus.RUNNING,
            at=CREATED_AT,
            summary="testcar_color_update",
            source_schema_change_id=SCHEMA_CHANGE_ID,
            left_out_operations=(),
            created_at=CREATED_AT,
            updated_at=UPDATED_AT,
        ),
        properties={
            **STEP_PROPERTIES,
            "position": 0,
            "direction": "direct",
            "status": "running",
            "at": CREATED_AT,
            "left_out_operations": "[]",
        },
    ),
    StepCase(
        name="waiting_step_without_timestamp",
        record=SchemaChangeStep(
            uuid=UUID,
            position=3,
            direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
            status=SchemaChangeStepStatus.WAITING,
            summary="testcar_color_update",
            source_schema_change_id=SCHEMA_CHANGE_ID,
            left_out_operations=(),
            created_at=CREATED_AT,
            updated_at=UPDATED_AT,
        ),
        properties={
            **STEP_PROPERTIES,
            "position": 3,
            "direction": "default_on_branch",
            "status": "waiting",
            "left_out_operations": "[]",
        },
    ),
    StepCase(
        name="step_that_cannot_be_applied_with_the_text_null_as_error",
        record=SchemaChangeStep(
            uuid=UUID,
            position=1,
            direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
            status=SchemaChangeStepStatus.CONFLICT,
            summary="testcar_color_update",
            source_schema_change_id=SCHEMA_CHANGE_ID,
            left_out_operations=(),
            error="NULL",
            created_at=CREATED_AT,
            updated_at=UPDATED_AT,
        ),
        properties={
            **STEP_PROPERTIES,
            "position": 1,
            "direction": "branch_on_default",
            "status": "conflict",
            "left_out_operations": "[]",
            "error": "NULL",
        },
    ),
    StepCase(
        name="skipped_step_with_its_left_out_operations_stored_as_one_json_text",
        record=SchemaChangeStep(
            uuid=UUID,
            position=2,
            direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
            status=SchemaChangeStepStatus.SKIPPED,
            summary="testcar_color_update",
            source_schema_change_id=SCHEMA_CHANGE_ID,
            left_out_operations=LEFT_OUT_OPERATION_RECORDS,
            created_at=CREATED_AT,
            updated_at=UPDATED_AT,
        ),
        properties={
            **STEP_PROPERTIES,
            "position": 2,
            "direction": "branch_on_default",
            "status": "skipped",
            "left_out_operations": LEFT_OUT_OPERATIONS,
        },
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in STEP_CASES])
def test_step_round_trips_through_its_properties(test_case: StepCase) -> None:
    serializer = SchemaChangeRecordSerializer()

    assert serializer.step_to_properties(record=test_case.record) == test_case.properties
    assert serializer.step_from_properties(properties=test_case.properties) == test_case.record


INVALID_STEP_CASES: list[InvalidPropertiesCase] = [
    InvalidPropertiesCase(
        name="left_out_operations_not_set",
        properties={
            **STEP_PROPERTIES,
            "position": 0,
            "direction": "direct",
            "status": "running",
        },
        error=r"^The property left_out_operations of a SchemaChangeStep is not set$",
    ),
    InvalidPropertiesCase(
        name="left_out_operations_that_are_a_list",
        properties={
            **STEP_PROPERTIES,
            "position": 0,
            "direction": "direct",
            "status": "running",
            "left_out_operations": [],
        },
        error=r"^The property left_out_operations of a SchemaChangeStep is not a text$",
    ),
    InvalidPropertiesCase(
        name="left_out_operations_whose_text_is_not_a_json_list",
        properties={
            **STEP_PROPERTIES,
            "position": 0,
            "direction": "direct",
            "status": "running",
            "left_out_operations": "{}",
        },
        error=r"^The left-out operations of a SchemaChangeStep are not a list$",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INVALID_STEP_CASES])
def test_step_from_invalid_properties_raises(test_case: InvalidPropertiesCase) -> None:
    with pytest.raises(ValueError, match=test_case.error):
        SchemaChangeRecordSerializer().step_from_properties(properties=test_case.properties)


@dataclass(frozen=True)
class LeftOutOperationsCase:
    name: str
    text: str
    expected: tuple[StoredLeftOutOperation, ...]


LEFT_OUT_OPERATIONS_CASES: list[LeftOutOperationsCase] = [
    LeftOutOperationsCase(name="step_that_applies_every_operation", text="[]", expected=()),
    LeftOutOperationsCase(
        name="operation_without_value", text=LEFT_OUT_OPERATIONS, expected=LEFT_OUT_OPERATION_RECORDS
    ),
    LeftOutOperationsCase(
        name="operations_with_a_text_a_null_and_a_definition_as_values_in_the_stored_order",
        text=(
            '[{"position": 3, "operation": {"operation_type": "element_property", "kind": "TestCar", '
            '"section": "attributes", "element_name": "color", "property_name": "label", "value": "NULL", '
            '"previous_value": null}, "reason": "conflict_resolved_for_branch"}, '
            '{"position": 0, "operation": {"operation_type": "node_add", "kind": "TestBoat", "node_type": "node", '
            '"value": {"name": "Boat", "namespace": "Test"}}, '
            '"reason": "already_exists_on_branch"}]'
        ),
        expected=(
            StoredLeftOutOperation(
                position=3,
                operation=SchemaOperation(
                    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
                    kind="TestCar",
                    section=SchemaOperationSection.ATTRIBUTES,
                    element_name="color",
                    property_name="label",
                    value="NULL",
                    previous_value=None,
                ),
                reason=SchemaChangeLeftOutReason.CONFLICT_RESOLVED_FOR_BRANCH,
            ),
            StoredLeftOutOperation(
                position=0,
                operation=SchemaOperation(
                    operation_type=SchemaOperationType.NODE_ADD,
                    kind="TestBoat",
                    node_type=SchemaOperationNodeType.NODE,
                    value={"name": "Boat", "namespace": "Test"},
                ),
                reason=SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_BRANCH,
            ),
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in LEFT_OUT_OPERATIONS_CASES])
def test_left_out_operations_are_read_from_the_json_text_of_a_step(test_case: LeftOutOperationsCase) -> None:
    assert SchemaChangeRecordSerializer().left_out_operations_from_text(text=test_case.text) == test_case.expected


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in LEFT_OUT_OPERATIONS_CASES])
def test_left_out_operations_are_written_as_the_json_text_that_a_step_stores(test_case: LeftOutOperationsCase) -> None:
    assert SchemaChangeRecordSerializer().left_out_operations_to_text(left_out=test_case.expected) == test_case.text


@dataclass(frozen=True)
class InvalidLeftOutOperationsCase:
    name: str
    text: str
    error: str


INVALID_LEFT_OUT_OPERATIONS_CASES: list[InvalidLeftOutOperationsCase] = [
    InvalidLeftOutOperationsCase(
        name="text_that_is_not_a_list",
        text='{"position": 0}',
        error=r"^The left-out operations of a SchemaChangeStep are not a list$",
    ),
    InvalidLeftOutOperationsCase(
        name="entry_that_is_not_a_mapping",
        text='["already_exists_on_branch"]',
        error=r"^A left-out operation of a SchemaChangeStep is not a mapping$",
    ),
    InvalidLeftOutOperationsCase(
        name="entry_without_position",
        text='[{"operation": {"operation_type": "node_remove", "kind": "TestCar"}, "reason": "removed_on_branch"}]',
        error=r"^The position of a left-out operation of a SchemaChangeStep is not an integer$",
    ),
    InvalidLeftOutOperationsCase(
        name="entry_without_operation",
        text='[{"position": 0, "reason": "removed_on_branch"}]',
        error=r"^The operation of a left-out operation of a SchemaChangeStep is not a mapping$",
    ),
    InvalidLeftOutOperationsCase(
        name="entry_without_reason",
        text='[{"position": 0, "operation": {"operation_type": "node_remove", "kind": "TestCar"}}]',
        error=r"^The reason of a left-out operation of a SchemaChangeStep is not a text$",
    ),
    InvalidLeftOutOperationsCase(
        name="operation_without_the_field_that_its_type_requires",
        text=(
            '[{"position": 0, "operation": {"operation_type": "node_property", "kind": "TestCar"}, '
            '"reason": "removed_on_branch"}]'
        ),
        error=r"Operation node_property requires 'property_name'",
    ),
    InvalidLeftOutOperationsCase(
        name="reason_that_is_not_a_left_out_reason",
        text='[{"position": 0, "operation": {"operation_type": "node_remove", "kind": "TestCar"}, "reason": "lost"}]',
        error=r"^'lost' is not a valid SchemaChangeLeftOutReason$",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INVALID_LEFT_OUT_OPERATIONS_CASES])
def test_left_out_operations_from_invalid_text_raise(test_case: InvalidLeftOutOperationsCase) -> None:
    with pytest.raises(ValueError, match=test_case.error):
        SchemaChangeRecordSerializer().left_out_operations_from_text(text=test_case.text)


@dataclass(frozen=True)
class ValidationCase:
    name: str
    record: SchemaChangeValidation
    properties: dict[str, CypherValue]
    summary: SchemaChangeValidationSummary


VALIDATION_PROPERTIES: dict[str, CypherValue] = {
    "uuid": UUID,
    "position": 2,
    "constraint_name": "attribute.optional.update",
    "path_type": "attribute",
    "schema_kind": "TestCar",
    "field_name": "color",
    "property_name": "optional",
    "created_at": CREATED_AT,
}
FAILING_NODE_PROPERTIES = ("failing_node_ids", "failing_node_details")

VALIDATION_CASES: list[ValidationCase] = [
    ValidationCase(
        name="passed_validation_with_a_total_of_zero_and_two_empty_lists",
        record=SchemaChangeValidation(
            uuid=UUID,
            position=2,
            constraint_name="attribute.optional.update",
            path_type=SchemaPathType.ATTRIBUTE,
            schema_kind="TestCar",
            field_name="color",
            property_name="optional",
            result=SchemaChangeValidationResult.PASSED,
            failing_nodes_total=0,
            failing_node_ids=(),
            failing_node_details=(),
            created_at=CREATED_AT,
        ),
        properties={
            **VALIDATION_PROPERTIES,
            "result": "passed",
            "failing_nodes_total": 0,
            "failing_node_ids": [],
            "failing_node_details": [],
        },
        summary=SchemaChangeValidationSummary(
            uuid=UUID,
            position=2,
            constraint_name="attribute.optional.update",
            path_type=SchemaPathType.ATTRIBUTE,
            schema_kind="TestCar",
            field_name="color",
            property_name="optional",
            result=SchemaChangeValidationResult.PASSED,
            failing_nodes_total=0,
            created_at=CREATED_AT,
        ),
    ),
    ValidationCase(
        name="failed_validation_with_more_failing_nodes_than_stored_and_an_empty_detail",
        record=SchemaChangeValidation(
            uuid=UUID,
            position=2,
            constraint_name="attribute.optional.update",
            path_type=SchemaPathType.ATTRIBUTE,
            schema_kind="TestCar",
            field_name="color",
            property_name="optional",
            result=SchemaChangeValidationResult.FAILED,
            failing_nodes_total=3,
            failing_node_ids=(FIRST_FAILING_NODE_ID, SECOND_FAILING_NODE_ID),
            failing_node_details=("The attribute color has no value", ""),
            created_at=CREATED_AT,
        ),
        properties={
            **VALIDATION_PROPERTIES,
            "result": "failed",
            "failing_nodes_total": 3,
            "failing_node_ids": [FIRST_FAILING_NODE_ID, SECOND_FAILING_NODE_ID],
            "failing_node_details": ["The attribute color has no value", ""],
        },
        summary=SchemaChangeValidationSummary(
            uuid=UUID,
            position=2,
            constraint_name="attribute.optional.update",
            path_type=SchemaPathType.ATTRIBUTE,
            schema_kind="TestCar",
            field_name="color",
            property_name="optional",
            result=SchemaChangeValidationResult.FAILED,
            failing_nodes_total=3,
            created_at=CREATED_AT,
        ),
    ),
    ValidationCase(
        name="validation_that_could_not_run_with_the_text_null_as_error",
        record=SchemaChangeValidation(
            uuid=UUID,
            position=0,
            constraint_name="node.uniqueness_constraints.update",
            path_type=SchemaPathType.NODE,
            schema_kind="TestCar",
            result=SchemaChangeValidationResult.ERROR,
            error="NULL",
            failing_nodes_total=0,
            failing_node_ids=(),
            failing_node_details=(),
            created_at=CREATED_AT,
        ),
        properties={
            "uuid": UUID,
            "position": 0,
            "constraint_name": "node.uniqueness_constraints.update",
            "path_type": "node",
            "schema_kind": "TestCar",
            "result": "error",
            "error": "NULL",
            "failing_nodes_total": 0,
            "failing_node_ids": [],
            "failing_node_details": [],
            "created_at": CREATED_AT,
        },
        summary=SchemaChangeValidationSummary(
            uuid=UUID,
            position=0,
            constraint_name="node.uniqueness_constraints.update",
            path_type=SchemaPathType.NODE,
            schema_kind="TestCar",
            result=SchemaChangeValidationResult.ERROR,
            error="NULL",
            failing_nodes_total=0,
            created_at=CREATED_AT,
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in VALIDATION_CASES])
def test_validation_is_stored_as_its_properties(test_case: ValidationCase) -> None:
    serializer = SchemaChangeRecordSerializer()

    assert serializer.validation_to_properties(record=test_case.record) == test_case.properties


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in VALIDATION_CASES])
def test_validation_summary_is_read_from_the_properties_without_the_failing_nodes(test_case: ValidationCase) -> None:
    properties = {key: value for key, value in test_case.properties.items() if key not in FAILING_NODE_PROPERTIES}

    summary = SchemaChangeRecordSerializer().validation_summary_from_properties(properties=properties)

    assert summary == test_case.summary


def test_validation_summary_without_its_total_of_failing_nodes_raises() -> None:
    properties: dict[str, CypherValue] = {**VALIDATION_PROPERTIES, "result": "failed"}

    with pytest.raises(ValueError, match=r"^The property failing_nodes_total of a SchemaChangeValidation is not set$"):
        SchemaChangeRecordSerializer().validation_summary_from_properties(properties=properties)


@dataclass(frozen=True)
class ImpactCase:
    name: str
    record: SchemaChangeImpact
    properties: dict[str, CypherValue]


SCHEMA_HASH = "0f343b0931126a20f133d67c2b018a3b"
DEFAULT_SCHEMA_HASH = "d1f194fa15779a456d2bf57051a59d07"
IMPACT_PROPERTIES: dict[str, CypherValue] = {
    "uuid": UUID,
    "impact_type": "before_merge",
    "branch": "branch1",
    "status": "done",
    "calculated_at": CREATED_AT,
    "calculated_by": USER_ID,
    "branched_from": BRANCHED_FROM,
    "schema_hash": SCHEMA_HASH,
    "default_branch_schema_hash": DEFAULT_SCHEMA_HASH,
    "resolutions_hash": "d41d8cd98f00b204e9800998ecf8427e",
    "invalid_operations": "[]",
}
STAGED_IMPACT_PROPERTIES: dict[str, CypherValue] = {
    "uuid": UUID,
    "impact_type": "staged",
    "branch": "branch1",
    "calculated_at": CREATED_AT,
    "calculated_by": USER_ID,
    "resolutions_hash": "d41d8cd98f00b204e9800998ecf8427e",
    "refusals": [],
}
TASK_ID = "6f1c2d3e-4a5b-4c6d-8e7f-9a0b1c2d3e4f"
INVALID_OPERATIONS = (
    StagedOperationProblem(position=0, reason=SchemaChangeInvalidOperationReason.ELEMENT_REMOVED, current_value=None),
    StagedOperationProblem(position=2, reason=SchemaChangeInvalidOperationReason.VALUE_CHANGED, current_value="red"),
    StagedOperationProblem(
        position=3,
        reason=SchemaChangeInvalidOperationReason.ELEMENT_EXISTS,
        current_value={"name": "color", "kind": "Text", "optional": True},
    ),
)
INVALID_OPERATIONS_TEXT = (
    '[{"position": 0, "reason": "element_removed", "current_value": null}, '
    '{"position": 2, "reason": "value_changed", "current_value": "red"}, '
    '{"position": 3, "reason": "element_exists", '
    '"current_value": {"name": "color", "kind": "Text", "optional": true}}]'
)

IMPACT_CASES: list[ImpactCase] = [
    ImpactCase(
        name="with_the_version_of_both_branches_and_no_refusal",
        record=SchemaChangeImpact(
            uuid=UUID,
            impact_type=SchemaChangeImpactType.BEFORE_MERGE,
            branch="branch1",
            status=SchemaChangeImpactStatus.DONE,
            calculated_at=CREATED_AT,
            calculated_by=USER_ID,
            branch_version=4,
            default_branch_version=3,
            branched_from=BRANCHED_FROM,
            schema_hash=SCHEMA_HASH,
            default_branch_schema_hash=DEFAULT_SCHEMA_HASH,
            resolutions_hash="d41d8cd98f00b204e9800998ecf8427e",
            refusals=(),
        ),
        properties={**IMPACT_PROPERTIES, "branch_version": 4, "default_branch_version": 3, "refusals": []},
    ),
    ImpactCase(
        name="without_version_and_with_the_refusals_in_order",
        record=SchemaChangeImpact(
            uuid=UUID,
            impact_type=SchemaChangeImpactType.BEFORE_MERGE,
            branch="branch1",
            status=SchemaChangeImpactStatus.DONE,
            calculated_at=CREATED_AT,
            calculated_by=USER_ID,
            branched_from=BRANCHED_FROM,
            schema_hash=SCHEMA_HASH,
            default_branch_schema_hash=DEFAULT_SCHEMA_HASH,
            resolutions_hash="d41d8cd98f00b204e9800998ecf8427e",
            refusals=("The branch changed a value of the renamed attribute color", "NULL"),
        ),
        properties={
            **IMPACT_PROPERTIES,
            "refusals": ["The branch changed a value of the renamed attribute color", "NULL"],
        },
    ),
    ImpactCase(
        name="failed_with_its_error_and_the_task_of_the_calculation",
        record=SchemaChangeImpact(
            uuid=UUID,
            impact_type=SchemaChangeImpactType.STAGED,
            branch="branch1",
            status=SchemaChangeImpactStatus.FAILED,
            calculated_at=CREATED_AT,
            calculated_by=USER_ID,
            resolutions_hash="d41d8cd98f00b204e9800998ecf8427e",
            refusals=(),
            error="NULL",
            task_id=TASK_ID,
        ),
        properties={
            **STAGED_IMPACT_PROPERTIES,
            "status": "failed",
            "error": "NULL",
            "task_id": TASK_ID,
            "invalid_operations": "[]",
        },
    ),
    ImpactCase(
        name="done_with_the_schema_hash",
        record=SchemaChangeImpact(
            uuid=UUID,
            impact_type=SchemaChangeImpactType.STAGED,
            branch="branch1",
            status=SchemaChangeImpactStatus.DONE,
            calculated_at=CREATED_AT,
            calculated_by=USER_ID,
            resolutions_hash="d41d8cd98f00b204e9800998ecf8427e",
            refusals=(),
            branched_from=BRANCHED_FROM,
            task_id=TASK_ID,
            schema_hash=SCHEMA_HASH,
        ),
        properties={
            **STAGED_IMPACT_PROPERTIES,
            "status": "done",
            "branched_from": BRANCHED_FROM,
            "task_id": TASK_ID,
            "schema_hash": SCHEMA_HASH,
            "invalid_operations": "[]",
        },
    ),
    ImpactCase(
        name="done_with_invalid_operations",
        record=SchemaChangeImpact(
            uuid=UUID,
            impact_type=SchemaChangeImpactType.STAGED,
            branch="branch1",
            status=SchemaChangeImpactStatus.DONE,
            calculated_at=CREATED_AT,
            calculated_by=USER_ID,
            resolutions_hash="d41d8cd98f00b204e9800998ecf8427e",
            refusals=(),
            branched_from=BRANCHED_FROM,
            schema_hash=SCHEMA_HASH,
            invalid_operations=INVALID_OPERATIONS,
        ),
        properties={
            **STAGED_IMPACT_PROPERTIES,
            "status": "done",
            "branched_from": BRANCHED_FROM,
            "schema_hash": SCHEMA_HASH,
            "invalid_operations": INVALID_OPERATIONS_TEXT,
        },
    ),
    ImpactCase(
        name="done_with_a_schema_error",
        record=SchemaChangeImpact(
            uuid=UUID,
            impact_type=SchemaChangeImpactType.STAGED,
            branch="branch1",
            status=SchemaChangeImpactStatus.DONE,
            calculated_at=CREATED_AT,
            calculated_by=USER_ID,
            resolutions_hash="d41d8cd98f00b204e9800998ecf8427e",
            refusals=(),
            branched_from=BRANCHED_FROM,
            schema_hash=SCHEMA_HASH,
            schema_error="The kind TestCar has no attribute named colour",
        ),
        properties={
            **STAGED_IMPACT_PROPERTIES,
            "status": "done",
            "branched_from": BRANCHED_FROM,
            "schema_hash": SCHEMA_HASH,
            "invalid_operations": "[]",
            "schema_error": "The kind TestCar has no attribute named colour",
        },
    ),
    ImpactCase(
        name="running_with_no_field_of_a_calculation",
        record=SchemaChangeImpact(
            uuid=UUID,
            impact_type=SchemaChangeImpactType.STAGED,
            branch="branch1",
            status=SchemaChangeImpactStatus.RUNNING,
            calculated_at=CREATED_AT,
            calculated_by=USER_ID,
            resolutions_hash="d41d8cd98f00b204e9800998ecf8427e",
            refusals=(),
        ),
        properties={**STAGED_IMPACT_PROPERTIES, "status": "running", "invalid_operations": "[]"},
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in IMPACT_CASES])
def test_impact_round_trips_through_its_properties(test_case: ImpactCase) -> None:
    serializer = SchemaChangeRecordSerializer()

    assert serializer.impact_to_properties(record=test_case.record) == test_case.properties
    assert serializer.impact_from_properties(properties=test_case.properties) == test_case.record


@dataclass(frozen=True)
class InvalidImpactCase:
    name: str
    properties: dict[str, CypherValue]
    error: str


INVALID_IMPACT_CASES = [
    InvalidImpactCase(
        name="invalid_operations_that_are_not_a_list",
        properties={**IMPACT_PROPERTIES, "refusals": [], "invalid_operations": "{}"},
        error=r"^The invalid operations of a SchemaChangeImpact are not a list$",
    ),
    InvalidImpactCase(
        name="invalid_operation_without_position",
        properties={
            **IMPACT_PROPERTIES,
            "refusals": [],
            "invalid_operations": '[{"reason": "element_removed", "current_value": null}]',
        },
        error=r"^The position of an invalid operation of a SchemaChangeImpact is not an integer$",
    ),
    InvalidImpactCase(
        name="invalid_operation_without_current_value",
        properties={
            **IMPACT_PROPERTIES,
            "refusals": [],
            "invalid_operations": '[{"position": 0, "reason": "element_removed"}]',
        },
        error=r"^An invalid operation of a SchemaChangeImpact has no current value$",
    ),
    InvalidImpactCase(
        name="without_status",
        properties={
            **{key: value for key, value in IMPACT_PROPERTIES.items() if key != "status"},
            "refusals": [],
        },
        error=r"^The property status of a SchemaChangeImpact is not set$",
    ),
    InvalidImpactCase(
        name="running_with_a_schema_hash",
        properties={
            **STAGED_IMPACT_PROPERTIES,
            "status": "running",
            "invalid_operations": "[]",
            "schema_hash": SCHEMA_HASH,
        },
        error=(
            r"^A running impact holds no branched_from, schema hash, default branch schema hash, "
            r"branch version, default branch version, staged schema change ID, "
            r"invalid operations, schema error or error$"
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INVALID_IMPACT_CASES])
def test_impact_from_invalid_properties_raises(test_case: InvalidImpactCase) -> None:
    with pytest.raises(ValueError, match=test_case.error):
        SchemaChangeRecordSerializer().impact_from_properties(properties=test_case.properties)


def test_waiting_migration_has_no_count_and_no_property_name_property() -> None:
    serializer = SchemaChangeRecordSerializer()
    record = SchemaChangeMigration(
        uuid=UUID,
        position=1,
        migration_name="node.attribute.add",
        path_type=SchemaPathType.ATTRIBUTE,
        schema_kind="TestCar",
        field_name="color",
        status=SchemaChangeMigrationStatus.WAITING,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )

    expected: dict[str, CypherValue] = {
        "uuid": UUID,
        "position": 1,
        "migration_name": "node.attribute.add",
        "path_type": "attribute",
        "schema_kind": "TestCar",
        "field_name": "color",
        "status": "waiting",
        "errors": [],
        "kind_counts": "[]",
        "created_at": CREATED_AT,
        "updated_at": CREATED_AT,
    }
    assert serializer.migration_to_properties(record=record) == expected
    assert serializer.migration_from_properties(properties=expected) == record


def test_failed_migration_keeps_its_count_of_zero_and_its_errors() -> None:
    serializer = SchemaChangeRecordSerializer()
    properties: dict[str, CypherValue] = {
        "uuid": UUID,
        "position": 0,
        "migration_name": "attribute.kind.update",
        "path_type": "attribute",
        "schema_kind": "TestCar",
        "field_name": "name",
        "status": "failed",
        "nbr_migrations_executed": 0,
        "errors": ["first error", "second error"],
        "kind_counts": "[]",
        "created_at": CREATED_AT,
        "updated_at": UPDATED_AT,
    }

    record = serializer.migration_from_properties(properties=properties)

    assert record == SchemaChangeMigration(
        uuid=UUID,
        position=0,
        migration_name="attribute.kind.update",
        path_type=SchemaPathType.ATTRIBUTE,
        schema_kind="TestCar",
        field_name="name",
        status=SchemaChangeMigrationStatus.FAILED,
        nbr_migrations_executed=0,
        errors=("first error", "second error"),
        created_at=CREATED_AT,
        updated_at=UPDATED_AT,
    )
    assert serializer.migration_to_properties(record=record) == properties


INVALID_SCHEMA_CHANGE_CASES = [
    InvalidPropertiesCase(
        name="missing_required_text",
        properties={key: value for key, value in RUNNING_SCHEMA_CHANGE_PROPERTIES.items() if key != "branch"},
        error=r"^The property branch of a SchemaChange is not set$",
    ),
    InvalidPropertiesCase(
        name="missing_required_integer",
        properties={key: value for key, value in RUNNING_SCHEMA_CHANGE_PROPERTIES.items() if key != "format_version"},
        error=r"^The property format_version of a SchemaChange is not set$",
    ),
    InvalidPropertiesCase(
        name="text_that_is_an_integer",
        properties={**RUNNING_SCHEMA_CHANGE_PROPERTIES, "summary": 3},
        error=r"^The property summary of a SchemaChange is not a text$",
    ),
    InvalidPropertiesCase(
        name="integer_that_is_a_boolean",
        properties={**RUNNING_SCHEMA_CHANGE_PROPERTIES, "version": True},
        error=r"^The property version of a SchemaChange is not an integer$",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INVALID_SCHEMA_CHANGE_CASES])
def test_schema_change_from_invalid_properties_raises(test_case: InvalidPropertiesCase) -> None:
    with pytest.raises(ValueError, match=test_case.error):
        SchemaChangeRecordSerializer().schema_change_from_properties(properties=test_case.properties)


def test_migration_whose_errors_hold_an_item_that_is_not_a_text_raises() -> None:
    properties: dict[str, CypherValue] = {
        "uuid": UUID,
        "position": 0,
        "migration_name": "node.attribute.add",
        "path_type": "attribute",
        "schema_kind": "TestCar",
        "status": "failed",
        "errors": ["first error", 2],
        "kind_counts": "[]",
        "created_at": CREATED_AT,
        "updated_at": UPDATED_AT,
    }

    with pytest.raises(
        ValueError, match=r"^The property errors of a SchemaChangeMigration holds an item that is not a text$"
    ):
        SchemaChangeRecordSerializer().migration_from_properties(properties=properties)


WAITING_MIGRATION_PROPERTIES: dict[str, CypherValue] = {
    "uuid": UUID,
    "position": 3,
    "migration_name": "node.uniqueness_constraints.update",
    "path_type": "node",
    "schema_kind": "TestCar",
    "property_name": "uniqueness_constraints",
    "status": "waiting",
    "errors": [],
    "kind_counts": "[]",
    "created_at": CREATED_AT,
    "updated_at": CREATED_AT,
}

PLANNED_MIGRATION = SchemaChangeMigration(
    uuid=UUID,
    position=0,
    migration_name="attribute.unique.update",
    path_type=SchemaPathType.ATTRIBUTE,
    schema_kind="DcimDevice",
    field_name="serial",
    property_name="unique",
    status=SchemaChangeMigrationStatus.PLANNED,
    created_at=CREATED_AT,
    updated_at=CREATED_AT,
    kind_counts=(
        MigrationKindCount(kind="ProfileDcimDevice", node_count=3, deleted_count=0),
        MigrationKindCount(kind="TemplateDcimDevice", node_count=2, deleted_count=2),
    ),
)
PLANNED_MIGRATION_PROPERTIES: dict[str, CypherValue] = {
    "uuid": UUID,
    "position": 0,
    "migration_name": "attribute.unique.update",
    "path_type": "attribute",
    "schema_kind": "DcimDevice",
    "field_name": "serial",
    "property_name": "unique",
    "status": "planned",
    "errors": [],
    "created_at": CREATED_AT,
    "updated_at": CREATED_AT,
}
PLANNED_MIGRATION_KIND_COUNTS = (
    '[{"kind": "ProfileDcimDevice", "node_count": 3, "deleted_count": 0}, '
    '{"kind": "TemplateDcimDevice", "node_count": 2, "deleted_count": 2}]'
)


def test_planned_migration_stores_its_counts_as_json_text_and_reads_them_back() -> None:
    serializer = SchemaChangeRecordSerializer()
    expected: dict[str, CypherValue] = {**PLANNED_MIGRATION_PROPERTIES, "kind_counts": PLANNED_MIGRATION_KIND_COUNTS}

    assert serializer.migration_to_properties(record=PLANNED_MIGRATION) == expected
    assert serializer.migration_from_properties(properties=expected) == PLANNED_MIGRATION


def test_migration_whose_stored_counts_are_an_empty_list_reads_no_count() -> None:
    record = SchemaChangeRecordSerializer().migration_from_properties(properties=WAITING_MIGRATION_PROPERTIES)

    assert record.kind_counts == ()


def test_planned_migration_that_is_not_counted_stores_and_reads_its_reason() -> None:
    serializer = SchemaChangeRecordSerializer()
    record = replace(
        PLANNED_MIGRATION,
        kind_counts=(),
        kind_counts_unknown_reason=SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_RENAMED,
    )

    expected: dict[str, CypherValue] = {
        **PLANNED_MIGRATION_PROPERTIES,
        "kind_counts": "[]",
        "kind_counts_unknown_reason": "attribute_renamed",
    }
    assert serializer.migration_to_properties(record=record) == expected
    assert serializer.migration_from_properties(properties=expected) == record


@dataclass(frozen=True)
class InvalidKindCountsCase:
    name: str
    kind_counts: str
    error: str


INVALID_KIND_COUNTS_CASES = [
    InvalidKindCountsCase(
        name="not_a_list",
        kind_counts='{"kind": "TestCar"}',
        error=r"^The counts by kind of a SchemaChangeMigration are not a list$",
    ),
    InvalidKindCountsCase(
        name="entry_without_kind",
        kind_counts='[{"node_count": 1, "deleted_count": 0}]',
        error=r"^The kind of a count of a SchemaChangeMigration is not a text$",
    ),
    InvalidKindCountsCase(
        name="counts_not_ordered_by_kind",
        kind_counts=(
            '[{"kind": "TemplateDcimDevice", "node_count": 2, "deleted_count": 2}, '
            '{"kind": "ProfileDcimDevice", "node_count": 3, "deleted_count": 0}]'
        ),
        error=r"^The counts by kind of a SchemaChangeMigration are not ordered by kind$",
    ),
    InvalidKindCountsCase(
        name="kind_counted_twice",
        kind_counts=(
            '[{"kind": "ProfileDcimDevice", "node_count": 3, "deleted_count": 0}, '
            '{"kind": "ProfileDcimDevice", "node_count": 2, "deleted_count": 2}]'
        ),
        error=r"^The counts by kind of a SchemaChangeMigration are not ordered by kind$",
    ),
    InvalidKindCountsCase(
        name="node_count_that_is_a_text",
        kind_counts='[{"kind": "TestCar", "node_count": "1", "deleted_count": 0}]',
        error=r"^The node_count of a count of a SchemaChangeMigration is not an integer$",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INVALID_KIND_COUNTS_CASES])
def test_migration_from_invalid_counts_raises(test_case: InvalidKindCountsCase) -> None:
    properties: dict[str, CypherValue] = {**PLANNED_MIGRATION_PROPERTIES, "kind_counts": test_case.kind_counts}

    with pytest.raises(ValueError, match=test_case.error):
        SchemaChangeRecordSerializer().migration_from_properties(properties=properties)


def test_link_without_cause_raises() -> None:
    with pytest.raises(ValueError, match=r"^The property cause of a SCHEMA_OPERATION_CAUSED_MIGRATION is not set$"):
        SchemaChangeRecordSerializer().migration_link_from_properties(
            link_properties={}, migration_properties=WAITING_MIGRATION_PROPERTIES, causes=[]
        )


def test_causes_of_a_record_keep_the_order_of_the_position_of_their_operation() -> None:
    causes = SchemaChangeRecordSerializer().causes_from_properties(
        causes=[{"position": 0, "cause": "derived"}, {"position": 2, "cause": "stated"}]
    )

    assert [(cause.operation_position, cause.cause) for cause in causes] == [
        (0, SchemaOperationCause.DERIVED),
        (2, SchemaOperationCause.STATED),
    ]


@dataclass(frozen=True)
class CausePositionsCase:
    name: str
    positions: tuple[int, ...]
    message: str


CAUSE_POSITIONS_CASES: list[CausePositionsCase] = [
    CausePositionsCase(
        name="positions_out_of_order",
        positions=(2, 0),
        message="The causes of a record are at the positions [2, 0], not in ascending order",
    ),
    CausePositionsCase(
        name="position_repeated",
        positions=(1, 1),
        message="The causes of a record are at the positions [1, 1], not in ascending order",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in CAUSE_POSITIONS_CASES])
def test_causes_of_a_record_that_are_not_in_ascending_order_of_position_raise(test_case: CausePositionsCase) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(test_case.message)}$"):
        SchemaChangeRecordSerializer().causes_from_properties(
            causes=[{"position": position, "cause": "stated"} for position in test_case.positions]
        )


def test_cause_without_position_raises() -> None:
    with pytest.raises(ValueError, match=r"^The property position of a SchemaItemCause is not set$"):
        SchemaChangeRecordSerializer().causes_from_properties(causes=[{"cause": "stated"}])


def test_operation_record_of_a_stored_operation_keeps_the_record_fields() -> None:
    record = SchemaChangeOperation(
        uuid=UUID,
        position=4,
        operation_type=SchemaOperationType.ELEMENT_REMOVE,
        kind="TestCar",
        section=SchemaOperationSection.RELATIONSHIPS,
        element_name="owner",
        created_at=CREATED_AT,
        created_by=USER_ID,
    )

    assert SchemaChangeRecordSerializer().record_to_operation(record=record) == SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_REMOVE,
        kind="TestCar",
        section=SchemaOperationSection.RELATIONSHIPS,
        element_name="owner",
    )
