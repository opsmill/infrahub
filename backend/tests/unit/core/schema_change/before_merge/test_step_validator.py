from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.merge.before_merge_check import UnstoredBeforeMergeCheck
from infrahub.core.merge.constraints import (
    ConflictedField,
    MergeConstraintValidationResult,
    build_merge_constraint_result,
)
from infrahub.core.models import SchemaUpdateConstraintInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.before_merge.models import BeforeMergeValidation
from infrahub.core.schema_change.before_merge.step_validator import BeforeMergeStepValidator
from infrahub.core.schema_change.enums import SchemaChangeStepStatus
from infrahub.core.schema_change.impact.impact_builder import ImpactValidationError, PlannedStepValidator
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData
from tests.constants import TestKind
from tests.unit.core.merge.helpers import (
    SERIAL_UNIQUE_PATH,
    FixedBeforeMergeCheck,
    build_merge_plan,
    errored_outcome,
    failed_outcome,
)
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    RecordingMigrationValidator,
    remove_element,
    set_element_property,
)

from .helpers import RecordingConstraints, build_reading

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.before_merge.models import BeforeMergeReading


REMOVE_WEIGHT = remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="weight")
LABEL_WEIGHT = set_element_property(
    kind=TestKind.DEVICE, section=ATTRIBUTES, name="weight", property_name="label", value="Mass"
)
LABEL_HEIGHT = set_element_property(
    kind=TestKind.DEVICE, section=ATTRIBUTES, name="height", property_name="label", value="Rack units"
)
MAKE_UNIQUE = set_element_property(
    kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", property_name="unique", value=True
)
PART_NUMBER = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind=TestKind.DEVICE, field_name="part_number", property_name="unique"
)


async def validate(*, validator: BeforeMergeStepValidator, reading: BeforeMergeReading) -> BeforeMergeValidation:
    steps = await validator.validate_steps(reading=reading, user_id="requester")
    constraint_result = await validator.validate_data(reading=reading)
    return BeforeMergeValidation(steps=steps, constraint_result=constraint_result)


async def test_validates_the_step_before_a_refusal_on_the_merge_view(equivalence_base_schema: SchemaBranch) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[[MAKE_UNIQUE], [LABEL_WEIGHT], [LABEL_HEIGHT]],
    )
    checker = RecordingMigrationValidator(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name="attribute.unique.update",
                schema_path=PART_NUMBER,
                violations=[
                    SchemaViolation(
                        node_id="failing-device",
                        node_kind=TestKind.DEVICE,
                        display_label="Device",
                        full_display_label="Device",
                        message="Not unique",
                    )
                ],
            )
        ]
    )
    data = RecordingConstraints()
    validator = BeforeMergeStepValidator(
        before_merge_check=UnstoredBeforeMergeCheck(
            step_validator=PlannedStepValidator(validation_runner=StepValidationRunner(migration_validator=checker))
        ),
        constraint_validator=data,
    )

    result = await validate(validator=validator, reading=build_reading(plan=plan))

    assert [(entry.status, entry.target_version) for entry in result.steps] == [
        (SchemaChangeStepStatus.PASSES, None),
        (SchemaChangeStepStatus.WOULD_FAIL, 2),
        (SchemaChangeStepStatus.CONFLICT, None),
        (SchemaChangeStepStatus.NOT_CHECKED, None),
    ]
    default, failed, conflict, remaining = result.steps
    assert default.validations == conflict.validations == remaining.validations == ()
    (failure,) = failed.validations
    assert failure.failing_node_ids == ("failing-device",)
    assert result.validations_by_schema_change == {"schema-change-101": (failure,)}
    assert conflict.step.refusal == (
        "The default branch removed the attribute 'weight' of 'TestingDevice', which the branch changed. "
        "Remove it on the branch as well."
    )
    (message,) = checker.messages
    assert message.is_isolated is False
    assert result.constraint_result is None
    assert result.data_validations == ()
    assert data.validations == []


async def test_only_applied_branch_changes_get_consecutive_versions_and_validations(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[REMOVE_WEIGHT], [LABEL_HEIGHT]],
        branch_changes=[
            [MAKE_UNIQUE],
            [REMOVE_WEIGHT],
            [remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="manufacturer")],
        ],
    )
    check = FixedBeforeMergeCheck(order=[], outcomes={})
    data = RecordingConstraints()
    validator = BeforeMergeStepValidator(before_merge_check=check, constraint_validator=data)

    result = await validate(validator=validator, reading=build_reading(plan=plan))

    assert not result.refuses_merge
    assert [(entry.status, entry.target_version) for entry in result.steps] == [
        (SchemaChangeStepStatus.SKIPPED, None),
        (SchemaChangeStepStatus.PASSES, None),
        (SchemaChangeStepStatus.PASSES, 3),
        (SchemaChangeStepStatus.SKIPPED, None),
        (SchemaChangeStepStatus.PASSES, 4),
    ]
    (request,) = check.requests
    assert request.user_id == "requester"
    assert request.plan.plan.branch_on_default == (plan.plan.branch_on_default[0], plan.plan.branch_on_default[2])
    assert data.validations == [((), frozenset(), plan.plan.final_schema)]


async def test_validates_data_against_the_final_schema_without_schema_changes(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema)
    reading = replace(
        build_reading(plan=plan),
        constraints=(SchemaUpdateConstraintInfo(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH),),
        conflicted_fields=frozenset({ConflictedField(node_id="device-a", field_name="serial")}),
    )
    failure = failed_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH, total=2)
    constraints = RecordingConstraints(result=MergeConstraintValidationResult(validations=(failure,)))
    validator = BeforeMergeStepValidator(
        before_merge_check=FixedBeforeMergeCheck(order=[], outcomes={}), constraint_validator=constraints
    )

    result = await validate(validator=validator, reading=reading)

    assert result.steps == ()
    assert constraints.validations == [(reading.constraints, reading.conflicted_fields, plan.plan.final_schema)]
    assert result.data_validations == (failure,)
    assert result.constraint_result is constraints.result


async def test_first_change_on_the_default_branch_would_get_version_one(equivalence_base_schema: SchemaBranch) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[MAKE_UNIQUE]])
    validator = BeforeMergeStepValidator(
        before_merge_check=FixedBeforeMergeCheck(order=[], outcomes={}), constraint_validator=RecordingConstraints()
    )

    steps = await validator.validate_steps(reading=build_reading(plan=plan), user_id="requester")

    (step,) = steps
    assert step.target_version == 1


async def test_validation_that_raises_fails_the_calculation(equivalence_base_schema: SchemaBranch) -> None:
    error = RuntimeError("workflow failure")
    validator = BeforeMergeStepValidator(
        before_merge_check=FixedBeforeMergeCheck(order=[], outcomes={}),
        constraint_validator=RecordingConstraints(error=error),
    )

    reading = build_reading(plan=build_merge_plan(base_schema=equivalence_base_schema))
    with pytest.raises(ImpactValidationError, match=r"^The validations of the data changes could not run$") as raised:
        await validator.validate_data(reading=reading)
    assert raised.value.__cause__ is error


@pytest.mark.parametrize("data_error", [False, True], ids=["step", "data"])
async def test_a_checker_error_returns_a_refusal(data_error: bool, equivalence_base_schema: SchemaBranch) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema, branch_changes=[[MAKE_UNIQUE]])
    error = errored_outcome(constraint_name="attribute.unique.update", path=PART_NUMBER)
    response = SchemaValidatorPathResponseData(
        constraint_name=error.constraint_name, schema_path=PART_NUMBER, error=error.error
    )
    validator = BeforeMergeStepValidator(
        before_merge_check=FixedBeforeMergeCheck(
            order=[], outcomes={} if data_error else {"schema-change-101": [error]}
        ),
        constraint_validator=RecordingConstraints(
            result=build_merge_constraint_result(
                responses=[response] if data_error else [], conflicted_fields=frozenset(), branch="feature"
            )
        ),
    )

    validation = await validate(validator=validator, reading=build_reading(plan=plan))

    assert validation.refuses_merge
    assert validation.steps[0].status is (
        SchemaChangeStepStatus.PASSES if data_error else SchemaChangeStepStatus.WOULD_FAIL
    )
    assert validation.data_validations == ((error,) if data_error else ())
    assert validation.steps[0].validations == (() if data_error else (error,))
