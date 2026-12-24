from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.models import SchemaBranchHash
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE
from infrahub.core.rebase.gate import RebaseGate
from infrahub.core.rebase.rebase_locker import RebaseLocker
from infrahub.core.rebase.stopped_rebase_ender import StoppedRebaseEnder, StoppedRebaseOutcome
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import InitializationError
from infrahub.lock import GLOBAL_GRAPH_LOCK, GLOBAL_SCHEMA_LOCK, get_lock_cache_key
from infrahub.locks.cleaner import StaleLockCleaner
from tests.adapters.cache import MemoryCache
from tests.adapters.lock import RecordingLockRegistry
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.unit.core.rebase.helpers import (
    ANNOUNCE_REFRESH,
    DELETE_CLOSED_EDGES,
    OPEN_STATE_UNLESS_UPGRADE_NEEDED,
    REFRESH_BRANCH,
    REMOVE_START_TIMES,
    RESTORE_START_TIMES,
    RESTORE_STATE,
    CallLog,
    RecordingBranchGraphRebaser,
    RecordingBranchRefreshAnnouncer,
    RecordingRebaseStateStore,
    StateOpen,
    StateRestore,
    StoredBranchRead,
    read_sequence,
)
from tests.unit.core.schema_change.staging.helpers import ApplyStateReadCall, FixedApplyStateReader, SteppingClock

BRANCH_NAME = "device-serials"
USER_ID = "17a41f28-3bbd-4b6d-9b55-6f0c5d2a8e11"
SCHEMA_HASH = SchemaBranchHash(main="5f2a9c1e")
REBASE_STARTED_AT = "2026-03-02T09:10:01.000000Z"
BRANCHED_FROM_AFTER_THE_MOVE = "2026-03-02T09:10:30.000000Z"
REQUEST_AT = Timestamp("2026-03-02T09:20:00.000000Z")
ACTIVE_WORKER_ID = "task-worker-1"
STOPPED_WORKER_ID = "task-worker-2"
REBASE_LOCK = f"{BRANCH_REBASE_LOCK_NAMESPACE}.{BRANCH_NAME}"
REBASE_LOCK_KEY = get_lock_cache_key(name=BRANCH_NAME, namespace=BRANCH_REBASE_LOCK_NAMESPACE)
GRAPH_LOCK_KEY = get_lock_cache_key(name=GLOBAL_GRAPH_LOCK)
SCHEMA_LOCK_KEY = get_lock_cache_key(name=GLOBAL_SCHEMA_LOCK)
LOCK_TOKEN_OF_THE_ACTIVE_WORKER = f"{REBASE_STARTED_AT}::{ACTIVE_WORKER_ID}"
LOCK_TOKEN_OF_THE_STOPPED_WORKER = f"{REBASE_STARTED_AT}::{STOPPED_WORKER_ID}"


@dataclass
class Ender:
    """An ender built on doubles, with each double that a test reads."""

    ender: StoppedRebaseEnder
    calls: CallLog
    cache: MemoryCache
    state_reader: FixedApplyStateReader
    refresh_announcer: RecordingBranchRefreshAnnouncer
    graph_rebaser: RecordingBranchGraphRebaser
    state_store: RecordingRebaseStateStore

    @property
    def sequence(self) -> list[str]:
        return read_sequence(timeline=self.calls.timeline)


def build_ender(*, state: StagedApplyState = StagedApplyState.STOPPED, stored_branch: Branch | None = None) -> Ender:
    """Build an ender on doubles.

    Args:
        state: What the reader of the state of a rebase returns.
        stored_branch: The branch as the database holds it once the rebase lock is taken, when it differs from the
            branch object.

    """
    calls = CallLog()
    cache = MemoryCache()
    state_reader = FixedApplyStateReader(state=state)
    refresh_announcer = RecordingBranchRefreshAnnouncer(calls=calls)
    graph_rebaser = RecordingBranchGraphRebaser(calls=calls)
    state_store = RecordingRebaseStateStore(calls=calls, refreshes=[StoredBranchRead(branch=stored_branch)])
    lock_cleaner = StaleLockCleaner(
        cache=cache, worker_liveness=StaticWorkerLiveness(active_worker_ids={ACTIVE_WORKER_ID})
    )
    lock_registry = RecordingLockRegistry(timeline=calls.timeline)
    ender = StoppedRebaseEnder(
        rebase_gate=RebaseGate(state_reader=state_reader, clock=SteppingClock(start=REQUEST_AT, step_seconds=1)),
        rebase_locker=RebaseLocker(
            lock_cleaner=lock_cleaner, lock_registry=lock_registry, branch_refresher=state_store
        ),
        lock_cleaner=lock_cleaner,
        lock_registry=lock_registry,
        refresh_announcer=refresh_announcer,
        graph_rebaser=graph_rebaser,
        state_store=state_store,
    )
    return Ender(
        ender=ender,
        calls=calls,
        cache=cache,
        state_reader=state_reader,
        refresh_announcer=refresh_announcer,
        graph_rebaser=graph_rebaser,
        state_store=state_store,
    )


def build_branch_in_a_rebase(*, branched_from: str) -> Branch:
    return Branch(
        name=BRANCH_NAME,
        status=BranchStatus.NEED_REBASE,
        status_before_rebase=BranchStatus.OPEN,
        branched_from=branched_from,
        schema_hash=SCHEMA_HASH,
        rebase_started_at=REBASE_STARTED_AT,
    )


CALLS_OF_A_RESTORE = [RESTORE_START_TIMES, RESTORE_STATE]
CALLS_OF_A_FINISH = [DELETE_CLOSED_EDGES, REMOVE_START_TIMES, OPEN_STATE_UNLESS_UPGRADE_NEEDED]


@dataclass(frozen=True)
class EndCase:
    name: str
    branched_from: str
    outcome: StoppedRebaseOutcome
    calls: list[str]
    deletion_at: list[Timestamp]
    """The rebase time of each deletion of the closed edges."""


END_CASES = [
    EndCase(
        name="branched_from_is_earlier_than_the_start_time",
        branched_from="2026-03-01T08:00:00.000000Z",
        outcome=StoppedRebaseOutcome.STATUS_RESTORED,
        calls=CALLS_OF_A_RESTORE,
        deletion_at=[],
    ),
    EndCase(
        name="branched_from_is_the_start_time",
        branched_from=REBASE_STARTED_AT,
        outcome=StoppedRebaseOutcome.FINISHED,
        calls=CALLS_OF_A_FINISH,
        deletion_at=[Timestamp(REBASE_STARTED_AT)],
    ),
    EndCase(
        name="branched_from_is_later_than_the_start_time",
        branched_from="2026-03-02T09:10:30.000000Z",
        outcome=StoppedRebaseOutcome.FINISHED,
        calls=CALLS_OF_A_FINISH,
        deletion_at=[Timestamp("2026-03-02T09:10:30.000000Z")],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in END_CASES])
async def test_end_finishes_a_branch_whose_branched_from_is_the_start_time_or_later_and_restores_an_earlier_one(
    case: EndCase,
) -> None:
    ender = build_ender()
    branch = build_branch_in_a_rebase(branched_from=case.branched_from)

    outcome = await ender.ender.end(branch=branch, user_id=USER_ID)

    graph_rebaser = ender.graph_rebaser
    state_store = ender.state_store
    assert outcome is case.outcome
    assert ender.calls.order == case.calls
    assert [
        edge_pass.at for edge_pass in graph_rebaser.passes if edge_pass.name == DELETE_CLOSED_EDGES
    ] == case.deletion_at
    assert [edge_pass.branch for edge_pass in graph_rebaser.passes] == [branch] * len(graph_rebaser.passes)
    assert state_store.restores == [StateRestore(branch=branch, user_id=USER_ID)] * case.calls.count(RESTORE_STATE)
    assert state_store.opens_unless_upgrade_needed == [
        StateOpen(branch=branch, schema_hash=SCHEMA_HASH, user_id=USER_ID)
    ] * case.calls.count(OPEN_STATE_UNLESS_UPGRADE_NEEDED)
    assert ender.refresh_announcer.nbr_announcements == 0


async def test_end_raises_and_writes_nothing_for_a_branch_that_moved_to_the_rebase_time_and_holds_no_schema_hash() -> (
    None
):
    ender = build_ender()
    branch = build_branch_in_a_rebase(branched_from=BRANCHED_FROM_AFTER_THE_MOVE)
    branch.schema_hash = None

    with pytest.raises(InitializationError, match=r"^The schema_hash has not been loaded for this branch$"):
        await ender.ender.end(branch=branch, user_id=USER_ID)

    assert ender.calls.order == []
    assert (branch.status, branch.status_before_rebase, branch.rebase_started_at) == (
        BranchStatus.NEED_REBASE,
        BranchStatus.OPEN,
        REBASE_STARTED_AT,
    )


@pytest.mark.parametrize(
    "state",
    [
        pytest.param(StagedApplyState.STOPPED, id="stopped"),
        pytest.param(StagedApplyState.STOPPED_WITHOUT_LOCK, id="stopped_without_lock"),
    ],
)
async def test_end_if_stopped_ends_a_stopped_rebase_under_the_rebase_and_graph_locks_then_announces_the_refresh(
    state: StagedApplyState,
) -> None:
    ender = build_ender(state=state)
    for key in (REBASE_LOCK_KEY, GRAPH_LOCK_KEY):
        await ender.cache.set(key=key, value=LOCK_TOKEN_OF_THE_STOPPED_WORKER)
    await ender.cache.set(key=SCHEMA_LOCK_KEY, value=LOCK_TOKEN_OF_THE_ACTIVE_WORKER)
    branch = build_branch_in_a_rebase(branched_from=BRANCHED_FROM_AFTER_THE_MOVE)

    outcome = await ender.ender.end_if_stopped(branch=branch, user_id=USER_ID)

    assert outcome is StoppedRebaseOutcome.FINISHED
    assert ender.state_reader.calls == [
        ApplyStateReadCall(branch=BRANCH_NAME, operation_started_at=Timestamp(REBASE_STARTED_AT), now=REQUEST_AT)
    ]
    assert ender.sequence == [
        f"acquire:{REBASE_LOCK}",
        REFRESH_BRANCH,
        f"acquire:{GLOBAL_GRAPH_LOCK}",
        f"acquire:{GLOBAL_SCHEMA_LOCK}",
        *CALLS_OF_A_FINISH,
        f"release:{GLOBAL_SCHEMA_LOCK}",
        f"release:{GLOBAL_GRAPH_LOCK}",
        f"release:{REBASE_LOCK}",
        ANNOUNCE_REFRESH,
    ]
    assert ender.cache.storage == {SCHEMA_LOCK_KEY: LOCK_TOKEN_OF_THE_ACTIVE_WORKER}
    assert ender.state_store.opens_unless_upgrade_needed == [
        StateOpen(branch=branch, schema_hash=SCHEMA_HASH, user_id=USER_ID)
    ]


@pytest.mark.parametrize(
    "state",
    [pytest.param(StagedApplyState.RUNNING, id="running"), pytest.param(StagedApplyState.NONE, id="no_rebase")],
)
async def test_end_if_stopped_ends_nothing_and_announces_nothing_when_the_rebase_has_not_stopped(
    state: StagedApplyState,
) -> None:
    ender = build_ender(state=state)
    tokens = dict.fromkeys((REBASE_LOCK_KEY, GRAPH_LOCK_KEY, SCHEMA_LOCK_KEY), LOCK_TOKEN_OF_THE_STOPPED_WORKER)
    for key, token in tokens.items():
        await ender.cache.set(key=key, value=token)
    branch = build_branch_in_a_rebase(branched_from=BRANCHED_FROM_AFTER_THE_MOVE)
    if state is StagedApplyState.NONE:
        branch.rebase_started_at = None

    outcome = await ender.ender.end_if_stopped(branch=branch, user_id=USER_ID)

    assert outcome is StoppedRebaseOutcome.NOTHING_TO_END
    assert ender.sequence == []
    assert ender.cache.storage == tokens


async def test_end_if_stopped_announces_nothing_when_the_database_holds_no_start_time_once_the_lock_is_taken() -> None:
    """Another worker ended the stopped rebase after the caller read the branch and before it took the lock."""
    ender = build_ender(
        stored_branch=Branch(
            name=BRANCH_NAME,
            status=BranchStatus.OPEN,
            branched_from=BRANCHED_FROM_AFTER_THE_MOVE,
            schema_hash=SCHEMA_HASH,
        )
    )
    branch = build_branch_in_a_rebase(branched_from=BRANCHED_FROM_AFTER_THE_MOVE)

    outcome = await ender.ender.end_if_stopped(branch=branch, user_id=USER_ID)

    assert outcome is StoppedRebaseOutcome.NOTHING_TO_END
    assert ender.sequence == [f"acquire:{REBASE_LOCK}", REFRESH_BRANCH, f"release:{REBASE_LOCK}"]
    assert (branch.status, branch.rebase_started_at) == (BranchStatus.OPEN, None)
