from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, override

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.merge.before_merge_check import UnstoredBeforeMergeCheck
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.enums import SchemaChangeValidationResult
from infrahub.core.schema_change.impact.impact_builder import PlannedStepValidator
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner, ValidationOutcome
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData
from tests.unit.core.schema_change.helpers import derived, stated
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    RecordingMigrationValidator,
    remove_element,
    set_element_property,
)

from .helpers import ConcurrencyRecordingMigrationValidator, build_merge_plan

if TYPE_CHECKING:
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.validators.models.validate_migration import SchemaValidateMigrationData

DEVICE = "TestingDevice"
TAG = "TestingTag"
USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
ATLANTA_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
BOSTON_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"

UNIQUE_CONSTRAINT = "attribute.unique.update"
UNIQUENESS_CONSTRAINT = "node.uniqueness_constraints.update"
MAX_LENGTH_CONSTRAINT = "attribute.parameters.max_length.update"
PART_NUMBER_UNIQUE_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind=DEVICE, field_name="part_number", property_name="unique"
)
DEVICE_UNIQUENESS_PATH = SchemaPath(
    path_type=SchemaPathType.NODE,
    schema_kind=DEVICE,
    field_name="uniqueness_constraints",
    property_name="uniqueness_constraints",
)
MANUFACTURER_MAX_LENGTH_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE,
    schema_kind=DEVICE,
    field_name="manufacturer",
    property_name="parameters.max_length",
)
PART_NUMBER_UNIQUE = (UNIQUE_CONSTRAINT, "schema/TestingDevice/part_number/unique")
DEVICE_UNIQUENESS = (UNIQUENESS_CONSTRAINT, "schema/TestingDevice/uniqueness_constraints")
MANUFACTURER_MAX_LENGTH = (MAX_LENGTH_CONSTRAINT, "schema/TestingDevice/manufacturer/parameters.max_length")

MAKE_PART_NUMBER_UNIQUE = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="part_number", property_name="unique", value=True
)
LABEL_HEIGHT = set_element_property(
    kind=DEVICE, section=ATTRIBUTES, name="height", property_name="label", value="Rack units"
)
LIMIT_TAG_DESCRIPTION = set_element_property(
    kind=TAG, section=ATTRIBUTES, name="description", property_name="parameters.max_length", value=10
)
REMOVE_WEIGHT = remove_element(kind=DEVICE, section=ATTRIBUTES, name="weight")
LABEL_WEIGHT = set_element_property(kind=DEVICE, section=ATTRIBUTES, name="weight", property_name="label", value="Mass")


FIVE_STEPS_WITH_A_CONSTRAINT_EACH = [
    [
        set_element_property(
            kind=DEVICE, section=ATTRIBUTES, name="manufacturer", property_name="parameters.max_length", value=10
        )
    ],
    [LIMIT_TAG_DESCRIPTION],
    [MAKE_PART_NUMBER_UNIQUE],
    [
        set_element_property(
            kind=DEVICE, section=ATTRIBUTES, name="part_number", property_name="parameters.max_length", value=30
        )
    ],
    [set_element_property(kind=TAG, section=ATTRIBUTES, name="name", property_name="parameters.max_length", value=40)],
]


def limit_manufacturer(max_length: int) -> SchemaOperation:
    return set_element_property(
        kind=DEVICE, section=ATTRIBUTES, name="manufacturer", property_name="parameters.max_length", value=max_length
    )


async def outcomes_of(
    plan: MergeSchemaPlan, validator: RecordingMigrationValidator, branch: Branch
) -> dict[str, list[ValidationOutcome]]:
    check = UnstoredBeforeMergeCheck(
        step_validator=PlannedStepValidator(validation_runner=StepValidationRunner(migration_validator=validator))
    )
    return await check.outcomes(branch=branch, default_branch=Branch(name="main"), plan=plan, user_id=USER_ID)


class FirstValidationFailsMigrationValidator(RecordingMigrationValidator):
    """A migration validator whose first validation raises, while the others that the bound allows never finish."""

    def __init__(self, *, error: Exception) -> None:
        super().__init__()
        self.error = error
        self.nbr_started_at_failure: int | None = None

    @override
    async def validate(self, *, message: SchemaValidateMigrationData) -> list[SchemaValidatorPathResponseData]:
        self.messages.append(message)
        if len(self.messages) > 1:
            await asyncio.Event().wait()
        await asyncio.sleep(0)
        self.nbr_started_at_failure = len(self.messages)
        raise self.error


def requested_constraints(message: SchemaValidateMigrationData) -> list[tuple[str, str]]:
    return sorted((constraint.constraint_name, constraint.path.get_path()) for constraint in message.constraints)


def violation(node_id: str, detail: str) -> SchemaViolation:
    return SchemaViolation(
        node_id=node_id,
        node_kind=DEVICE,
        display_label=f"Device {node_id}",
        full_display_label=f"Device {node_id} ({DEVICE})",
        message=f"Node Device {node_id} is not compliant.",
        detail=detail,
    )


def passed(
    constraint_name: str, schema_path: SchemaPath, *, position: int, is_derived: bool = False
) -> ValidationOutcome:
    return ValidationOutcome(
        constraint_name=constraint_name,
        schema_path=schema_path,
        result=SchemaChangeValidationResult.PASSED,
        error=None,
        failing_nodes_total=0,
        failing_node_ids=(),
        failing_node_details=(),
        causes=(derived(position) if is_derived else stated(position),),
    )


async def test_each_step_on_the_default_branch_is_validated_on_the_branch_with_its_own_schema_and_gives_its_outcomes(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        branch_changes=[[MAKE_PART_NUMBER_UNIQUE], [limit_manufacturer(20)], [LABEL_HEIGHT]],
        default_branch_changes=[[LIMIT_TAG_DESCRIPTION]],
    )
    validator = RecordingMigrationValidator(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name=UNIQUE_CONSTRAINT,
                schema_path=PART_NUMBER_UNIQUE_PATH,
                violations=[
                    violation(ATLANTA_ID, detail="part_number='PN-1'"),
                    violation(BOSTON_ID, detail="part_number='PN-1'"),
                ],
            ),
            SchemaValidatorPathResponseData(constraint_name=UNIQUENESS_CONSTRAINT, schema_path=DEVICE_UNIQUENESS_PATH),
            SchemaValidatorPathResponseData(
                constraint_name=MAX_LENGTH_CONSTRAINT, schema_path=MANUFACTURER_MAX_LENGTH_PATH
            ),
        ]
    )
    branch = Branch(name="branch-1")

    outcomes = await outcomes_of(plan, validator, branch)

    assert outcomes == {
        "schema-change-101": [
            ValidationOutcome(
                constraint_name=UNIQUE_CONSTRAINT,
                schema_path=PART_NUMBER_UNIQUE_PATH,
                result=SchemaChangeValidationResult.FAILED,
                error=None,
                failing_nodes_total=2,
                failing_node_ids=(ATLANTA_ID, BOSTON_ID),
                failing_node_details=("part_number='PN-1'", "part_number='PN-1'"),
                causes=(stated(0),),
            ),
            passed(UNIQUENESS_CONSTRAINT, DEVICE_UNIQUENESS_PATH, position=0, is_derived=True),
        ],
        "schema-change-102": [passed(MAX_LENGTH_CONSTRAINT, MANUFACTURER_MAX_LENGTH_PATH, position=0)],
        "schema-change-103": [],
    }
    assert list(outcomes) == ["schema-change-101", "schema-change-102", "schema-change-103"]
    unique_step, max_length_step, _ = plan.plan.branch_on_default
    assert unique_step.candidate is not None
    assert max_length_step.candidate is not None
    messages = {id(message.schema_branch): message for message in validator.messages}
    assert len(validator.messages) == len(messages) == 2
    unique_message = messages[id(unique_step.candidate.schema)]
    max_length_message = messages[id(max_length_step.candidate.schema)]
    assert requested_constraints(unique_message) == [PART_NUMBER_UNIQUE, DEVICE_UNIQUENESS]
    assert requested_constraints(max_length_message) == [MANUFACTURER_MAX_LENGTH]
    assert [(message.branch is branch, message.is_isolated) for message in validator.messages] == [(True, False)] * 2


async def test_constraint_that_a_later_step_replaces_is_not_validated(equivalence_base_schema: SchemaBranch) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema, branch_changes=[[limit_manufacturer(10)], [limit_manufacturer(50)]]
    )
    validator = RecordingMigrationValidator(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name=MAX_LENGTH_CONSTRAINT, schema_path=MANUFACTURER_MAX_LENGTH_PATH
            )
        ]
    )

    outcomes = await outcomes_of(plan, validator, Branch(name="branch-1"))

    first_step, second_step = plan.plan.branch_on_default
    assert second_step.candidate is not None
    assert first_step.replaced_constraints == frozenset({MANUFACTURER_MAX_LENGTH_PATH})
    assert outcomes == {
        "schema-change-101": [],
        "schema-change-102": [passed(MAX_LENGTH_CONSTRAINT, MANUFACTURER_MAX_LENGTH_PATH, position=0)],
    }
    (message,) = validator.messages
    assert message.schema_branch is second_step.candidate.schema
    assert requested_constraints(message) == [MANUFACTURER_MAX_LENGTH]


async def test_at_most_two_steps_are_validated_at_the_same_time(equivalence_base_schema: SchemaBranch) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        branch_changes=FIVE_STEPS_WITH_A_CONSTRAINT_EACH,
    )
    validator = ConcurrencyRecordingMigrationValidator()

    outcomes = await outcomes_of(plan, validator, Branch(name="branch-1"))

    assert [step.replaced_constraints for step in plan.plan.branch_on_default] == [frozenset()] * 5
    assert len(outcomes) == 5
    assert len(validator.messages) == 5
    assert validator.max_running == 2
    assert validator.nbr_running == 0


async def test_no_validation_starts_after_the_first_failure_and_the_error_is_raised_as_it_is(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(base_schema=equivalence_base_schema, branch_changes=FIVE_STEPS_WITH_A_CONSTRAINT_EACH)
    error = RuntimeError("The validation failed")
    validator = FirstValidationFailsMigrationValidator(error=error)

    with pytest.raises(RuntimeError, match=r"^The validation failed$") as exc_info:
        await outcomes_of(plan, validator, Branch(name="branch-1"))

    assert exc_info.value is error
    assert validator.nbr_started_at_failure is not None
    assert len(validator.messages) == validator.nbr_started_at_failure
    assert len(validator.messages) < len(plan.plan.branch_on_default)


async def test_plan_without_a_step_on_the_default_branch_gives_no_outcome_and_validates_nothing(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema, branch_changes=[], default_branch_changes=[[LIMIT_TAG_DESCRIPTION]]
    )
    validator = RecordingMigrationValidator()

    outcomes = await outcomes_of(plan, validator, Branch(name="branch-1"))

    assert len(plan.plan.default_on_branch) == 1
    assert outcomes == {}
    assert validator.messages == []


async def test_plan_with_a_step_that_holds_no_candidate_raises_and_validates_nothing(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        branch_changes=[[limit_manufacturer(10)], [LABEL_WEIGHT], [LABEL_HEIGHT]],
        default_branch_changes=[[REMOVE_WEIGHT]],
    )
    validator = RecordingMigrationValidator()

    with pytest.raises(
        ValueError,
        match=r"^The step of the schema change schema-change-102 has no candidate to build an impact from$",
    ):
        await outcomes_of(plan, validator, Branch(name="branch-1"))

    assert [step.candidate is None for step in plan.plan.branch_on_default] == [False, True, True]
    assert validator.messages == []
