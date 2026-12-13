from dataclasses import dataclass
from uuid import uuid4

import pytest
from pydantic import ValidationError

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.models import SchemaItemCause, SchemaUpdateConstraintInfo
from infrahub.core.path import SchemaPath
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import (
    SchemaValidateMigrationData,
    SchemaValidatorPathResponseData,
)
from tests.unit.core.migrations.schema.helpers import full_schema_branch

CAR_NAME_UNIQUE = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestingCar", field_name="name", property_name="unique"
)
TWO_CAUSES = [
    SchemaItemCause(operation_position=0, cause=SchemaOperationCause.STATED),
    SchemaItemCause(operation_position=2, cause=SchemaOperationCause.DERIVED),
]


def test_validation_workflow_payload_leaves_out_the_causes_of_each_constraint() -> None:
    data = SchemaValidateMigrationData(
        branch=Branch(name="main", uuid=uuid4()),
        schema_branch=full_schema_branch(),
        constraints=[
            SchemaUpdateConstraintInfo(
                path=CAR_NAME_UNIQUE, constraint_name="attribute.unique.update", causes=TWO_CAUSES
            )
        ],
        is_isolated=False,
    )

    payload = data.model_dump(mode="json")

    assert payload["constraints"] == [
        {
            "path": {
                "path_type": "attribute",
                "schema_kind": "TestingCar",
                "schema_id": None,
                "field_name": "name",
                "property_name": "unique",
            },
            "constraint_name": "attribute.unique.update",
            "node_uuids": None,
        }
    ]
    rebuilt = SchemaValidateMigrationData(**payload)
    assert rebuilt.constraints == [
        SchemaUpdateConstraintInfo(path=CAR_NAME_UNIQUE, constraint_name="attribute.unique.update")
    ]


FIRST_MESSAGE = "Node sw1 (TestingCar: 17d2) is not compliant."
SECOND_MESSAGE = "Node sw2 (TestingCar: 17d3) is not compliant."
CHECKER_ERROR = "The checker could not read the nodes"


def violation(message: str) -> SchemaViolation:
    return SchemaViolation(
        node_id="17d2", node_kind="TestingCar", display_label="sw1", full_display_label="Node sw1", message=message
    )


@dataclass(frozen=True)
class ResponseOutcomeTestCase:
    name: str
    violations: list[SchemaViolation]
    error: str | None
    expected_has_failed: bool
    expected_messages: list[str]


RESPONSE_OUTCOME_TEST_CASES: list[ResponseOutcomeTestCase] = [
    ResponseOutcomeTestCase(
        name="no_violation_and_no_error",
        violations=[],
        error=None,
        expected_has_failed=False,
        expected_messages=[],
    ),
    ResponseOutcomeTestCase(
        name="violations_give_their_messages_in_order",
        violations=[violation(message=FIRST_MESSAGE), violation(message=SECOND_MESSAGE)],
        error=None,
        expected_has_failed=True,
        expected_messages=[FIRST_MESSAGE, SECOND_MESSAGE],
    ),
    ResponseOutcomeTestCase(
        name="error_is_the_only_message",
        violations=[],
        error=CHECKER_ERROR,
        expected_has_failed=True,
        expected_messages=[CHECKER_ERROR],
    ),
    ResponseOutcomeTestCase(
        name="error_with_an_empty_text_still_fails",
        violations=[],
        error="",
        expected_has_failed=True,
        expected_messages=[""],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in RESPONSE_OUTCOME_TEST_CASES])
def test_validation_response_fails_on_a_violation_or_an_error_and_gives_their_messages(
    test_case: ResponseOutcomeTestCase,
) -> None:
    response = SchemaValidatorPathResponseData(
        constraint_name="attribute.unique.update",
        schema_path=CAR_NAME_UNIQUE,
        violations=test_case.violations,
        error=test_case.error,
    )

    assert response.has_failed is test_case.expected_has_failed
    assert response.get_messages() == test_case.expected_messages


def test_validation_response_rejects_an_error_together_with_violations() -> None:
    with pytest.raises(ValidationError, match=r"A validation response holds an error or violations, not both"):
        SchemaValidatorPathResponseData(
            constraint_name="attribute.unique.update",
            schema_path=CAR_NAME_UNIQUE,
            violations=[violation(message=FIRST_MESSAGE)],
            error=CHECKER_ERROR,
        )
