from __future__ import annotations

import re
from dataclasses import dataclass

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import DiffAction
from infrahub.core.diff.merger.exclusion_plan import MergeExclusionPlanBuilder
from infrahub.core.diff.model.path import (
    BranchTrackingId,
    ConflictLevel,
    EnrichedDiffConflict,
    EnrichedDiffRoot,
)
from infrahub.core.rebase.conflict_checker import RebaseConflictChecker
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import ValidationError
from tests.unit.core.rebase.helpers import FixedConflictedDiffReader

BRANCH_NAME = "device-serials"
DEFAULT_BRANCH_NAME = "main"
DIFF_ID = "6f0d4c1e-8a25-4b7e-9c33-2d1a5e7f9b04"
BRANCHED_FROM = Timestamp("2026-03-01T08:00:00.000000Z")
DIFF_END = Timestamp("2026-03-02T09:10:30.000000Z")
CONFLICT_PATH = "data/1c8e7d42-9f0b-4e55-8a31-6d2f4b7c9e10/serial/value"

REFUSAL = f"Branch {BRANCH_NAME} contains conflicts with the default branch that must be addressed before rebasing."
REFUSAL_THAT_ASKS_FOR_A_RESOLUTION = (
    f"{REFUSAL} Resolve these conflicts in favor of the branch, in a proposed change or with the ResolveDiffConflict"
    f" mutation, or update the data so that both branches agree: {CONFLICT_PATH}."
)
REFUSAL_THAT_ASKS_FOR_A_DATA_CHANGE = (
    f"{REFUSAL} Update the data so that both branches agree on these conflicts: {CONFLICT_PATH}."
)


@dataclass(frozen=True)
class UnresolvedConflictCase:
    name: str
    conflict_level: ConflictLevel
    base_branch_action: DiffAction
    expected_refusal: str


UNRESOLVED_CONFLICT_CASES = [
    UnresolvedConflictCase(
        name="attribute_updated_on_the_default_branch",
        conflict_level=ConflictLevel.ATTRIBUTE_PROPERTY,
        base_branch_action=DiffAction.UPDATED,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_RESOLUTION,
    ),
    UnresolvedConflictCase(
        name="attribute_removed_on_the_default_branch",
        conflict_level=ConflictLevel.ATTRIBUTE_PROPERTY,
        base_branch_action=DiffAction.REMOVED,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_DATA_CHANGE,
    ),
    UnresolvedConflictCase(
        name="relationship_property_updated_on_the_default_branch",
        conflict_level=ConflictLevel.RELATIONSHIP_PROPERTY,
        base_branch_action=DiffAction.UPDATED,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_DATA_CHANGE,
    ),
    UnresolvedConflictCase(
        name="cardinality_one_peer",
        conflict_level=ConflictLevel.RELATIONSHIP_ELEMENT,
        base_branch_action=DiffAction.UPDATED,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_DATA_CHANGE,
    ),
    UnresolvedConflictCase(
        name="node",
        conflict_level=ConflictLevel.NODE,
        base_branch_action=DiffAction.REMOVED,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_DATA_CHANGE,
    ),
]


@pytest.mark.parametrize("case", UNRESOLVED_CONFLICT_CASES, ids=lambda case: case.name)
async def test_check_asks_for_a_resolution_only_for_a_conflict_whose_branch_side_the_rebase_keeps(
    case: UnresolvedConflictCase,
) -> None:
    conflict = EnrichedDiffConflict(
        uuid="3b9d5a70-4c1e-4f82-a6d3-7e0b2c8f1a95",
        base_branch_action=case.base_branch_action,
        base_branch_value=None,
        diff_branch_action=DiffAction.UPDATED,
        diff_branch_value="branch-value",
    )
    diff = EnrichedDiffRoot(
        base_branch_name=DEFAULT_BRANCH_NAME,
        diff_branch_name=BRANCH_NAME,
        from_time=BRANCHED_FROM,
        to_time=DIFF_END,
        uuid=DIFF_ID,
        tracking_id=BranchTrackingId(name=BRANCH_NAME),
    )
    conflict_checker = RebaseConflictChecker(
        branch=Branch(name=BRANCH_NAME),
        diff_repository=FixedConflictedDiffReader(
            conflicts=[(CONFLICT_PATH, case.conflict_level, conflict)],
            conflicted_diff=diff,
        ),
        schema_manager=SchemaManager(),
        exclusion_plan_builder=MergeExclusionPlanBuilder(),
    )

    with pytest.raises(ValidationError, match=rf"^{re.escape(case.expected_refusal)}$"):
        await conflict_checker.check(diff=diff)
