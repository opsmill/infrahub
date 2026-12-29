from __future__ import annotations

import asyncio
import contextvars
import gc
import logging
import re
import weakref
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.diff.model.path import BranchTrackingId, EnrichedDiffRoot, EnrichedDiffRootMetadata
from infrahub.core.diff.update_requester import BranchDiffUpdateRequester
from infrahub.core.merge.schema_gate import MergeSchemaGateResult
from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
from infrahub.core.models import SchemaBranchHash
from infrahub.core.ownership.models import HolderKey, HolderVertex, StoredOwnerState
from infrahub.core.rebase.branched_from_mover import BeforeMoveReading
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE
from infrahub.core.rebase.errors import RebaseEndedByAnotherWorkerError, RebaseRolledBackError
from infrahub.core.rebase.gate import RebaseGate
from infrahub.core.rebase.orchestrator import RebaseOrchestrator, RebaseResult
from infrahub.core.rebase.rebase_locker import RebaseLocker
from infrahub.core.rebase.refusals import RebaseFailure, describe_work_left_out_of_finished_rebase
from infrahub.core.rebase.replaced_kind_deleter import ReplacedKindDeleter
from infrahub.core.rebase.stopped_rebase_ender import StoppedRebaseOutcome
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeApplicationType
from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
from infrahub.core.schema_change.models import SchemaChangeApplication
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineageBuilder
from infrahub.core.schema_change.replay.planner import SchemaReplayPlan
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    BranchNotFoundError,
    MergeRefusedError,
    MergeSchemaStepFailedError,
    RebaseNotEndedError,
    StagedSchemaChangeApplyUnfinishedError,
    ValidationError,
)
from infrahub.lock import GLOBAL_GRAPH_LOCK, GLOBAL_SCHEMA_LOCK, LOCAL_SCHEMA_LOCK, get_lock_cache_key
from infrahub.locks.cleaner import StaleLockCleaner
from tests.adapters.cache import MemoryCache
from tests.adapters.lock import RecordingLockRegistry
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.helpers.lock import wait_until_waiting
from tests.helpers.merge_application_doubles import (
    APPLICATION_ID,
    CLOSE_MERGE_APPLICATION,
    DELETE_MERGE_APPLICATIONS,
    MergeStoreCall,
    RecordingMergeApplicationStore,
)
from tests.unit.core.merge.helpers import UPDATE_BRANCH_DIFF, RecordingDiffLocker
from tests.unit.core.rebase.helpers import (
    ANNOUNCE_REFRESH,
    APPLY_STEPS,
    CHECK_GATE,
    DELETE_CLOSED_EDGES,
    END_REBASE_UNDER_GRAPH_LOCK,
    END_STOPPED_REBASE,
    MOVE_BRANCHED_FROM,
    MOVE_EDGES,
    OPEN_STATE,
    READ_BEFORE_MOVE,
    READ_BRANCH_CHANGES,
    READ_DIFF,
    READ_STAGED_SCHEMA_CHANGE,
    REFRESH_BRANCH,
    REFRESH_CACHED_BRANCH,
    REMOVE_START_TIMES,
    RESTORE_STATE,
    START_STATE,
    BeforeMoveRead,
    BranchedFromMove,
    CallLog,
    EdgePass,
    FailedRebaseEnd,
    FixedBranchChangesReader,
    FixedEndTimeDiffCoordinator,
    FixedSchemaGate,
    GateCheck,
    RecordingBranchedFromMover,
    RecordingBranchGraphRebaser,
    RecordingBranchRefreshAnnouncer,
    RecordingDiffReader,
    RecordingRebaseStateStore,
    RecordingStagedSchemaChangeReader,
    RecordingStepApplierBuilder,
    RecordingStoppedRebaseEnder,
    RecordingStoredSchemaStore,
    StateOpen,
    StateRestore,
    StateStart,
    StepsApplied,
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
DIFF_LOCK = "diff-update.main__device-serials"
DIFF_LOCK_KEY = "lock.diff-update.main__device-serials"
INCREMENTAL_DIFF_LOCK_KEY = "lock.diff-update.main__device-serials__incremental"
DIFF_LOCK_KEY_OF_ANOTHER_BRANCH = "lock.diff-update.main__interface-speeds"

SCHEMA_HASH = SchemaBranchHash(main="5f2a9c1e")
SCHEMA_HASH_AFTER_ANOTHER_REBASE = SchemaBranchHash(main="c47d0b83")
READING = BeforeMoveReading(
    owner_lists=[
        (
            "1c8e7d42-9f0b-4e55-8a31-6d2f4b7c9e10",
            HolderKey(vertex=HolderVertex.NODE),
            StoredOwnerState(owner_ids=("9a4b2c6d-3e1f-4a70-b582-0c7d9e3f1a24",)),
        )
    ],
    node_uuids_to_check=["4d6e8f10-2a3b-4c5d-9e7f-1a2b3c4d5e6f"],
)


def build_device_schema(*attributes: str) -> SchemaBranch:
    """Build the schema of the branch, with one kind that has these text attributes."""
    schema = SchemaBranch(cache={}, name=BRANCH_NAME)
    schema.load_schema(
        schema=SchemaRoot(
            nodes=[
                NodeSchema(
                    name="Device",
                    namespace="Test",
                    attributes=[AttributeSchema(name=name, kind="Text", optional=True) for name in attributes],
                )
            ]
        )
    )
    return schema


SCHEMA_BEFORE_THE_STEPS = build_device_schema("name")
SCHEMA_AFTER_THE_STEPS = build_device_schema("name", "serial")


def build_gate_result(*, application_id: str | None) -> MergeSchemaGateResult:
    """Build what the gate returns for an accepted rebase; the plan holds no step."""
    return MergeSchemaGateResult(
        plan=MergeSchemaPlan(
            plan=SchemaReplayPlan(default_on_branch=(), branch_on_default=(), final_schema=None),
            schema_hash=SCHEMA_HASH.main,
            default_branch_schema_hash=SCHEMA_HASH.main,
            resolutions_hash="",
            resolutions=SchemaConflictResolutions(),
            ancestor_schema=None,
            branch_version=None,
            default_branch_version=None,
            branched_from=BRANCHED_FROM,
        ),
        application_id=application_id,
        step_ids=(),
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
    DELETE_MERGE_APPLICATIONS,
    START_STATE,
    ANNOUNCE_REFRESH,
    UPDATE_BRANCH_DIFF,
    f"acquire:{DIFF_LOCK}",
    READ_DIFF,
    READ_BRANCH_CHANGES,
    CHECK_GATE,
]
SEQUENCE_UNTIL_THE_READ_BEFORE_THE_MOVE = [
    *SEQUENCE_UNTIL_THE_CHECK,
    f"acquire:{GLOBAL_GRAPH_LOCK}",
    f"acquire:{GLOBAL_SCHEMA_LOCK}",
    READ_BEFORE_MOVE,
]
SEQUENCE_UNTIL_THE_MOVE = [*SEQUENCE_UNTIL_THE_READ_BEFORE_THE_MOVE, MOVE_EDGES]
SEQUENCE_OF_THE_END = [ANNOUNCE_REFRESH, f"release:{REBASE_LOCK}"]
"""The announcement that each end of a rebase sends once the branch has its last status, then the release of the rebase lock."""

SEQUENCE_OF_A_REFUSAL = [RESTORE_STATE, f"release:{DIFF_LOCK}", *SEQUENCE_OF_THE_END]
"""What follows a refusal that the rebase raises while it holds the lock of the diff of the branch."""

SEQUENCE_OF_THE_RELEASES = [
    f"release:{GLOBAL_SCHEMA_LOCK}",
    f"release:{GLOBAL_GRAPH_LOCK}",
    f"release:{DIFF_LOCK}",
    *SEQUENCE_OF_THE_END,
]
SEQUENCE_UNTIL_THE_STEPS = [*SEQUENCE_UNTIL_THE_MOVE, MOVE_BRANCHED_FROM, REFRESH_CACHED_BRANCH, APPLY_STEPS]
SEQUENCE_OF_THE_END_OF_A_FAILED_REBASE = [REFRESH_BRANCH, END_REBASE_UNDER_GRAPH_LOCK, *SEQUENCE_OF_THE_RELEASES]
SEQUENCE_OF_THE_RETURN_OF_THE_REGISTRY_SCHEMA = [
    f"acquire:{LOCAL_SCHEMA_LOCK}",
    REFRESH_CACHED_BRANCH,
    f"release:{LOCAL_SCHEMA_LOCK}",
]
"""What a rebase does to give its worker the schema that the worker held for the branch before the steps."""

SEQUENCE_OF_A_REBASE_THAT_MOVES_THE_BRANCH = [
    *SEQUENCE_UNTIL_THE_STEPS,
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
    diff_reader: RecordingDiffReader
    branch_changes_reader: FixedBranchChangesReader
    merge_applications: RecordingMergeApplicationStore
    schema_gate: FixedSchemaGate
    step_applier_builder: RecordingStepApplierBuilder
    graph_rebaser: RecordingBranchGraphRebaser
    branched_from_mover: RecordingBranchedFromMover

    async def run(self) -> RebaseResult:
        return await self.orchestrator.rebase(context=CONTEXT, user_id=USER_ID)

    @property
    def sequence(self) -> list[str]:
        return read_sequence(timeline=self.calls.timeline)


def read_logged_messages(caplog: pytest.LogCaptureFixture, *, level: int) -> list[str]:
    """Return each message that the orchestrator of the test logged at the level, in their order."""
    return [record.getMessage() for record in caplog.records if record.name == LOGGER_NAME and record.levelno == level]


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
    """The error that each step of a rebase raises, and what the end of the failed rebase does."""

    refresh_error: Exception | None = None
    """The error of the read of the branch from the database once the rebase lock is taken."""

    check_error: Exception | None = None
    restore_error: Exception | None = None
    read_before_move_error: Exception | None = None
    edge_move_error: Exception | None = None
    branched_from_move_error: Exception | None = None
    steps_error: BaseException | None = None
    delete_error: Exception | None = None
    refresh_after_failure_error: Exception | None = None
    """The error of the read of the branch from the database once the rebase has failed under the graph lock."""

    branch_after_failure: Branch | None = None
    """The branch as the database holds it once the rebase has failed under the graph lock, when it differs from the branch object."""

    end_error: Exception | None = None
    """The error of the end of the rebase that has failed under the graph lock."""

    end_outcome: StoppedRebaseOutcome = StoppedRebaseOutcome.ROLLED_BACK
    """What the end of the rebase that has failed under the graph lock returns."""

    end_announcement_error: Exception | None = None
    """The error of the announcement that the end of the rebase sends; the announcement of the start succeeds."""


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
        outcome_of_failed_rebase=failures.end_outcome,
        error=failures.end_error,
    )
    state_store = RecordingRebaseStateStore(
        calls=calls,
        refreshes=[
            StoredBranchRead(branch=stored_branch, error=failures.refresh_error),
            StoredBranchRead(branch=failures.branch_after_failure, error=failures.refresh_after_failure_error),
        ],
        restore_error=failures.restore_error,
    )
    refresh_announcer = RecordingBranchRefreshAnnouncer(
        calls=calls, error=failures.end_announcement_error, nbr_announcements_before_error=1
    )
    diff_coordinator = FixedEndTimeDiffCoordinator(calls=calls, to_times=diff_to_times)
    diff_reader = RecordingDiffReader(calls=calls, diff_coordinator=diff_coordinator)
    branch_changes_reader = FixedBranchChangesReader(calls=calls, changes=build_branch_changes())
    merge_applications = RecordingMergeApplicationStore(order=calls.order, timeline=calls.timeline)
    schema_gate = FixedSchemaGate(
        calls=calls,
        result=build_gate_result(application_id=APPLICATION_ID),
        error=failures.check_error,
    )
    schema_manager = SchemaManager()
    schema_manager.set_schema_branch(
        name=BRANCH_NAME, schema=SCHEMA_BEFORE_THE_STEPS.duplicate_with_own_cache(name=BRANCH_NAME)
    )
    step_applier_builder = RecordingStepApplierBuilder(
        calls=calls,
        schema_manager=schema_manager,
        branch_name=BRANCH_NAME,
        schema_after=SCHEMA_AFTER_THE_STEPS.duplicate_with_own_cache(name=BRANCH_NAME),
        error=failures.steps_error,
    )
    graph_rebaser = RecordingBranchGraphRebaser(
        calls=calls, move_error=failures.edge_move_error, delete_error=failures.delete_error
    )
    branched_from_mover = RecordingBranchedFromMover(
        calls=calls,
        reading=READING,
        read_error=failures.read_before_move_error,
        move_error=failures.branched_from_move_error,
    )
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
        diff_locker=RecordingDiffLocker(lock_registry=lock_registry),
        state_store=state_store,
        refresh_announcer=refresh_announcer,
        diff_update_requester=BranchDiffUpdateRequester(diff_coordinator=diff_coordinator),
        diff_reader=diff_reader,
        branch_changes_reader=branch_changes_reader,
        merge_applications=merge_applications,
        schema_gate=schema_gate,
        build_step_applier=step_applier_builder,
        schema_manager=schema_manager,
        lineage_builder=SchemaNameLineageBuilder(),
        graph_rebaser=graph_rebaser,
        branched_from_mover=branched_from_mover,
        replaced_kind_deleter=ReplacedKindDeleter(
            schema_store=RecordingStoredSchemaStore(schema=SCHEMA_BEFORE_THE_STEPS)
        ),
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
        diff_reader=diff_reader,
        branch_changes_reader=branch_changes_reader,
        merge_applications=merge_applications,
        schema_gate=schema_gate,
        step_applier_builder=step_applier_builder,
        graph_rebaser=graph_rebaser,
        branched_from_mover=branched_from_mover,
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
    assert rebase.merge_applications.calls == [
        MergeStoreCall(
            method=DELETE_MERGE_APPLICATIONS,
            arguments={"branch": BRANCH_NAME, "batch_size": SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE},
        )
    ]
    assert rebase.branch_changes_reader.diffs == [diff]
    assert rebase.schema_gate.checks == [GateCheck(merge_at=REBASE_AT, user_id=USER_ID)]
    assert rebase.branched_from_mover.reads == [
        BeforeMoveRead(
            branch=rebase.branch,
            previous_branched_from=Timestamp(BRANCHED_FROM),
            rebase_at=REBASE_AT,
        )
    ]
    assert rebase.branched_from_mover.moves == [
        BranchedFromMove(
            branch=rebase.branch,
            reading=READING,
            rebase_at=REBASE_AT,
            user_id=USER_ID,
        )
    ]
    assert rebase.state_store.cached_branch_objects == [rebase.branch]
    assert rebase.step_applier_builder.applied == [
        StepsApplied(
            branched_from=Timestamp(BRANCHED_FROM),
            gate_result=rebase.schema_gate.result,
            merge_at=REBASE_AT,
            context=CONTEXT,
            user_id=USER_ID,
        )
    ]
    assert rebase.graph_rebaser.passes == [
        EdgePass(name=MOVE_EDGES, branch=rebase.branch, at=REBASE_AT),
        EdgePass(name=DELETE_CLOSED_EDGES, branch=rebase.branch, at=REBASE_AT),
        EdgePass(name=REMOVE_START_TIMES, branch=rebase.branch, at=None),
    ]
    assert rebase.state_store.opens == [
        StateOpen(branch=rebase.branch, schema_hash=SCHEMA_AFTER_THE_STEPS.get_hash_full(), user_id=USER_ID)
    ]
    assert rebase.state_store.restores == []
    assert result == RebaseResult(
        rebase_at=REBASE_AT,
        previous_branched_from=Timestamp(BRANCHED_FROM),
        branch_diff=rebase.branch_changes_reader.changes,
        application_id=APPLICATION_ID,
        attributes_renamed_by_branch={},
        attributes_renamed_by_default_branch={},
    )


async def test_rebase_whose_plan_has_no_step_opens_the_branch_with_the_schema_hash_that_it_had() -> None:
    rebase = build_rebase()
    rebase.schema_gate.result = build_gate_result(application_id=None)
    rebase.step_applier_builder.schema_after = None

    result = await rebase.run()

    assert rebase.sequence == SEQUENCE_OF_A_REBASE_THAT_MOVES_THE_BRANCH
    assert rebase.state_store.opens == [StateOpen(branch=rebase.branch, schema_hash=SCHEMA_HASH, user_id=USER_ID)]
    assert result.application_id is None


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


async def test_rebase_ends_a_stopped_rebase_of_the_branch_before_it_starts_its_own_state(
    caplog: pytest.LogCaptureFixture,
) -> None:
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
    assert read_logged_messages(caplog, level=logging.WARNING) == [
        describe_work_left_out_of_finished_rebase(branch_name=BRANCH_NAME)
    ]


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
    [applied] = rebase.step_applier_builder.applied
    assert applied.branched_from == Timestamp(BRANCHED_FROM_AFTER_ANOTHER_REBASE)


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
        failures=StepFailures(check_error=MergeRefusedError(CHECK_REFUSAL), restore_error=case.restore_error)
    )

    with pytest.raises(MergeRefusedError, match=rf"^{CHECK_REFUSAL}$"):
        await rebase.run()

    assert rebase.sequence == [*SEQUENCE_UNTIL_THE_CHECK, *SEQUENCE_OF_A_REFUSAL]
    assert rebase.state_store.restores == [StateRestore(branch=rebase.branch, user_id=USER_ID)]
    assert rebase.graph_rebaser.passes == []


def build_stored_diff(*, to_time: Timestamp) -> EnrichedDiffRootMetadata:
    return EnrichedDiffRootMetadata(
        base_branch_name=DEFAULT_BRANCH_NAME,
        diff_branch_name=BRANCH_NAME,
        from_time=Timestamp(BRANCHED_FROM),
        to_time=to_time,
        uuid=str(uuid4()),
        tracking_id=BranchTrackingId(name=BRANCH_NAME),
    )


async def test_rebase_uses_the_diff_that_another_update_stored_before_the_rebase_held_the_lock_of_the_diff() -> None:
    end_of_the_stored_diff = REBASE_AT.add(seconds=5)
    stored_diff = build_stored_diff(to_time=end_of_the_stored_diff)
    rebase = build_rebase()
    rebase.diff_reader.stored = [stored_diff]

    result = await rebase.run()

    assert result.rebase_at == end_of_the_stored_diff
    assert rebase.branch_changes_reader.diffs == [stored_diff]
    assert rebase.schema_gate.checks == [GateCheck(merge_at=end_of_the_stored_diff, user_id=USER_ID)]


async def test_rebase_restores_the_state_and_runs_no_check_when_the_diff_was_deleted_after_its_update() -> None:
    rebase = build_rebase()
    rebase.diff_reader.stored = []

    with pytest.raises(
        ValidationError,
        match=(
            rf"^The diff of branch '{BRANCH_NAME}' was deleted while the rebase of the branch started\. The branch is "
            r"unchanged\. Rebase the branch again\.$"
        ),
    ):
        await rebase.run()

    read = SEQUENCE_UNTIL_THE_CHECK.index(READ_DIFF)
    assert rebase.sequence == [*SEQUENCE_UNTIL_THE_CHECK[: read + 1], *SEQUENCE_OF_A_REFUSAL]
    assert rebase.state_store.restores == [StateRestore(branch=rebase.branch, user_id=USER_ID)]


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
    assert rebase.schema_gate.checks == [GateCheck(merge_at=REBASE_AT, user_id=USER_ID)]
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
        f"acquire:{DIFF_LOCK}",
        READ_DIFF,
        *SEQUENCE_OF_A_REFUSAL,
    ]
    assert [diff.to_time for diff in rebase.diff_coordinator.returned] == [
        DIFF_END_BEFORE_THE_STATE_STARTED,
        SECOND_DIFF_END_BEFORE_THE_STATE_STARTED,
    ]
    assert rebase.state_store.restores == [StateRestore(branch=rebase.branch, user_id=USER_ID)]
    assert rebase.schema_gate.checks == []
    assert rebase.graph_rebaser.passes == []


GENERAL_FAILURE = f"Failed to rebase branch '{BRANCH_NAME}'."
STEP_FAILURE = MergeSchemaStepFailedError(
    schema_change_summary="Add the attribute serial to TestDevice",
    version=4,
    failed_part="the migration node.attribute.add",
    schema_path=None,
    step_timestamps=[REBASE_AT.add(seconds=1)],
)
STEP_FAILURE_TEXT = (
    f"Failed to rebase branch '{BRANCH_NAME}': the schema change 'Add the attribute serial to TestDevice' (version 4) "
    "failed in the migration node.attribute.add."
)
ROLLED_BACK_TEXT = "The rebase was rolled back and the branch is unchanged. Rebase the branch again."


def build_running_application() -> MergeApplicationRecord:
    """Build the application that the gate stored for the rebase, before any of its steps ran."""
    at = REBASE_AT.to_string()
    return MergeApplicationRecord(
        application=SchemaChangeApplication(
            uuid=APPLICATION_ID,
            target_branch=BRANCH_NAME,
            application_type=SchemaChangeApplicationType.REBASE,
            status=SchemaChangeApplicationStatus.RUNNING,
            at=at,
            created_at=at,
            created_by=USER_ID,
            updated_at=at,
            updated_by=USER_ID,
            source_branch=DEFAULT_BRANCH_NAME,
            branched_from=BRANCHED_FROM,
        ),
        steps=(),
    )


@dataclass(frozen=True)
class CancelledWaitCase:
    name: str
    close_error: Exception | None
    """The error of the close of the application, which must not replace the cancellation."""


CANCELLED_WAIT_CASES = [
    CancelledWaitCase(name="application_closed", close_error=None),
    CancelledWaitCase(
        name="close_of_the_application_fails", close_error=RebaseStepError("The database is unreachable")
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CANCELLED_WAIT_CASES])
async def test_rebase_cancelled_while_it_waits_for_the_graph_lock_closes_its_application_and_restores_the_state(
    case: CancelledWaitCase,
) -> None:
    rebase = build_rebase()
    rebase.merge_applications.stored_application = build_running_application()
    rebase.merge_applications.close_error = case.close_error
    graph_lock = rebase.orchestrator.lock_registry.global_graph_lock()
    await graph_lock.acquire()
    # A context without the lock of the test, because a lock is re-entrant for the tasks that its holder starts.
    running = asyncio.create_task(rebase.run(), context=contextvars.Context())
    try:
        await wait_until_waiting(timeline=rebase.calls.timeline, name=GLOBAL_GRAPH_LOCK)
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
    finally:
        await graph_lock.release()

    assert rebase.merge_applications.calls_of(CLOSE_MERGE_APPLICATION) == [
        {
            "application_id": APPLICATION_ID,
            "status": SchemaChangeApplicationStatus.ROLLED_BACK,
            "error": f"{GENERAL_FAILURE} {ROLLED_BACK_TEXT}",
            "user_id": USER_ID,
        }
    ]
    assert rebase.state_store.restores == [StateRestore(branch=rebase.branch, user_id=USER_ID)]
    assert rebase.calls.order.index(CLOSE_MERGE_APPLICATION) < rebase.calls.order.index(RESTORE_STATE)
    assert rebase.graph_rebaser.passes == []


@dataclass(frozen=True)
class FailureUnderGraphLockCase:
    name: str
    failures: StepFailures
    expected_cause: Exception
    expected_failure: str
    """What the end of the rebase receives as the failure, and the start of the text that the rebase raises."""

    expected_sequence: list[str]
    """The calls until the failure."""


READ_FAILURE = RebaseStepError("The database is unreachable")
EDGE_MOVE_FAILURE = RebaseStepError("The second batch of the move failed")
BRANCHED_FROM_MOVE_FAILURE = RebaseStepError("The transaction failed")
CANCELLATION = asyncio.CancelledError("The task was cancelled")

FAILURE_UNDER_GRAPH_LOCK_CASES = [
    FailureUnderGraphLockCase(
        name="read_before_the_move",
        failures=StepFailures(read_before_move_error=READ_FAILURE),
        expected_cause=READ_FAILURE,
        expected_failure=GENERAL_FAILURE,
        expected_sequence=SEQUENCE_UNTIL_THE_READ_BEFORE_THE_MOVE,
    ),
    FailureUnderGraphLockCase(
        name="read_before_the_move_after_which_the_end_restores_only_the_status",
        failures=StepFailures(read_before_move_error=READ_FAILURE, end_outcome=StoppedRebaseOutcome.STATUS_RESTORED),
        expected_cause=READ_FAILURE,
        expected_failure=GENERAL_FAILURE,
        expected_sequence=SEQUENCE_UNTIL_THE_READ_BEFORE_THE_MOVE,
    ),
    FailureUnderGraphLockCase(
        name="second_batch_of_the_move_of_the_edges",
        failures=StepFailures(edge_move_error=EDGE_MOVE_FAILURE),
        expected_cause=EDGE_MOVE_FAILURE,
        expected_failure=GENERAL_FAILURE,
        expected_sequence=SEQUENCE_UNTIL_THE_MOVE,
    ),
    FailureUnderGraphLockCase(
        name="transaction_that_moves_branched_from",
        failures=StepFailures(branched_from_move_error=BRANCHED_FROM_MOVE_FAILURE),
        expected_cause=BRANCHED_FROM_MOVE_FAILURE,
        expected_failure=GENERAL_FAILURE,
        expected_sequence=[*SEQUENCE_UNTIL_THE_MOVE, MOVE_BRANCHED_FROM],
    ),
    FailureUnderGraphLockCase(
        name="step",
        failures=StepFailures(steps_error=STEP_FAILURE),
        expected_cause=STEP_FAILURE,
        expected_failure=STEP_FAILURE_TEXT,
        expected_sequence=SEQUENCE_UNTIL_THE_STEPS,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILURE_UNDER_GRAPH_LOCK_CASES])
async def test_rebase_that_fails_under_the_graph_lock_is_ended_with_its_failure_and_raises_that_it_was_rolled_back(
    case: FailureUnderGraphLockCase,
) -> None:
    rebase = build_rebase(failures=case.failures)

    expected_text = f"{case.expected_failure} {ROLLED_BACK_TEXT}"
    with pytest.raises(RebaseRolledBackError, match=rf"^{re.escape(expected_text)}$") as exc_info:
        await rebase.run()

    assert exc_info.value.__cause__ is case.expected_cause
    assert rebase.sequence == [*case.expected_sequence, *SEQUENCE_OF_THE_END_OF_A_FAILED_REBASE]
    assert rebase.stopped_rebase_ender.ends_of_failed_rebases == [
        FailedRebaseEnd(branch=rebase.branch, failure=RebaseFailure(reason=case.expected_failure), user_id=USER_ID)
    ]
    assert rebase.state_store.opens == []


@dataclass(frozen=True)
class FailedEndCase:
    name: str
    refresh_error: Exception | None
    end_error: Exception | None
    expected_end: list[str]


FAILED_END_CASES = [
    FailedEndCase(
        name="branch_cannot_be_read",
        refresh_error=RebaseStepError("The database is unreachable"),
        end_error=None,
        expected_end=[REFRESH_BRANCH],
    ),
    FailedEndCase(
        name="end_fails",
        refresh_error=None,
        end_error=RebaseStepError("The rollback failed"),
        expected_end=[REFRESH_BRANCH, END_REBASE_UNDER_GRAPH_LOCK],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_END_CASES])
async def test_rebase_raises_that_it_could_not_be_ended_and_logs_the_error_of_an_end_that_fails(
    case: FailedEndCase, caplog: pytest.LogCaptureFixture
) -> None:
    rebase = build_rebase(
        failures=StepFailures(
            steps_error=STEP_FAILURE, refresh_after_failure_error=case.refresh_error, end_error=case.end_error
        )
    )
    expected_text = (
        f"{STEP_FAILURE_TEXT} The rebase could not be ended, so the branch accepts no write. The merge watcher task, "
        "which runs each minute, ends the rebase, and so does the next rebase of the branch."
    )

    with (
        caplog.at_level(logging.ERROR, logger=LOGGER_NAME),
        pytest.raises(RebaseNotEndedError, match=rf"^{re.escape(expected_text)}$") as exc_info,
    ):
        await rebase.run()

    assert exc_info.value.__cause__ is STEP_FAILURE
    assert read_logged_messages(caplog, level=logging.ERROR) == [
        f"The rebase of branch '{BRANCH_NAME}' failed and could not be ended; the next rebase of the branch ends it, "
        "and so does the merge watcher task"
    ]
    assert rebase.sequence == [
        *SEQUENCE_UNTIL_THE_STEPS,
        *case.expected_end,
        *SEQUENCE_OF_THE_RETURN_OF_THE_REGISTRY_SCHEMA,
        *SEQUENCE_OF_THE_RELEASES,
    ]
    assert_worker_holds_the_schema_from_before_the_steps(rebase)


def assert_worker_holds_the_schema_from_before_the_steps(rebase: Rebase) -> None:
    registry_schema = rebase.orchestrator.schema_manager.get_schema_branch(name=BRANCH_NAME)
    assert registry_schema.get_hash() == SCHEMA_BEFORE_THE_STEPS.get_hash()
    assert registry_schema.get(name="TestDevice").attribute_names == ["name"]
    assert rebase.state_store.cached_branch_objects[-1].schema_hash == SCHEMA_HASH


def build_ended_branch(
    *, branched_from: str, schema_hash: SchemaBranchHash, rebase_started_at: str | None = None
) -> Branch:
    """Build the branch as the end of its rebase left it, with the start time of a later rebase when one started."""
    return Branch(
        name=BRANCH_NAME,
        status=BranchStatus.OPEN if rebase_started_at is None else BranchStatus.NEED_REBASE,
        branched_from=branched_from,
        schema_hash=schema_hash,
        schema_changed_at=SCHEMA_CHANGED_AT,
        rebase_started_at=rebase_started_at,
        status_before_rebase=None if rebase_started_at is None else BranchStatus.OPEN,
    )


@dataclass(frozen=True)
class EndedByAnotherWorkerCase:
    name: str
    rebase_started_at: str | None
    """The start time that the branch holds once the other worker has ended the rebase."""


ENDED_BY_ANOTHER_WORKER_CASES = [
    EndedByAnotherWorkerCase(name="rolled_back", rebase_started_at=None),
    EndedByAnotherWorkerCase(
        name="rolled_back_and_another_rebase_started", rebase_started_at="2026-03-02T09:20:00.000000Z"
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in ENDED_BY_ANOTHER_WORKER_CASES])
async def test_rebase_that_another_worker_rolled_back_raises_and_leaves_the_branch_as_that_worker_left_it(
    case: EndedByAnotherWorkerCase,
) -> None:
    rebase = build_rebase(
        failures=StepFailures(
            steps_error=STEP_FAILURE,
            branch_after_failure=build_ended_branch(
                branched_from=BRANCHED_FROM, schema_hash=SCHEMA_HASH, rebase_started_at=case.rebase_started_at
            ),
        )
    )
    expected_text = f"Failed to rebase branch '{BRANCH_NAME}'. Rebase the branch again."

    with pytest.raises(RebaseEndedByAnotherWorkerError, match=rf"^{re.escape(expected_text)}$") as exc_info:
        await rebase.run()

    assert exc_info.value.__cause__ is STEP_FAILURE
    assert rebase.sequence == [
        *SEQUENCE_UNTIL_THE_STEPS,
        REFRESH_BRANCH,
        *SEQUENCE_OF_THE_RETURN_OF_THE_REGISTRY_SCHEMA,
        *SEQUENCE_OF_THE_RELEASES,
    ]
    assert_worker_holds_the_schema_from_before_the_steps(rebase)


async def test_rebase_returns_its_result_when_the_branch_was_opened_before_the_error() -> None:
    rebase = build_rebase(
        failures=StepFailures(
            delete_error=RebaseStepError("The connection was closed"),
            branch_after_failure=build_ended_branch(
                branched_from=REBASE_AT.to_string(), schema_hash=SCHEMA_AFTER_THE_STEPS.get_hash_full()
            ),
        )
    )

    result = await rebase.run()

    assert rebase.sequence == [
        *SEQUENCE_UNTIL_THE_STEPS,
        DELETE_CLOSED_EDGES,
        REFRESH_BRANCH,
        *SEQUENCE_OF_THE_RELEASES,
    ]
    assert result.rebase_at == REBASE_AT
    registry_schema = rebase.orchestrator.schema_manager.get_schema_branch(name=BRANCH_NAME)
    assert registry_schema.get_hash() == SCHEMA_AFTER_THE_STEPS.get_hash()


@dataclass(frozen=True)
class ReleasedSchemaCase:
    name: str
    failures: StepFailures
    expected_error: type[BaseException] | None


RELEASED_SCHEMA_CASES = [
    ReleasedSchemaCase(name="rebased", failures=NO_FAILURE, expected_error=None),
    ReleasedSchemaCase(
        name="rolled_back", failures=StepFailures(steps_error=STEP_FAILURE), expected_error=RebaseRolledBackError
    ),
    ReleasedSchemaCase(
        name="not_ended",
        failures=StepFailures(steps_error=STEP_FAILURE, end_error=RebaseStepError("The rollback failed")),
        expected_error=RebaseNotEndedError,
    ),
    ReleasedSchemaCase(
        name="cancelled", failures=StepFailures(steps_error=CANCELLATION), expected_error=asyncio.CancelledError
    ),
]


def give_registry_a_schema(rebase: Rebase) -> list[weakref.ref[object]]:
    """Give the registry a schema that only the registry holds, and return references that do not keep it in memory."""
    schema = build_device_schema("name", "position")
    rebase.orchestrator.schema_manager.set_schema_branch(name=BRANCH_NAME, schema=schema)
    return [weakref.ref(schema), weakref.ref(schema.get(name="TestDevice", duplicate=False))]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in RELEASED_SCHEMA_CASES])
async def test_rebase_keeps_no_schema_from_before_the_steps_in_memory_once_it_ends(case: ReleasedSchemaCase) -> None:
    """The error stays referenced during the check, because its traceback keeps what the frames of the rebase hold."""
    rebase = build_rebase(failures=case.failures)
    schema_from_before = give_registry_a_schema(rebase)
    error: BaseException | None = None

    try:
        await rebase.run()
    except (Exception, asyncio.CancelledError) as exc:  # noqa: BLE001
        error = exc
    # A rebase that was not ended gives the registry the schema back. The next refresh replaces it and purges the registry.
    rebase.orchestrator.schema_manager.set_schema_branch(name=BRANCH_NAME, schema=build_device_schema("name", "serial"))
    rebase.orchestrator.schema_manager.purge_inactive_branches(active_branches=[BRANCH_NAME])
    gc.collect()

    assert (None if error is None else type(error)) is case.expected_error
    assert [reference() for reference in schema_from_before] == [None, None]


async def test_rebase_returns_its_result_when_the_end_finishes_the_branch_after_an_error() -> None:
    rebase = build_rebase(
        failures=StepFailures(
            delete_error=RebaseStepError("The deletion of the closed edges failed"),
            end_outcome=StoppedRebaseOutcome.FINISHED,
        )
    )

    result = await rebase.run()

    assert rebase.sequence == [
        *SEQUENCE_UNTIL_THE_STEPS,
        DELETE_CLOSED_EDGES,
        *SEQUENCE_OF_THE_END_OF_A_FAILED_REBASE,
    ]
    assert result == RebaseResult(
        rebase_at=REBASE_AT,
        previous_branched_from=Timestamp(BRANCHED_FROM),
        branch_diff=rebase.branch_changes_reader.changes,
        application_id=APPLICATION_ID,
        attributes_renamed_by_branch={},
        attributes_renamed_by_default_branch={},
    )


@pytest.mark.parametrize(
    "end_outcome",
    [
        pytest.param(StoppedRebaseOutcome.ROLLED_BACK, id="end_rolls_the_rebase_back"),
        pytest.param(StoppedRebaseOutcome.FINISHED, id="end_finishes_the_branch"),
    ],
)
async def test_rebase_that_is_cancelled_under_the_graph_lock_is_ended_and_raises_the_cancellation(
    end_outcome: StoppedRebaseOutcome,
) -> None:
    rebase = build_rebase(failures=StepFailures(steps_error=CANCELLATION, end_outcome=end_outcome))

    with pytest.raises(asyncio.CancelledError, match=r"^The task was cancelled$"):
        await rebase.run()

    assert rebase.sequence == [*SEQUENCE_UNTIL_THE_STEPS, *SEQUENCE_OF_THE_END_OF_A_FAILED_REBASE]
    assert rebase.stopped_rebase_ender.ends_of_failed_rebases == [
        FailedRebaseEnd(branch=rebase.branch, failure=RebaseFailure(reason=GENERAL_FAILURE), user_id=USER_ID)
    ]


@dataclass(frozen=True)
class FailedEndAnnouncementCase:
    name: str
    check_error: Exception | None
    """The refusal of the check, which the error of the announcement must not replace."""


FAILED_END_ANNOUNCEMENT_CASES = [
    FailedEndAnnouncementCase(name="rebase_that_succeeds", check_error=None),
    FailedEndAnnouncementCase(name="rebase_that_the_check_refuses", check_error=MergeRefusedError(CHECK_REFUSAL)),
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
        with pytest.raises(MergeRefusedError, match=rf"^{CHECK_REFUSAL}$"):
            await rebase.run()
        assert rebase.sequence == [*SEQUENCE_UNTIL_THE_CHECK, *SEQUENCE_OF_A_REFUSAL]

    assert rebase.refresh_announcer.nbr_announcements == NBR_ANNOUNCEMENTS_OF_A_REBASE
