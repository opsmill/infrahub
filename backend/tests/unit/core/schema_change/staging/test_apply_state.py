from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.schema_change.staging.apply_state import StagedApplyState, describe_unfinished_apply

BRANCH_NAME = "device-serials"


@dataclass(frozen=True)
class UnfinishedApplyTextCase:
    name: str
    state: StagedApplyState
    expected: str | None


UNFINISHED_APPLY_TEXT_CASES: list[UnfinishedApplyTextCase] = [
    UnfinishedApplyTextCase(name="no_apply", state=StagedApplyState.NONE, expected=None),
    UnfinishedApplyTextCase(
        name="running",
        state=StagedApplyState.RUNNING,
        expected=(
            f"An apply of the schema change staged on branch '{BRANCH_NAME}' is running. "
            "Wait until the task 'Apply the staged schema change' of the branch ends, then retry."
        ),
    ),
    UnfinishedApplyTextCase(
        name="stopped",
        state=StagedApplyState.STOPPED,
        expected=f"An apply of the schema change staged on branch '{BRANCH_NAME}' stopped before it ended. "
        f"Run 'infrahub recover apply {BRANCH_NAME}' to roll it back.",
    ),
    UnfinishedApplyTextCase(
        name="stopped_without_lock",
        state=StagedApplyState.STOPPED_WITHOUT_LOCK,
        expected=f"An apply of the schema change staged on branch '{BRANCH_NAME}' stopped before it ended, "
        f"and no worker holds its lock. Run 'infrahub recover apply {BRANCH_NAME} --force' to roll it back.",
    ),
    UnfinishedApplyTextCase(
        name="left_running",
        state=StagedApplyState.LEFT_RUNNING,
        expected=f"An earlier apply of the schema change staged on branch '{BRANCH_NAME}' is still recorded as "
        f"running, but it no longer holds the lock of the apply. Run 'infrahub recover apply {BRANCH_NAME} --force' "
        "to roll it back.",
    ),
    UnfinishedApplyTextCase(
        name="lock_left",
        state=StagedApplyState.LOCK_LEFT,
        expected=f"A worker that stopped still holds the lock of the apply of the schema change staged on branch "
        f"'{BRANCH_NAME}'. Wait until the lock cleanup task deletes the lock, or run "
        f"'infrahub recover apply {BRANCH_NAME}' to clear it now.",
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in UNFINISHED_APPLY_TEXT_CASES])
def test_each_state_of_an_apply_gives_its_refusal_text_and_no_apply_gives_none(case: UnfinishedApplyTextCase) -> None:
    assert describe_unfinished_apply(branch_name=BRANCH_NAME, state=case.state) == case.expected
