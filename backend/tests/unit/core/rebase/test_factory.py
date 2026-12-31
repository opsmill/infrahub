from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.core.branch import Branch
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE
from infrahub.core.rebase.factory import build_rebase_gate
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.timestamp import Timestamp
from infrahub.lock import get_lock_cache_key
from tests.adapters.cache import MemoryCache
from tests.adapters.worker_liveness import StaticWorkerLiveness

if TYPE_CHECKING:
    from collections.abc import Generator

BRANCH_NAME = "device-serials"
ACTIVE_WORKER_ID = "task-worker-1"
STOPPED_WORKER_ID = "task-worker-2"
GRACE_PERIOD_SECONDS = 60
STARTED_BEFORE_THE_GRACE_PERIOD = 120
"""How many seconds before the read the rebase started: more than the grace period that the test sets, and less than the default one."""


@pytest.fixture
def grace_period_of_one_minute() -> Generator[None]:
    original = config.SETTINGS.main.merge_failure_grace_period_seconds
    config.SETTINGS.main.merge_failure_grace_period_seconds = GRACE_PERIOD_SECONDS
    yield
    config.SETTINGS.main.merge_failure_grace_period_seconds = original


@dataclass(frozen=True)
class LockNamespaceCase:
    name: str
    lock_holders: dict[str, str]
    """The worker that holds the lock of the branch in each namespace named."""

    expected: StagedApplyState


LOCK_NAMESPACE_CASES: list[LockNamespaceCase] = [
    LockNamespaceCase(
        name="only_the_staged_apply_lock_held_by_an_active_worker",
        lock_holders={SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE: ACTIVE_WORKER_ID},
        expected=StagedApplyState.STOPPED_WITHOUT_LOCK,
    ),
    LockNamespaceCase(
        name="rebase_lock_held_by_a_stopped_worker_and_the_staged_apply_lock_by_an_active_one",
        lock_holders={
            BRANCH_REBASE_LOCK_NAMESPACE: STOPPED_WORKER_ID,
            SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE: ACTIVE_WORKER_ID,
        },
        expected=StagedApplyState.STOPPED,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in LOCK_NAMESPACE_CASES])
async def test_rebase_gate_reads_the_rebase_lock_of_the_branch_and_the_grace_period_of_the_settings(
    case: LockNamespaceCase, grace_period_of_one_minute: None
) -> None:
    now = Timestamp()
    branch = Branch(
        name=BRANCH_NAME, rebase_started_at=now.subtract(seconds=STARTED_BEFORE_THE_GRACE_PERIOD).to_string()
    )
    cache = MemoryCache()
    for namespace, worker_id in case.lock_holders.items():
        await cache.set(
            key=get_lock_cache_key(name=BRANCH_NAME, namespace=namespace),
            value=f"{now.subtract(seconds=STARTED_BEFORE_THE_GRACE_PERIOD + 1).to_string()}::{worker_id}",
        )
    gate = build_rebase_gate(cache=cache, worker_liveness=StaticWorkerLiveness(active_worker_ids={ACTIVE_WORKER_ID}))

    state = await gate.read_state(branch=branch)

    assert state == case.expected
