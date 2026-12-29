from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, override
from uuid import uuid4

from infrahub.core.diff.model.path import BranchTrackingId, EnrichedDiffRootMetadata
from infrahub.core.rebase.protocols import StoredSchemaStore
from infrahub.core.rebase.stopped_rebase_ender import StoppedRebaseOutcome
from infrahub.core.timestamp import Timestamp
from tests.adapters.lock import LockAction, LockTimeline
from tests.unit.core.merge.helpers import UPDATE_BRANCH_DIFF
from tests.unit.core.schema_change.staging.helpers import ApplyStateReadCall

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable, Mapping, Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.diff.model.path import ConflictLevel, EnrichedDiffConflict, EnrichedDiffRoot, TrackingId
    from infrahub.core.merge.application_closer import FailedMergeApplication
    from infrahub.core.merge.rollback_handler import PreMergeState
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.models import SchemaBranchHash, SchemaDiff
    from infrahub.core.query.branch import BranchGetRebaseStartedQueryResult
    from infrahub.core.rebase.branched_from_mover import BeforeMoveReading
    from infrahub.core.rebase.refusals import RebaseFailure
    from infrahub.core.schema import GenericSchema, NodeSchema
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.repository import StagedSchemaChangeState
    from infrahub.core.schema_change.staging.apply_state import StagedApplyState

READ_STAGED_SCHEMA_CHANGE = "read_staged_schema_change"
REFRESH_BRANCH = "refresh_branch"
END_STOPPED_REBASE = "end_stopped_rebase"
END_REBASE_UNDER_GRAPH_LOCK = "end_rebase_under_graph_lock"
START_STATE = "start_state"
RESTORE_STATE = "restore_state"
OPEN_STATE = "open_state"
OPEN_STATE_UNLESS_UPGRADE_NEEDED = "open_state_unless_upgrade_needed"
ANNOUNCE_REFRESH = "announce_refresh"
READ_DIFF = "read_diff"
CHECK_GATE = "check_gate"
APPLY_STEPS = "apply_steps"
READ_BRANCH_CHANGES = "read_branch_changes"
READ_BEFORE_MOVE = "read_before_move"
MOVE_EDGES = "move_edges"
RESTORE_START_TIMES = "restore_start_times"
MOVE_BRANCHED_FROM = "move_branched_from"
REFRESH_CACHED_BRANCH = "refresh_cached_branch"
DELETE_CLOSED_EDGES = "delete_closed_edges"
REMOVE_START_TIMES = "remove_start_times"
ROLL_BACK = "roll_back"


@dataclass
class CallLog:
    """The names of the calls that the doubles of one test received, in their order, with the locks held at each call."""

    order: list[str] = field(default_factory=list)
    timeline: LockTimeline = field(default_factory=LockTimeline)

    def record(self, label: str) -> None:
        self.order.append(label)
        self.timeline.checkpoint(label)


class FixedEndTimeDiffCoordinator:
    """A diff coordinator whose diffs end at the times it was built with; it calculates nothing.

    Each update returns a diff that ends at the next time of `to_times`, and at the last time once the others are used.
    """

    def __init__(self, *, calls: CallLog, to_times: Sequence[Timestamp]) -> None:
        self.calls = calls
        self.to_times = to_times
        self.updates: list[tuple[Branch, Branch]] = []
        """The base branch and the diff branch of each update."""
        self.returned: list[EnrichedDiffRootMetadata] = []

    async def update_branch_diff(self, *, base_branch: Branch, diff_branch: Branch) -> EnrichedDiffRootMetadata:
        self.calls.record(UPDATE_BRANCH_DIFF)
        self.updates.append((base_branch, diff_branch))
        metadata = EnrichedDiffRootMetadata(
            base_branch_name=base_branch.name,
            diff_branch_name=diff_branch.name,
            from_time=Timestamp(diff_branch.get_branched_from()),
            to_time=self.to_times[min(len(self.returned), len(self.to_times) - 1)],
            uuid=str(uuid4()),
            tracking_id=BranchTrackingId(name=diff_branch.name),
        )
        self.returned.append(metadata)
        return metadata


class RecordingDiffReader:
    """Returns `stored` as the diffs of the branch, or the last diff that the coordinator returned when `stored` is none."""

    def __init__(
        self,
        *,
        calls: CallLog,
        diff_coordinator: FixedEndTimeDiffCoordinator,
        stored: Sequence[EnrichedDiffRootMetadata] | None = None,
    ) -> None:
        self.calls = calls
        self.diff_coordinator = diff_coordinator
        self.stored = stored

    async def get_roots_metadata(
        self, *, diff_branch_names: list[str], base_branch_names: list[str], tracking_id: TrackingId
    ) -> list[EnrichedDiffRootMetadata]:
        self.calls.record(READ_DIFF)
        diffs = self.diff_coordinator.returned[-1:] if self.stored is None else self.stored
        return [
            diff
            for diff in diffs
            if diff.diff_branch_name in diff_branch_names
            and diff.base_branch_name in base_branch_names
            and diff.tracking_id == tracking_id
        ]


class RecordingStagedSchemaChangeReader:
    """Returns the staged schema change it was built with for every branch, and keeps the branch of each read."""

    def __init__(self, *, calls: CallLog, staged: StagedSchemaChangeState | None) -> None:
        self.calls = calls
        self.staged = staged
        self.branches: list[str] = []

    async def get_staged_schema_change(self, *, branch: str) -> StagedSchemaChangeState | None:
        self.calls.record(READ_STAGED_SCHEMA_CHANGE)
        self.branches.append(branch)
        return self.staged


class StateOfEachBranchReader:
    """Returns the state that it was built with for each branch, and keeps each read."""

    def __init__(self, *, states: Mapping[str, StagedApplyState]) -> None:
        self.states = states
        self.calls: list[ApplyStateReadCall] = []

    async def read(self, *, branch: str, operation_started_at: Timestamp | None, now: Timestamp) -> StagedApplyState:
        self.calls.append(ApplyStateReadCall(branch=branch, operation_started_at=operation_started_at, now=now))
        return self.states[branch]


@dataclass(frozen=True)
class StateStart:
    branch: Branch
    at: Timestamp


@dataclass(frozen=True)
class StateRestore:
    branch: Branch
    user_id: str


@dataclass(frozen=True)
class StateRestoreWithBranchedFrom:
    branch: Branch
    branched_from: Timestamp
    user_id: str


@dataclass(frozen=True)
class StateOpen:
    branch: Branch
    schema_hash: SchemaBranchHash
    user_id: str


@dataclass(frozen=True)
class StoredBranchRead:
    """What one read of a branch from the database gives."""

    branch: Branch | None = None
    """The branch as the database holds it; with none, the read changes nothing on the branch object."""

    error: Exception | None = None
    """The error that the read raises, when it has one."""


class RecordingRebaseStateStore:
    """A state store that keeps each write, then raises `restore_error` for a restore when it has one; it saves and caches nothing.

    A start gives the branch object the start time.

    Each refresh gives what the next item of `refreshes` holds, and a refresh after the last item changes nothing.
    The list of the started rebases is `started_rebases`.
    """

    def __init__(
        self,
        *,
        calls: CallLog,
        refreshes: Sequence[StoredBranchRead] = (),
        restore_error: Exception | None = None,
        started_rebases: Sequence[BranchGetRebaseStartedQueryResult] = (),
    ) -> None:
        self.calls = calls
        self.refreshes = refreshes
        self.restore_error = restore_error
        self.started_rebases = started_rebases
        self.nbr_refreshes = 0
        self.starts: list[StateStart] = []
        self.restores: list[StateRestore] = []
        self.restores_with_branched_from: list[StateRestoreWithBranchedFrom] = []
        self.opens: list[StateOpen] = []
        self.opens_unless_upgrade_needed: list[StateOpen] = []
        self.cached_branch_objects: list[Branch] = []

    async def refresh(self, *, branch: Branch) -> None:
        self.calls.record(REFRESH_BRANCH)
        self.nbr_refreshes += 1
        if self.nbr_refreshes > len(self.refreshes):
            return
        read = self.refreshes[self.nbr_refreshes - 1]
        if read.error is not None:
            raise read.error
        if read.branch is not None:
            for field_name, value in read.branch:
                setattr(branch, field_name, value)

    async def start(self, *, branch: Branch, at: Timestamp) -> None:
        self.calls.record(START_STATE)
        self.starts.append(StateStart(branch=branch, at=at))
        branch.rebase_started_at = at.to_string()

    async def restore(self, *, branch: Branch, user_id: str) -> None:
        self.calls.record(RESTORE_STATE)
        self.restores.append(StateRestore(branch=branch, user_id=user_id))
        if self.restore_error is not None:
            raise self.restore_error

    async def restore_with_branched_from(self, *, branch: Branch, branched_from: Timestamp, user_id: str) -> None:
        self.calls.record(RESTORE_STATE)
        self.restores_with_branched_from.append(
            StateRestoreWithBranchedFrom(branch=branch, branched_from=branched_from, user_id=user_id)
        )
        if self.restore_error is not None:
            raise self.restore_error

    async def open(self, *, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> None:
        self.calls.record(OPEN_STATE)
        self.opens.append(StateOpen(branch=branch, schema_hash=schema_hash, user_id=user_id))

    async def open_unless_upgrade_needed(self, *, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> None:
        self.calls.record(OPEN_STATE_UNLESS_UPGRADE_NEEDED)
        self.opens_unless_upgrade_needed.append(StateOpen(branch=branch, schema_hash=schema_hash, user_id=user_id))

    def cache_branch_object(self, *, branch: Branch) -> None:
        self.calls.record(REFRESH_CACHED_BRANCH)
        self.cached_branch_objects.append(branch)

    async def list_started(self) -> list[BranchGetRebaseStartedQueryResult]:
        return list(self.started_rebases)


@dataclass(frozen=True)
class StoppedRebaseEnd:
    branch: Branch
    user_id: str


@dataclass(frozen=True)
class FailedRebaseEnd:
    branch: Branch
    failure: RebaseFailure
    user_id: str


class RecordingStoppedRebaseEnder:
    """An ender that keeps each call and takes no lock; it writes nothing.

    The end of a stopped rebase gives the branch the `branched_from` that the ender was built with and removes its
    start time. The end of a failed rebase changes nothing: it raises `error` when the ender has one, and returns
    `outcome_of_failed_rebase` otherwise.
    """

    def __init__(
        self,
        *,
        calls: CallLog,
        branched_from_after: str,
        outcome_of_failed_rebase: StoppedRebaseOutcome = StoppedRebaseOutcome.ROLLED_BACK,
        error: Exception | None = None,
    ) -> None:
        self.calls = calls
        self.branched_from_after = branched_from_after
        self.outcome_of_failed_rebase = outcome_of_failed_rebase
        self.error = error
        self.ends: list[StoppedRebaseEnd] = []
        self.ends_of_failed_rebases: list[FailedRebaseEnd] = []

    async def end(self, *, branch: Branch, user_id: str) -> StoppedRebaseOutcome:
        self.calls.record(END_STOPPED_REBASE)
        self.ends.append(StoppedRebaseEnd(branch=branch, user_id=user_id))
        branch.branched_from = self.branched_from_after
        branch.rebase_started_at = None
        return StoppedRebaseOutcome.FINISHED

    async def end_under_graph_lock(
        self, *, branch: Branch, failure: RebaseFailure, user_id: str
    ) -> StoppedRebaseOutcome:
        self.calls.record(END_REBASE_UNDER_GRAPH_LOCK)
        self.ends_of_failed_rebases.append(FailedRebaseEnd(branch=branch, failure=failure, user_id=user_id))
        if self.error is not None:
            raise self.error
        return self.outcome_of_failed_rebase


class RecordingBranchRefreshAnnouncer:
    """An announcer that counts its announcements; it sends nothing.

    Each announcement after the first `nbr_announcements_before_error` raises `error`, when it has one.
    """

    def __init__(
        self, *, calls: CallLog, error: Exception | None = None, nbr_announcements_before_error: int = 0
    ) -> None:
        self.calls = calls
        self.error = error
        self.nbr_announcements_before_error = nbr_announcements_before_error
        self.nbr_announcements = 0

    async def announce(self) -> None:
        self.calls.record(ANNOUNCE_REFRESH)
        self.nbr_announcements += 1
        if self.error is not None and self.nbr_announcements > self.nbr_announcements_before_error:
            raise self.error


class FixedBranchChangesReader:
    """Returns the changes it was built with for every diff, and keeps each diff; it reads nothing."""

    def __init__(self, *, calls: CallLog, changes: EnrichedDiffRoot | None) -> None:
        self.calls = calls
        self.changes = changes
        self.diffs: list[EnrichedDiffRootMetadata] = []

    async def read(self, *, diff: EnrichedDiffRootMetadata) -> EnrichedDiffRoot | None:
        self.calls.record(READ_BRANCH_CHANGES)
        self.diffs.append(diff)
        return self.changes


class FixedConflictLevelReader:
    """Yields the conflicts it was built with for the diff of one branch, and none for another diff; it reads nothing."""

    def __init__(
        self, *, branch_name: str, conflicts: Sequence[tuple[str, ConflictLevel, EnrichedDiffConflict]]
    ) -> None:
        self.branch_name = branch_name
        self.conflicts = conflicts

    async def get_all_conflicts_with_level_for_diff(
        self, *, diff_branch_name: str, tracking_id: TrackingId
    ) -> AsyncGenerator[tuple[str, ConflictLevel, EnrichedDiffConflict]]:
        if diff_branch_name != self.branch_name or tracking_id != BranchTrackingId(name=self.branch_name):
            return
        for conflict in self.conflicts:
            yield conflict


@dataclass(frozen=True)
class GateCheck:
    merge_at: Timestamp
    user_id: str


class FixedSchemaGate:
    """A gate that keeps each check, then raises `error` when it has one or returns its result; it reads and stores nothing."""

    def __init__(self, *, calls: CallLog, result: MergeSchemaGateResult, error: Exception | None = None) -> None:
        self.calls = calls
        self.result = result
        self.error = error
        self.checks: list[GateCheck] = []

    async def check(self, *, merge_at: Timestamp, user_id: str) -> MergeSchemaGateResult:
        self.calls.record(CHECK_GATE)
        self.checks.append(GateCheck(merge_at=merge_at, user_id=user_id))
        if self.error is not None:
            raise self.error
        return self.result


@dataclass(frozen=True)
class StepsApplied:
    branched_from: Timestamp
    """The `branched_from` that the step applier was built with."""

    gate_result: MergeSchemaGateResult
    merge_at: Timestamp
    context: InfrahubContext
    user_id: str


class RecordingStepApplierBuilder:
    """Builds step appliers that keep each call in `applied`; they run no step.

    An applier gives the branch `schema_after` in the schema manager when it has one, then raises `error` when it has
    one.
    """

    def __init__(
        self,
        *,
        calls: CallLog,
        schema_manager: SchemaManager,
        branch_name: str,
        schema_after: SchemaBranch | None,
        error: BaseException | None = None,
    ) -> None:
        self.calls = calls
        self.schema_manager = schema_manager
        self.branch_name = branch_name
        self.schema_after = schema_after
        self.error = error
        self.applied: list[StepsApplied] = []

    def __call__(self, *, branched_from: Timestamp) -> RecordingStepApplier:
        return RecordingStepApplier(builder=self, branched_from=branched_from)


class RecordingStepApplier:
    def __init__(self, *, builder: RecordingStepApplierBuilder, branched_from: Timestamp) -> None:
        self.builder = builder
        self.branched_from = branched_from

    async def apply(
        self, *, gate_result: MergeSchemaGateResult, merge_at: Timestamp, context: InfrahubContext, user_id: str
    ) -> SchemaDiff | None:
        builder = self.builder
        builder.calls.record(APPLY_STEPS)
        builder.applied.append(
            StepsApplied(
                branched_from=self.branched_from,
                gate_result=gate_result,
                merge_at=merge_at,
                context=context,
                user_id=user_id,
            )
        )
        if builder.schema_after is not None:
            builder.schema_manager.set_schema_branch(name=builder.branch_name, schema=builder.schema_after)
        if builder.error is not None:
            raise builder.error
        return None


@dataclass(frozen=True)
class EdgePass:
    name: str
    branch: Branch
    at: Timestamp | None
    """The rebase time that the pass received, or none for a pass that takes no time."""


class RecordingBranchGraphRebaser:
    """A graph rebaser that keeps each pass and changes no edge.

    A move raises `move_error` and a deletion of the closed edges raises `delete_error`, when it has them.
    """

    def __init__(
        self,
        *,
        calls: CallLog,
        move_error: Exception | None = None,
        delete_error: Exception | None = None,
    ) -> None:
        self.calls = calls
        self.move_error = move_error
        self.delete_error = delete_error
        self.passes: list[EdgePass] = []

    async def move(self, *, branch: Branch, at: Timestamp) -> int:
        self.calls.record(MOVE_EDGES)
        self.passes.append(EdgePass(name=MOVE_EDGES, branch=branch, at=at))
        if self.move_error is not None:
            raise self.move_error
        return 0

    async def restore(self, *, branch: Branch) -> int:
        self.calls.record(RESTORE_START_TIMES)
        self.passes.append(EdgePass(name=RESTORE_START_TIMES, branch=branch, at=None))
        return 0

    async def delete_closed_edges(self, *, branch: Branch, at: Timestamp) -> int:
        self.calls.record(DELETE_CLOSED_EDGES)
        self.passes.append(EdgePass(name=DELETE_CLOSED_EDGES, branch=branch, at=at))
        if self.delete_error is not None:
            raise self.delete_error
        return 0

    async def remove_start_times(self, *, branch: Branch) -> int:
        self.calls.record(REMOVE_START_TIMES)
        self.passes.append(EdgePass(name=REMOVE_START_TIMES, branch=branch, at=None))
        return 0


@dataclass(frozen=True)
class BeforeMoveRead:
    branch: Branch
    previous_branched_from: Timestamp
    rebase_at: Timestamp


@dataclass(frozen=True)
class BranchedFromMove:
    branch: Branch
    reading: BeforeMoveReading
    rebase_at: Timestamp
    user_id: str


class RecordingBranchedFromMover:
    """A mover that returns the reading it was built with and keeps each call; it reads and writes nothing.

    The read raises `read_error` and the move raises `move_error`, when it has them.
    """

    def __init__(
        self,
        *,
        calls: CallLog,
        reading: BeforeMoveReading,
        read_error: Exception | None = None,
        move_error: Exception | None = None,
    ) -> None:
        self.calls = calls
        self.reading = reading
        self.read_error = read_error
        self.move_error = move_error
        self.reads: list[BeforeMoveRead] = []
        self.moves: list[BranchedFromMove] = []

    async def read_before_move(
        self,
        *,
        branch: Branch,
        previous_branched_from: Timestamp,
        rebase_at: Timestamp,
    ) -> BeforeMoveReading:
        self.calls.record(READ_BEFORE_MOVE)
        self.reads.append(
            BeforeMoveRead(
                branch=branch,
                previous_branched_from=previous_branched_from,
                rebase_at=rebase_at,
            )
        )
        if self.read_error is not None:
            raise self.read_error
        return self.reading

    async def move(
        self,
        *,
        branch: Branch,
        reading: BeforeMoveReading,
        rebase_at: Timestamp,
        user_id: str,
    ) -> None:
        self.calls.record(MOVE_BRANCHED_FROM)
        self.moves.append(
            BranchedFromMove(
                branch=branch,
                reading=reading,
                rebase_at=rebase_at,
                user_id=user_id,
            )
        )
        if self.move_error is not None:
            raise self.move_error
        branch.branched_from = rebase_at.to_string()


@dataclass(frozen=True)
class RollbackCall:
    step_timestamps: tuple[Timestamp, ...]
    pre_merge_state: PreMergeState
    application: FailedMergeApplication | None
    user_id: str


class RecordingRollbackHandler:
    """A rollback handler that keeps each rollback and returns whether it completed, as it was built; it reverts nothing."""

    def __init__(self, *, calls: CallLog, is_rolled_back: bool) -> None:
        self.calls = calls
        self.is_rolled_back = is_rolled_back
        self.rollbacks: list[RollbackCall] = []

    async def rollback(
        self,
        *,
        step_timestamps: Sequence[Timestamp],
        pre_merge_state: PreMergeState,
        application: FailedMergeApplication | None,
        user_id: str,
    ) -> bool:
        self.calls.record(ROLL_BACK)
        self.rollbacks.append(
            RollbackCall(
                step_timestamps=tuple(step_timestamps),
                pre_merge_state=pre_merge_state,
                application=application,
                user_id=user_id,
            )
        )
        return self.is_rolled_back


@dataclass(frozen=True)
class RollbackHandlerBuild:
    branch: Branch
    branched_from: Timestamp


class FixedRollbackHandlerBuilder:
    """Returns the rollback handler it was built with, and keeps the branch and the `branched_from` of each request."""

    def __init__(self, *, handler: RecordingRollbackHandler) -> None:
        self.handler = handler
        self.builds: list[RollbackHandlerBuild] = []

    def __call__(self, *, branch: Branch, branched_from: Timestamp) -> RecordingRollbackHandler:
        self.builds.append(RollbackHandlerBuild(branch=branch, branched_from=branched_from))
        return self.handler


def read_sequence(*, timeline: LockTimeline) -> list[str]:
    """Return each lock taken or released and each call recorded on the timeline, in their order."""
    sequence: list[str] = []
    for event in timeline.events:
        if event.action is LockAction.CHECKPOINT:
            sequence.append(event.name)
        elif event.action in {LockAction.ACQUIRE, LockAction.RELEASE}:
            sequence.append(f"{event.action.value}:{event.name}")
    return sequence


@dataclass(frozen=True)
class SchemaSave:
    schema: SchemaBranch
    changes: dict[str, set[str]]
    branch: Branch
    at: Timestamp
    user_id: str


def describe_changes(diff: SchemaDiff) -> dict[str, set[str]]:
    """Return what a difference names, by kind: `+` marks an addition, `-` a removal, and a path a changed property."""
    changes = {kind: {"+"} for kind in diff.added} | {kind: {"-"} for kind in diff.removed}
    for kind, kind_diff in diff.changed.items():
        changes[kind] = {name for name in kind_diff.changed if name not in {"attributes", "relationships"}}
        for section in ("attributes", "relationships"):
            section_diff = kind_diff.changed.get(section)
            if section_diff is None:
                continue
            changes[kind] |= {f"+{section}.{name}" for name in section_diff.added}
            changes[kind] |= {f"-{section}.{name}" for name in section_diff.removed}
            changes[kind] |= {
                f"{section}.{name}.{property_name}"
                for name, element_diff in section_diff.changed.items()
                if element_diff is not None
                for property_name in element_diff.changed
            }
    return changes


class RecordingStoredSchemaStore(StoredSchemaStore):
    """Holds the stored schema of a branch in memory, and keeps each save."""

    def __init__(self, schema: SchemaBranch) -> None:
        self.schema = schema
        self.saves: list[SchemaSave] = []

    @override
    async def read(self, *, branch: Branch) -> SchemaBranch:
        return self.schema

    @override
    async def save(
        self, *, schema: SchemaBranch, diff: SchemaDiff, branch: Branch, at: Timestamp, user_id: str
    ) -> None:
        self.saves.append(
            SchemaSave(schema=schema, changes=describe_changes(diff), branch=branch, at=at, user_id=user_id)
        )
        self.schema = schema.duplicate()
        for kind in diff.removed:
            self.schema.delete(name=kind)


def change_kind(schema: SchemaBranch, kind: str, change: Callable[[NodeSchema | GenericSchema], None]) -> None:
    node = schema.get_node_or_generic_schema(name=kind)
    change(node)
    schema.set(name=kind, schema=node)
