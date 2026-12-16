from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.core.schema_change.staging.apply_state import (
    StagedApplyState,
    StagedApplyStateReader,
    describe_unfinished_apply,
)
from infrahub.core.schema_change.staging.apply_write_blocker import (
    StagedApplyProtectionState,
    StagedApplyWriteBlocker,
)
from infrahub.core.timestamp import Timestamp
from infrahub.lock import get_lock_cache_key
from tests.adapters.cache import MemoryCache
from tests.adapters.worker_liveness import StaticWorkerLiveness

BRANCH_NAME = "device-serials"
OTHER_BRANCH_NAME = "site-codes"
ACTIVE_WORKER_ID = "task-worker-1"
STOPPED_WORKER_ID = "task-worker-2"
GRACE_PERIOD_SECONDS = 60
NOW = Timestamp("2026-03-02T09:10:00.000000Z")
STARTED_INSIDE_THE_GRACE_PERIOD = Timestamp("2026-03-02T09:09:30.000000Z")
STARTED_BEFORE_THE_GRACE_PERIOD = Timestamp("2026-03-02T09:05:00.000000Z")


def lock_token(worker_id: str, requested_at: Timestamp = STARTED_BEFORE_THE_GRACE_PERIOD) -> str:
    return f"{requested_at.to_string()}::{worker_id}"


def build_reader(cache: MemoryCache) -> StagedApplyStateReader:
    return StagedApplyStateReader(
        cache=cache,
        write_blocker=StagedApplyWriteBlocker(cache=cache),
        worker_liveness=StaticWorkerLiveness(active_worker_ids={ACTIVE_WORKER_ID}),
        grace_period_seconds=GRACE_PERIOD_SECONDS,
    )


async def read_state(
    *,
    started_at: Timestamp | None,
    lock_holders: dict[str, str],
    lock_requested_at: Timestamp = STARTED_BEFORE_THE_GRACE_PERIOD,
    protection: StagedApplyProtectionState | None = None,
) -> StagedApplyState:
    """Read the apply state of the branch, with the apply lock of each branch given held by the worker given."""
    cache = MemoryCache()
    for branch, worker_id in lock_holders.items():
        await cache.set(
            key=get_lock_cache_key(name=branch, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE),
            value=lock_token(worker_id=worker_id, requested_at=lock_requested_at),
        )
    if protection is not None:
        await StagedApplyWriteBlocker(cache=cache).set(branch=BRANCH_NAME, state=protection)
    return await build_reader(cache=cache).read(branch=BRANCH_NAME, running_apply_started_at=started_at, now=NOW)


@dataclass(frozen=True)
class ApplyStateCase:
    name: str
    started_at: Timestamp | None
    lock_holders: dict[str, str]
    """The worker that holds the apply lock of each branch named."""

    expected: StagedApplyState
    lock_requested_at: Timestamp = STARTED_BEFORE_THE_GRACE_PERIOD
    protection: StagedApplyProtectionState | None = None


APPLY_STATE_CASES: list[ApplyStateCase] = [
    ApplyStateCase(
        name="no_running_apply",
        started_at=None,
        lock_holders={},
        expected=StagedApplyState.NONE,
    ),
    ApplyStateCase(
        name="no_running_apply_with_the_lock_held_by_an_active_worker",
        started_at=None,
        lock_holders={BRANCH_NAME: ACTIVE_WORKER_ID},
        expected=StagedApplyState.RUNNING,
    ),
    ApplyStateCase(
        name="no_running_apply_with_the_lock_asked_for_by_a_stopped_worker_inside_the_grace_period",
        started_at=None,
        lock_holders={BRANCH_NAME: STOPPED_WORKER_ID},
        lock_requested_at=STARTED_INSIDE_THE_GRACE_PERIOD,
        expected=StagedApplyState.RUNNING,
    ),
    ApplyStateCase(
        name="no_running_apply_with_the_lock_held_by_a_stopped_worker_after_the_grace_period",
        started_at=None,
        lock_holders={BRANCH_NAME: STOPPED_WORKER_ID},
        expected=StagedApplyState.LOCK_LEFT,
    ),
    ApplyStateCase(
        name="no_running_apply_on_a_branch_whose_apply_failed",
        started_at=None,
        lock_holders={},
        protection=StagedApplyProtectionState.APPLY_FAILED,
        expected=StagedApplyState.STOPPED,
    ),
    ApplyStateCase(
        name="running_apply_without_a_lock_on_a_branch_whose_apply_failed",
        started_at=STARTED_BEFORE_THE_GRACE_PERIOD,
        lock_holders={},
        protection=StagedApplyProtectionState.APPLY_FAILED,
        expected=StagedApplyState.STOPPED,
    ),
    ApplyStateCase(
        name="running_apply_inside_the_grace_period_on_a_branch_whose_apply_runs",
        started_at=STARTED_INSIDE_THE_GRACE_PERIOD,
        lock_holders={},
        protection=StagedApplyProtectionState.APPLYING,
        expected=StagedApplyState.RUNNING,
    ),
    ApplyStateCase(
        name="lock_held_by_an_active_worker_after_the_grace_period",
        started_at=STARTED_BEFORE_THE_GRACE_PERIOD,
        lock_holders={BRANCH_NAME: ACTIVE_WORKER_ID},
        expected=StagedApplyState.RUNNING,
    ),
    ApplyStateCase(
        name="lock_held_by_a_stopped_worker_inside_the_grace_period",
        started_at=STARTED_INSIDE_THE_GRACE_PERIOD,
        lock_holders={BRANCH_NAME: STOPPED_WORKER_ID},
        expected=StagedApplyState.RUNNING,
    ),
    ApplyStateCase(
        name="no_lock_inside_the_grace_period",
        started_at=STARTED_INSIDE_THE_GRACE_PERIOD,
        lock_holders={},
        expected=StagedApplyState.RUNNING,
    ),
    ApplyStateCase(
        name="lock_held_by_a_stopped_worker_after_the_grace_period",
        started_at=STARTED_BEFORE_THE_GRACE_PERIOD,
        lock_holders={BRANCH_NAME: STOPPED_WORKER_ID},
        expected=StagedApplyState.STOPPED,
    ),
    ApplyStateCase(
        name="no_lock_after_the_grace_period",
        started_at=STARTED_BEFORE_THE_GRACE_PERIOD,
        lock_holders={},
        expected=StagedApplyState.STOPPED_WITHOUT_LOCK,
    ),
    ApplyStateCase(
        name="only_the_lock_of_another_branch_held_by_an_active_worker_after_the_grace_period",
        started_at=STARTED_BEFORE_THE_GRACE_PERIOD,
        lock_holders={OTHER_BRANCH_NAME: ACTIVE_WORKER_ID},
        expected=StagedApplyState.STOPPED_WITHOUT_LOCK,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in APPLY_STATE_CASES])
async def test_read_tells_a_running_apply_from_a_stopped_one(case: ApplyStateCase) -> None:
    state = await read_state(
        started_at=case.started_at,
        lock_holders=case.lock_holders,
        lock_requested_at=case.lock_requested_at,
        protection=case.protection,
    )

    assert state == case.expected


async def test_read_of_an_unreadable_lock_token_after_the_grace_period_returns_stopped_without_lock() -> None:
    cache = MemoryCache()
    await cache.set(
        key=get_lock_cache_key(name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE),
        value=ACTIVE_WORKER_ID,
    )
    reader = build_reader(cache=cache)

    state = await reader.read(branch=BRANCH_NAME, running_apply_started_at=STARTED_BEFORE_THE_GRACE_PERIOD, now=NOW)

    assert state == StagedApplyState.STOPPED_WITHOUT_LOCK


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
        expected=f"An apply of the schema change staged on branch '{BRANCH_NAME}' is running.",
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
