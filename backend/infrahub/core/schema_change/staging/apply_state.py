from __future__ import annotations

from enum import Enum

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_ENDED_DURING_REQUEST_ERROR


class StagedApplyState(Enum):
    NONE = "none"
    RUNNING = "running"
    STOPPED = "stopped"
    """The worker that holds the lock of the apply is not active, or the branch is apply failed."""

    STOPPED_WITHOUT_LOCK = "stopped_without_lock"
    """No worker holds the lock of the apply, so its recovery must be forced."""

    LEFT_RUNNING = "left_running"
    """The application of an apply is running while the caller holds the lock of the apply, so no worker runs it."""

    LOCK_LEFT = "lock_left"
    """No application of an apply is running, and a worker that is not active holds the lock of the apply."""


def describe_running_apply(*, branch_name: str) -> str:
    """Return the refusal of a request on the staged schema change of a branch while an apply of it runs."""
    return (
        f"An apply of the schema change staged on branch '{branch_name}' is running. "
        "Wait until the task 'Apply the staged schema change' of the branch ends, then retry."
    )


def describe_apply_ended_during_request(*, branch_name: str) -> str:
    """Return the refusal of a request whose write found a running apply that ended before the next read of the apply."""
    return SCHEMA_CHANGE_STAGED_APPLY_ENDED_DURING_REQUEST_ERROR.format(branch=branch_name)


def describe_stopped_apply(*, branch_name: str) -> str:
    """Return the refusal of a request on a branch whose apply stopped, or failed without a complete rollback."""
    return (
        f"An apply of the schema change staged on branch '{branch_name}' stopped before it ended. "
        f"Run 'infrahub recover apply {branch_name}' to roll it back."
    )


def describe_stopped_apply_without_lock(*, branch_name: str) -> str:
    """Return the refusal of a request on a branch whose apply stopped while no worker holds its lock."""
    return (
        f"An apply of the schema change staged on branch '{branch_name}' stopped before it ended, "
        f"and no worker holds its lock. Run 'infrahub recover apply {branch_name} --force' to roll it back."
    )


def describe_unfinished_apply(*, branch_name: str, state: StagedApplyState) -> str | None:
    """Return why the state of an apply refuses a request on the staged schema change of a branch, or none when it refuses nothing."""
    match state:
        case StagedApplyState.NONE:
            return None
        case StagedApplyState.RUNNING:
            return describe_running_apply(branch_name=branch_name)
        case StagedApplyState.STOPPED:
            return describe_stopped_apply(branch_name=branch_name)
        case StagedApplyState.STOPPED_WITHOUT_LOCK:
            return describe_stopped_apply_without_lock(branch_name=branch_name)
        case StagedApplyState.LEFT_RUNNING:
            return (
                f"An earlier apply of the schema change staged on branch '{branch_name}' is still recorded as "
                f"running, but it no longer holds the lock of the apply. Run 'infrahub recover apply {branch_name} "
                "--force' to roll it back."
            )
        case StagedApplyState.LOCK_LEFT:
            return (
                f"A worker that stopped still holds the lock of the apply of the schema change staged on branch "
                f"'{branch_name}'. Wait until the lock cleanup task deletes the lock, or run "
                f"'infrahub recover apply {branch_name}' to clear it now."
            )
