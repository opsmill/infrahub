from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import DiffAction, SchemaPathType
from infrahub.core.diff.model.diff import SchemaConflict
from infrahub.core.diff.model.path import EnrichedDiffConflict, NodeDiffFieldSummary
from infrahub.core.merge.constraints import ConflictedField, MergeConstraintValidationResult, MergeConstraintValidator
from infrahub.core.models import SchemaUpdateConstraintInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.enums import SchemaChangeValidationResult
from infrahub.core.schema_change.factory import build_planned_kind_renames
from infrahub.core.schema_change.replay.planner import SchemaReplayPlan
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.validators.constraint_merge import build_constraint_info_merger
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import (
    SchemaValidateMigrationData,
    SchemaValidatorPathResponseData,
)
from tests.unit.core.merge.helpers import DataDiffConstraintRequest, RecordingConstraintDeterminer
from tests.unit.core.schema_change.replay.helpers import FakeBranchDiffReader, plan_two_sides, rename_kind

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch

BRANCH_NAME = "feature"
DEVICE_KIND = "TestingDevice"
HOST_KIND = "TestingHost"
TAG_KIND = "TestingTag"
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


def plan_without_a_step(final_schema: SchemaBranch | None) -> SchemaReplayPlan:
    return SchemaReplayPlan(default_on_branch=(), branch_on_default=(), final_schema=final_schema)


def build_validator(
    *, source_branch: Branch, determiner: RecordingConstraintDeterminer, kinds: list[str]
) -> MergeConstraintValidator:
    return MergeConstraintValidator(
        branch=source_branch,
        diff_repository=FakeBranchDiffReader(field_summaries=[field_summary(kind) for kind in kinds]),
        determiner=determiner,
        constraint_info_merger=build_constraint_info_merger(),
        migration_validator=RecordingMigrationValidation(responses=[]),
        kind_renames=build_planned_kind_renames(),
    )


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
        kind_renames=build_planned_kind_renames(),
    )

    constraints, conflicted_fields = await validator.read_constraints(plan=plan_without_a_step(equivalence_base_schema))
    result = await validator.validate(
        constraints=constraints, conflicted_fields=conflicted_fields, schema=equivalence_base_schema
    )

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
        kind_renames=build_planned_kind_renames(),
    )

    constraints, conflicted_fields = await validator.read_constraints(plan=plan_without_a_step(equivalence_base_schema))
    assert constraints == (NAME_REGEX_CONSTRAINT,)
    assert conflicted_fields == frozenset()
    result = await validator.validate(
        constraints=constraints, conflicted_fields=conflicted_fields, schema=equivalence_base_schema
    )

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


async def test_duplicate_names_on_nodes_created_on_different_branches_give_one_failed_validation(
    equivalence_base_schema: SchemaBranch, source_branch: Branch
) -> None:
    path = SchemaPath(
        path_type=SchemaPathType.ATTRIBUTE, schema_kind=DEVICE_KIND, field_name="name", property_name="unique"
    )
    constraint = SchemaUpdateConstraintInfo(path=path, constraint_name="attribute.unique.update")
    violations = [
        SchemaViolation(
            node_id=node_id,
            node_kind=DEVICE_KIND,
            display_label="edge-01",
            full_display_label="edge-01",
            detail="The name 'edge-01' is not unique.",
        )
        for node_id in ("branch-device", "main-device")
    ]
    validator = MergeConstraintValidator(
        branch=source_branch,
        diff_repository=FakeBranchDiffReader(
            field_summaries=[NodeDiffFieldSummary(kind=DEVICE_KIND, attribute_node_uuids={"name": {"branch-device"}})]
        ),
        determiner=RecordingConstraintDeterminer(constraints=[constraint]),
        constraint_info_merger=build_constraint_info_merger(),
        migration_validator=RecordingMigrationValidation(
            responses=[
                SchemaValidatorPathResponseData(
                    constraint_name="attribute.unique.update", schema_path=path, violations=violations
                )
            ]
        ),
        kind_renames=build_planned_kind_renames(),
    )

    constraints, conflicted_fields = await validator.read_constraints(plan=plan_without_a_step(equivalence_base_schema))
    result = await validator.validate(
        constraints=constraints, conflicted_fields=conflicted_fields, schema=equivalence_base_schema
    )

    assert result.violations == violations
    assert result.validations == (
        ValidationOutcome(
            constraint_name="attribute.unique.update",
            schema_path=path,
            result=SchemaChangeValidationResult.FAILED,
            error=None,
            failing_nodes_total=2,
            failing_node_ids=("branch-device", "main-device"),
            failing_node_details=("The name 'edge-01' is not unique.", "The name 'edge-01' is not unique."),
            causes=(),
        ),
    )


async def test_only_violation_on_a_conflicted_field_gives_a_passing_validation(
    equivalence_base_schema: SchemaBranch, source_branch: Branch
) -> None:
    conflict = EnrichedDiffConflict(
        uuid="name-conflict",
        base_branch_action=DiffAction.UPDATED,
        base_branch_value="edge-01",
        diff_branch_action=DiffAction.UPDATED,
        diff_branch_value="atlanta",
    )
    validator = MergeConstraintValidator(
        branch=source_branch,
        diff_repository=FakeBranchDiffReader(
            conflicts=[(f"data/{ATLANTA_ID}/name/value", conflict)], field_summaries=[field_summary(DEVICE_KIND)]
        ),
        determiner=RecordingConstraintDeterminer(constraints=[NAME_REGEX_CONSTRAINT]),
        constraint_info_merger=build_constraint_info_merger(),
        migration_validator=RecordingMigrationValidation(
            responses=[
                SchemaValidatorPathResponseData(
                    constraint_name=REGEX_CONSTRAINT, schema_path=NAME_REGEX_PATH, violations=[ATLANTA_VIOLATION]
                )
            ]
        ),
        kind_renames=build_planned_kind_renames(),
    )

    constraints, conflicted_fields = await validator.read_constraints(plan=plan_without_a_step(equivalence_base_schema))
    assert conflicted_fields == frozenset({ConflictedField(node_id=ATLANTA_ID, field_name="name")})
    result = await validator.validate(
        constraints=constraints, conflicted_fields=conflicted_fields, schema=equivalence_base_schema
    )

    assert result.violations == []
    assert result.schema_conflicts == []
    assert result.validations == (
        ValidationOutcome(
            constraint_name=REGEX_CONSTRAINT,
            schema_path=NAME_REGEX_PATH,
            result=SchemaChangeValidationResult.PASSED,
            error=None,
            failing_nodes_total=0,
            failing_node_ids=(),
            failing_node_details=(),
            causes=(),
        ),
    )


async def test_diff_nodes_of_a_kind_that_the_default_branch_renamed_are_checked_under_the_name_that_the_plan_gives(
    equivalence_base_schema: SchemaBranch, source_branch: Branch
) -> None:
    plan = plan_two_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[rename_kind(kind=DEVICE_KIND, namespace="Testing", name="Host")]],
    )
    determiner = RecordingConstraintDeterminer()
    validator = build_validator(source_branch=source_branch, determiner=determiner, kinds=[DEVICE_KIND, TAG_KIND])

    await validator.read_constraints(plan=plan)

    assert plan.final_schema is not None
    assert determiner.requests == [
        DataDiffConstraintRequest(schema_branch=plan.final_schema, kinds=[HOST_KIND, TAG_KIND])
    ]
    assert determiner.requests[0].schema_branch is plan.final_schema


async def test_plan_without_a_schema_for_the_default_branch_is_not_validated(
    equivalence_base_schema: SchemaBranch, source_branch: Branch
) -> None:
    determiner = RecordingConstraintDeterminer()
    validator = build_validator(source_branch=source_branch, determiner=determiner, kinds=[DEVICE_KIND])

    with pytest.raises(
        ValueError, match=r"^The plan of a merge that its checks accepted holds no schema for the default branch$"
    ):
        await validator.read_constraints(plan=plan_without_a_step(None))

    assert determiner.requests == []
