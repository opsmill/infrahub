from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.diff.diff_locker import DiffLocker
from infrahub.core.merge.application_closer import FailedMergeApplication
from infrahub.core.merge.rollback_handler import PreMergeState
from infrahub.core.models import SchemaBranchHash
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE
from infrahub.core.rebase.gate import RebaseGate
from infrahub.core.rebase.rebase_locker import RebaseLocker
from infrahub.core.rebase.refusals import RebaseFailure
from infrahub.core.rebase.stopped_rebase_ender import StoppedRebaseEnder, StoppedRebaseOutcome
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
)
from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
from infrahub.core.schema_change.models import SchemaChangeApplication, SchemaChangeStep
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import InitializationError, RebaseNotEndedError
from infrahub.lock import GLOBAL_GRAPH_LOCK, GLOBAL_SCHEMA_LOCK, get_lock_cache_key
from infrahub.locks.cleaner import StaleLockCleaner
from tests.adapters.cache import MemoryCache
from tests.adapters.lock import RecordingLockRegistry
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.helpers.merge_application_doubles import (
    APPLICATION_ID,
    GET_LATEST_MERGE_APPLICATION,
    RecordingMergeApplicationStore,
)
from tests.unit.core.rebase.helpers import (
    ANNOUNCE_REFRESH,
    DELETE_CLOSED_EDGES,
    OPEN_STATE_UNLESS_UPGRADE_NEEDED,
    REFRESH_BRANCH,
    REMOVE_START_TIMES,
    RESTORE_START_TIMES,
    RESTORE_STATE,
    ROLL_BACK,
    CallLog,
    FixedRollbackHandlerBuilder,
    RecordingBranchGraphRebaser,
    RecordingBranchRefreshAnnouncer,
    RecordingRebaseStateStore,
    RecordingRollbackHandler,
    RollbackCall,
    RollbackHandlerBuild,
    StateOpen,
    StateRestore,
    StoredBranchRead,
    read_sequence,
)
from tests.unit.core.schema_change.helpers import RecordingStoredSchemaReader, StoredSchemaRead
from tests.unit.core.schema_change.staging.helpers import ApplyStateReadCall, FixedApplyStateReader, SteppingClock

BRANCH_NAME = "device-serials"
USER_ID = "17a41f28-3bbd-4b6d-9b55-6f0c5d2a8e11"
SCHEMA_HASH = SchemaBranchHash(main="5f2a9c1e")
SCHEMA_CHANGED_AT = "2026-03-01T12:00:00.000000Z"
FAILURE = f"Failed to rebase branch '{BRANCH_NAME}'."
BRANCHED_FROM_BEFORE_THE_REBASE = "2026-03-01T08:00:00.000000Z"
REBASE_STARTED_AT = "2026-03-02T09:10:01.000000Z"
BRANCHED_FROM_AFTER_THE_MOVE = "2026-03-02T09:10:30.000000Z"
STEP_AT = Timestamp("2026-03-02T09:10:31.000000Z")
REQUEST_AT = Timestamp("2026-03-02T09:20:00.000000Z")
ACTIVE_WORKER_ID = "task-worker-1"
STOPPED_WORKER_ID = "task-worker-2"
REBASE_LOCK = f"{BRANCH_REBASE_LOCK_NAMESPACE}.{BRANCH_NAME}"
REBASE_LOCK_KEY = get_lock_cache_key(name=BRANCH_NAME, namespace=BRANCH_REBASE_LOCK_NAMESPACE)
GRAPH_LOCK_KEY = get_lock_cache_key(name=GLOBAL_GRAPH_LOCK)
SCHEMA_LOCK_KEY = get_lock_cache_key(name=GLOBAL_SCHEMA_LOCK)
DIFF_LOCK_KEY = "lock.diff-update.main__device-serials"
INCREMENTAL_DIFF_LOCK_KEY = "lock.diff-update.main__device-serials__incremental"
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
    merge_applications: RecordingMergeApplicationStore
    rollback_handler: RecordingRollbackHandler
    rollback_handler_builder: FixedRollbackHandlerBuilder
    schema_reader: RecordingStoredSchemaReader
    schema_manager: SchemaManager

    @property
    def sequence(self) -> list[str]:
        return read_sequence(timeline=self.calls.timeline)


def build_ender(
    *,
    state: StagedApplyState = StagedApplyState.STOPPED,
    stored_branch: Branch | None = None,
    application: MergeApplicationRecord | None = None,
    is_rolled_back: bool = True,
) -> Ender:
    """Build an ender on doubles.

    Args:
        state: What the reader of the state of a rebase returns.
        stored_branch: The branch as the database holds it once the rebase lock is taken, when it differs from the
            branch object.
        application: The latest application of a rebase of the branch.
        is_rolled_back: Whether a rollback of the rebase completes.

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
    merge_applications = RecordingMergeApplicationStore(order=[])
    merge_applications.stored_application = application
    rollback_handler = RecordingRollbackHandler(calls=calls, is_rolled_back=is_rolled_back)
    rollback_handler_builder = FixedRollbackHandlerBuilder(handler=rollback_handler)
    schema_reader = RecordingStoredSchemaReader(schema=SchemaBranch(cache={}, name=BRANCH_NAME))
    schema_manager = SchemaManager()
    ender = StoppedRebaseEnder(
        rebase_gate=RebaseGate(state_reader=state_reader, clock=SteppingClock(start=REQUEST_AT, step_seconds=1)),
        rebase_locker=RebaseLocker(
            lock_cleaner=lock_cleaner, lock_registry=lock_registry, branch_refresher=state_store
        ),
        lock_cleaner=lock_cleaner,
        lock_registry=lock_registry,
        diff_locker=DiffLocker(),
        default_branch_name="main",
        refresh_announcer=refresh_announcer,
        graph_rebaser=graph_rebaser,
        state_store=state_store,
        merge_applications=merge_applications,
        build_rollback_handler=rollback_handler_builder,
        schema_reader=schema_reader,
        schema_manager=schema_manager,
    )
    return Ender(
        ender=ender,
        calls=calls,
        cache=cache,
        state_reader=state_reader,
        refresh_announcer=refresh_announcer,
        graph_rebaser=graph_rebaser,
        state_store=state_store,
        merge_applications=merge_applications,
        rollback_handler=rollback_handler,
        rollback_handler_builder=rollback_handler_builder,
        schema_reader=schema_reader,
        schema_manager=schema_manager,
    )


def build_branch_in_a_rebase(*, branched_from: str) -> Branch:
    return Branch(
        name=BRANCH_NAME,
        status=BranchStatus.NEED_REBASE,
        status_before_rebase=BranchStatus.OPEN,
        branched_from=branched_from,
        schema_hash=SCHEMA_HASH,
        schema_changed_at=SCHEMA_CHANGED_AT,
        rebase_started_at=REBASE_STARTED_AT,
    )


def build_application(
    *,
    status: SchemaChangeApplicationStatus,
    at: str = BRANCHED_FROM_AFTER_THE_MOVE,
    branched_from: str | None = BRANCHED_FROM_BEFORE_THE_REBASE,
) -> MergeApplicationRecord:
    """Build the application of a rebase with two steps, of which only the first one started."""
    return MergeApplicationRecord(
        application=SchemaChangeApplication(
            uuid=APPLICATION_ID,
            target_branch=BRANCH_NAME,
            application_type=SchemaChangeApplicationType.REBASE,
            status=status,
            at=at,
            created_at=at,
            created_by=USER_ID,
            updated_at=at,
            updated_by=USER_ID,
            source_branch="main",
            branched_from=branched_from,
        ),
        steps=tuple(
            SchemaChangeStep(
                uuid=f"step-{position}",
                position=position,
                direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
                status=step_status,
                summary=f"Schema change {position}",
                source_schema_change_id=f"schema-change-{position}",
                left_out_operations=(),
                created_at=at,
                updated_at=at,
                at=step_at,
            )
            for position, (step_status, step_at) in enumerate(
                [(SchemaChangeStepStatus.RUNNING, STEP_AT.to_string()), (SchemaChangeStepStatus.WAITING, None)]
            )
        ),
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


@pytest.mark.parametrize(
    "branched_from",
    [
        pytest.param(BRANCHED_FROM_BEFORE_THE_REBASE, id="before_the_branch_moved"),
        pytest.param(BRANCHED_FROM_AFTER_THE_MOVE, id="after_the_branch_moved"),
    ],
)
@pytest.mark.parametrize(
    "status",
    [
        pytest.param(status, id=status.value)
        for status in SchemaChangeApplicationStatus
        if status is not SchemaChangeApplicationStatus.APPLIED
    ],
)
async def test_end_under_graph_lock_rolls_back_a_rebase_whose_application_is_not_applied(
    status: SchemaChangeApplicationStatus, branched_from: str
) -> None:
    application = build_application(status=status)
    ender = build_ender(application=application)
    branch = build_branch_in_a_rebase(branched_from=branched_from)

    outcome = await ender.ender.end_under_graph_lock(
        branch=branch, failure=RebaseFailure(reason=FAILURE), user_id=USER_ID
    )

    assert outcome is StoppedRebaseOutcome.ROLLED_BACK
    assert ender.calls.order == [ROLL_BACK]
    assert ender.merge_applications.calls_of(GET_LATEST_MERGE_APPLICATION) == [{"branch": BRANCH_NAME}]
    assert ender.rollback_handler_builder.builds == [
        RollbackHandlerBuild(branch=branch, branched_from=Timestamp(BRANCHED_FROM_BEFORE_THE_REBASE))
    ]
    assert ender.rollback_handler.rollbacks == [
        RollbackCall(
            step_timestamps=(STEP_AT,),
            pre_merge_state=PreMergeState(
                captured_at=Timestamp(BRANCHED_FROM_AFTER_THE_MOVE),
                target_schema_changed_at=SCHEMA_CHANGED_AT,
                source_branched_from=BRANCHED_FROM_BEFORE_THE_REBASE,
            ),
            application=FailedMergeApplication(
                record=application,
                reverted_status=SchemaChangeApplicationStatus.ROLLED_BACK,
                reverted_error=(
                    f"{FAILURE} The rebase was rolled back and the branch is unchanged. Rebase the branch again."
                ),
                failed_error=(
                    f"{FAILURE} The rebase could not be rolled back, so the branch accepts no write. The merge "
                    "watcher task, which runs each minute, rolls the rebase back, and so does the next rebase of the "
                    "branch."
                ),
            ),
            user_id=USER_ID,
        )
    ]


async def test_end_raises_when_the_rollback_does_not_complete() -> None:
    ender = build_ender(
        application=build_application(status=SchemaChangeApplicationStatus.RUNNING), is_rolled_back=False
    )
    branch = build_branch_in_a_rebase(branched_from=BRANCHED_FROM_AFTER_THE_MOVE)

    with pytest.raises(
        RebaseNotEndedError,
        match=(
            rf"^Branch '{BRANCH_NAME}': The rebase stopped before it ended\. The rebase could not be rolled back, so "
            r"the branch accepts no write\. The merge watcher task, which runs each minute, rolls the rebase back, "
            r"and so does the next rebase of the branch\.$"
        ),
    ):
        await ender.ender.end(branch=branch, user_id=USER_ID)

    assert ender.calls.order == [ROLL_BACK]
    assert branch.rebase_started_at == REBASE_STARTED_AT


async def test_end_raises_and_rolls_nothing_back_for_an_application_without_the_earlier_branched_from() -> None:
    ender = build_ender(application=build_application(status=SchemaChangeApplicationStatus.RUNNING, branched_from=None))
    branch = build_branch_in_a_rebase(branched_from=BRANCHED_FROM_AFTER_THE_MOVE)

    with pytest.raises(
        ValueError,
        match=(
            rf"^The application of the rebase of branch '{BRANCH_NAME}' holds no `branched_from` from before the rebase$"
        ),
    ):
        await ender.ender.end(branch=branch, user_id=USER_ID)

    assert ender.calls.order == []


async def test_end_finishes_a_rebase_whose_application_is_applied_with_the_schema_that_the_database_holds() -> None:
    ender = build_ender(application=build_application(status=SchemaChangeApplicationStatus.APPLIED))
    branch = build_branch_in_a_rebase(branched_from=BRANCHED_FROM_AFTER_THE_MOVE)

    outcome = await ender.ender.end(branch=branch, user_id=USER_ID)

    assert outcome is StoppedRebaseOutcome.FINISHED
    assert ender.calls.order == CALLS_OF_A_FINISH
    assert [edge_pass.at for edge_pass in ender.graph_rebaser.passes if edge_pass.name == DELETE_CLOSED_EDGES] == [
        Timestamp(BRANCHED_FROM_AFTER_THE_MOVE)
    ]
    assert ender.schema_reader.reads == [StoredSchemaRead(branch=BRANCH_NAME, at=None)]
    assert ender.schema_manager.get_schema_branch(name=BRANCH_NAME) is ender.schema_reader.schema
    assert ender.state_store.opens_unless_upgrade_needed == [
        StateOpen(branch=branch, schema_hash=ender.schema_reader.schema.get_hash_full(), user_id=USER_ID)
    ]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in END_CASES])
async def test_end_ignores_the_application_of_a_rebase_from_before_the_start_time(case: EndCase) -> None:
    ender = build_ender(
        application=build_application(status=SchemaChangeApplicationStatus.RUNNING, at="2026-03-02T09:10:00.999999Z")
    )

    outcome = await ender.ender.end(branch=build_branch_in_a_rebase(branched_from=case.branched_from), user_id=USER_ID)

    assert outcome is case.outcome
    assert ender.calls.order == case.calls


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
    for key in (REBASE_LOCK_KEY, GRAPH_LOCK_KEY, DIFF_LOCK_KEY, INCREMENTAL_DIFF_LOCK_KEY):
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
