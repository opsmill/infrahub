from __future__ import annotations

from infrahub.core.constants import SchemaPathType
from infrahub.core.diff.model.diff import SchemaConflict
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
BRANCH_NAME = "branch-1"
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


def conflict(node_id: str, value: str) -> SchemaConflict:
    return SchemaConflict(
        name="schema/TestPerson/name/regex",
        type=REGEX_CONSTRAINT,
        kind=PERSON_KIND,
        id=node_id,
        path="schema/TestPerson/name/regex",
        value=value,
        branch=BRANCH_NAME,
    )


def test_each_violation_gives_a_conflict_with_its_node_and_its_message() -> None:
    john = violation(node_id=JOHN_ID, message=JOHN_MESSAGE)
    jane = violation(node_id=JANE_ID, message=JANE_MESSAGE)

    result = build_merge_constraint_result(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name=REGEX_CONSTRAINT, schema_path=NAME_REGEX_PATH, violations=[john, jane]
            )
        ],
        conflicted_fields=set(),
        branch=BRANCH_NAME,
    )

    assert result.violations == [john, jane]
    assert result.schema_conflicts == [
        conflict(node_id=JOHN_ID, value=JOHN_MESSAGE),
        conflict(node_id=JANE_ID, value=JANE_MESSAGE),
    ]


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
        branch=BRANCH_NAME,
    )

    assert result.violations == [jane]
    assert result.schema_conflicts == [conflict(node_id=JANE_ID, value=JANE_MESSAGE)]
    (outcome,) = result.validations
    assert outcome.result is SchemaChangeValidationResult.FAILED
    assert outcome.failing_nodes_total == 1
    assert outcome.failing_node_ids == (JANE_ID,)


def test_response_with_an_error_gives_one_conflict_with_the_unknown_node_the_kind_of_the_path_and_a_fixed_message() -> (
    None
):
    result = build_merge_constraint_result(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name=REGEX_CONSTRAINT, schema_path=NAME_REGEX_PATH, error=CHECKER_ERROR
            )
        ],
        conflicted_fields=set(),
        branch=BRANCH_NAME,
    )

    assert result.schema_conflicts == [conflict(node_id="unknown", value=ERROR_LABEL)]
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


def test_response_with_no_violation_and_no_error_gives_no_conflict() -> None:
    result = build_merge_constraint_result(
        responses=[SchemaValidatorPathResponseData(constraint_name=REGEX_CONSTRAINT, schema_path=NAME_REGEX_PATH)],
        conflicted_fields=set(),
        branch=BRANCH_NAME,
    )

    assert result.violations == []
    assert result.schema_conflicts == []
