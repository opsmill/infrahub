from __future__ import annotations

import re
from dataclasses import dataclass

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import DiffAction
from infrahub.core.diff.model.path import ConflictLevel, ConflictSelection, EnrichedDiffConflict
from infrahub.core.rebase.conflict_gate import RebaseConflictGate
from infrahub.exceptions import MergeRefusedError
from tests.unit.core.rebase.helpers import FixedConflictLevelReader

BRANCH_NAME = "device-serials"
CONFLICT_PATH = "data/1c8e7d42-9f0b-4e55-8a31-6d2f4b7c9e10/serial/value"
SECOND_CONFLICT_PATH = "data/0b7f6c31-8e9a-4d44-9b20-5c1e3a6b8d0f/serial/value"
THIRD_CONFLICT_PATH = "data/5e2a9d74-3c1b-4f66-a042-7b8d6e5f4c21"

REFUSAL = f"Branch {BRANCH_NAME} contains conflicts with the default branch that must be addressed before rebasing."
REFUSAL_THAT_ASKS_FOR_A_RESOLUTION = (
    f"{REFUSAL} Resolve these conflicts in favor of the branch, in a proposed change or with the ResolveDiffConflict"
    f" mutation, or update the data so that both branches agree: {CONFLICT_PATH}."
)
REFUSAL_THAT_ASKS_FOR_A_DATA_CHANGE = (
    f"{REFUSAL} Update the data so that both branches agree on these conflicts: {CONFLICT_PATH}."
)


def build_conflict(
    *, base_branch_action: DiffAction, selected_branch: ConflictSelection | None
) -> EnrichedDiffConflict:
    return EnrichedDiffConflict(
        uuid="3b9d5a70-4c1e-4f82-a6d3-7e0b2c8f1a95",
        base_branch_action=base_branch_action,
        base_branch_value=None,
        diff_branch_action=DiffAction.UPDATED,
        diff_branch_value="branch-value",
        selected_branch=selected_branch,
    )


async def check(conflicts: list[tuple[str, ConflictLevel, EnrichedDiffConflict]]) -> None:
    conflict_reader = FixedConflictLevelReader(branch_name=BRANCH_NAME, conflicts=conflicts)
    await RebaseConflictGate(conflict_reader=conflict_reader).check(branch=Branch(name=BRANCH_NAME))


@dataclass(frozen=True)
class RefusedConflictCase:
    name: str
    conflict_level: ConflictLevel
    base_branch_action: DiffAction
    expected_refusal: str
    selected_branch: ConflictSelection | None = None


REFUSED_CONFLICT_CASES = [
    RefusedConflictCase(
        name="attribute_updated_on_the_default_branch",
        conflict_level=ConflictLevel.ATTRIBUTE_PROPERTY,
        base_branch_action=DiffAction.UPDATED,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_RESOLUTION,
    ),
    RefusedConflictCase(
        name="attribute_with_the_default_branch_selected",
        conflict_level=ConflictLevel.ATTRIBUTE_PROPERTY,
        base_branch_action=DiffAction.UPDATED,
        selected_branch=ConflictSelection.BASE_BRANCH,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_RESOLUTION,
    ),
    RefusedConflictCase(
        name="attribute_removed_on_the_default_branch",
        conflict_level=ConflictLevel.ATTRIBUTE_PROPERTY,
        base_branch_action=DiffAction.REMOVED,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_DATA_CHANGE,
    ),
    RefusedConflictCase(
        name="attribute_removed_on_the_default_branch_with_the_branch_selected",
        conflict_level=ConflictLevel.ATTRIBUTE_PROPERTY,
        base_branch_action=DiffAction.REMOVED,
        selected_branch=ConflictSelection.DIFF_BRANCH,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_DATA_CHANGE,
    ),
    RefusedConflictCase(
        name="relationship_property_updated_on_the_default_branch",
        conflict_level=ConflictLevel.RELATIONSHIP_PROPERTY,
        base_branch_action=DiffAction.UPDATED,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_DATA_CHANGE,
    ),
    RefusedConflictCase(
        name="cardinality_one_peer",
        conflict_level=ConflictLevel.RELATIONSHIP_ELEMENT,
        base_branch_action=DiffAction.UPDATED,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_DATA_CHANGE,
    ),
    RefusedConflictCase(
        name="node",
        conflict_level=ConflictLevel.NODE,
        base_branch_action=DiffAction.REMOVED,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_DATA_CHANGE,
    ),
    RefusedConflictCase(
        name="node_with_the_branch_selected",
        conflict_level=ConflictLevel.NODE,
        base_branch_action=DiffAction.UPDATED,
        selected_branch=ConflictSelection.DIFF_BRANCH,
        expected_refusal=REFUSAL_THAT_ASKS_FOR_A_DATA_CHANGE,
    ),
]


@pytest.mark.parametrize("case", REFUSED_CONFLICT_CASES, ids=lambda case: case.name)
async def test_check_asks_for_a_resolution_only_for_a_conflict_whose_branch_side_the_rebase_keeps(
    case: RefusedConflictCase,
) -> None:
    conflict = build_conflict(base_branch_action=case.base_branch_action, selected_branch=case.selected_branch)

    with pytest.raises(MergeRefusedError, match=rf"^{re.escape(case.expected_refusal)}$"):
        await check(conflicts=[(CONFLICT_PATH, case.conflict_level, conflict)])


async def test_check_accepts_an_attribute_conflict_with_the_branch_selected() -> None:
    conflict = build_conflict(base_branch_action=DiffAction.UPDATED, selected_branch=ConflictSelection.DIFF_BRANCH)

    await check(conflicts=[(CONFLICT_PATH, ConflictLevel.ATTRIBUTE_PROPERTY, conflict)])


async def test_check_lists_every_conflict_that_refuses_the_rebase_in_one_error() -> None:
    not_selected = build_conflict(base_branch_action=DiffAction.UPDATED, selected_branch=None)
    removed = build_conflict(base_branch_action=DiffAction.REMOVED, selected_branch=None)
    expected_refusal = (
        f"{REFUSAL} Resolve these conflicts in favor of the branch, in a proposed change or with the"
        " ResolveDiffConflict mutation, or update the data so that both branches agree:"
        f" {SECOND_CONFLICT_PATH}, {CONFLICT_PATH}."
        f" Update the data so that both branches agree on these conflicts: {THIRD_CONFLICT_PATH}."
    )

    with pytest.raises(MergeRefusedError, match=rf"^{re.escape(expected_refusal)}$"):
        await check(
            conflicts=[
                (CONFLICT_PATH, ConflictLevel.ATTRIBUTE_PROPERTY, not_selected),
                (THIRD_CONFLICT_PATH, ConflictLevel.NODE, removed),
                (SECOND_CONFLICT_PATH, ConflictLevel.ATTRIBUTE_PROPERTY, not_selected),
            ]
        )
