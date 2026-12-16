from __future__ import annotations

import asyncio
import contextvars
from dataclasses import dataclass

import pytest

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.core.schema_change.staging.apply_lock_reader import (
    StagedApplyLock,
    StagedApplyLockReader,
    StagedApplyLockStatus,
)
from infrahub.core.timestamp import Timestamp
from infrahub.lock import InfrahubLockRegistry, get_lock_cache_key
from infrahub.services.protocols import WorkerLiveness
from tests.adapters.cache import MemoryCache
from tests.unit.core.schema_change.staging.helpers import SteppingClock

BRANCH_NAME = "device-serials"
OTHER_BRANCH_NAME = "site-codes"
ACTIVE_WORKER_ID = "task-worker-1"
STOPPED_WORKER_ID = "task-worker-2"
GRACE_PERIOD_SECONDS = 60
NOW = Timestamp("2026-03-02T09:10:00.000000Z")
INSIDE_THE_GRACE_PERIOD = Timestamp("2026-03-02T09:09:30.000000Z")
AT_THE_END_OF_THE_GRACE_PERIOD = Timestamp("2026-03-02T09:09:00.000000Z")
BEFORE_THE_GRACE_PERIOD = Timestamp("2026-03-02T09:05:00.000000Z")


class CountingWorkerLiveness(WorkerLiveness):
    """Reports a fixed set of active workers, and counts each listing."""

    def __init__(self, active_worker_ids: set[str]) -> None:
        self.active_worker_ids = active_worker_ids
        self.nbr_listings = 0

    async def list_active_worker_ids(self) -> set[str]:
        self.nbr_listings += 1
        return self.active_worker_ids


def lock_token(worker_id: str, requested_at: Timestamp) -> str:
    return f"{requested_at.to_string()}::{worker_id}"


@dataclass
class LockReading:
    reader: StagedApplyLockReader
    cache: MemoryCache
    lock_registry: InfrahubLockRegistry
    worker_liveness: CountingWorkerLiveness

    async def store_token(self, branch: str, token: str) -> None:
        await self.cache.set(
            key=get_lock_cache_key(name=branch, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE), value=token
        )


def build_reading() -> LockReading:
    cache = MemoryCache()
    lock_registry = InfrahubLockRegistry(local_only=True)
    worker_liveness = CountingWorkerLiveness(active_worker_ids={ACTIVE_WORKER_ID})
    return LockReading(
        reader=StagedApplyLockReader(
            cache=cache,
            lock_registry=lock_registry,
            worker_liveness=worker_liveness,
            grace_period_seconds=GRACE_PERIOD_SECONDS,
            clock=SteppingClock(start=NOW, step_seconds=0),
        ),
        cache=cache,
        lock_registry=lock_registry,
        worker_liveness=worker_liveness,
    )


@dataclass(frozen=True)
class LockCase:
    name: str
    token: str | None
    expected: StagedApplyLock


LOCK_CASES: list[LockCase] = [
    LockCase(
        name="absent_lock",
        token=None,
        expected=StagedApplyLock(status=StagedApplyLockStatus.ABSENT, worker_id=None),
    ),
    LockCase(
        name="token_that_names_no_worker",
        token=ACTIVE_WORKER_ID,
        expected=StagedApplyLock(status=StagedApplyLockStatus.ABSENT, worker_id=None),
    ),
    LockCase(
        name="lock_held_by_an_active_worker_after_the_grace_period",
        token=lock_token(worker_id=ACTIVE_WORKER_ID, requested_at=BEFORE_THE_GRACE_PERIOD),
        expected=StagedApplyLock(status=StagedApplyLockStatus.HELD, worker_id=ACTIVE_WORKER_ID),
    ),
    LockCase(
        name="lock_asked_for_by_a_stopped_worker_inside_the_grace_period",
        token=lock_token(worker_id=STOPPED_WORKER_ID, requested_at=INSIDE_THE_GRACE_PERIOD),
        expected=StagedApplyLock(status=StagedApplyLockStatus.HELD, worker_id=STOPPED_WORKER_ID),
    ),
    LockCase(
        name="lock_asked_for_by_a_stopped_worker_at_the_end_of_the_grace_period",
        token=lock_token(worker_id=STOPPED_WORKER_ID, requested_at=AT_THE_END_OF_THE_GRACE_PERIOD),
        expected=StagedApplyLock(status=StagedApplyLockStatus.HELD, worker_id=STOPPED_WORKER_ID),
    ),
    LockCase(
        name="lock_held_by_a_stopped_worker_after_the_grace_period",
        token=lock_token(worker_id=STOPPED_WORKER_ID, requested_at=BEFORE_THE_GRACE_PERIOD),
        expected=StagedApplyLock(status=StagedApplyLockStatus.LEFT, worker_id=STOPPED_WORKER_ID),
    ),
    LockCase(
        name="lock_of_a_stopped_worker_whose_token_tells_no_time",
        token=f"not-a-time::{STOPPED_WORKER_ID}",
        expected=StagedApplyLock(status=StagedApplyLockStatus.HELD, worker_id=STOPPED_WORKER_ID),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in LOCK_CASES])
async def test_read_tells_a_lock_that_a_stopped_worker_left_from_a_held_or_absent_one(case: LockCase) -> None:
    reading = build_reading()
    if case.token is not None:
        await reading.store_token(branch=BRANCH_NAME, token=case.token)
    await reading.store_token(
        branch=OTHER_BRANCH_NAME, token=lock_token(worker_id=ACTIVE_WORKER_ID, requested_at=BEFORE_THE_GRACE_PERIOD)
    )

    assert await reading.reader.read(branch=BRANCH_NAME) == case.expected


async def test_read_each_lists_the_active_workers_once_for_every_lock_past_the_grace_period() -> None:
    reading = build_reading()
    await reading.store_token(
        branch=BRANCH_NAME, token=lock_token(worker_id=STOPPED_WORKER_ID, requested_at=BEFORE_THE_GRACE_PERIOD)
    )
    await reading.store_token(
        branch=OTHER_BRANCH_NAME, token=lock_token(worker_id=ACTIVE_WORKER_ID, requested_at=BEFORE_THE_GRACE_PERIOD)
    )

    locks = await reading.reader.read_each(branches=[BRANCH_NAME, OTHER_BRANCH_NAME])

    assert {branch: apply_lock.status for branch, apply_lock in locks.items()} == {
        BRANCH_NAME: StagedApplyLockStatus.LEFT,
        OTHER_BRANCH_NAME: StagedApplyLockStatus.HELD,
    }
    assert reading.worker_liveness.nbr_listings == 1


async def test_read_each_lists_no_active_worker_when_no_lock_is_past_the_grace_period() -> None:
    reading = build_reading()
    await reading.store_token(
        branch=BRANCH_NAME, token=lock_token(worker_id=STOPPED_WORKER_ID, requested_at=INSIDE_THE_GRACE_PERIOD)
    )

    await reading.reader.read_each(branches=[BRANCH_NAME, OTHER_BRANCH_NAME])

    assert reading.worker_liveness.nbr_listings == 0


async def test_list_locked_branches_returns_each_branch_with_an_apply_lock_key() -> None:
    reading = build_reading()
    await reading.store_token(branch=OTHER_BRANCH_NAME, token=ACTIVE_WORKER_ID)
    await reading.store_token(
        branch=BRANCH_NAME, token=lock_token(worker_id=ACTIVE_WORKER_ID, requested_at=BEFORE_THE_GRACE_PERIOD)
    )
    await reading.cache.set(key=get_lock_cache_key(name="global.schema"), value=ACTIVE_WORKER_ID)

    assert await reading.reader.list_locked_branches() == [BRANCH_NAME, OTHER_BRANCH_NAME]


async def test_apply_lock_is_held_by_the_task_that_holds_it_and_by_no_task_that_does_not_copy_its_context() -> None:
    reading = build_reading()
    apply_lock = reading.lock_registry.get(name=BRANCH_NAME, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)

    async def is_held() -> bool:
        return reading.reader.is_held_by_current_task(branch=BRANCH_NAME)

    before = await is_held()
    async with apply_lock:
        while_held = (await is_held(), await asyncio.create_task(is_held(), context=contextvars.Context()))
        of_another_branch = reading.reader.is_held_by_current_task(branch=OTHER_BRANCH_NAME)

    assert (before, while_held, of_another_branch) == (False, (True, False), False)


@pytest.mark.parametrize(
    ("since", "expected"),
    [
        pytest.param(INSIDE_THE_GRACE_PERIOD, True, id="inside"),
        pytest.param(AT_THE_END_OF_THE_GRACE_PERIOD, True, id="at_the_end"),
        pytest.param(BEFORE_THE_GRACE_PERIOD, False, id="after"),
    ],
)
def test_grace_period_lasts_until_its_end_included(since: Timestamp, expected: bool) -> None:
    assert build_reading().reader.is_in_grace_period(since=since) is expected
