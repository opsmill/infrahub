from dataclasses import dataclass

import pytest

from infrahub.core.branch.tasks import _rebase_constraint_error_messages, _rebase_keeps_branch_side
from infrahub.core.constants import DiffAction, SchemaPathType
from infrahub.core.diff.model.path import ConflictLevel, EnrichedDiffConflict
from infrahub.core.path import SchemaPath
from infrahub.core.validators.model import SchemaViolation
from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData


@dataclass
class RebaseKeepsBranchSideCase:
    name: str
    conflict_level: ConflictLevel
    base_branch_action: DiffAction
    expected: bool


REBASE_KEEPS_BRANCH_SIDE_CASES = [
    RebaseKeepsBranchSideCase(
        name="attribute_updated_on_the_default_branch",
        conflict_level=ConflictLevel.ATTRIBUTE_PROPERTY,
        base_branch_action=DiffAction.UPDATED,
        expected=True,
    ),
    RebaseKeepsBranchSideCase(
        name="attribute_removed_on_the_default_branch",
        conflict_level=ConflictLevel.ATTRIBUTE_PROPERTY,
        base_branch_action=DiffAction.REMOVED,
        expected=False,
    ),
    RebaseKeepsBranchSideCase(
        name="relationship_property_updated_on_the_default_branch",
        conflict_level=ConflictLevel.RELATIONSHIP_PROPERTY,
        base_branch_action=DiffAction.UPDATED,
        expected=False,
    ),
    RebaseKeepsBranchSideCase(
        name="cardinality_one_peer",
        conflict_level=ConflictLevel.RELATIONSHIP_ELEMENT,
        base_branch_action=DiffAction.UPDATED,
        expected=False,
    ),
    RebaseKeepsBranchSideCase(
        name="node",
        conflict_level=ConflictLevel.NODE,
        base_branch_action=DiffAction.REMOVED,
        expected=False,
    ),
]


@pytest.mark.parametrize("case", REBASE_KEEPS_BRANCH_SIDE_CASES, ids=lambda case: case.name)
def test_rebase_keeps_branch_side(case: RebaseKeepsBranchSideCase) -> None:
    conflict = EnrichedDiffConflict(
        uuid="conflict",
        base_branch_action=case.base_branch_action,
        base_branch_value=None,
        diff_branch_action=DiffAction.UPDATED,
        diff_branch_value="branch-value",
    )

    assert _rebase_keeps_branch_side(conflict_level=case.conflict_level, conflict=conflict) is case.expected


def test_rebase_constraint_error_messages_name_the_constraint_and_the_node_of_each_error_and_violation() -> None:
    responses = [
        SchemaValidatorPathResponseData(
            constraint_name="attribute.regex.update",
            schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestPerson", field_name="name"),
            error="The checker could not read the nodes",
        ),
        SchemaValidatorPathResponseData(
            constraint_name="attribute.optional.update",
            schema_path=SchemaPath(
                path_type=SchemaPathType.ATTRIBUTE,
                schema_kind="TestCar",
                field_name="color",
                property_name="optional",
            ),
            violations=[
                SchemaViolation(
                    node_id=node_id,
                    node_kind="TestCar",
                    display_label=node_id,
                    full_display_label=node_id,
                    message="The attribute color has no value",
                )
                for node_id in ("car-1", "car-2")
            ],
        ),
        SchemaValidatorPathResponseData(
            constraint_name="attribute.unique.update",
            schema_path=SchemaPath(
                path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="name", property_name="unique"
            ),
        ),
    ]

    assert _rebase_constraint_error_messages(responses=responses) == [
        "The checker could not read the nodes for constraint attribute.regex.update name None and node unknown TestPerson",
        "The attribute color has no value for constraint attribute.optional.update color optional and node car-1 TestCar",
        "The attribute color has no value for constraint attribute.optional.update color optional and node car-2 TestCar",
    ]
