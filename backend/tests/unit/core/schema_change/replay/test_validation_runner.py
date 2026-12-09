from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.models import SchemaDiff, SchemaItemCause, SchemaUpdateConstraintInfo, SchemaUpdateValidationResult
from infrahub.core.path import SchemaPath
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES
from infrahub.core.schema_change.enums import SchemaChangeValidationResult
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner, ValidationOutcome
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData
from tests.unit.core.schema_change.helpers import derived, stated
from tests.unit.core.schema_change.replay.helpers import RecordingMigrationValidator

DEVICE_KIND = "InfraDevice"
OPTIONAL_CONSTRAINT = "attribute.optional.update"
UNIQUE_CONSTRAINT = "attribute.unique.update"
UNIQUENESS_CONSTRAINT = "node.uniqueness_constraints.update"
SERIAL_OPTIONAL_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind=DEVICE_KIND, field_name="serial", property_name="optional"
)
SERIAL_UNIQUE_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind=DEVICE_KIND, field_name="serial", property_name="unique"
)
ASSET_TAG_UNIQUE_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind=DEVICE_KIND, field_name="asset_tag", property_name="unique"
)
DEVICE_UNIQUENESS_PATH = SchemaPath(
    path_type=SchemaPathType.NODE,
    schema_kind=DEVICE_KIND,
    field_name="uniqueness_constraints",
    property_name="uniqueness_constraints",
)
ATLANTA_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
BOSTON_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
CHECKER_ERROR = "The checker could not read the nodes"
NBR_FAILING_NODES_OVER_THE_STORED_LIMIT = SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES + 3


def build_branch() -> Branch:
    return Branch(name="branch-1")


def build_schema() -> SchemaBranch:
    return SchemaBranch(cache={}, name="branch-1")


def build_validation(*constraints: SchemaUpdateConstraintInfo) -> SchemaUpdateValidationResult:
    return SchemaUpdateValidationResult(diff=SchemaDiff(), constraints=list(constraints))


def constraint(
    name: str, path: SchemaPath, *causes: SchemaItemCause, node_uuids: list[str] | None = None
) -> SchemaUpdateConstraintInfo:
    return SchemaUpdateConstraintInfo(constraint_name=name, path=path, causes=list(causes), node_uuids=node_uuids)


def violation(node_id: str, detail: str = "") -> SchemaViolation:
    return SchemaViolation(
        node_id=node_id,
        node_kind=DEVICE_KIND,
        display_label=f"Device {node_id}",
        full_display_label=f"Device {node_id} ({DEVICE_KIND})",
        message=f"Node Device {node_id} is not compliant.",
        detail=detail,
    )


async def run_one(response: SchemaValidatorPathResponseData) -> ValidationOutcome:
    """Run the one constraint that the response answers, and return its outcome."""
    runner = StepValidationRunner(migration_validator=RecordingMigrationValidator(responses=[response]))

    outcomes = await runner.run(
        branch=build_branch(),
        schema=build_schema(),
        validation=build_validation(constraint(response.constraint_name, response.schema_path)),
        skip=frozenset(),
        is_isolated=False,
    )

    assert len(outcomes) == 1
    return outcomes[0]


@dataclass(frozen=True)
class OutcomeCase:
    name: str
    response: SchemaValidatorPathResponseData
    expected: ValidationOutcome


OUTCOME_CASES: list[OutcomeCase] = [
    OutcomeCase(
        name="response_without_violation_passes_with_a_total_of_zero",
        response=SchemaValidatorPathResponseData(constraint_name=OPTIONAL_CONSTRAINT, schema_path=SERIAL_OPTIONAL_PATH),
        expected=ValidationOutcome(
            constraint_name=OPTIONAL_CONSTRAINT,
            schema_path=SERIAL_OPTIONAL_PATH,
            result=SchemaChangeValidationResult.PASSED,
            error=None,
            failing_nodes_total=0,
            failing_node_ids=(),
            failing_node_details=(),
            causes=(),
        ),
    ),
    OutcomeCase(
        name="response_with_violations_fails_with_each_node_and_its_detail_in_the_order_given",
        response=SchemaValidatorPathResponseData(
            constraint_name=UNIQUE_CONSTRAINT,
            schema_path=SERIAL_UNIQUE_PATH,
            violations=[violation(BOSTON_ID, detail="serial='SN-1'"), violation(ATLANTA_ID)],
        ),
        expected=ValidationOutcome(
            constraint_name=UNIQUE_CONSTRAINT,
            schema_path=SERIAL_UNIQUE_PATH,
            result=SchemaChangeValidationResult.FAILED,
            error=None,
            failing_nodes_total=2,
            failing_node_ids=(BOSTON_ID, ATLANTA_ID),
            failing_node_details=("serial='SN-1'", ""),
            causes=(),
        ),
    ),
    OutcomeCase(
        name="node_with_two_violations_counts_once_with_its_details_joined",
        response=SchemaValidatorPathResponseData(
            constraint_name=UNIQUE_CONSTRAINT,
            schema_path=SERIAL_UNIQUE_PATH,
            violations=[
                violation(ATLANTA_ID, detail="serial='SN-1'"),
                violation(BOSTON_ID, detail="serial='SN-1'"),
                violation(ATLANTA_ID, detail="owner.id=17f3"),
                violation(BOSTON_ID),
            ],
        ),
        expected=ValidationOutcome(
            constraint_name=UNIQUE_CONSTRAINT,
            schema_path=SERIAL_UNIQUE_PATH,
            result=SchemaChangeValidationResult.FAILED,
            error=None,
            failing_nodes_total=2,
            failing_node_ids=(ATLANTA_ID, BOSTON_ID),
            failing_node_details=("serial='SN-1'; owner.id=17f3", "serial='SN-1'"),
            causes=(),
        ),
    ),
    OutcomeCase(
        name="response_with_an_error_gives_an_error_and_no_failing_node",
        response=SchemaValidatorPathResponseData(
            constraint_name=OPTIONAL_CONSTRAINT, schema_path=SERIAL_OPTIONAL_PATH, error=CHECKER_ERROR
        ),
        expected=ValidationOutcome(
            constraint_name=OPTIONAL_CONSTRAINT,
            schema_path=SERIAL_OPTIONAL_PATH,
            result=SchemaChangeValidationResult.ERROR,
            error=CHECKER_ERROR,
            failing_nodes_total=0,
            failing_node_ids=(),
            failing_node_details=(),
            causes=(),
        ),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in OUTCOME_CASES])
async def test_run_turns_a_response_into_its_outcome(case: OutcomeCase) -> None:
    assert await run_one(response=case.response) == case.expected


async def test_run_stores_the_full_total_and_the_first_nodes_up_to_the_limit_of_a_validation_that_fails_on_more() -> (
    None
):
    node_ids = [f"node-{index:04d}" for index in range(NBR_FAILING_NODES_OVER_THE_STORED_LIMIT)]

    outcome = await run_one(
        response=SchemaValidatorPathResponseData(
            constraint_name=UNIQUE_CONSTRAINT,
            schema_path=SERIAL_UNIQUE_PATH,
            violations=[violation(node_id, detail=f"serial='{node_id}'") for node_id in node_ids],
        )
    )

    assert outcome.result == SchemaChangeValidationResult.FAILED
    kept_node_ids = node_ids[:SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES]
    assert outcome.failing_nodes_total == NBR_FAILING_NODES_OVER_THE_STORED_LIMIT
    assert outcome.failing_node_ids == tuple(kept_node_ids)
    assert outcome.failing_node_details == tuple(f"serial='{node_id}'" for node_id in kept_node_ids)


async def test_run_returns_one_outcome_for_each_response_ordered_by_kind_field_property_and_constraint() -> None:
    validator = RecordingMigrationValidator(
        responses=[
            SchemaValidatorPathResponseData(constraint_name=UNIQUE_CONSTRAINT, schema_path=SERIAL_UNIQUE_PATH),
            SchemaValidatorPathResponseData(constraint_name=UNIQUENESS_CONSTRAINT, schema_path=DEVICE_UNIQUENESS_PATH),
            SchemaValidatorPathResponseData(constraint_name=OPTIONAL_CONSTRAINT, schema_path=SERIAL_OPTIONAL_PATH),
            SchemaValidatorPathResponseData(constraint_name=UNIQUE_CONSTRAINT, schema_path=ASSET_TAG_UNIQUE_PATH),
        ]
    )
    runner = StepValidationRunner(migration_validator=validator)

    outcomes = await runner.run(
        branch=build_branch(),
        schema=build_schema(),
        validation=build_validation(
            constraint(UNIQUE_CONSTRAINT, SERIAL_UNIQUE_PATH),
            constraint(UNIQUENESS_CONSTRAINT, DEVICE_UNIQUENESS_PATH),
            constraint(OPTIONAL_CONSTRAINT, SERIAL_OPTIONAL_PATH),
            constraint(UNIQUE_CONSTRAINT, ASSET_TAG_UNIQUE_PATH),
        ),
        skip=frozenset(),
        is_isolated=False,
    )

    assert [(outcome.constraint_name, outcome.schema_path) for outcome in outcomes] == [
        (UNIQUE_CONSTRAINT, ASSET_TAG_UNIQUE_PATH),
        (OPTIONAL_CONSTRAINT, SERIAL_OPTIONAL_PATH),
        (UNIQUE_CONSTRAINT, SERIAL_UNIQUE_PATH),
        (UNIQUENESS_CONSTRAINT, DEVICE_UNIQUENESS_PATH),
    ]


async def test_run_gives_each_outcome_the_causes_of_its_constraint_and_none_to_a_constraint_without_cause() -> None:
    validator = RecordingMigrationValidator(
        responses=[
            SchemaValidatorPathResponseData(constraint_name=UNIQUE_CONSTRAINT, schema_path=SERIAL_UNIQUE_PATH),
            SchemaValidatorPathResponseData(constraint_name=UNIQUENESS_CONSTRAINT, schema_path=DEVICE_UNIQUENESS_PATH),
            SchemaValidatorPathResponseData(constraint_name=OPTIONAL_CONSTRAINT, schema_path=SERIAL_OPTIONAL_PATH),
        ]
    )
    runner = StepValidationRunner(migration_validator=validator)

    outcomes = await runner.run(
        branch=build_branch(),
        schema=build_schema(),
        validation=build_validation(
            constraint(UNIQUE_CONSTRAINT, SERIAL_UNIQUE_PATH, stated(position=4)),
            constraint(UNIQUENESS_CONSTRAINT, DEVICE_UNIQUENESS_PATH, stated(position=2), derived(position=4)),
            constraint(OPTIONAL_CONSTRAINT, SERIAL_OPTIONAL_PATH),
        ),
        skip=frozenset(),
        is_isolated=False,
    )

    assert {(outcome.constraint_name, outcome.schema_path.get_path()): outcome.causes for outcome in outcomes} == {
        (UNIQUE_CONSTRAINT, "schema/InfraDevice/serial/unique"): (stated(position=4),),
        (UNIQUENESS_CONSTRAINT, "schema/InfraDevice/uniqueness_constraints"): (
            stated(position=2),
            derived(position=4),
        ),
        (OPTIONAL_CONSTRAINT, "schema/InfraDevice/serial/optional"): (),
    }


async def test_run_matches_a_response_with_its_constraint_without_comparing_the_schema_id() -> None:
    validator = RecordingMigrationValidator(
        responses=[SchemaValidatorPathResponseData(constraint_name=UNIQUE_CONSTRAINT, schema_path=SERIAL_UNIQUE_PATH)]
    )
    runner = StepValidationRunner(migration_validator=validator)
    path_with_schema_id = SERIAL_UNIQUE_PATH.model_copy(update={"schema_id": "17f3a0c1"})

    outcomes = await runner.run(
        branch=build_branch(),
        schema=build_schema(),
        validation=build_validation(constraint(UNIQUE_CONSTRAINT, path_with_schema_id, derived(position=1))),
        skip=frozenset(),
        is_isolated=False,
    )

    assert [(outcome.schema_path, outcome.causes) for outcome in outcomes] == [
        (SERIAL_UNIQUE_PATH, (derived(position=1),))
    ]


async def test_run_does_not_validate_the_constraints_to_skip() -> None:
    validator = RecordingMigrationValidator(
        responses=[
            SchemaValidatorPathResponseData(constraint_name=UNIQUE_CONSTRAINT, schema_path=SERIAL_UNIQUE_PATH),
            SchemaValidatorPathResponseData(constraint_name=OPTIONAL_CONSTRAINT, schema_path=SERIAL_OPTIONAL_PATH),
        ]
    )
    runner = StepValidationRunner(migration_validator=validator)

    outcomes = await runner.run(
        branch=build_branch(),
        schema=build_schema(),
        validation=build_validation(
            constraint(UNIQUE_CONSTRAINT, SERIAL_UNIQUE_PATH),
            constraint(OPTIONAL_CONSTRAINT, SERIAL_OPTIONAL_PATH),
        ),
        skip=frozenset({SERIAL_UNIQUE_PATH}),
        is_isolated=False,
    )

    assert [(outcome.constraint_name, outcome.schema_path) for outcome in outcomes] == [
        (OPTIONAL_CONSTRAINT, SERIAL_OPTIONAL_PATH)
    ]
    assert [
        [(requested.constraint_name, requested.path) for requested in message.constraints]
        for message in validator.messages
    ] == [[(OPTIONAL_CONSTRAINT, SERIAL_OPTIONAL_PATH)]]


async def test_run_asks_for_no_validation_when_every_constraint_is_skipped() -> None:
    validator = RecordingMigrationValidator()
    runner = StepValidationRunner(migration_validator=validator)

    outcomes = await runner.run(
        branch=build_branch(),
        schema=build_schema(),
        validation=build_validation(constraint(UNIQUE_CONSTRAINT, SERIAL_UNIQUE_PATH)),
        skip=frozenset({SERIAL_UNIQUE_PATH}),
        is_isolated=False,
    )

    assert outcomes == []
    assert validator.messages == []


async def test_run_sends_no_node_list_to_the_validation() -> None:
    validator = RecordingMigrationValidator(
        responses=[SchemaValidatorPathResponseData(constraint_name=UNIQUE_CONSTRAINT, schema_path=SERIAL_UNIQUE_PATH)]
    )
    runner = StepValidationRunner(migration_validator=validator)
    listed = constraint(UNIQUE_CONSTRAINT, SERIAL_UNIQUE_PATH, node_uuids=[ATLANTA_ID, BOSTON_ID])

    outcomes = await runner.run(
        branch=build_branch(),
        schema=build_schema(),
        validation=build_validation(listed),
        skip=frozenset(),
        is_isolated=False,
    )

    assert len(outcomes) == 1
    assert [[requested.node_uuids for requested in message.constraints] for message in validator.messages] == [[None]]
    assert listed.node_uuids == [ATLANTA_ID, BOSTON_ID]


@pytest.mark.parametrize("is_isolated", [True, False])
async def test_run_validates_a_validation_that_no_candidate_built_against_the_schema_given(is_isolated: bool) -> None:
    validator = RecordingMigrationValidator(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name=UNIQUE_CONSTRAINT, schema_path=SERIAL_UNIQUE_PATH, violations=[violation(ATLANTA_ID)]
            ),
            SchemaValidatorPathResponseData(constraint_name=OPTIONAL_CONSTRAINT, schema_path=SERIAL_OPTIONAL_PATH),
        ]
    )
    runner = StepValidationRunner(migration_validator=validator)
    branch = build_branch()
    schema = build_schema()

    outcomes = await runner.run(
        branch=branch,
        schema=schema,
        validation=build_validation(
            constraint(UNIQUE_CONSTRAINT, SERIAL_UNIQUE_PATH),
            constraint(OPTIONAL_CONSTRAINT, SERIAL_OPTIONAL_PATH),
        ),
        skip=frozenset(),
        is_isolated=is_isolated,
    )

    assert [(outcome.constraint_name, outcome.result, outcome.causes) for outcome in outcomes] == [
        (OPTIONAL_CONSTRAINT, SchemaChangeValidationResult.PASSED, ()),
        (UNIQUE_CONSTRAINT, SchemaChangeValidationResult.FAILED, ()),
    ]
    assert len(validator.messages) == 1
    assert validator.messages[0].schema_branch is schema
    assert validator.messages[0].branch is branch
    assert validator.messages[0].is_isolated is is_isolated
