"""The detection of an apply of a staged schema change whose worker stopped, and the reconciliation of the write blocks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.initialization import create_branch
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.core.schema_change.staging.apply_branch_status import StoredStagedApplyBranchStatusWriter
from infrahub.core.schema_change.staging.apply_failure_identifier import StagedApplyFailureIdentifier
from infrahub.core.schema_change.staging.apply_lock_reader import StagedApplyLockReader
from infrahub.core.schema_change.staging.apply_write_blocker import (
    StagedApplyProtectionState,
    StagedApplyWriteBlocker,
)
from infrahub.core.timestamp import Timestamp
from infrahub.lock import InfrahubLockRegistry, get_lock_cache_key
from tests.adapters.cache import MemoryCache
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.component.core.schema_change.helpers import STOPPED_APPLY_AGE_HOURS
from tests.helpers.log import find_logged_event

from .helpers import STOPPED_WORKER_ID, block_branch_for_an_apply, lock_token

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

ACTIVE_WORKER_ID = "task-worker-active"
GRACE_PERIOD_SECONDS = 180


@dataclass(frozen=True)
class SeededBranch:
    name: str
    status: BranchStatus
    has_write_block: bool
    """Whether the cache holds the write block of the status of the branch; an open branch holds an applying block."""

    lock_holder: str | None
    lock_requested_long_ago: bool
    expected_status: BranchStatus
    expected_protection: StagedApplyProtectionState | None


SEEDED_BRANCHES: list[SeededBranch] = [
    SeededBranch(
        name="apply-of-a-stopped-worker",
        status=BranchStatus.APPLYING,
        has_write_block=True,
        lock_holder=STOPPED_WORKER_ID,
        lock_requested_long_ago=True,
        expected_status=BranchStatus.APPLY_FAILED,
        expected_protection=StagedApplyProtectionState.APPLY_FAILED,
    ),
    SeededBranch(
        name="apply-of-an-active-worker-without-a-block",
        status=BranchStatus.APPLYING,
        has_write_block=False,
        lock_holder=ACTIVE_WORKER_ID,
        lock_requested_long_ago=True,
        expected_status=BranchStatus.APPLYING,
        expected_protection=StagedApplyProtectionState.APPLYING,
    ),
    SeededBranch(
        name="apply-of-a-stopped-worker-inside-the-grace-period",
        status=BranchStatus.APPLYING,
        has_write_block=True,
        lock_holder=STOPPED_WORKER_ID,
        lock_requested_long_ago=False,
        expected_status=BranchStatus.APPLYING,
        expected_protection=StagedApplyProtectionState.APPLYING,
    ),
    SeededBranch(
        name="apply-without-a-lock",
        status=BranchStatus.APPLYING,
        has_write_block=True,
        lock_holder=None,
        lock_requested_long_ago=True,
        expected_status=BranchStatus.APPLYING,
        expected_protection=StagedApplyProtectionState.APPLYING,
    ),
    SeededBranch(
        name="failed-apply-without-a-block",
        status=BranchStatus.APPLY_FAILED,
        has_write_block=False,
        lock_holder=None,
        lock_requested_long_ago=True,
        expected_status=BranchStatus.APPLY_FAILED,
        expected_protection=StagedApplyProtectionState.APPLY_FAILED,
    ),
    SeededBranch(
        name="open-branch-with-a-block-and-no-lock",
        status=BranchStatus.OPEN,
        has_write_block=True,
        lock_holder=None,
        lock_requested_long_ago=True,
        expected_status=BranchStatus.OPEN,
        expected_protection=None,
    ),
    SeededBranch(
        name="open-branch-whose-apply-is-starting",
        status=BranchStatus.OPEN,
        has_write_block=True,
        lock_holder=ACTIVE_WORKER_ID,
        lock_requested_long_ago=False,
        expected_status=BranchStatus.OPEN,
        expected_protection=StagedApplyProtectionState.APPLYING,
    ),
]


@dataclass(frozen=True)
class BranchOutcome:
    status: BranchStatus
    protection: StagedApplyProtectionState | None


async def _read_outcomes(db: InfrahubDatabase, cache: MemoryCache) -> dict[str, BranchOutcome]:
    write_blocker = StagedApplyWriteBlocker(cache=cache)
    return {
        seeded.name: BranchOutcome(
            status=(await Branch.get_by_name(db=db, name=seeded.name)).status,
            protection=await write_blocker.get(branch=seeded.name),
        )
        for seeded in SEEDED_BRANCHES
    }


EXPECTED_OUTCOMES = {
    seeded.name: BranchOutcome(status=seeded.expected_status, protection=seeded.expected_protection)
    for seeded in SEEDED_BRANCHES
}


class TestDetectionOfStoppedApplies:
    """The branches are seeded once; the first scan flags and reconciles them, and a second scan changes nothing."""

    @pytest.fixture(scope="class")
    async def cache(self) -> MemoryCache:
        return MemoryCache()

    @pytest.fixture(scope="class")
    async def seeded(self, db: InfrahubDatabase, cache: MemoryCache, default_branch_scope_class: Branch) -> None:
        write_blocker = StagedApplyWriteBlocker(cache=cache)
        long_ago = Timestamp().subtract(hours=STOPPED_APPLY_AGE_HOURS)
        for seeded in SEEDED_BRANCHES:
            await create_branch(db=db, branch_name=seeded.name)
            if seeded.status == BranchStatus.OPEN:
                await write_blocker.set(branch=seeded.name, state=StagedApplyProtectionState.APPLYING)
            else:
                await block_branch_for_an_apply(db=db, cache=cache, branch_name=seeded.name, status=seeded.status)
                if not seeded.has_write_block:
                    await write_blocker.delete(branch=seeded.name)
            if seeded.lock_holder is not None:
                await cache.set(
                    key=get_lock_cache_key(name=seeded.name, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE),
                    value=lock_token(
                        seeded.lock_holder, requested_at=long_ago if seeded.lock_requested_long_ago else None
                    ),
                )

    def _identifier(self, db: InfrahubDatabase, cache: MemoryCache) -> StagedApplyFailureIdentifier:
        write_blocker = StagedApplyWriteBlocker(cache=cache)
        return StagedApplyFailureIdentifier(
            db=db,
            lock_reader=StagedApplyLockReader(
                cache=cache,
                lock_registry=InfrahubLockRegistry(local_only=True),
                worker_liveness=StaticWorkerLiveness(active_worker_ids={ACTIVE_WORKER_ID}),
                grace_period_seconds=GRACE_PERIOD_SECONDS,
                clock=Timestamp,
            ),
            write_blocker=write_blocker,
            branch_status=StoredStagedApplyBranchStatusWriter(db=db, write_blocker=write_blocker),
        )

    async def test_scan_flags_the_apply_of_a_stopped_worker_and_aligns_each_write_block_with_its_branch(
        self, db: InfrahubDatabase, cache: MemoryCache, seeded: None, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level("WARNING", logger="infrahub"):
            flagged = await self._identifier(db=db, cache=cache).scan()

        assert flagged == ["apply-of-a-stopped-worker"]
        assert await _read_outcomes(db=db, cache=cache) == EXPECTED_OUTCOMES
        logged = find_logged_event(
            caplog, event="schema_change.staged_apply.failure.detected", branch="apply-of-a-stopped-worker"
        )
        assert logged is not None
        assert logged["worker_id"] == STOPPED_WORKER_ID

    async def test_second_scan_flags_nothing_and_changes_nothing(
        self, db: InfrahubDatabase, cache: MemoryCache, seeded: None
    ) -> None:
        flagged = await self._identifier(db=db, cache=cache).scan()

        assert flagged == []
        assert await _read_outcomes(db=db, cache=cache) == EXPECTED_OUTCOMES
