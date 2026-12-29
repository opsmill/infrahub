from __future__ import annotations

from infrahub.core.constants import SchemaPathType
from infrahub.core.merge.constraints import ConflictedField, build_merge_constraint_result
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.enums import SchemaChangeValidationResult
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData

PERSON_KIND = "TestPerson"
REGEX_CONSTRAINT = "attribute.regex.update"
NAME_REGEX_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind=PERSON_KIND, field_name="name", property_name="regex"
)
JOHN_ID = "17d2"
JANE_ID = "17d3"
JOHN_MESSAGE = "Node John (TestPerson: 17d2) is not compliant. The error relates to field name='John'."
JANE_MESSAGE = "Node Jane (TestPerson: 17d3) is not compliant. The error relates to field name='Jane'."
CHECKER_ERROR = "The checker could not read the nodes"
ERROR_LABEL = "Error validating attribute.regex.update on TestPerson"


def violation(node_id: str, message: str) -> SchemaViolation:
    return SchemaViolation(
        node_id=node_id,
        node_kind=PERSON_KIND,
        display_label=f"Node ({PERSON_KIND}: {node_id})",
        full_display_label=f"Node ({PERSON_KIND}: {node_id})",
        message=message,
    )


def test_all_violations_contribute_their_nodes_to_the_failed_validation() -> None:
    john = violation(node_id=JOHN_ID, message=JOHN_MESSAGE)
    jane = violation(node_id=JANE_ID, message=JANE_MESSAGE)

    result = build_merge_constraint_result(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name=REGEX_CONSTRAINT, schema_path=NAME_REGEX_PATH, violations=[john, jane]
            )
        ],
        conflicted_fields=set(),
    )

    assert result.violations == [john, jane]
    (outcome,) = result.validations
    assert outcome.result is SchemaChangeValidationResult.FAILED
    assert outcome.failing_nodes_total == 2
    assert outcome.failing_node_ids == (JOHN_ID, JANE_ID)
    assert outcome.failing_node_details == ("", "")


def test_violation_on_a_field_with_a_diff_conflict_is_left_out() -> None:
    john = violation(node_id=JOHN_ID, message=JOHN_MESSAGE)
    jane = violation(node_id=JANE_ID, message=JANE_MESSAGE)

    result = build_merge_constraint_result(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name=REGEX_CONSTRAINT, schema_path=NAME_REGEX_PATH, violations=[john, jane]
            )
        ],
        conflicted_fields={
            ConflictedField(node_id=JOHN_ID, field_name="name"),
            ConflictedField(node_id=JANE_ID, field_name="height"),
        },
    )

    assert result.violations == [jane]
    (outcome,) = result.validations
    assert outcome.result is SchemaChangeValidationResult.FAILED
    assert outcome.failing_nodes_total == 1
    assert outcome.failing_node_ids == (JANE_ID,)


def test_checker_error_gives_one_violation_with_a_fixed_message_and_no_failing_nodes() -> None:
    result = build_merge_constraint_result(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name=REGEX_CONSTRAINT, schema_path=NAME_REGEX_PATH, error=CHECKER_ERROR
            )
        ],
        conflicted_fields=set(),
    )

    (outcome,) = result.validations
    assert outcome.result is SchemaChangeValidationResult.ERROR
    assert outcome.error == CHECKER_ERROR
    assert outcome.failing_nodes_total == 0
    assert outcome.failing_node_ids == ()
    assert result.violations == [
        SchemaViolation(
            node_id="unknown",
            node_kind=PERSON_KIND,
            display_label=ERROR_LABEL,
            full_display_label=ERROR_LABEL,
            message=ERROR_LABEL,
        )
    ]


def test_response_with_no_violation_and_no_error_passes() -> None:
    result = build_merge_constraint_result(
        responses=[SchemaValidatorPathResponseData(constraint_name=REGEX_CONSTRAINT, schema_path=NAME_REGEX_PATH)],
        conflicted_fields=set(),
    )

    assert result.violations == []
    (outcome,) = result.validations
    assert outcome.result is SchemaChangeValidationResult.PASSED
