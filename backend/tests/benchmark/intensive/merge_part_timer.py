"""Time the parts of a merge or of a rebase and the flow calls that it makes, by observing calls through `sys.monitoring`."""

from __future__ import annotations

import inspect
import json
import sys
from dataclasses import dataclass
from operator import itemgetter
from time import perf_counter
from typing import TYPE_CHECKING, Any, Self

from prefect.context import TaskRunContext
from prefect.flow_engine import run_flow_async

from infrahub.core.branch import tasks as branch_tasks
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.diff.update_requester import BranchDiffUpdateRequester
from infrahub.core.merge.before_merge_check import UnstoredBeforeMergeCheck
from infrahub.core.merge.constraints import MergeConstraintValidator
from infrahub.core.merge.orchestrator import BranchMergeOrchestrator
from infrahub.core.merge.schema_gate import MergeSchemaGate
from infrahub.core.merge.schema_plan_builder import MergeSchemaPlanBuilder
from infrahub.core.merge.schema_vertex_metadata import SchemaVertexMetadataRepository
from infrahub.core.merge.steps_completion import LockedStepsCompletion
from infrahub.core.merge.steps_final_check import MergeFinalCheck
from infrahub.core.migrations.schema.tasks import schema_apply_migrations, schema_path_migrate
from infrahub.core.rebase.branch_changes_reader import StoredDiffBranchChangesReader
from infrahub.core.rebase.branched_from_mover import BranchedFromMover
from infrahub.core.rebase.final_check import RebaseFinalCheck
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.rebase.replaced_kind_deleter import ReplacedKindDeleter
from infrahub.core.rebase.schema_difference_saver import DatabaseStoredSchemaStore
from infrahub.core.schema_change.before_merge.migration_counter import BeforeMergeMigrationCounter
from infrahub.core.schema_change.before_merge.repository import BeforeMergeResultRepository
from infrahub.core.schema_change.candidate import SchemaCandidateBuilder
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STEP_VALIDATION_CONCURRENCY
from infrahub.core.schema_change.merge_application_repository import MergeApplicationRepository
from infrahub.core.schema_change.replay.step_runner import SchemaReplayStepRunner
from infrahub.core.validators.tasks import schema_path_validate, schema_validate_migrations

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from types import CodeType, FrameType

MONITORING_TOOL_IDS = range(6)
"""The tool IDs that `sys.monitoring` offers."""

MONITORING_TOOL_NAME = "merge-part-timer"
TIMED_EVENTS = sys.monitoring.events.PY_START | sys.monitoring.events.PY_RETURN

UPDATE_DIFF = "update of the diff"
SCHEMA_CHECKS = "schema checks before the first graph write"
PLAN = "plan of the steps"
BEFORE_MERGE_VALIDATIONS = "validations of each step"
READ_DATA_CONSTRAINTS = "reading constraints of the data diff"
DATA_CONSTRAINTS = "validating constraints of the data diff"
MIGRATION_COUNTS = "counting planned migrations"
STORE_RESULT = "storing the pre-merge result"
GRAPH_MERGE = "graph merge"
METADATA_COPY = "metadata copy (SchemaVertexMetadataCopyQuery)"
STEP = "step"
FINAL_CHECK = "final check"
FINAL_CHECK_OF_DATA = "final data validation"
COMPLETION = "completion"
FOLLOW_UPS = "follow-ups after the merge"
DELETE_EARLIER_APPLICATION = "deletion of the application of the earlier rebase"
READ_BRANCH_CHANGES = "read of the changes of the branch"
MOVE_EDGES = "move of the edges of the branch"
MOVE_BRANCHED_FROM = "move of `branched_from`"
DELETE_REPLACED_KINDS = "deletion of the kinds that the default branch replaces"
DELETE_CLOSED_EDGES = "deletion of the closed edges of the branch"
REMOVE_START_TIMES = "removal of the stored start times"
READ_DEFAULT_BRANCH_CHANGES = "diff of the changes of the default branch"
GRAPH_MIGRATIONS = "graph migrations and refresh of the diffs"
EVENTS = "events and recomputes"
CANDIDATE_BUILD = "candidate build"
STORED_SCHEMA_READ = "stored schema read"
STORED_SCHEMA_SAVE = "stored schema save"
FLOW_CALL = "flow call"
MIGRATION = "migration"
VALIDATION = "validation"

OTHER = "other (not split)"
TIMED_FLOWS = {schema_apply_migrations.name: MIGRATION, schema_validate_migrations.name: VALIDATION}
"""The flows whose calls are reported, with the part that is their work."""

SECONDS_WIDTH = 9


@dataclass(frozen=True)
class TimedCall:
    started: float
    ended: float
    detail: object = None
    """What the capture of the timed function read from the frame at its return."""

    @property
    def duration(self) -> float:
        return self.ended - self.started


@dataclass(frozen=True)
class TimedFunction:
    function: Callable[..., Any]
    capture: Callable[[FrameType], object] | None = None
    """Reads what the report needs from the frame of a call when it returns."""

    @property
    def code(self) -> CodeType:
        return inspect.unwrap(self.function).__code__


class CallTimer:
    """Records the wall time of each call of the given functions, from the start of its frame to its return.

    The calls are observed through `sys.monitoring`, so no function is replaced; a call that raises is not recorded.
    """

    def __init__(self, functions: Mapping[str, TimedFunction]) -> None:
        self.functions = dict(functions)
        self.calls: dict[str, list[TimedCall]] = {name: [] for name in functions}
        self._names = {function.code: name for name, function in self.functions.items()}
        self._started: dict[int, tuple[FrameType, float]] = {}
        self._tool_id: int | None = None

    def __enter__(self) -> Self:
        """Start to record the calls.

        Raises:
            RuntimeError: When `sys.monitoring` has no free tool ID.

        """
        free_tool_ids = [tool_id for tool_id in MONITORING_TOOL_IDS if sys.monitoring.get_tool(tool_id) is None]
        if not free_tool_ids:
            raise RuntimeError("Every tool ID of sys.monitoring is in use")
        tool_id = free_tool_ids[-1]
        sys.monitoring.use_tool_id(tool_id, MONITORING_TOOL_NAME)
        sys.monitoring.register_callback(tool_id, sys.monitoring.events.PY_START, self._on_start)
        sys.monitoring.register_callback(tool_id, sys.monitoring.events.PY_RETURN, self._on_return)
        for code in self._names:
            sys.monitoring.set_local_events(tool_id, code, TIMED_EVENTS)
        self._tool_id = tool_id
        return self

    def __exit__(self, *_: object) -> None:
        if self._tool_id is None:
            return
        for code in self._names:
            sys.monitoring.set_local_events(self._tool_id, code, 0)
        sys.monitoring.register_callback(self._tool_id, sys.monitoring.events.PY_START, None)
        sys.monitoring.register_callback(self._tool_id, sys.monitoring.events.PY_RETURN, None)
        sys.monitoring.free_tool_id(self._tool_id)
        self._tool_id = None
        self._started.clear()

    def _on_start(self, code: CodeType, instruction_offset: int) -> None:
        frame = _monitored_frame()
        # The frame is kept until its return, so that no other frame takes its ID meanwhile.
        self._started[id(frame)] = (frame, perf_counter())

    def _on_return(self, code: CodeType, instruction_offset: int, retval: object) -> None:
        ended = perf_counter()
        frame = _monitored_frame()
        started = self._started.pop(id(frame), None)
        if started is None:
            return
        name = self._names[code]
        capture = self.functions[name].capture
        self.calls[name].append(
            TimedCall(started=started[1], ended=ended, detail=capture(frame) if capture is not None else None)
        )


def _monitored_frame() -> FrameType:
    """Return the frame whose event `sys.monitoring` reports, from inside the callback that receives it.

    Raises:
        RuntimeError: When the stack holds no frame above the callback.

    """
    callback_frame = inspect.currentframe()
    caller = callback_frame.f_back if callback_frame is not None else None
    monitored = caller.f_back if caller is not None else None
    if monitored is None:
        raise RuntimeError("The monitored frame is not on the stack")
    return monitored


@dataclass(frozen=True)
class FlowCallDetail:
    flow_name: str
    flow_run_id: str
    serialized_parameters: Callable[[], dict[str, Any]]
    """Gives the parameters as Prefect serializes them for the flow run; called after the operation, because it is slow."""


def _flow_call_detail(frame: FrameType) -> FlowCallDetail:
    flow = frame.f_locals["flow"]
    parameters = frame.f_locals["parameters"]
    return FlowCallDetail(
        flow_name=flow.name,
        flow_run_id=str(frame.f_locals["engine"].flow_run.id),
        serialized_parameters=lambda: flow.serialize_parameters(parameters),
    )


def _task_flow_run_id(frame: FrameType) -> str | None:
    context = TaskRunContext.get()
    return str(context.task_run.flow_run_id) if context is not None else None


def _step_label(frame: FrameType) -> str:
    step = frame.f_locals["step"]
    return f"{step.direction.value} {step.schema_change.summary}"


@dataclass(frozen=True)
class TimedOperation:
    """What a report times of a kind of operation."""

    name: str
    functions: Mapping[str, TimedFunction]
    """The functions that the report times, by the name of the part that each one does."""

    sequential_parts: tuple[str, ...]
    """The parts that run one after the other, in their order, among which the slowest one is named."""

    schema_check_parts: tuple[str, ...]
    """The parts of the schema checks, which can overlap."""

    repeated_parts: tuple[str, ...]
    """The parts that run several times inside the sequential parts, each reported with the number of its calls."""


SHARED_FUNCTIONS: dict[str, TimedFunction] = {
    SCHEMA_CHECKS: TimedFunction(MergeSchemaGate.check),
    PLAN: TimedFunction(MergeSchemaPlanBuilder.build),
    BEFORE_MERGE_VALIDATIONS: TimedFunction(UnstoredBeforeMergeCheck.outcomes),
    READ_DATA_CONSTRAINTS: TimedFunction(MergeConstraintValidator.read_constraints),
    DATA_CONSTRAINTS: TimedFunction(MergeConstraintValidator.validate),
    STEP: TimedFunction(SchemaReplayStepRunner.run, capture=_step_label),
    COMPLETION: TimedFunction(LockedStepsCompletion.complete),
    CANDIDATE_BUILD: TimedFunction(SchemaCandidateBuilder.from_operations),
    FLOW_CALL: TimedFunction(run_flow_async, capture=_flow_call_detail),
    MIGRATION: TimedFunction(schema_path_migrate.fn, capture=_task_flow_run_id),
    VALIDATION: TimedFunction(schema_path_validate.fn, capture=_task_flow_run_id),
}
"""The functions that a merge and a rebase both run."""

# A part with no public entry point is timed through its private function.
MERGE = TimedOperation(
    name="merge",
    functions={
        **SHARED_FUNCTIONS,
        UPDATE_DIFF: TimedFunction(DiffCoordinator.update_branch_diff),
        MIGRATION_COUNTS: TimedFunction(BeforeMergeMigrationCounter.count),
        STORE_RESULT: TimedFunction(BeforeMergeResultRepository.store_done),
        GRAPH_MERGE: TimedFunction(DiffMerger.merge_graph),
        METADATA_COPY: TimedFunction(SchemaVertexMetadataRepository.copy_previous_metadata),
        FINAL_CHECK: TimedFunction(MergeFinalCheck.check),
        FOLLOW_UPS: TimedFunction(BranchMergeOrchestrator._run_post_merge),  # noqa: SLF001
    },
    sequential_parts=(
        UPDATE_DIFF,
        SCHEMA_CHECKS,
        GRAPH_MERGE,
        METADATA_COPY,
        STEP,
        FINAL_CHECK,
        COMPLETION,
        FOLLOW_UPS,
    ),
    schema_check_parts=(
        PLAN,
        READ_DATA_CONSTRAINTS,
        BEFORE_MERGE_VALIDATIONS,
        DATA_CONSTRAINTS,
        MIGRATION_COUNTS,
        STORE_RESULT,
    ),
    repeated_parts=(CANDIDATE_BUILD,),
)

REBASE = TimedOperation(
    name="rebase",
    functions={
        **SHARED_FUNCTIONS,
        DELETE_EARLIER_APPLICATION: TimedFunction(MergeApplicationRepository.delete_merge_applications),
        UPDATE_DIFF: TimedFunction(BranchDiffUpdateRequester.request),
        READ_BRANCH_CHANGES: TimedFunction(StoredDiffBranchChangesReader.read),
        MOVE_EDGES: TimedFunction(BranchGraphRebaser.move),
        MOVE_BRANCHED_FROM: TimedFunction(BranchedFromMover.move),
        DELETE_REPLACED_KINDS: TimedFunction(ReplacedKindDeleter.delete),
        FINAL_CHECK: TimedFunction(RebaseFinalCheck.check),
        FINAL_CHECK_OF_DATA: TimedFunction(MergeFinalCheck.check),
        DELETE_CLOSED_EDGES: TimedFunction(BranchGraphRebaser.delete_closed_edges),
        REMOVE_START_TIMES: TimedFunction(BranchGraphRebaser.remove_start_times),
        READ_DEFAULT_BRANCH_CHANGES: TimedFunction(DiffCoordinator.calculate_arbitrary_timeframe_diff),
        GRAPH_MIGRATIONS: TimedFunction(branch_tasks._migrate_rebased_branch),  # noqa: SLF001
        STORED_SCHEMA_READ: TimedFunction(DatabaseStoredSchemaStore.read),
        STORED_SCHEMA_SAVE: TimedFunction(DatabaseStoredSchemaStore.save),
        EVENTS: TimedFunction(branch_tasks._send_rebase_events),  # noqa: SLF001
    },
    sequential_parts=(
        DELETE_EARLIER_APPLICATION,
        UPDATE_DIFF,
        READ_BRANCH_CHANGES,
        SCHEMA_CHECKS,
        MOVE_EDGES,
        MOVE_BRANCHED_FROM,
        DELETE_REPLACED_KINDS,
        STEP,
        FINAL_CHECK,
        COMPLETION,
        DELETE_CLOSED_EDGES,
        REMOVE_START_TIMES,
        READ_DEFAULT_BRANCH_CHANGES,
        GRAPH_MIGRATIONS,
        EVENTS,
    ),
    schema_check_parts=(PLAN, READ_DATA_CONSTRAINTS, BEFORE_MERGE_VALIDATIONS, DATA_CONSTRAINTS),
    repeated_parts=(CANDIDATE_BUILD, STORED_SCHEMA_READ, STORED_SCHEMA_SAVE, FINAL_CHECK_OF_DATA),
)


def _union_length(intervals: list[tuple[float, float]]) -> float:
    """Return the time that at least one of the intervals covers."""
    covered = 0.0
    current_start: float | None = None
    current_end = 0.0
    for start, end in sorted(intervals):
        if current_start is None or start > current_end:
            if current_start is not None:
                covered += current_end - current_start
            current_start, current_end = start, end
        else:
            current_end = max(current_end, end)
    if current_start is not None:
        covered += current_end - current_start
    return covered


@dataclass(frozen=True)
class FlowCallsSummary:
    flow_name: str
    calls: int
    seconds_in_calls: float
    seconds_in_work: float
    """The time in the migrations or the validations that the calls ran; concurrent ones count once in each call."""

    parameter_bytes: tuple[int, ...]
    """The size of the parameters of each call, as Prefect serializes them to JSON for the flow run."""

    @property
    def seconds_outside_work(self) -> float:
        return self.seconds_in_calls - self.seconds_in_work

    def render(self) -> str:
        return (
            f"  flow {self.flow_name}: {self.calls} calls, {self.seconds_in_calls:.3f} s in the calls, "
            f"{self.seconds_in_work:.3f} s in their {TIMED_FLOWS[self.flow_name]}s, "
            f"{self.seconds_outside_work:.3f} s outside them; parameters "
            f"{sum(self.parameter_bytes)} bytes in all, {max(self.parameter_bytes, default=0)} bytes at most"
        )


def summarize_flow_calls(timer: CallTimer) -> list[FlowCallsSummary]:
    """Return, for each timed flow, the time of its calls in the operation and the time outside its migrations or validations."""
    summaries = []
    for flow_name, work_part in TIMED_FLOWS.items():
        calls = [
            (call, call.detail)
            for call in timer.calls[FLOW_CALL]
            if isinstance(call.detail, FlowCallDetail) and call.detail.flow_name == flow_name
        ]
        work_by_flow_run: dict[str, list[tuple[float, float]]] = {}
        for work in timer.calls[work_part]:
            if isinstance(work.detail, str):
                work_by_flow_run.setdefault(work.detail, []).append((work.started, work.ended))
        summaries.append(
            FlowCallsSummary(
                flow_name=flow_name,
                calls=len(calls),
                seconds_in_calls=sum(call.duration for call, _ in calls),
                seconds_in_work=sum(_union_length(work_by_flow_run.get(detail.flow_run_id, [])) for _, detail in calls),
                parameter_bytes=tuple(len(json.dumps(detail.serialized_parameters()).encode()) for _, detail in calls),
            )
        )
    return summaries


@dataclass(frozen=True)
class OperationReport:
    """The duration of one merge or rebase, and of each of its parts that the timer recorded."""

    operation: TimedOperation
    title: str
    seconds: float
    timer: CallTimer
    """The timer of the functions of the operation."""

    def sequential_parts(self) -> list[tuple[str, float]]:
        """Return each part that runs one after the other, in order, with one entry for each step."""
        parts: list[tuple[str, float]] = []
        for name in self.operation.sequential_parts:
            calls = self.timer.calls[name]
            if name == STEP:
                parts.extend(
                    (f"step {position}: {call.detail}", call.duration) for position, call in enumerate(calls, start=1)
                )
            elif calls:
                parts.append((name, sum(call.duration for call in calls)))
        return parts

    def render(self) -> str:
        lines = [
            f"{self.title} (SCHEMA_CHANGE_STEP_VALIDATION_CONCURRENCY={SCHEMA_CHANGE_STEP_VALIDATION_CONCURRENCY})",
            report_line(name=f"whole {self.operation.name}", seconds=self.seconds),
        ]
        timer = self.timer
        parts = self.sequential_parts()
        for name, seconds in parts:
            lines.append(report_line(name=name, seconds=seconds, indent=2))
            if name == SCHEMA_CHECKS:
                lines.extend(
                    report_line(name=part, seconds=sum(call.duration for call in timer.calls[part]), indent=4)
                    for part in self.operation.schema_check_parts
                )
        lines.append(report_line(name=OTHER, seconds=self.seconds - sum(seconds for _, seconds in parts), indent=2))
        if parts:
            slowest_name, slowest_seconds = max(parts, key=itemgetter(1))
            lines.append(f"  slowest part: {slowest_name} ({slowest_seconds:.3f} s)")
        lines.extend(
            report_line(
                name=f"{part}s ({len(timer.calls[part])} calls, inside the parts above)",
                seconds=sum(call.duration for call in timer.calls[part]),
                indent=2,
            )
            for part in self.operation.repeated_parts
        )
        lines.extend(summary.render() for summary in summarize_flow_calls(timer))
        return "\n".join(lines)


def report_line(*, name: str, seconds: float, indent: int = 2) -> str:
    """Return one line of a report: a name, then its duration in a column."""
    return f"{' ' * indent}{name:<70}{seconds:>{SECONDS_WIDTH}.3f} s"
