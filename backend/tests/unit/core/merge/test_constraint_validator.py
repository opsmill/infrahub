from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.diff.model.diff import SchemaConflict
from infrahub.core.diff.model.path import NodeDiffFieldSummary
from infrahub.core.merge.constraints import MergeConstraintValidationResult, MergeConstraintValidator
from infrahub.core.models import SchemaUpdateConstraintInfo
from infrahub.core.path import SchemaPath
from infrahub.core.validators.constraint_merge import build_constraint_info_merger
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import (
    SchemaValidateMigrationData,
    SchemaValidatorPathResponseData,
)
from tests.unit.core.merge.helpers import DataDiffConstraintRequest, RecordingConstraintDeterminer
from tests.unit.core.schema_change.replay.helpers import FakeBranchDiffReader

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch

BRANCH_NAME = "feature"
DEVICE_KIND = "TestingDevice"
ATLANTA_ID = "17d2"
REGEX_CONSTRAINT = "attribute.regex.update"
NAME_REGEX_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind=DEVICE_KIND, field_name="name", property_name="regex"
)
NAME_REGEX_CONSTRAINT = SchemaUpdateConstraintInfo(
    path=NAME_REGEX_PATH, constraint_name=REGEX_CONSTRAINT, node_uuids=[ATLANTA_ID]
)
ATLANTA_MESSAGE = "Node atlanta (TestingDevice: 17d2) is not compliant."
ATLANTA_VIOLATION = SchemaViolation(
    node_id=ATLANTA_ID,
    node_kind=DEVICE_KIND,
    display_label="atlanta",
    full_display_label="atlanta",
    message=ATLANTA_MESSAGE,
)


class RecordingMigrationValidation:
    """Returns the responses it was built with, and keeps each message."""

    def __init__(self, responses: list[SchemaValidatorPathResponseData]) -> None:
        self.responses = responses
        self.messages: list[SchemaValidateMigrationData] = []

    async def __call__(self, message: SchemaValidateMigrationData) -> list[SchemaValidatorPathResponseData]:
        self.messages.append(message)
        return self.responses


def field_summary(kind: str) -> NodeDiffFieldSummary:
    return NodeDiffFieldSummary(kind=kind, attribute_node_uuids={"name": {ATLANTA_ID}})


@pytest.fixture
def source_branch() -> Branch:
    return Branch(name=BRANCH_NAME)


async def test_diff_nodes_of_the_schema_kinds_give_no_constraint(
    equivalence_base_schema: SchemaBranch, source_branch: Branch
) -> None:
    determiner = RecordingConstraintDeterminer()
    migration_validation = RecordingMigrationValidation(responses=[])
    validator = MergeConstraintValidator(
        branch=source_branch,
        diff_repository=FakeBranchDiffReader(
            field_summaries=[
                field_summary("SchemaNode"),
                field_summary(DEVICE_KIND),
                field_summary("SchemaGeneric"),
                field_summary("SchemaAttribute"),
                field_summary("SchemaRelationship"),
            ]
        ),
        determiner=determiner,
        constraint_info_merger=build_constraint_info_merger(),
        migration_validator=migration_validation,
    )

    result = await validator.validate(candidate_schema=equivalence_base_schema)

    assert determiner.requests == [
        DataDiffConstraintRequest(schema_branch=equivalence_base_schema, kinds=[DEVICE_KIND])
    ]
    assert result == MergeConstraintValidationResult()
    assert migration_validation.messages == []


async def test_constraints_of_the_data_diff_are_validated_on_the_branch_view_against_the_given_schema(
    equivalence_base_schema: SchemaBranch, source_branch: Branch
) -> None:
    determiner = RecordingConstraintDeterminer(constraints=[NAME_REGEX_CONSTRAINT])
    migration_validation = RecordingMigrationValidation(
        responses=[
            SchemaValidatorPathResponseData(
                constraint_name=REGEX_CONSTRAINT, schema_path=NAME_REGEX_PATH, violations=[ATLANTA_VIOLATION]
            )
        ]
    )
    validator = MergeConstraintValidator(
        branch=source_branch,
        diff_repository=FakeBranchDiffReader(field_summaries=[field_summary(DEVICE_KIND)]),
        determiner=determiner,
        constraint_info_merger=build_constraint_info_merger(),
        migration_validator=migration_validation,
    )

    result = await validator.validate(candidate_schema=equivalence_base_schema)

    assert len(migration_validation.messages) == 1
    message = migration_validation.messages[0]
    assert message.branch is source_branch
    assert message.schema_branch is equivalence_base_schema
    assert message.constraints == [NAME_REGEX_CONSTRAINT]
    assert message.is_isolated is True
    assert result.violations == [ATLANTA_VIOLATION]
    assert result.schema_conflicts == [
        SchemaConflict(
            name="schema/TestingDevice/name/regex",
            type=REGEX_CONSTRAINT,
            kind=DEVICE_KIND,
            id=ATLANTA_ID,
            path="schema/TestingDevice/name/regex",
            value=ATLANTA_MESSAGE,
            branch=BRANCH_NAME,
        )
    ]
