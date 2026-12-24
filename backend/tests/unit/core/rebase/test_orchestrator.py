from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SchemaPathType
from infrahub.core.diff.diff_locker import DiffLocker
from infrahub.core.diff.merger.exclusion_plan import OwnerDiffResolution
from infrahub.core.diff.model.path import BranchTrackingId, EnrichedDiffRoot
from infrahub.core.diff.update_requester import BranchDiffUpdateRequester
from infrahub.core.merge.rollback_handler import PreMergeState
from infrahub.core.models import SchemaBranchHash, SchemaUpdateMigrationInfo
from infrahub.core.ownership.models import HolderKey, HolderVertex, StoredOwnerState
from infrahub.core.path import SchemaPath
from infrahub.core.rebase.branched_from_mover import BeforeMoveReading
from infrahub.core.rebase.combined_schema import SchemasBeforeRebase
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE
from infrahub.core.rebase.gate import RebaseGate
from infrahub.core.rebase.orchestrator import RebaseOrchestrator, RebaseResult
from infrahub.core.rebase.rebase_locker import RebaseLocker
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import BranchNotFoundError, StagedSchemaChangeApplyUnfinishedError, ValidationError
from infrahub.lock import GLOBAL_GRAPH_LOCK, GLOBAL_SCHEMA_LOCK, get_lock_cache_key
from infrahub.locks.cleaner import StaleLockCleaner
from tests.adapters.cache import MemoryCache
from tests.adapters.lock import RecordingLockRegistry
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.unit.core.merge.helpers import UPDATE_BRANCH_DIFF
from tests.unit.core.rebase.helpers import (
    ANNOUNCE_REFRESH,
    CHECK_CONFLICTS,
    DELETE_CLOSED_EDGES,
    END_REBASE_UNDER_GRAPH_LOCK,
    END_STOPPED_REBASE,
    MIGRATE,
    MOVE_BRANCHED_FROM,
    MOVE_EDGES,
    OPEN_STATE,
    READ_BEFORE_MOVE,
    READ_BRANCH_CHANGES,
    READ_SCHEMAS_BEFORE_MOVE,
    READ_STAGED_SCHEMA_CHANGE,
    REFRESH_BRANCH,
    REFRESH_CACHED_BRANCH,
    REMOVE_START_TIMES,
    RESTORE_STATE,
    ROLL_BACK,
    START_STATE,
    VALIDATE_CONSTRAINTS,
    BeforeMoveRead,
    BranchedFromMove,
    CallLog,
    EdgePass,
    FixedBranchChangesReader,
    FixedEndTimeDiffCoordinator,
    MigrateCall,
    RecordingBranchedFromMover,
    RecordingBranchGraphRebaser,
    RecordingBranchRefreshAnnouncer,
    RecordingCombinedSchemaRebaser,
    RecordingConflictChecker,
    RecordingRebaseStateStore,
    RecordingRollbackHandler,
    RecordingStagedSchemaChangeReader,
    RecordingStoppedRebaseEnder,
    RollbackCall,
    SchemaRebaserResults,
    StateOpen,
    StateRestore,
    StateStart,
    StoppedRebaseEnd,
    StoredBranchRead,
    read_sequence,
)
from tests.unit.core.schema_change.staging.helpers import (
    ApplyStateReadCall,
    FixedApplyStateReader,
    SteppingClock,
    build_staged,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

BRANCH_NAME = "device-serials"
DEFAULT_BRANCH_NAME = "main"
USER_ID = "17a41f28-3bbd-4b6d-9b55-6f0c5d2a8e11"
ACTIVE_WORKER_ID = "task-worker-1"
STOPPED_WORKER_ID = "task-worker-2"

BRANCHED_FROM = "2026-03-01T08:00:00.000000Z"
BRANCHED_FROM_AFTER_THE_END_OF_A_STOPPED_REBASE = "2026-03-02T09:05:00.000000Z"
BRANCHED_FROM_AFTER_ANOTHER_REBASE = "2026-03-02T09:09:40.000000Z"
"""The `branched_from` that a rebase gave the branch after the request read the branch and before it took the lock."""

STOPPED_REBASE_STARTED_AT = "2026-03-02T09:00:00.000000Z"
APPLY_STARTED_AT = Timestamp("2026-03-02T08:30:00.000000Z")
"""The start time of the apply of the schema change staged on the branch, when the branch holds one that has not ended."""

SCHEMA_CHANGED_AT = "2026-03-01T12:00:00.000000Z"
SCHEMA_CHANGED_AT_AFTER_ANOTHER_REBASE = "2026-03-02T09:09:40.000001Z"
REQUEST_AT = Timestamp("2026-03-02T09:10:00.000000Z")
"""The first time that the clock returns, which the orchestrator reads the state of the rebase with."""

SECONDS_BETWEEN_CLOCK_READS = 1
NBR_ANNOUNCEMENTS_OF_A_REBASE = 2
"""One announcement once the status of the rebase is set, and one once the rebase has ended."""

STATE_STARTED_AT = Timestamp("2026-03-02T09:10:01.000000Z")
"""The second time that the clock returns, which the orchestrator starts the state of the rebase with."""

REBASE_AT = Timestamp("2026-03-02T09:10:30.000000Z")
"""The end time of the diff that the diff update returns."""

DIFF_END_BEFORE_THE_STATE_STARTED = Timestamp("2026-03-02T09:09:50.000000Z")
"""The end time of a diff whose update started before the rebase started its state."""

SECOND_DIFF_END_BEFORE_THE_STATE_STARTED = Timestamp("2026-03-02T09:09:55.000000Z")

LOGGER_NAME = "tests.rebase"
"""The name of the logger that the orchestrator of a test writes to."""

REBASE_LOCK = f"{BRANCH_REBASE_LOCK_NAMESPACE}.{BRANCH_NAME}"
REBASE_LOCK_KEY = get_lock_cache_key(name=BRANCH_NAME, namespace=BRANCH_REBASE_LOCK_NAMESPACE)
GRAPH_LOCK_KEY = get_lock_cache_key(name=GLOBAL_GRAPH_LOCK)
SCHEMA_LOCK_KEY = get_lock_cache_key(name=GLOBAL_SCHEMA_LOCK)
DIFF_LOCK_KEY = "lock.diff-update.main__device-serials"
INCREMENTAL_DIFF_LOCK_KEY = "lock.diff-update.main__device-serials__incremental"
DIFF_LOCK_KEY_OF_ANOTHER_BRANCH = "lock.diff-update.main__interface-speeds"

SCHEMA_HASH = SchemaBranchHash(main="5f2a9c1e")
SCHEMA_HASH_AFTER_ANOTHER_REBASE = SchemaBranchHash(main="c47d0b83")
OWNER_LIST_RESOLUTION = OwnerDiffResolution(
    node_uuid="1c8e7d42-9f0b-4e55-8a31-6d2f4b7c9e10",
    holder=HolderKey(vertex=HolderVertex.NODE),
    owner_ids=("9a4b2c6d-3e1f-4a70-b582-0c7d9e3f1a24",),
)
READING = BeforeMoveReading(
    owner_lists=[
        (
            OWNER_LIST_RESOLUTION.node_uuid,
            OWNER_LIST_RESOLUTION.holder,
            StoredOwnerState(owner_ids=OWNER_LIST_RESOLUTION.owner_ids),
        )
    ],
    node_uuids_to_check=["4d6e8f10-2a3b-4c5d-9e7f-1a2b3c4d5e6f"],
)
SCHEMAS_BEFORE_REBASE = SchemasBeforeRebase(
    common_ancestor=SchemaBranch(cache={}, name=DEFAULT_BRANCH_NAME),
    branch=SchemaBranch(cache={}, name=BRANCH_NAME),
)
MIGRATION = SchemaUpdateMigrationInfo(
    path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestDevice", field_name="serial"),
    migration_name="node.attribute.add",
)
CHECK_REFUSAL = (
    f"Branch '{BRANCH_NAME}' cannot be rebased: the conflict on the serial of device 'atl1-edge1' needs a resolution"
)
CONTEXT = InfrahubContext(
    branch=BranchContext(name=DEFAULT_BRANCH_NAME, id="1111aaaa-0000-0000-0000-000000000000"),
    account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID),
)

SEQUENCE_UNTIL_THE_CHECK = [
    READ_STAGED_SCHEMA_CHANGE,
    f"acquire:{REBASE_LOCK}",
    REFRESH_BRANCH,
    START_STATE,
    ANNOUNCE_REFRESH,
    UPDATE_BRANCH_DIFF,
    CHECK_CONFLICTS,
]
SEQUENCE_UNTIL_THE_READ_BEFORE_THE_MOVE = [
    *SEQUENCE_UNTIL_THE_CHECK,
    VALIDATE_CONSTRAINTS,
    READ_BRANCH_CHANGES,
    f"acquire:{GLOBAL_GRAPH_LOCK}",
    f"acquire:{GLOBAL_SCHEMA_LOCK}",
    READ_BEFORE_MOVE,
]
SEQUENCE_UNTIL_THE_MOVE = [*SEQUENCE_UNTIL_THE_READ_BEFORE_THE_MOVE, READ_SCHEMAS_BEFORE_MOVE, MOVE_EDGES]
SEQUENCE_OF_THE_END = [ANNOUNCE_REFRESH, f"release:{REBASE_LOCK}"]
"""The announcement that each end of a rebase sends once the branch has its last status, then the release of the rebase lock."""

SEQUENCE_OF_THE_RELEASES = [
    f"release:{GLOBAL_SCHEMA_LOCK}",
    f"release:{GLOBAL_GRAPH_LOCK}",
    *SEQUENCE_OF_THE_END,
]
SEQUENCE_OF_A_REBASE_THAT_MOVES_THE_BRANCH = [
    *SEQUENCE_UNTIL_THE_MOVE,
    MOVE_BRANCHED_FROM,
    REFRESH_CACHED_BRANCH,
    MIGRATE,
    DELETE_CLOSED_EDGES,
    REMOVE_START_TIMES,
    OPEN_STATE,
    *SEQUENCE_OF_THE_RELEASES,
]


class RebaseStepError(Exception):
    """The error that a double of a step of the rebase raises."""


@dataclass
class Rebase:
    """An orchestrator built on doubles, with the branch to rebase and each double that a test reads."""

    orchestrator: RebaseOrchestrator
    branch: Branch
    default_branch: Branch
    calls: CallLog
    cache: MemoryCache
    staged_schema_change_reader: RecordingStagedSchemaChangeReader
    apply_state_reader: FixedApplyStateReader
    state_reader: FixedApplyStateReader
    stopped_rebase_ender: RecordingStoppedRebaseEnder
    state_store: RecordingRebaseStateStore
    refresh_announcer: RecordingBranchRefreshAnnouncer
    diff_coordinator: FixedEndTimeDiffCoordinator
    branch_changes_reader: FixedBranchChangesReader
    conflict_checker: RecordingConflictChecker
    schema_rebaser: RecordingCombinedSchemaRebaser
    graph_rebaser: RecordingBranchGraphRebaser
    branched_from_mover: RecordingBranchedFromMover
    rollback_handler: RecordingRollbackHandler

    async def run(self) -> RebaseResult:
        return await self.orchestrator.rebase(context=CONTEXT, user_id=USER_ID)

    @property
    def sequence(self) -> list[str]:
        return read_sequence(timeline=self.calls.timeline)


def read_logged_errors(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the message of each error that the orchestrator of the test logged, in their order."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == LOGGER_NAME and record.levelno == logging.ERROR
    ]


def build_branch_changes() -> EnrichedDiffRoot:
    return EnrichedDiffRoot(
        base_branch_name=DEFAULT_BRANCH_NAME,
        diff_branch_name=BRANCH_NAME,
        from_time=Timestamp(BRANCHED_FROM),
        to_time=REBASE_AT,
        uuid=str(uuid4()),
        tracking_id=BranchTrackingId(name=BRANCH_NAME),
    )


@dataclass(frozen=True)
class StepFailures:
    """The error that each step of a rebase raises, and whether the rollback of the rebase completes."""

    refresh_error: Exception | None = None
    """The error of the read of the branch from the database once the rebase lock is taken."""

    check_error: Exception | None = None
    validate_error: Exception | None = None
    restore_error: Exception | None = None
    read_before_move_error: Exception | None = None
    edge_move_error: Exception | None = None
    branched_from_move_error: Exception | None = None
    refresh_after_move_error: Exception | None = None
    """The error of the read of the branch from the database once the move of the branch has raised."""

    migrate_error: Exception | None = None
    end_of_moved_branch_error: Exception | None = None
    """The error of the end of the rebase that the orchestrator requests for a branch that moved to the rebase time."""

    end_announcement_error: Exception | None = None
    """The error of the announcement that the end of the rebase sends; the announcement of the start succeeds."""

    is_move_committed: bool = False
    """Whether the database holds the rebase time as the `branched_from` of the branch once the move has raised."""

    is_rollback_complete: bool = True


NO_FAILURE = StepFailures()


@dataclass(frozen=True)
class EarlierRebase:
    """A rebase of the branch that started before the request and has not ended."""

    state: StagedApplyState
    """What the reader of the state of a rebase returns."""

    started_at: str
    """The start time of the rebase, which the branch object holds."""


RUNNING_REBASE = EarlierRebase(state=StagedApplyState.RUNNING, started_at=STOPPED_REBASE_STARTED_AT)
STOPPED_REBASE = EarlierRebase(state=StagedApplyState.STOPPED, started_at=STOPPED_REBASE_STARTED_AT)
STOPPED_REBASE_WITHOUT_LOCK = EarlierRebase(
    state=StagedApplyState.STOPPED_WITHOUT_LOCK, started_at=STOPPED_REBASE_STARTED_AT
)


def build_branch_that_moved() -> Branch:
    """Build the branch as the database holds it once the transaction that moves `branched_from` has committed."""
    return Branch(
        name=BRANCH_NAME,
        status=BranchStatus.NEED_REBASE,
        branched_from=REBASE_AT.to_string(),
        schema_hash=SCHEMA_HASH,
        schema_changed_at=SCHEMA_CHANGED_AT,
        rebase_started_at=STATE_STARTED_AT.to_string(),
        status_before_rebase=BranchStatus.OPEN,
    )


def build_rebase(
    *,
    earlier_rebase: EarlierRebase | None = None,
    apply_state: StagedApplyState = StagedApplyState.NONE,
    stored_branch: Branch | None = None,
    diff_to_times: Sequence[Timestamp] = (REBASE_AT,),
    failures: StepFailures = NO_FAILURE,
) -> Rebase:
    """Build a rebase of a branch on doubles.

    Args:
        earlier_rebase: A rebase of the branch that has not ended; with none, the branch object holds no start time
            and the reader of the state of a rebase returns `NONE`.
        apply_state: What the reader of the state of an apply returns. With another state than `NONE`, the branch
            holds a staged schema change whose apply started at `APPLY_STARTED_AT`; with `NONE`, it stages nothing.
        stored_branch: The branch as the database holds it once the rebase lock is taken, when it differs from the
            branch object.
        diff_to_times: The end time of the diff that each diff update returns; the last one serves every later update.
        failures: The steps that raise.

    """
    calls = CallLog()
    cache = MemoryCache()
    branch = Branch(
        name=BRANCH_NAME,
        status=BranchStatus.OPEN,
        branched_from=BRANCHED_FROM,
        schema_hash=SCHEMA_HASH,
        schema_changed_at=SCHEMA_CHANGED_AT,
        rebase_started_at=None if earlier_rebase is None else earlier_rebase.started_at,
    )
    default_branch = Branch(name=DEFAULT_BRANCH_NAME, is_default=True)
    staged_schema_change_reader = RecordingStagedSchemaChangeReader(
        calls=calls,
        staged=None
        if apply_state is StagedApplyState.NONE
        else build_staged(running_apply_started_at=APPLY_STARTED_AT),
    )
    apply_state_reader = FixedApplyStateReader(state=apply_state)
    state_reader = FixedApplyStateReader(
        state=StagedApplyState.NONE if earlier_rebase is None else earlier_rebase.state
    )
    stopped_rebase_ender = RecordingStoppedRebaseEnder(
        calls=calls,
        branched_from_after=BRANCHED_FROM_AFTER_THE_END_OF_A_STOPPED_REBASE,
        error=failures.end_of_moved_branch_error,
    )
    state_store = RecordingRebaseStateStore(
        calls=calls,
        refreshes=[
            StoredBranchRead(branch=stored_branch, error=failures.refresh_error),
            StoredBranchRead(
                branch=build_branch_that_moved() if failures.is_move_committed else None,
                error=failures.refresh_after_move_error,
            ),
        ],
        restore_error=failures.restore_error,
    )
    refresh_announcer = RecordingBranchRefreshAnnouncer(
        calls=calls, error=failures.end_announcement_error, nbr_announcements_before_error=1
    )
    diff_coordinator = FixedEndTimeDiffCoordinator(calls=calls, to_times=diff_to_times)
    branch_changes_reader = FixedBranchChangesReader(calls=calls, changes=build_branch_changes())
    conflict_checker = RecordingConflictChecker(
        calls=calls, owner_list_resolutions=[OWNER_LIST_RESOLUTION], error=failures.check_error
    )
    schema_rebaser = RecordingCombinedSchemaRebaser(
        calls=calls,
        results=SchemaRebaserResults(schemas=SCHEMAS_BEFORE_REBASE, migrations=[MIGRATION]),
        validate_error=failures.validate_error,
        migrate_error=failures.migrate_error,
    )
    graph_rebaser = RecordingBranchGraphRebaser(calls=calls, move_error=failures.edge_move_error)
    branched_from_mover = RecordingBranchedFromMover(
        calls=calls,
        reading=READING,
        read_error=failures.read_before_move_error,
        move_error=failures.branched_from_move_error,
    )
    rollback_handler = RecordingRollbackHandler(calls=calls, is_rolled_back=failures.is_rollback_complete)
    lock_cleaner = StaleLockCleaner(
        cache=cache, worker_liveness=StaticWorkerLiveness(active_worker_ids={ACTIVE_WORKER_ID})
    )
    lock_registry = RecordingLockRegistry(timeline=calls.timeline)
    clock = SteppingClock(start=REQUEST_AT, step_seconds=SECONDS_BETWEEN_CLOCK_READS)
    orchestrator = RebaseOrchestrator(
        branch=branch,
        default_branch=default_branch,
        apply_gate=StagedApplyGate(
            schema_changes=staged_schema_change_reader,
            apply_state_reader=apply_state_reader,
            clock=SteppingClock(start=REQUEST_AT, step_seconds=0),
        ),
        rebase_gate=RebaseGate(state_reader=state_reader, clock=clock),
        rebase_locker=RebaseLocker(
            lock_cleaner=lock_cleaner, lock_registry=lock_registry, branch_refresher=state_store
        ),
        stopped_rebase_ender=stopped_rebase_ender,
        lock_cleaner=lock_cleaner,
        global_locks_to_clear=(GLOBAL_GRAPH_LOCK,),
        lock_registry=lock_registry,
        diff_locker=DiffLocker(),
        state_store=state_store,
        refresh_announcer=refresh_announcer,
        diff_update_requester=BranchDiffUpdateRequester(diff_coordinator=diff_coordinator),
        branch_changes_reader=branch_changes_reader,
        conflict_checker=conflict_checker,
        schema_rebaser=schema_rebaser,
        graph_rebaser=graph_rebaser,
        branched_from_mover=branched_from_mover,
        rollback_handler=rollback_handler,
        clock=clock,
        log=logging.getLogger(LOGGER_NAME),
    )
    return Rebase(
        orchestrator=orchestrator,
        branch=branch,
        default_branch=default_branch,
        calls=calls,
        cache=cache,
        staged_schema_change_reader=staged_schema_change_reader,
        apply_state_reader=apply_state_reader,
        state_reader=state_reader,
        stopped_rebase_ender=stopped_rebase_ender,
        state_store=state_store,
        refresh_announcer=refresh_announcer,
        diff_coordinator=diff_coordinator,
        branch_changes_reader=branch_changes_reader,
        conflict_checker=conflict_checker,
        schema_rebaser=schema_rebaser,
        graph_rebaser=graph_rebaser,
        branched_from_mover=branched_from_mover,
        rollback_handler=rollback_handler,
    )


async def test_rebase_runs_its_steps_in_order_and_gives_each_step_what_the_steps_before_it_returned() -> None:
    rebase = build_rebase()

    result = await rebase.run()

    assert rebase.sequence == SEQUENCE_OF_A_REBASE_THAT_MOVES_THE_BRANCH
    assert rebase.staged_schema_change_reader.branches == [BRANCH_NAME]
    assert rebase.apply_state_reader.calls == []
    assert rebase.state_reader.calls == [
        ApplyStateReadCall(branch=BRANCH_NAME, operation_started_at=None, now=REQUEST_AT)
    ]
    assert rebase.stopped_rebase_ender.ends == []
    assert rebase.state_store.starts == [StateStart(branch=rebase.branch, at=STATE_STARTED_AT)]
    assert rebase.refresh_announcer.nbr_announcements == NBR_ANNOUNCEMENTS_OF_A_REBASE
    assert rebase.diff_coordinator.updates == [(rebase.default_branch, rebase.branch)]
    [diff] = rebase.diff_coordinator.returned
    assert rebase.conflict_checker.checked_diffs == [diff]
    assert rebase.schema_rebaser.validated_diffs == [diff]
    assert rebase.branch_changes_reader.diffs == [diff]
    assert rebase.branched_from_mover.reads == [
        BeforeMoveRead(
            branch=rebase.branch,
            previous_branched_from=Timestamp(BRANCHED_FROM),
            owner_list_resolutions=[OWNER_LIST_RESOLUTION],
            rebase_at=REBASE_AT,
        )
    ]
    assert rebase.branched_from_mover.moves == [
        BranchedFromMove(
            branch=rebase.branch,
            reading=READING,
            previous_branched_from=Timestamp(BRANCHED_FROM),
            rebase_at=REBASE_AT,
            user_id=USER_ID,
        )
    ]
    assert rebase.state_store.cached_branch_objects == [rebase.branch]
    assert rebase.schema_rebaser.migrate_calls == [
        MigrateCall(schemas=SCHEMAS_BEFORE_REBASE, rebase_at=REBASE_AT, context=CONTEXT, user_id=USER_ID)
    ]
    assert rebase.graph_rebaser.passes == [
        EdgePass(name=MOVE_EDGES, branch=rebase.branch, at=REBASE_AT),
        EdgePass(name=DELETE_CLOSED_EDGES, branch=rebase.branch, at=REBASE_AT),
        EdgePass(name=REMOVE_START_TIMES, branch=rebase.branch, at=None),
    ]
    assert rebase.state_store.opens == [StateOpen(branch=rebase.branch, schema_hash=SCHEMA_HASH, user_id=USER_ID)]
    assert rebase.state_store.opens_unless_upgrade_needed == []
    assert rebase.state_store.restores == []
    assert rebase.rollback_handler.rollbacks == []
    assert result == RebaseResult(
        rebase_at=REBASE_AT,
        previous_branched_from=Timestamp(BRANCHED_FROM),
        branch_diff=rebase.branch_changes_reader.changes,
        migrations=[MIGRATION],
    )


@dataclass(frozen=True)
class UnfinishedApplyCase:
    name: str
    apply_state: StagedApplyState
    expected_message: str


UNFINISHED_APPLY_CASES = [
    UnfinishedApplyCase(
        name="running",
        apply_state=StagedApplyState.RUNNING,
        expected_message=(
            f"An apply of the schema change staged on branch '{BRANCH_NAME}' is running. "
            "Wait until the apply task ends, then retry."
        ),
    ),
    UnfinishedApplyCase(
        name="stopped",
        apply_state=StagedApplyState.STOPPED,
        expected_message=(
            f"An apply of the schema change staged on branch '{BRANCH_NAME}' stopped before it ended. "
            f"Run 'infrahub recover apply {BRANCH_NAME}' to roll it back."
        ),
    ),
    UnfinishedApplyCase(
        name="stopped_without_lock",
        apply_state=StagedApplyState.STOPPED_WITHOUT_LOCK,
        expected_message=(
            f"An apply of the schema change staged on branch '{BRANCH_NAME}' stopped before it ended, "
            f"and no worker holds its lock. Run 'infrahub recover apply {BRANCH_NAME} --force' to roll it back."
        ),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in UNFINISHED_APPLY_CASES])
async def test_rebase_refuses_a_branch_whose_staged_apply_has_not_ended_and_calls_nothing_else(
    case: UnfinishedApplyCase,
) -> None:
    """The branch also holds a stopped rebase, and a worker that is not active holds each lock that a rebase clears."""
    rebase = build_rebase(earlier_rebase=STOPPED_REBASE, apply_state=case.apply_state)
    locks_before = dict.fromkeys(
        (REBASE_LOCK_KEY, GRAPH_LOCK_KEY, SCHEMA_LOCK_KEY), f"{STOPPED_REBASE_STARTED_AT}::{STOPPED_WORKER_ID}"
    )
    for key, token in locks_before.items():
        await rebase.cache.set(key=key, value=token)

    with pytest.raises(StagedSchemaChangeApplyUnfinishedError, match=f"^{re.escape(case.expected_message)}$"):
        await rebase.run()

    assert rebase.sequence == [READ_STAGED_SCHEMA_CHANGE]
    assert rebase.staged_schema_change_reader.branches == [BRANCH_NAME]
    assert rebase.apply_state_reader.calls == [
        ApplyStateReadCall(branch=BRANCH_NAME, operation_started_at=APPLY_STARTED_AT, now=REQUEST_AT)
    ]
    assert rebase.state_reader.calls == []
    assert rebase.cache.storage == locks_before
    assert rebase.state_store.starts == []
    assert rebase.stopped_rebase_ender.ends == []
    assert rebase.refresh_announcer.nbr_announcements == 0


async def test_rebase_refuses_a_branch_whose_rebase_runs_before_it_takes_a_lock_or_writes() -> None:
    rebase = build_rebase(earlier_rebase=RUNNING_REBASE)
    await rebase.cache.set(key=REBASE_LOCK_KEY, value=f"{STOPPED_REBASE_STARTED_AT}::{STOPPED_WORKER_ID}")

    with pytest.raises(
        ValidationError,
        match=rf"^A rebase of branch '{BRANCH_NAME}' is running\. Wait until the rebase task ends, then retry\.$",
    ):
        await rebase.run()

    assert rebase.state_reader.calls == [
        ApplyStateReadCall(
            branch=BRANCH_NAME, operation_started_at=Timestamp(STOPPED_REBASE_STARTED_AT), now=REQUEST_AT
        )
    ]
    assert rebase.sequence == [READ_STAGED_SCHEMA_CHANGE]
    assert rebase.cache.storage == {REBASE_LOCK_KEY: f"{STOPPED_REBASE_STARTED_AT}::{STOPPED_WORKER_ID}"}


async def test_rebase_ends_a_stopped_rebase_of_the_branch_before_it_starts_its_own_state() -> None:
    rebase = build_rebase(earlier_rebase=STOPPED_REBASE)
    await rebase.cache.set(key=REBASE_LOCK_KEY, value=f"{STOPPED_REBASE_STARTED_AT}::{STOPPED_WORKER_ID}")

    result = await rebase.run()

    assert rebase.sequence == [
        READ_STAGED_SCHEMA_CHANGE,
        f"acquire:{REBASE_LOCK}",
        REFRESH_BRANCH,
        END_STOPPED_REBASE,
        *SEQUENCE_OF_A_REBASE_THAT_MOVES_THE_BRANCH[3:],
    ]
    assert rebase.cache.storage == {}
    assert rebase.stopped_rebase_ender.ends == [StoppedRebaseEnd(branch=rebase.branch, user_id=USER_ID)]
    assert result.previous_branched_from == Timestamp(BRANCHED_FROM_AFTER_THE_END_OF_A_STOPPED_REBASE)
    [read] = rebase.branched_from_mover.reads
    assert read.previous_branched_from == Timestamp(BRANCHED_FROM_AFTER_THE_END_OF_A_STOPPED_REBASE)


async def test_rebase_ends_a_stopped_rebase_of_the_branch_whose_lock_no_worker_holds() -> None:
    rebase = build_rebase(earlier_rebase=STOPPED_REBASE_WITHOUT_LOCK)

    result = await rebase.run()

    assert rebase.state_reader.calls == [
        ApplyStateReadCall(
            branch=BRANCH_NAME, operation_started_at=Timestamp(STOPPED_REBASE_STARTED_AT), now=REQUEST_AT
        )
    ]
    assert rebase.sequence == [
        READ_STAGED_SCHEMA_CHANGE,
        f"acquire:{REBASE_LOCK}",
        REFRESH_BRANCH,
        END_STOPPED_REBASE,
        *SEQUENCE_OF_A_REBASE_THAT_MOVES_THE_BRANCH[3:],
    ]
    assert rebase.stopped_rebase_ender.ends == [StoppedRebaseEnd(branch=rebase.branch, user_id=USER_ID)]
    assert result.previous_branched_from == Timestamp(BRANCHED_FROM_AFTER_THE_END_OF_A_STOPPED_REBASE)


async def test_rebase_deletes_the_diff_update_locks_of_the_branch_whose_holder_is_not_an_active_worker() -> None:
    rebase = build_rebase()
    for key in (DIFF_LOCK_KEY, INCREMENTAL_DIFF_LOCK_KEY, DIFF_LOCK_KEY_OF_ANOTHER_BRANCH):
        await rebase.cache.set(key=key, value=f"{STOPPED_REBASE_STARTED_AT}::{STOPPED_WORKER_ID}")

    await rebase.run()

    assert rebase.cache.storage == {
        DIFF_LOCK_KEY_OF_ANOTHER_BRANCH: f"{STOPPED_REBASE_STARTED_AT}::{STOPPED_WORKER_ID}"
    }


async def test_rebase_deletes_only_the_global_locks_that_it_was_given_when_their_holder_is_not_an_active_worker() -> (
    None
):
    rebase = build_rebase()
    token = f"{STOPPED_REBASE_STARTED_AT}::{STOPPED_WORKER_ID}"
    for key in (GRAPH_LOCK_KEY, SCHEMA_LOCK_KEY):
        await rebase.cache.set(key=key, value=token)

    await rebase.run()

    assert rebase.cache.storage == {SCHEMA_LOCK_KEY: token}


def build_branch_after_another_rebase(*, rebase_started_at: str | None = None) -> Branch:
    """Build the branch as another rebase left it in the database, with the start time of that rebase when it stopped."""
    return Branch(
        name=BRANCH_NAME,
        status=BranchStatus.OPEN if rebase_started_at is None else BranchStatus.NEED_REBASE,
        branched_from=BRANCHED_FROM_AFTER_ANOTHER_REBASE,
        schema_hash=SCHEMA_HASH_AFTER_ANOTHER_REBASE,
        schema_changed_at=SCHEMA_CHANGED_AT_AFTER_ANOTHER_REBASE,
        rebase_started_at=rebase_started_at,
        status_before_rebase=None if rebase_started_at is None else BranchStatus.OPEN,
    )


async def test_rebase_starts_from_the_branch_that_the_database_holds_once_the_rebase_lock_is_taken() -> None:
    rebase = build_rebase(stored_branch=build_branch_after_another_rebase())

    result = await rebase.run()

    assert rebase.sequence == SEQUENCE_OF_A_REBASE_THAT_MOVES_THE_BRANCH
    assert rebase.stopped_rebase_ender.ends == []
    assert rebase.branch.branched_from == REBASE_AT.to_string()
    assert result.previous_branched_from == Timestamp(BRANCHED_FROM_AFTER_ANOTHER_REBASE)
    [read] = rebase.branched_from_mover.reads
    assert read.previous_branched_from == Timestamp(BRANCHED_FROM_AFTER_ANOTHER_REBASE)
    [move] = rebase.branched_from_mover.moves
    assert move.previous_branched_from == Timestamp(BRANCHED_FROM_AFTER_ANOTHER_REBASE)
    assert rebase.state_store.opens == [
        StateOpen(branch=rebase.branch, schema_hash=SCHEMA_HASH_AFTER_ANOTHER_REBASE, user_id=USER_ID)
    ]


async def test_rebase_ends_a_stopped_rebase_whose_start_time_only_the_database_holds() -> None:
    rebase = build_rebase(stored_branch=build_branch_after_another_rebase(rebase_started_at=STOPPED_REBASE_STARTED_AT))

    result = await rebase.run()

    assert rebase.sequence == [
        READ_STAGED_SCHEMA_CHANGE,
        f"acquire:{REBASE_LOCK}",
        REFRESH_BRANCH,
        END_STOPPED_REBASE,
        *SEQUENCE_OF_A_REBASE_THAT_MOVES_THE_BRANCH[3:],
    ]
    assert rebase.stopped_rebase_ender.ends == [StoppedRebaseEnd(branch=rebase.branch, user_id=USER_ID)]
    assert result.previous_branched_from == Timestamp(BRANCHED_FROM_AFTER_THE_END_OF_A_STOPPED_REBASE)


async def test_rebase_raises_the_error_and_starts_nothing_for_a_branch_deleted_before_the_rebase_lock_is_taken() -> (
    None
):
    rebase = build_rebase(failures=StepFailures(refresh_error=BranchNotFoundError(identifier=BRANCH_NAME)))

    with pytest.raises(BranchNotFoundError, match=rf"^Branch: {BRANCH_NAME} not found\.$"):
        await rebase.run()

    assert rebase.sequence == [
        READ_STAGED_SCHEMA_CHANGE,
        f"acquire:{REBASE_LOCK}",
        REFRESH_BRANCH,
        f"release:{REBASE_LOCK}",
    ]
    assert rebase.state_store.starts == []
    assert rebase.refresh_announcer.nbr_announcements == 0


async def test_rebase_rolls_back_to_the_branch_that_the_database_held_once_the_rebase_lock_was_taken() -> None:
    rebase = build_rebase(
        stored_branch=build_branch_after_another_rebase(),
        failures=StepFailures(edge_move_error=RebaseStepError("The second batch of the move failed")),
    )

    with pytest.raises(RebaseStepError, match=r"^The second batch of the move failed$"):
        await rebase.run()

    assert rebase.sequence == [*SEQUENCE_UNTIL_THE_MOVE, REFRESH_BRANCH, ROLL_BACK, *SEQUENCE_OF_THE_RELEASES]
    assert rebase.rollback_handler.rollbacks == [
        RollbackCall(
            step_timestamps=(),
            pre_merge_state=PreMergeState(
                captured_at=REBASE_AT,
                target_schema_changed_at=SCHEMA_CHANGED_AT_AFTER_ANOTHER_REBASE,
                source_branched_from=BRANCHED_FROM_AFTER_ANOTHER_REBASE,
            ),
            application=None,
            user_id=USER_ID,
        )
    ]


@dataclass(frozen=True)
class RefusedCheckCase:
    name: str
    restore_error: Exception | None
    """The error of the restore of the state, which must not replace the refusal of the check."""


REFUSED_CHECK_CASES = [
    RefusedCheckCase(name="state_restored", restore_error=None),
    RefusedCheckCase(name="restore_of_the_state_fails", restore_error=RebaseStepError("The database is unreachable")),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REFUSED_CHECK_CASES])
async def test_rebase_restores_the_state_and_runs_no_pass_when_the_check_refuses(case: RefusedCheckCase) -> None:
    rebase = build_rebase(
        failures=StepFailures(check_error=ValidationError(CHECK_REFUSAL), restore_error=case.restore_error)
    )

    with pytest.raises(ValidationError, match=rf"^{CHECK_REFUSAL}$"):
        await rebase.run()

    assert rebase.sequence == [*SEQUENCE_UNTIL_THE_CHECK, RESTORE_STATE, *SEQUENCE_OF_THE_END]
    assert rebase.state_store.restores == [StateRestore(branch=rebase.branch, user_id=USER_ID)]
    assert rebase.graph_rebaser.passes == []
    assert rebase.rollback_handler.rollbacks == []


CONSTRAINT_VIOLATION = ValidationError("The attribute serial has no value")
FAILED_READ_BEFORE_THE_MOVE = RebaseStepError("The database is unreachable")


@dataclass(frozen=True)
class FailedStepBeforeMoveCase:
    name: str
    failures: StepFailures
    expected_error: Exception
    expected_sequence: list[str]


FAILED_STEP_BEFORE_MOVE_CASES = [
    FailedStepBeforeMoveCase(
        name="validation_of_the_constraints",
        failures=StepFailures(validate_error=CONSTRAINT_VIOLATION),
        expected_error=CONSTRAINT_VIOLATION,
        expected_sequence=[*SEQUENCE_UNTIL_THE_CHECK, VALIDATE_CONSTRAINTS, RESTORE_STATE, *SEQUENCE_OF_THE_END],
    ),
    FailedStepBeforeMoveCase(
        name="read_before_the_move_under_the_graph_lock",
        failures=StepFailures(read_before_move_error=FAILED_READ_BEFORE_THE_MOVE),
        expected_error=FAILED_READ_BEFORE_THE_MOVE,
        expected_sequence=[*SEQUENCE_UNTIL_THE_READ_BEFORE_THE_MOVE, RESTORE_STATE, *SEQUENCE_OF_THE_RELEASES],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_STEP_BEFORE_MOVE_CASES])
async def test_rebase_restores_the_state_and_raises_the_error_of_a_step_that_fails_before_the_move(
    case: FailedStepBeforeMoveCase,
) -> None:
    rebase = build_rebase(failures=case.failures)

    with pytest.raises(type(case.expected_error), match=rf"^{case.expected_error}$") as raised:
        await rebase.run()

    assert raised.value is case.expected_error
    assert rebase.sequence == case.expected_sequence
    assert rebase.state_store.restores == [StateRestore(branch=rebase.branch, user_id=USER_ID)]
    assert rebase.graph_rebaser.passes == []
    assert rebase.rollback_handler.rollbacks == []


async def test_rebase_requests_the_diff_once_more_when_the_first_diff_ends_before_the_state_started() -> None:
    rebase = build_rebase(diff_to_times=[DIFF_END_BEFORE_THE_STATE_STARTED, REBASE_AT])

    result = await rebase.run()

    update = SEQUENCE_OF_A_REBASE_THAT_MOVES_THE_BRANCH.index(UPDATE_BRANCH_DIFF)
    assert rebase.sequence == [
        *SEQUENCE_OF_A_REBASE_THAT_MOVES_THE_BRANCH[:update],
        UPDATE_BRANCH_DIFF,
        *SEQUENCE_OF_A_REBASE_THAT_MOVES_THE_BRANCH[update:],
    ]
    assert rebase.state_store.starts == [StateStart(branch=rebase.branch, at=STATE_STARTED_AT)]
    assert rebase.diff_coordinator.updates == [(rebase.default_branch, rebase.branch)] * 2
    [first_diff, second_diff] = rebase.diff_coordinator.returned
    assert (first_diff.to_time, second_diff.to_time) == (DIFF_END_BEFORE_THE_STATE_STARTED, REBASE_AT)
    assert rebase.conflict_checker.checked_diffs == [second_diff]
    assert rebase.schema_rebaser.validated_diffs == [second_diff]
    assert rebase.branch_changes_reader.diffs == [second_diff]
    assert rebase.graph_rebaser.passes == [
        EdgePass(name=MOVE_EDGES, branch=rebase.branch, at=REBASE_AT),
        EdgePass(name=DELETE_CLOSED_EDGES, branch=rebase.branch, at=REBASE_AT),
        EdgePass(name=REMOVE_START_TIMES, branch=rebase.branch, at=None),
    ]
    assert [move.rebase_at for move in rebase.branched_from_mover.moves] == [REBASE_AT]
    assert result.rebase_at == REBASE_AT


async def test_rebase_restores_the_state_and_runs_no_check_when_the_second_diff_ends_before_the_state_started_too() -> (
    None
):
    rebase = build_rebase(
        diff_to_times=[DIFF_END_BEFORE_THE_STATE_STARTED, SECOND_DIFF_END_BEFORE_THE_STATE_STARTED, REBASE_AT]
    )

    with pytest.raises(
        ValidationError,
        match=(
            rf"^The rebase of branch '{BRANCH_NAME}' received a diff of the branch that ends before the rebase "
            r"started, because other updates of that diff were in progress\. The branch is unchanged\. Rebase the "
            r"branch again\.$"
        ),
    ):
        await rebase.run()

    update = SEQUENCE_UNTIL_THE_CHECK.index(UPDATE_BRANCH_DIFF)
    assert rebase.sequence == [
        *SEQUENCE_UNTIL_THE_CHECK[: update + 1],
        UPDATE_BRANCH_DIFF,
        RESTORE_STATE,
        *SEQUENCE_OF_THE_END,
    ]
    assert [diff.to_time for diff in rebase.diff_coordinator.returned] == [
        DIFF_END_BEFORE_THE_STATE_STARTED,
        SECOND_DIFF_END_BEFORE_THE_STATE_STARTED,
    ]
    assert rebase.state_store.restores == [StateRestore(branch=rebase.branch, user_id=USER_ID)]
    assert rebase.conflict_checker.checked_diffs == []
    assert rebase.schema_rebaser.validated_diffs == []
    assert rebase.graph_rebaser.passes == []
    assert rebase.rollback_handler.rollbacks == []


@dataclass(frozen=True)
class FailedMoveCase:
    name: str
    edge_move_error: Exception | None
    branched_from_move_error: Exception | None
    is_rollback_complete: bool
    expected_sequence: list[str]
    expected_logged_errors: list[str]


FAILED_MOVE_CASES = [
    FailedMoveCase(
        name="second_batch_of_the_move_of_the_edges",
        edge_move_error=RebaseStepError("The second batch of the move failed"),
        branched_from_move_error=None,
        is_rollback_complete=True,
        expected_sequence=[*SEQUENCE_UNTIL_THE_MOVE, REFRESH_BRANCH, ROLL_BACK, *SEQUENCE_OF_THE_RELEASES],
        expected_logged_errors=[],
    ),
    FailedMoveCase(
        name="transaction_that_moves_branched_from",
        edge_move_error=None,
        branched_from_move_error=RebaseStepError("The transaction failed"),
        is_rollback_complete=True,
        expected_sequence=[
            *SEQUENCE_UNTIL_THE_MOVE,
            MOVE_BRANCHED_FROM,
            REFRESH_BRANCH,
            ROLL_BACK,
            *SEQUENCE_OF_THE_RELEASES,
        ],
        expected_logged_errors=[],
    ),
    FailedMoveCase(
        name="rollback_that_does_not_complete",
        edge_move_error=RebaseStepError("The second batch of the move failed"),
        branched_from_move_error=None,
        is_rollback_complete=False,
        expected_sequence=[*SEQUENCE_UNTIL_THE_MOVE, REFRESH_BRANCH, ROLL_BACK, *SEQUENCE_OF_THE_RELEASES],
        expected_logged_errors=[
            f"The rebase of branch '{BRANCH_NAME}' failed and its rollback did not complete; "
            "the next rebase of the branch ends this rebase"
        ],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_MOVE_CASES])
async def test_rebase_runs_the_rollback_handler_and_raises_the_error_when_the_move_fails(
    case: FailedMoveCase, caplog: pytest.LogCaptureFixture
) -> None:
    rebase = build_rebase(
        failures=StepFailures(
            edge_move_error=case.edge_move_error,
            branched_from_move_error=case.branched_from_move_error,
            is_rollback_complete=case.is_rollback_complete,
        )
    )
    error = case.edge_move_error or case.branched_from_move_error
    assert error is not None

    with caplog.at_level(logging.ERROR, logger=LOGGER_NAME), pytest.raises(RebaseStepError, match=rf"^{error}$"):
        await rebase.run()

    assert read_logged_errors(caplog) == case.expected_logged_errors
    assert rebase.sequence == case.expected_sequence
    assert rebase.rollback_handler.rollbacks == [
        RollbackCall(
            step_timestamps=(),
            pre_merge_state=PreMergeState(
                captured_at=REBASE_AT,
                target_schema_changed_at=SCHEMA_CHANGED_AT,
                source_branched_from=BRANCHED_FROM,
            ),
            application=None,
            user_id=USER_ID,
        )
    ]
    assert rebase.state_store.restores == []
    assert rebase.state_store.opens == []
    assert rebase.schema_rebaser.migrate_calls == []


async def test_rebase_finishes_the_branch_and_raises_the_error_when_the_move_raises_after_the_database_committed_it() -> (
    None
):
    rebase = build_rebase(
        failures=StepFailures(
            branched_from_move_error=RebaseStepError("The connection dropped before the reply to the commit"),
            is_move_committed=True,
        )
    )

    with pytest.raises(RebaseStepError, match=r"^The connection dropped before the reply to the commit$"):
        await rebase.run()

    assert rebase.sequence == [
        *SEQUENCE_UNTIL_THE_MOVE,
        MOVE_BRANCHED_FROM,
        REFRESH_BRANCH,
        END_REBASE_UNDER_GRAPH_LOCK,
        *SEQUENCE_OF_THE_RELEASES,
    ]
    assert rebase.stopped_rebase_ender.ends == [StoppedRebaseEnd(branch=rebase.branch, user_id=USER_ID)]
    assert rebase.rollback_handler.rollbacks == []
    assert rebase.state_store.restores == []
    assert rebase.schema_rebaser.migrate_calls == []


async def test_rebase_raises_the_error_of_the_move_when_the_end_of_the_rebase_fails_after_the_database_committed_the_move(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rebase = build_rebase(
        failures=StepFailures(
            branched_from_move_error=RebaseStepError("The connection dropped before the reply to the commit"),
            is_move_committed=True,
            end_of_moved_branch_error=RebaseStepError("The database is unreachable"),
        )
    )

    with (
        caplog.at_level(logging.ERROR, logger=LOGGER_NAME),
        pytest.raises(RebaseStepError, match=r"^The connection dropped before the reply to the commit$"),
    ):
        await rebase.run()

    assert read_logged_errors(caplog) == [
        f"Could not finish the rebase of branch '{BRANCH_NAME}' after the move of its `branched_from` was committed "
        "and raised an error"
    ]
    assert rebase.sequence == [
        *SEQUENCE_UNTIL_THE_MOVE,
        MOVE_BRANCHED_FROM,
        REFRESH_BRANCH,
        END_REBASE_UNDER_GRAPH_LOCK,
        *SEQUENCE_OF_THE_RELEASES,
    ]
    assert rebase.rollback_handler.rollbacks == []


async def test_rebase_runs_no_rollback_and_no_end_when_the_branch_cannot_be_read_after_the_move_failed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rebase = build_rebase(
        failures=StepFailures(
            branched_from_move_error=RebaseStepError("The connection dropped before the reply to the commit"),
            refresh_after_move_error=RebaseStepError("The database is unreachable"),
        ),
    )

    with (
        caplog.at_level(logging.ERROR, logger=LOGGER_NAME),
        pytest.raises(RebaseStepError, match=r"^The connection dropped before the reply to the commit$"),
    ):
        await rebase.run()

    assert read_logged_errors(caplog) == [
        f"The rebase of branch '{BRANCH_NAME}' failed, and the branch could not be read from the database to find "
        "whether it moved to the rebase time; the next rebase of the branch ends this rebase, and so does the merge "
        "watcher task"
    ]
    assert rebase.sequence == [*SEQUENCE_UNTIL_THE_MOVE, MOVE_BRANCHED_FROM, REFRESH_BRANCH, *SEQUENCE_OF_THE_RELEASES]
    assert rebase.rollback_handler.rollbacks == []
    assert rebase.stopped_rebase_ender.ends == []
    assert rebase.state_store.restores == []


async def test_rebase_finishes_the_moved_branch_then_raises_the_error_when_the_migrations_fail() -> None:
    rebase = build_rebase(failures=StepFailures(migrate_error=RebaseStepError("The migration of the serial failed")))

    with pytest.raises(RebaseStepError, match=r"^The migration of the serial failed$"):
        await rebase.run()

    assert rebase.sequence == [
        *SEQUENCE_UNTIL_THE_MOVE,
        MOVE_BRANCHED_FROM,
        REFRESH_CACHED_BRANCH,
        MIGRATE,
        END_REBASE_UNDER_GRAPH_LOCK,
        *SEQUENCE_OF_THE_RELEASES,
    ]
    assert rebase.stopped_rebase_ender.ends == [StoppedRebaseEnd(branch=rebase.branch, user_id=USER_ID)]
    assert rebase.state_store.opens == []
    assert rebase.state_store.restores == []
    assert rebase.rollback_handler.rollbacks == []


async def test_rebase_raises_the_error_of_the_migrations_when_the_end_of_the_rebase_fails_after_them(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rebase = build_rebase(
        failures=StepFailures(
            migrate_error=RebaseStepError("The migration of the serial failed"),
            end_of_moved_branch_error=RebaseStepError("The database is unreachable"),
        )
    )

    with (
        caplog.at_level(logging.ERROR, logger=LOGGER_NAME),
        pytest.raises(RebaseStepError, match=r"^The migration of the serial failed$"),
    ):
        await rebase.run()

    assert read_logged_errors(caplog) == [
        f"Could not finish the rebase of branch '{BRANCH_NAME}' after its migrations failed"
    ]
    assert rebase.sequence == [
        *SEQUENCE_UNTIL_THE_MOVE,
        MOVE_BRANCHED_FROM,
        REFRESH_CACHED_BRANCH,
        MIGRATE,
        END_REBASE_UNDER_GRAPH_LOCK,
        *SEQUENCE_OF_THE_RELEASES,
    ]
    assert rebase.stopped_rebase_ender.ends == [StoppedRebaseEnd(branch=rebase.branch, user_id=USER_ID)]
    assert rebase.state_store.opens == []
    assert rebase.state_store.restores == []
    assert rebase.rollback_handler.rollbacks == []


@dataclass(frozen=True)
class FailedEndAnnouncementCase:
    name: str
    check_error: Exception | None
    """The refusal of the check, which the error of the announcement must not replace."""


FAILED_END_ANNOUNCEMENT_CASES = [
    FailedEndAnnouncementCase(name="rebase_that_succeeds", check_error=None),
    FailedEndAnnouncementCase(name="rebase_that_the_check_refuses", check_error=ValidationError(CHECK_REFUSAL)),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_END_ANNOUNCEMENT_CASES])
async def test_rebase_ends_as_it_would_when_the_announcement_of_its_end_fails(case: FailedEndAnnouncementCase) -> None:
    rebase = build_rebase(
        failures=StepFailures(
            check_error=case.check_error, end_announcement_error=RebaseStepError("The message bus is unreachable")
        )
    )

    if case.check_error is None:
        result = await rebase.run()
        assert result.rebase_at == REBASE_AT
        assert rebase.sequence == SEQUENCE_OF_A_REBASE_THAT_MOVES_THE_BRANCH
    else:
        with pytest.raises(ValidationError, match=rf"^{CHECK_REFUSAL}$"):
            await rebase.run()
        assert rebase.sequence == [*SEQUENCE_UNTIL_THE_CHECK, RESTORE_STATE, *SEQUENCE_OF_THE_END]

    assert rebase.refresh_announcer.nbr_announcements == NBR_ANNOUNCEMENTS_OF_A_REBASE
