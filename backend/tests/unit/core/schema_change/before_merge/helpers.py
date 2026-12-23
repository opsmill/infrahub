from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Never

from infrahub.core.branch import Branch
from infrahub.core.merge.constraints import MergeConstraintValidationResult
from infrahub.core.migrations.schema.node_scope import BranchDiffNodesScope, CreatedNodesScope
from infrahub.core.schema_change.before_merge.models import (
    BeforeMergeFacts,
    BeforeMergeMigrationCounts,
    BeforeMergeNodeIds,
    BeforeMergeReading,
)
from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecordBuilder
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus, SchemaChangeImpactType
from infrahub.core.schema_change.impact.impact_builder import ImpactValidationError
from infrahub.core.schema_change.models import SchemaChangeImpact
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictSelections
from infrahub.core.timestamp import Timestamp
from infrahub.lock import InfrahubLockRegistry
from tests.adapters.lock import LockAction, LockTimeline

if TYPE_CHECKING:
    from prefect.client.schemas.filters import FlowFilter, FlowRunFilter
    from prefect.client.schemas.objects import FlowRun
    from prefect.client.schemas.sorting import FlowRunSort

    from infrahub.core.merge.constraints import ConflictedField
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaUpdateConstraintInfo
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.before_merge.models import (
        BeforeMergeResult,
        BeforeMergeStepValidation,
        BeforeMergeValidation,
    )
    from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecords
    from infrahub.core.schema_change.before_merge.state_reader import BeforeMergeCalculationState
    from infrahub.core.schema_change.replay.planner import SchemaReplayPlan
    from infrahub.core.schema_change.replay.renamed_field_detector import RenamedFieldRefusal
    from infrahub.core.schema_change.replay.renamed_kind_node_detector import RenamedKindNodeRefusal


def build_reading(plan: MergeSchemaPlan) -> BeforeMergeReading:
    """Give the plan a branch and the schema hashes at the time of the checks."""
    branch = Branch(name="feature", branched_from=plan.branched_from)
    main = Branch(name="main", is_default=True)
    at = Timestamp("2026-12-07T10:00:00Z")
    branch_scope = BranchDiffNodesScope(diff_branch=branch.name)
    default_scope = CreatedNodesScope(branches=[main.name], created_from=Timestamp(plan.branched_from), created_to=at)
    return BeforeMergeReading(
        branch=branch,
        default_branch=main,
        plan=plan,
        facts=BeforeMergeFacts(
            calculated_at=at,
            branched_from=Timestamp(plan.branched_from),
            branch_version=plan.branch_version,
            default_branch_version=plan.default_branch_version,
            schema_hash="branch-hash",
            default_branch_schema_hash="default-hash",
            staged_schema_change_id=None,
            resolutions_hash="resolutions-hash",
        ),
        refusals=(),
        merge_refusals=(),
        constraints=(),
        conflicted_fields=frozenset(),
        default_on_branch_scope=branch_scope,
        branch_on_default_scope=default_scope,
    )


class FixedFieldDetector:
    def __init__(self, refusals: list[RenamedFieldRefusal]) -> None:
        self.refusals = refusals

    async def detect(self, *, plan: SchemaReplayPlan, branch: Branch) -> list[RenamedFieldRefusal]:
        return self.refusals


class FixedKindDetector:
    def __init__(self, refusals: list[RenamedKindNodeRefusal]) -> None:
        self.refusals = refusals

    async def detect(
        self, *, plan: SchemaReplayPlan, ancestor_schema: SchemaBranch | None, branch: Branch
    ) -> list[RenamedKindNodeRefusal]:
        return self.refusals


class RecordingConstraints:
    def __init__(
        self,
        *,
        constraints: tuple[SchemaUpdateConstraintInfo, ...] = (),
        conflicted_fields: frozenset[ConflictedField] = frozenset(),
        result: MergeConstraintValidationResult | None = None,
        error: Exception | None = None,
    ) -> None:
        self.constraints = constraints
        self.conflicted_fields = conflicted_fields
        self.result = result or MergeConstraintValidationResult()
        self.error = error
        self.plans: list[SchemaReplayPlan] = []
        self.validations: list[
            tuple[tuple[SchemaUpdateConstraintInfo, ...], frozenset[ConflictedField], SchemaBranch]
        ] = []

    async def read_constraints(
        self, *, plan: SchemaReplayPlan
    ) -> tuple[tuple[SchemaUpdateConstraintInfo, ...], frozenset[ConflictedField]]:
        self.plans.append(plan)
        return self.constraints, self.conflicted_fields

    async def validate(
        self,
        *,
        constraints: tuple[SchemaUpdateConstraintInfo, ...],
        conflicted_fields: frozenset[ConflictedField],
        schema: SchemaBranch,
    ) -> MergeConstraintValidationResult:
        self.validations.append((constraints, conflicted_fields, schema))
        if self.error is not None:
            raise self.error
        return self.result


class RecordingMergeScopes:
    def __init__(self, *, branch_scope: BranchDiffNodesScope, default_scope: CreatedNodesScope) -> None:
        self.scopes = branch_scope, default_scope
        self.requests: list[tuple[Branch, Branch, Timestamp]] = []
        self.resolved: list[MigrationNodeScope] = []

    def merge_scopes(
        self, *, branch: Branch, default_branch: Branch, at: Timestamp
    ) -> tuple[BranchDiffNodesScope, CreatedNodesScope]:
        self.requests.append((branch, default_branch, at))
        return self.scopes

    async def resolve(self, *, scope: MigrationNodeScope) -> list[str]:
        self.resolved.append(scope)
        return ["branch-node"] if isinstance(scope, BranchDiffNodesScope) else ["default-node"]


class RecordingSelectionReader:
    def __init__(self, *, selections: SchemaConflictSelections | None = None) -> None:
        self.selections = selections if selections is not None else SchemaConflictSelections(selections=())
        self.requests: list[Branch] = []

    async def read(self, *, branch: Branch) -> SchemaConflictSelections:
        self.requests.append(branch)
        return self.selections


def waiting_calculation(*, at: Timestamp) -> SchemaChangeImpact:
    return SchemaChangeImpact(
        uuid="impact",
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        branch="feature",
        status=SchemaChangeImpactStatus.WAITING,
        calculated_at=at.to_string(),
        calculated_by="requester",
        resolutions_hash="",
        refusals=(),
    )


def running_calculation(*, at: Timestamp, stage: str) -> SchemaChangeImpact:
    return SchemaChangeImpact(
        uuid="impact",
        impact_type=SchemaChangeImpactType.BEFORE_MERGE,
        branch="feature",
        status=SchemaChangeImpactStatus.RUNNING,
        calculated_at=at.to_string(),
        calculated_by="requester",
        resolutions_hash="",
        refusals=(),
        stage=stage,
    )


class RecordingResultRepository:
    def __init__(self, *, records: list[SchemaChangeImpact | None]) -> None:
        self.records = iter(records)
        self.branches: list[str] = []

    async def get(self, *, branch: str) -> SchemaChangeImpact | None:
        self.branches.append(branch)
        return next(self.records)


class UnexpectedLockRegistry(InfrahubLockRegistry):
    def get(self, *args: object, **kwargs: object) -> Never:
        raise AssertionError("The record alone determines the state")


class FixedProposedChangeSource:
    """Return the same open proposed changes for every source branch, or raise, and record each lookup."""

    def __init__(self, *, ids: list[str], error: Exception | None = None) -> None:
        self.ids = ids
        self.error = error
        self.lookups: list[str] = []

    async def find_open_ids(self, *, source_branch: str) -> list[str]:
        self.lookups.append(source_branch)
        if self.error is not None:
            raise self.error
        return self.ids


class RequestRecorder:
    """Supply the state of a branch's tasks and record the writes made by a request."""

    def __init__(
        self,
        *,
        record: SchemaChangeImpact | None = None,
        state: BeforeMergeCalculationState | None = None,
        merge_task_id: str | None = None,
        concurrent_result: SchemaChangeImpact | None = None,
    ) -> None:
        self.record = record
        self.state = state
        self.merge_task_id = merge_task_id
        self.concurrent_result = concurrent_result
        self.set_task_error: Exception | None = None
        self.fail_error: Exception | None = None
        self.writes: list[tuple[str, ...]] = []
        self.merge_branches: list[str] = []

    async def find_running(self, *, branch_name: str) -> str | None:
        self.merge_branches.append(branch_name)
        return self.merge_task_id

    async def get(self, *, branch: str) -> SchemaChangeImpact | None:
        assert self.record is None or self.record.branch == branch
        return self.record

    async def read(self, *, record: SchemaChangeImpact) -> BeforeMergeCalculationState:
        assert record is self.record
        assert self.state is not None
        return self.state

    async def start(self, *, branch: str, at: Timestamp, user_id: str, expected_impact_id: str | None) -> str | None:
        assert expected_impact_id == (self.record.uuid if self.record else None)
        if self.concurrent_result is not None:
            self.record = self.concurrent_result
            return None
        self.writes.append(("start", branch, at.to_string(), user_id))
        return "new-impact"

    async def set_task(self, *, impact_id: str, task_id: str) -> bool:
        self.writes.append(("set_task", impact_id, task_id))
        if self.set_task_error is not None:
            raise self.set_task_error
        return True

    async def fail(self, *, impact_id: str, error: str) -> bool:
        self.writes.append(("fail", impact_id, error))
        if self.fail_error is not None:
            raise self.fail_error
        return True


class RecordingFlowRuns:
    def __init__(self, *, runs: list[FlowRun]) -> None:
        self.runs = runs
        self.filters: list[tuple[FlowFilter | None, FlowRunFilter | None]] = []

    async def read_flow_runs(
        self,
        flow_filter: FlowFilter | None = None,
        flow_run_filter: FlowRunFilter | None = None,
        limit: int | None = None,
        offset: int = 0,
        sort: FlowRunSort | None = None,
    ) -> list[FlowRun]:
        self.filters.append((flow_filter, flow_run_filter))
        return self.runs[:limit]


DIFF_TO_TIME = Timestamp("2026-03-02T09:11:00Z")


@dataclass(frozen=True)
class UpdatedDiff:
    to_time: Timestamp


class CalculationRecorder:
    """Track the worker's calls on the same timeline as its locks."""

    def __init__(self, *, record: SchemaChangeImpact, reading: BeforeMergeReading) -> None:
        self.record: SchemaChangeImpact | None = record
        self.reading = reading
        self.node_ids = BeforeMergeNodeIds(default_on_branch=("branch-node",), branch_on_default=("default-node",))
        self.constraint_result = MergeConstraintValidationResult()
        self.timeline = LockTimeline()
        self.replace_at: str | None = None
        self.raise_at: str | None = None
        self.get_error: Exception | None = None
        self.errors: list[tuple[str, str]] = []
        self.completed: list[tuple[str, BeforeMergeRecords]] = []
        self.read_at: list[Timestamp] = []
        self.diff_to_times = [DIFF_TO_TIME]
        """The end time of the diff that each update returns; the last one is also that of every later update."""

    @property
    def calls(self) -> list[str]:
        return [
            event.name if event.action is LockAction.CHECKPOINT else f"{event.action} {event.name}"
            for event in self.timeline.events
            if event.action is not LockAction.WAIT
        ]

    def record_call(self, call: str) -> None:
        self.timeline.checkpoint(call)
        if call == self.raise_at:
            if call in {"validate steps", "validate data"}:
                raise ImpactValidationError("Internal checker details")
            raise RuntimeError("Internal calculation details")

    async def get(self, *, branch: str) -> SchemaChangeImpact | None:
        self.record_call(f"get {branch}")
        if self.get_error is not None:
            raise self.get_error
        return self.record

    async def set_stage(self, *, impact_id: str, stage: str) -> bool:
        self.record_call(f"{impact_id}: {stage}")
        return stage != self.replace_at

    async def fail(self, *, impact_id: str, error: str) -> bool:
        self.errors.append((impact_id, error))
        self.record_call("fail")
        return True

    async def complete(self, *, impact_id: str, records: BeforeMergeRecords) -> bool:
        self.record_call("complete")
        self.completed.append((impact_id, records))
        return True

    async def refresh_registry(self, *, branch_name: str) -> SchemaBranch:
        self.record_call(f"refresh {branch_name}")
        schema = self.reading.plan.plan.final_schema
        assert schema is not None
        return schema

    async def update_branch_diff(self, *, base_branch: Branch, diff_branch: Branch) -> UpdatedDiff:
        self.record_call(f"update {diff_branch.name} on {base_branch.name}")
        to_time, *later_to_times = self.diff_to_times
        if later_to_times:
            self.diff_to_times = later_to_times
        return UpdatedDiff(to_time=to_time)

    async def read(self, *, branch: Branch, default_branch: Branch, at: Timestamp) -> BeforeMergeReading:
        self.record_call(f"read {branch.name} on {default_branch.name}")
        self.read_at.append(at)
        return self.reading

    async def validate_steps(
        self, *, reading: BeforeMergeReading, user_id: str
    ) -> tuple[BeforeMergeStepValidation, ...]:
        self.record_call("validate steps")
        assert reading is self.reading
        assert user_id == "requester"
        return ()

    async def validate_data(self, *, reading: BeforeMergeReading) -> MergeConstraintValidationResult:
        self.record_call("validate data")
        assert reading is self.reading
        return self.constraint_result

    async def count(
        self, *, reading: BeforeMergeReading, validation: BeforeMergeValidation, node_ids: BeforeMergeNodeIds
    ) -> BeforeMergeMigrationCounts:
        self.record_call("count")
        assert reading is self.reading
        assert node_ids is self.node_ids
        return BeforeMergeMigrationCounts(by_step=())

    def build(self, *, result: BeforeMergeResult, user_id: str) -> BeforeMergeRecords:
        self.record_call("build")
        return BeforeMergeRecordBuilder().build(result=result, user_id=user_id)


class RecordingNodeIdReader:
    def __init__(self, *, recorder: CalculationRecorder) -> None:
        self.recorder = recorder

    async def read(self, *, reading: BeforeMergeReading) -> BeforeMergeNodeIds:
        self.recorder.record_call("read node IDs")
        assert reading is self.recorder.reading
        return self.recorder.node_ids
