from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from enum import Enum, auto
from typing import TYPE_CHECKING, Any, Never, override

from infrahub import config
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.data_deleter import BranchDataDeleter
from infrahub.core.constants import GLOBAL_BRANCH_NAME, SYSTEM_USER_ID
from infrahub.core.diff.ipam_diff_parser import IpamDiffParser
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.merge.builder import build_branch_merge_orchestrator
from infrahub.core.merge.conflict_gate import RefuseEveryConflictGate
from infrahub.core.merge.gate_validation_recorder import MergeValidationRecorder
from infrahub.core.merge.graph_merger import GraphMerger
from infrahub.core.merge.orchestrator import BranchMergeOrchestrator
from infrahub.core.merge.rollback_handler import MergeRollbackHandler
from infrahub.core.merge.schema_gate import MergeSchemaGateResult
from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
from infrahub.core.merge.schema_step_applier import MergeSchemaStepApplier
from infrahub.core.merge.steps_completion import MergeCompletion
from infrahub.core.merge.steps_final_check import MergeFinalCheck
from infrahub.core.node import Node
from infrahub.core.path import SchemaPath
from infrahub.core.query.rollback import RollbackScope
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema_change.before_merge.protocols import BeforeMergeRecordSource
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_IMPACT_COUNT_CONCURRENCY,
    SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT,
    SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT,
)
from infrahub.core.schema_change.enums import (
    SchemaChangeImpactStatus,
    SchemaChangeStepDirection,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.factory import (
    build_before_merge_calculation_runner,
    build_before_merge_result_repository,
    build_merge_application_repository,
    build_schema_change_history_reader,
    build_schema_change_repository,
)
from infrahub.core.schema_change.impact.migration_counter import MigrationImpactCounter
from infrahub.core.schema_change.merge_application_repository import MergeApplicationRepository
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictResolutions
from infrahub.core.schema_change.replay.planner import SchemaReplayPlan
from infrahub.core.schema_change.replay.step_runner import SchemaReplayStepRunner
from infrahub.core.schema_change.replay.step_schema_saver import SchemaCandidateSaver
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import (
    MergeConflictsUnresolvedError,
    MergeConstraintsViolatedError,
    MergeFailedError,
    MergeFinalCheckFailedError,
    MergeRefusedError,
    MergeSchemaChangesRefusedError,
)
from infrahub.git.sync_status import RepositoryBranchSyncStatus, RepositoryBranchSyncStatusReader
from infrahub.tasks.registry import WorkerBranchRegistryReloader
from infrahub.workers.dependencies import build_cache, build_component, build_database, build_event_service
from tests.adapters.cache import MemoryCache
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.log import FakeLogger
from tests.adapters.workflow import HoldingWorkflowExecution
from tests.component.core.migrations.schema.metadata_helpers import EdgeFingerprint, branch_edge_fingerprint
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.component import build_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema_load import store_default_branch_schema, widget_file
from tests.helpers.workflow_override import override_workflow

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable, Sequence

    from fast_depends import Provider

    from infrahub.core.ipam.model import IpamNodeDetails
    from infrahub.core.merge.application_closer import FailedMergeApplication
    from infrahub.core.merge.rollback_handler import PreMergeState
    from infrahub.core.merge.schema_step_applier import StepsCompletion, StepsFinalCheck
    from infrahub.core.migrations.schema.node_scope import MigrationNodeScope
    from infrahub.core.models import SchemaDiff, SchemaUpdateMigrationInfo, SchemaUpdateValidationResult
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.before_merge.models import BeforeMergeResult
    from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecords
    from infrahub.core.schema_change.merge_application_repository import (
        ApplicationScope,
        MergeApplicationRecord,
        SchemaChangeCopy,
    )
    from infrahub.core.schema_change.models import (
        SchemaChangeImpact,
        SchemaChangeMigration,
        SchemaChangeValidationSummary,
    )
    from infrahub.core.schema_change.record_serializer import SchemaChangeRecordSerializer
    from infrahub.core.schema_change.replay.step_schema_saver import StepSchemaUpdateExecutor
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.database import InfrahubDatabase
    from infrahub.services.component import InfrahubComponent
    from tests.adapters.workflow import HeldWorkflow

FAILURE_TEXT = "This merge fails on purpose"
WIDGET_KIND = "TestingWidget"
WIDGET_NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
WIDGET_COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
WIDGET_SERIAL: dict[str, Any] = {"name": "serial", "kind": "Text", "optional": True, "branch": "agnostic"}


async def delete_branch(*, db: InfrahubDatabase, branch_name: str) -> None:
    """Delete the branch with its data and its schema change records, as the deletion of a branch does."""
    result = await BranchDataDeleter(
        db=db,
        batch_size=config.SETTINGS.database.query_size_limit,
        schema_change_records=build_schema_change_repository(db=db),
        log=FakeLogger(),
    ).delete(branch=await Branch.get_by_name(db=db, name=branch_name))
    assert result.branch_deleted


def gate_result_without_a_step(
    *, source_branch: Branch, destination_branch: Branch, application_id: str | None
) -> MergeSchemaGateResult:
    """Return what the checks before a merge return for a plan with no step, with the application that they stored."""
    return MergeSchemaGateResult(
        plan=MergeSchemaPlan(
            plan=SchemaReplayPlan(
                default_on_branch=(),
                branch_on_default=(),
                final_schema=registry.schema.get_schema_branch(name=destination_branch.name),
            ),
            resolutions=SchemaConflictResolutions(),
            schema_hash=registry.schema.get_schema_branch(name=source_branch.name).get_hash(),
            default_branch_schema_hash=registry.schema.get_schema_branch(name=destination_branch.name).get_hash(),
            resolutions_hash=SchemaConflictResolutions().hash(),
            ancestor_schema=None,
            branch_version=None,
            default_branch_version=None,
            branched_from=source_branch.get_branched_from(),
            has_later_schema_changes=False,
        ),
        application_id=application_id,
        step_ids=(),
    )


class NoRepositoryStatusReader(RepositoryBranchSyncStatusReader):
    """Reads no repository, so no import refuses a merge."""

    def __init__(self) -> None:
        pass

    @override
    async def list_statuses_on_branch(self, branch: Branch) -> list[RepositoryBranchSyncStatus]:
        return []


@dataclass(frozen=True)
class SchemaStepApplication:
    gate_result: MergeSchemaGateResult
    merge_at: Timestamp
    user_id: str


class FixedMergeSchemaStepApplier(MergeSchemaStepApplier):
    """Returns the schema difference it was built with, or raises `error`, and keeps each request; it runs no step."""

    def __init__(self, schema_diff: SchemaDiff | None = None, error: BaseException | None = None) -> None:
        self.schema_diff = schema_diff
        self.error = error
        self.applications: list[SchemaStepApplication] = []

    @override
    async def apply(
        self, *, gate_result: MergeSchemaGateResult, merge_at: Timestamp, context: InfrahubContext, user_id: str
    ) -> SchemaDiff | None:
        self.applications.append(SchemaStepApplication(gate_result=gate_result, merge_at=merge_at, user_id=user_id))
        if self.error is not None:
            raise self.error
        return self.schema_diff


@dataclass(frozen=True)
class CompletedMerge:
    """The timestamps at which a merge that completed wrote to the graph."""

    merge_at: Timestamp
    step_timestamps: tuple[Timestamp, ...]
    """The timestamp of each step of the merge, in the order of the steps."""


@dataclass(frozen=True)
class MergeComponents:
    """The doubles that a merge is built with, and the workflows that the merge submitted."""

    cache: MemoryCache
    """The cache that holds the write protection of the merge."""

    event_service: MemoryInfrahubEvent
    component: InfrahubComponent
    held: list[HeldWorkflow]
    """The workflows that the merge submitted, in order; none of them ran."""


@asynccontextmanager
async def components_of_a_merge(
    *, db: InfrahubDatabase, dependency_provider: Provider, database_of_the_merge: InfrahubDatabase | None = None
) -> AsyncGenerator[MergeComponents]:
    """Build a merge on a memory cache, event service and component, and hold the workflows that it submits.

    The merge reads its database from `database_of_the_merge` when it is given, and from `db` otherwise.
    """
    cache = MemoryCache()
    event_service = MemoryInfrahubEvent()
    component = await build_worker_component(db=db, cache=cache)
    workflow = HoldingWorkflowExecution()
    merge_db = database_of_the_merge or db
    with (
        override_dependency(build_database, lambda singleton=True: merge_db, dependency_provider=dependency_provider),  # noqa: ARG005
        override_dependency(build_cache, lambda: cache, dependency_provider=dependency_provider),
        override_dependency(build_event_service, lambda: event_service, dependency_provider=dependency_provider),
        override_dependency(build_component, lambda: component, dependency_provider=dependency_provider),
        override_workflow(workflow, dependency_provider=dependency_provider),
        workflow.hold() as held,
    ):
        yield MergeComponents(cache=cache, event_service=event_service, component=component, held=held)


async def merge_with_the_components_of_a_merge(
    *,
    db: InfrahubDatabase,
    branch: Branch,
    default_branch: Branch,
    dependency_provider: Provider,
    user_id: str,
    compare_before_merge: bool = False,
    validation_depends_on_earlier_change: bool = False,
) -> CompletedMerge:
    """Merge a branch into the default branch with the components that a merge is built with.

    The merge refuses every conflict. The workflows that it submits are held and none of them runs.

    Raises:
        ValueError: When the merge stored no application, as for a branch with no schema change.

    """
    await merge_branch(
        db=db,
        branch=branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id=user_id,
        compare_before_merge=compare_before_merge,
        validation_depends_on_earlier_change=validation_depends_on_earlier_change,
    )
    application = await latest_merge_application(db=db, branch_name=branch.name)
    return CompletedMerge(merge_at=Timestamp(application.application.at), step_timestamps=application.step_timestamps)


async def merge_branch(
    *,
    db: InfrahubDatabase,
    branch: Branch,
    default_branch: Branch,
    dependency_provider: Provider,
    user_id: str,
    compare_before_merge: bool = False,
    validation_depends_on_earlier_change: bool = False,
) -> None:
    """Run a merge, optionally comparing its decision and migrations with the checks.

    Raises:
        MergeFailedError: When the merge fails after its first write.

    """
    diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=branch)
    source_branch = await Branch.get_by_name(db=db, name=branch.name)
    async with components_of_a_merge(db=db, dependency_provider=dependency_provider):
        orchestrator = await build_branch_merge_orchestrator(
            db=db,
            source_branch=source_branch,
            destination_branch=default_branch,
            conflict_gate=RefuseEveryConflictGate(diff_reader=diff_repository),
        )
        context = InfrahubContext.init(
            branch=default_branch, account=AccountSession(account_id=user_id, auth_type=AuthType.NONE)
        )
        if compare_before_merge:
            await merge_and_compare(
                orchestrator=orchestrator,
                context=context,
                validation_depends_on_earlier_change=validation_depends_on_earlier_change,
            )
        else:
            await orchestrator.merge(context=context)


@dataclass
class _RecordingBuilder(BeforeMergeRecordSource):
    builder: BeforeMergeRecordSource
    calculations: list[tuple[BeforeMergeResult, SchemaChangeImpact]] = field(default_factory=list)

    @override
    def build(self, *, result: BeforeMergeResult, user_id: str) -> BeforeMergeRecords:
        records = self.builder.build(result=result, user_id=user_id)
        self.calculations.append((result, records.impact))
        return records


class _MergeDecision(Enum):
    ACCEPTED = auto()
    REFUSED = auto()
    DATA_CONFLICT = auto()


async def calculate_before_merge(
    *, db: InfrahubDatabase, branch: Branch, default_branch: Branch, user_id: str
) -> tuple[BeforeMergeResult, SchemaChangeImpact]:
    """Run the checks and return the calculation and the completed result read from storage."""
    repository = build_before_merge_result_repository(db=db)
    runner = await build_before_merge_calculation_runner(
        db=db,
        source_branch=branch,
        destination_branch=default_branch,
        component_registry=get_component_registry(),
        registry_reloader=WorkerBranchRegistryReloader(db=db),
        migration_counter=MigrationImpactCounter(database=db, concurrency=SCHEMA_CHANGE_IMPACT_COUNT_CONCURRENCY),
    )
    checks = _RecordingBuilder(builder=runner.record_builder)
    runner.record_builder = checks
    previous = await repository.get(branch=branch.name)
    impact_id = await repository.start(
        branch=branch.name, at=Timestamp(), user_id=user_id, expected_impact_id=previous.uuid if previous else None
    )
    assert impact_id is not None
    await runner.run(branch_name=branch.name, impact_id=impact_id)
    checked = await repository.get(branch=branch.name)
    assert checked is not None
    assert checked.status is SchemaChangeImpactStatus.DONE, checked
    ((before, impact),) = checks.calculations
    assert checked == replace(impact, uuid=impact_id)
    return before, checked


async def merge_and_compare(
    *,
    orchestrator: BranchMergeOrchestrator,
    context: InfrahubContext,
    validation_depends_on_earlier_change: bool = False,
) -> None:
    """Compare the merge decision, stored result and migration counts with the pre-merge checks.

    Raises:
        MergeSchemaChangesRefusedError: When the schema changes prevent the merge.
        MergeConstraintsViolatedError: When the data would violate a constraint.
        MergeRefusedError: When a conflict prevents the merge.
        MergeConflictsUnresolvedError: When the merge requires a conflict resolution.
        MergeFailedError: When the merge fails after its first graph write.

    """
    db = orchestrator.db
    branch = orchestrator.source_branch
    before, checked = await calculate_before_merge(
        db=db, branch=branch, default_branch=orchestrator.destination_branch, user_id=context.account.account_id
    )
    repository = build_before_merge_result_repository(db=db)
    recorder = orchestrator.graph_merger.schema_gate.validation_recorder
    assert isinstance(recorder, MergeValidationRecorder)
    builder = recorder.record_builder
    merge = _RecordingBuilder(builder=builder)
    recorder.record_builder = merge
    decision = None
    try:
        await orchestrator.merge(context=context)
    except (MergeSchemaChangesRefusedError, MergeConstraintsViolatedError):
        decision = _MergeDecision.REFUSED
        raise
    except (MergeRefusedError, MergeConflictsUnresolvedError):
        decision = _MergeDecision.DATA_CONFLICT
        raise
    except MergeFailedError as exc:
        if isinstance(exc.__cause__, MergeFinalCheckFailedError):
            decision = _MergeDecision.ACCEPTED
        raise
    else:
        decision = _MergeDecision.ACCEPTED
    finally:
        recorder.record_builder = builder
        if decision is not None:
            stored = await repository.get(branch=branch.name)
            refused_before_validation = before.reading.plan.plan.refusals or before.reading.merge_refusals
            if decision is _MergeDecision.REFUSED and not refused_before_validation:
                ((recalculated, replacement),) = merge.calculations
                assert stored == replacement
                assert replacement.uuid != checked.uuid
                assert recalculated.is_refused
                assert recalculated.counts == before.counts, f"Migration counts changed for {branch.name}"
            else:
                assert merge.calculations == []
                assert stored == checked
            if decision is _MergeDecision.ACCEPTED and before.validation.steps:
                await _compare_migration_counts(db=db, before=before)
            if decision is not _MergeDecision.DATA_CONFLICT and not validation_depends_on_earlier_change:
                assert before.is_refused == (decision is _MergeDecision.REFUSED), (
                    f"{branch.name} was {decision.name} with checks reporting refused={before.is_refused}"
                )


async def roll_back_completed_merge(*, db: InfrahubDatabase, default_branch: Branch, merge: CompletedMerge) -> None:
    """Reverse the writes of a merge on the default branch, at its timestamp and at the timestamp of each of its steps."""
    await GraphRollbacker(db=db).rollback(
        target_branch=default_branch,
        ats=[merge.merge_at, *merge.step_timestamps],
        scope=RollbackScope.SINCE_TIMESTAMP,
    )


async def read_data_validations(*, db: InfrahubDatabase, branch_name: str) -> list[SchemaChangeValidationSummary]:
    """Read the data validations of the completed pre-merge result on a branch."""
    impact = await build_before_merge_result_repository(db=db).get(branch=branch_name)
    assert impact is not None
    assert impact.status is SchemaChangeImpactStatus.DONE
    assert impact.refusals == ()
    pages = await build_schema_change_history_reader(db=db).list_impact_validations(
        impact_ids=[impact.uuid], limit=SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT, offset=0
    )
    page = pages[impact.uuid]
    assert len(page.validations) == page.count
    return [entry.validation for entry in page.validations]


async def assert_duplicate_name_failures(
    *,
    db: InfrahubDatabase,
    validations: list[SchemaChangeValidationSummary],
    attribute_kind: str,
    node_kind: str,
    node_ids: set[str],
    name: str,
) -> None:
    """Check that both uniqueness constraints identify the same nodes and their duplicate name."""
    failed = [item for item in validations if item.result is not SchemaChangeValidationResult.PASSED]
    assert len(failed) == 2
    assert len(node_ids) == 2
    expected_ids = tuple(sorted(node_ids))
    nodes = await build_schema_change_history_reader(db=db).get_failing_nodes(
        validation_ids=[item.uuid for item in failed]
    )
    for item in failed:
        assert item.result is SchemaChangeValidationResult.FAILED
        assert item.failing_nodes_total == len(node_ids)
        assert nodes[item.uuid].node_ids == expected_ids
    assert {(item.constraint_name, item.schema_kind): nodes[item.uuid].details for item in failed} == {
        ("attribute.unique.update", attribute_kind): (f"name='{name}'",) * len(node_ids),
        ("node.uniqueness_constraints.update", node_kind): (f"name.value='{name}'",) * len(node_ids),
    }


async def latest_merge_application(*, db: InfrahubDatabase, branch_name: str) -> MergeApplicationRecord:
    """Return the latest merge application of a branch.

    Raises:
        ValueError: When the branch has no merge application.

    """
    application = await build_merge_application_repository(db=db).get_latest_merge_application(branch=branch_name)
    if application is None:
        raise ValueError(f"The merge of the branch {branch_name} stored no application")
    return application


def _schema_path(record: SchemaChangeMigration | SchemaChangeValidationSummary) -> str:
    return SchemaPath(
        path_type=record.path_type,
        schema_kind=record.schema_kind,
        field_name=record.field_name,
        property_name=record.property_name,
    ).get_path()


@dataclass(frozen=True)
class MergeMigrationCount:
    direction: SchemaChangeStepDirection
    migration_name: str
    path: str
    """The schema path as the API returns it, such as `schema/<kind>/<field>/<property>`."""

    nbr_nodes: int | None
    step_position: int = 0


async def read_merge_migration_counts(*, db: InfrahubDatabase, branch_name: str) -> list[MergeMigrationCount]:
    """Return the number of nodes of each migration of the latest merge of a branch, in the order of its steps.

    Raises:
        ValueError: When the branch has no merge application.

    """
    application = await latest_merge_application(db=db, branch_name=branch_name)
    pages = await build_schema_change_history_reader(db=db).list_migrations(
        step_ids=[step.uuid for step in application.steps], limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, offset=0
    )
    return [
        MergeMigrationCount(
            direction=step.direction,
            migration_name=caused.migration.migration_name,
            path=_schema_path(caused.migration),
            nbr_nodes=caused.migration.nbr_migrations_executed,
            step_position=step.position,
        )
        for step in application.steps
        for caused in pages[step.uuid].migrations
    ]


async def _compare_migration_counts(*, db: InfrahubDatabase, before: BeforeMergeResult) -> None:
    applied = await read_merge_migration_counts(db=db, branch_name=before.reading.branch.name)
    actual = {(m.step_position, m.direction, m.migration_name, m.path): m.nbr_nodes for m in applied}
    assert len(actual) == len(applied)
    for position, (checked, migrations) in enumerate(zip(before.validation.steps, before.counts.by_step, strict=True)):
        for planned in migrations:
            migration = planned.migration
            key = position, checked.step.direction, migration.migration_name, migration.path.get_path()
            assert key in actual, f"No migration recorded for {key}"
            executed = actual.pop(key)
            if planned.kind_counts is None:
                assert planned.kind_counts_unknown_reason is not None, key
            else:
                expected = sum(count.node_count for count in planned.kind_counts)
                assert expected == executed, f"{key} counted {expected} nodes before the merge and migrated {executed}"
    assert actual == {}, f"Unplanned migrations: {actual}"


@dataclass(frozen=True)
class FinalValidation:
    constraint_name: str
    path: str
    """The schema path as the API returns it, such as `schema/<kind>/<field>/<property>`."""

    result: SchemaChangeValidationResult
    failing_node_ids: tuple[str, ...] = ()
    """The IDs of the failing nodes that the record stores, sorted."""


async def read_final_validations(*, db: InfrahubDatabase, branch_name: str) -> list[FinalValidation]:
    """Return the validations of the final check of the latest merge of a branch, in the order of their position.

    Raises:
        ValueError: When the branch has no merge application.

    """
    application = await latest_merge_application(db=db, branch_name=branch_name)
    reader = build_schema_change_history_reader(db=db)
    pages = await reader.list_parent_validations(
        parent_ids=[application.application.uuid], limit=SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT, offset=0
    )
    validations = [caused.validation for caused in pages[application.application.uuid].validations]
    failing_nodes = await reader.get_failing_nodes(
        validation_ids=[
            validation.uuid for validation in validations if validation.result == SchemaChangeValidationResult.FAILED
        ]
    )
    return [
        FinalValidation(
            constraint_name=validation.constraint_name,
            path=_schema_path(validation),
            result=validation.result,
            failing_node_ids=tuple(sorted(failing_nodes[validation.uuid].node_ids))
            if validation.uuid in failing_nodes
            else (),
        )
        for validation in validations
    ]


class FailurePoint:
    """Raises at one point of a merge, after reading the schema hash that the database holds for the default branch."""

    def __init__(self, db: InfrahubDatabase, default_branch_name: str) -> None:
        self.db = db
        self.default_branch_name = default_branch_name
        self.stored_hashes: list[str] = []
        """The stored schema hash of the default branch at each failure."""

    async def fail(self) -> Never:
        stored_branch = await Branch.get_by_name(db=self.db, name=self.default_branch_name)
        self.stored_hashes.append(stored_branch.active_schema_hash.main)
        raise RuntimeError(FAILURE_TEXT)


class DiffMergerFailingAfterItsWrites(DiffMerger):
    """Writes the changes of the branch with the merger it was built with, then fails."""

    def __init__(self, diff_merger: DiffMerger, failure_point: FailurePoint) -> None:
        self.diff_merger = diff_merger
        self.failure_point = failure_point

    @override
    async def merge_graph(
        self, at: Timestamp, user_id: str = SYSTEM_USER_ID, excluded_kinds: Sequence[str] = ()
    ) -> None:
        await self.diff_merger.merge_graph(at=at, user_id=user_id, excluded_kinds=excluded_kinds)
        await self.failure_point.fail()


class ExecutorFailingAfterTheSave:
    """Saves the schema and runs the migrations of each step with the executor it was built with, and fails after one of them."""

    def __init__(self, executor: StepSchemaUpdateExecutor, failure_point: FailurePoint, failing_step: int) -> None:
        self.executor = executor
        self.failure_point = failure_point
        self.failing_step = failing_step
        """The step that fails, counted from 1 among the steps that save the schema."""

        self.steps_run = 0

    async def execute(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        rollback_schema: SchemaBranch,
        candidate_schema: SchemaBranch,
        at: Timestamp,
        context: InfrahubContext,
        diff: SchemaDiff,
        migrations: list[SchemaUpdateMigrationInfo],
        limit: list[str],
        user_id: str,
        manage_rollback: bool,
        step_id: str,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
    ) -> str:
        schema_hash = await self.executor.execute(
            branch=branch,
            origin_schema=origin_schema,
            rollback_schema=rollback_schema,
            candidate_schema=candidate_schema,
            at=at,
            context=context,
            diff=diff,
            migrations=migrations,
            limit=limit,
            user_id=user_id,
            manage_rollback=manage_rollback,
            step_id=step_id,
            node_scope=node_scope,
            operation_ats=operation_ats,
        )
        self.steps_run += 1
        if self.steps_run == self.failing_step:
            await self.failure_point.fail()
        return schema_hash


class FailingValidationRunner(StepValidationRunner):
    """Fails in place of the validations of the check that follows the last step of a merge."""

    def __init__(self, failure_point: FailurePoint) -> None:
        self.failure_point = failure_point

    @override
    async def run(
        self,
        *,
        branch: Branch,
        schema: SchemaBranch,
        validation: SchemaUpdateValidationResult,
        skip: frozenset[SchemaPath],
        is_isolated: bool,
    ) -> list[ValidationOutcome]:
        await self.failure_point.fail()


class RepositoryFailingAtTheCopies(MergeApplicationRepository):
    """Fails in place of the write of the schema changes of the default branch; every other write and read is stored."""

    def __init__(
        self,
        db: InfrahubDatabase,
        serializer: SchemaChangeRecordSerializer,
        scope: ApplicationScope,
        failure_point: FailurePoint,
    ) -> None:
        super().__init__(db=db, serializer=serializer, scope=scope)
        self.failure_point = failure_point

    @override
    async def complete_merge_application(
        self,
        *,
        application_id: str,
        default_branch: str,
        copies: Sequence[SchemaChangeCopy],
        parent_id: str | None,
        user_id: str,
    ) -> bool:
        await self.failure_point.fail()


class FailingIpamDiffParser(IpamDiffParser):
    """Fails in place of the read of the changed addresses and prefixes, which follows the last write of a merge to its records."""

    def __init__(self, failure_point: FailurePoint) -> None:
        self.failure_point = failure_point

    @override
    async def get_changed_ipam_node_details(
        self, source_branch_name: str, target_branch_name: str
    ) -> list[IpamNodeDetails]:
        await self.failure_point.fail()


class WorkerStoppedError(BaseException):
    """The worker that runs a merge or an apply stops: nothing that follows in it runs, and nothing rolls it back."""


class RollbackHandlerOfAStoppedWorker(MergeRollbackHandler):
    """Rolls nothing back and stops the merge, as when the worker stops at the moment the merge fails."""

    def __init__(self) -> None:
        pass

    @override
    async def rollback(
        self,
        *,
        step_timestamps: Sequence[Timestamp],
        pre_merge_state: PreMergeState,
        application: FailedMergeApplication | None,
        user_id: str,
    ) -> bool:
        raise WorkerStoppedError


def orchestrator_with(
    orchestrator: BranchMergeOrchestrator,
    *,
    graph_merger: GraphMerger | None = None,
    schema_step_applier: MergeSchemaStepApplier | None = None,
    rollback_handler: MergeRollbackHandler | None = None,
    ipam_diff_parser: IpamDiffParser | None = None,
) -> BranchMergeOrchestrator:
    """Return an orchestrator with the collaborators of `orchestrator`, except the ones given."""
    return BranchMergeOrchestrator(
        db=orchestrator.db,
        source_branch=orchestrator.source_branch,
        destination_branch=orchestrator.destination_branch,
        graph_merger=graph_merger or orchestrator.graph_merger,
        schema_step_applier=schema_step_applier or orchestrator.schema_step_applier,
        merge_applications=orchestrator.merge_applications,
        schema_manager=orchestrator.schema_manager,
        rollback_handler=rollback_handler or orchestrator.rollback_handler,
        post_merge_dispatcher=orchestrator.post_merge_dispatcher,
        merge_write_blocker=orchestrator.merge_write_blocker,
        merge_start_gate=orchestrator.merge_start_gate,
        staged_change_guard=orchestrator.staged_change_guard,
        ipam_diff_parser=ipam_diff_parser or orchestrator.ipam_diff_parser,
        diff_repository=orchestrator.diff_repository,
        diff_serializer=orchestrator.diff_serializer,
        diff_summary_cache=orchestrator.diff_summary_cache,
        changelog_collector_factory=orchestrator.changelog_collector_factory,
    )


def step_applier_with(
    applier: MergeSchemaStepApplier,
    *,
    step_runner: SchemaReplayStepRunner | None = None,
    final_check: StepsFinalCheck | None = None,
    completion: StepsCompletion | None = None,
) -> MergeSchemaStepApplier:
    """Return a step applier with the collaborators of `applier`, except the ones given."""
    return MergeSchemaStepApplier(
        step_runner=step_runner or applier.step_runner,
        scope_resolver=applier.scope_resolver,
        records=applier.records,
        metadata_store=applier.metadata_store,
        final_check=final_check or applier.final_check,
        completion=completion or applier.completion,
        schema_manager=applier.schema_manager,
        branches=applier.branches,
        clock=applier.clock,
    )


# Takes the orchestrator of a merge and returns one that fails at one point of its merge.
type MergeFailure = Callable[[BranchMergeOrchestrator, FailurePoint], BranchMergeOrchestrator]


def fail_in_the_graph_merge(
    orchestrator: BranchMergeOrchestrator, failure_point: FailurePoint
) -> BranchMergeOrchestrator:
    graph_merger = orchestrator.graph_merger
    return orchestrator_with(
        orchestrator,
        graph_merger=GraphMerger(
            source_branch=graph_merger.source_branch,
            destination_branch=graph_merger.destination_branch,
            diff_coordinator=graph_merger.diff_coordinator,
            diff_merger=DiffMergerFailingAfterItsWrites(
                diff_merger=graph_merger.diff_merger, failure_point=failure_point
            ),
            diff_locker=graph_merger.diff_locker,
            schema_gate=graph_merger.schema_gate,
        ),
    )


def fail_after_the_save_of_a_step(failing_step: int) -> MergeFailure:
    """Return a failure after the save and the migrations of one step, counted from 1 among the steps that save the schema."""

    def fail_at(orchestrator: BranchMergeOrchestrator, failure_point: FailurePoint) -> BranchMergeOrchestrator:
        step_runner = orchestrator.schema_step_applier.step_runner
        schema_saver = step_runner.schema_saver
        assert isinstance(schema_saver, SchemaCandidateSaver)
        return orchestrator_with(
            orchestrator,
            schema_step_applier=step_applier_with(
                orchestrator.schema_step_applier,
                step_runner=SchemaReplayStepRunner(
                    schema_saver=SchemaCandidateSaver(
                        candidate_builder=schema_saver.candidate_builder,
                        executor=ExecutorFailingAfterTheSave(
                            executor=schema_saver.executor, failure_point=failure_point, failing_step=failing_step
                        ),
                        schema_manager=schema_saver.schema_manager,
                    ),
                    step_migrator=step_runner.step_migrator,
                    step_records=step_runner.step_records,
                ),
            ),
        )

    return fail_at


def fail_at_the_final_check(
    orchestrator: BranchMergeOrchestrator, failure_point: FailurePoint
) -> BranchMergeOrchestrator:
    final_check = orchestrator.schema_step_applier.final_check
    assert isinstance(final_check, MergeFinalCheck)
    return orchestrator_with(
        orchestrator,
        schema_step_applier=step_applier_with(
            orchestrator.schema_step_applier,
            final_check=MergeFinalCheck(
                validation_runner=FailingValidationRunner(failure_point=failure_point),
                records=final_check.records,
                schema_manager=final_check.schema_manager,
                target_branch=final_check.target_branch,
            ),
        ),
    )


def fail_at_the_write_of_the_copies(
    orchestrator: BranchMergeOrchestrator, failure_point: FailurePoint
) -> BranchMergeOrchestrator:
    completion = orchestrator.schema_step_applier.completion
    assert isinstance(completion, MergeCompletion)
    records = completion.records
    assert isinstance(records, MergeApplicationRepository)
    return orchestrator_with(
        orchestrator,
        schema_step_applier=step_applier_with(
            orchestrator.schema_step_applier,
            completion=MergeCompletion(
                records=RepositoryFailingAtTheCopies(
                    db=records.db,
                    serializer=records.serializer,
                    scope=records.scope,
                    failure_point=failure_point,
                ),
                version_resolver=completion.version_resolver,
                lock_registry=completion.lock_registry,
                target_branch=completion.target_branch,
            ),
        ),
    )


def fail_after_the_write_of_the_copies(
    orchestrator: BranchMergeOrchestrator, failure_point: FailurePoint
) -> BranchMergeOrchestrator:
    return orchestrator_with(orchestrator, ipam_diff_parser=FailingIpamDiffParser(failure_point=failure_point))


def stop_the_worker_at(fail_at: MergeFailure) -> MergeFailure:
    """Return a failure at the same point, after which the worker stops: the merge is not rolled back and its records stay as they are."""

    def stop_at(orchestrator: BranchMergeOrchestrator, failure_point: FailurePoint) -> BranchMergeOrchestrator:
        return orchestrator_with(
            fail_at(orchestrator, failure_point), rollback_handler=RollbackHandlerOfAStoppedWorker()
        )

    return stop_at


@dataclass(frozen=True)
class FailedMerge:
    """A merge that failed at one point, with what a test reads from it afterwards."""

    error: BaseException
    failure_point: FailurePoint
    cache: MemoryCache
    """The cache that holds the write protection of the merge."""

    component: InfrahubComponent


async def fail_merge_with_the_components_of_a_merge(
    *,
    db: InfrahubDatabase,
    branch_name: str,
    default_branch: Branch,
    dependency_provider: Provider,
    user_id: str,
    fail_at: MergeFailure,
) -> FailedMerge:
    """Merge a branch into the default branch with the components that a merge is built with, and one that fails.

    The merge refuses every conflict. The workflows that it submits are held and none of them runs.

    Raises:
        ValueError: When the merge raises nothing.

    """
    source_branch = await Branch.get_by_name(db=db, name=branch_name)
    diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=source_branch)
    failure_point = FailurePoint(db=db, default_branch_name=default_branch.name)
    async with components_of_a_merge(db=db, dependency_provider=dependency_provider) as merge_components:
        orchestrator = fail_at(
            await build_branch_merge_orchestrator(
                db=db,
                source_branch=source_branch,
                destination_branch=default_branch,
                conflict_gate=RefuseEveryConflictGate(diff_reader=diff_repository),
            ),
            failure_point,
        )
        try:
            await orchestrator.merge(
                context=InfrahubContext.init(
                    branch=default_branch, account=AccountSession(account_id=user_id, auth_type=AuthType.NONE)
                )
            )
        # A stopped worker ends the merge with an error that is not an `Exception`, and the test asserts the error.
        except BaseException as exc:  # noqa: BLE001
            return FailedMerge(
                error=exc,
                failure_point=failure_point,
                cache=merge_components.cache,
                component=merge_components.component,
            )
    raise ValueError(f"The merge of the branch {branch_name} did not fail")


@dataclass(frozen=True)
class BranchWithTwoSchemaChanges:
    """A default branch whose schema is stored, and a branch with two schema changes of the widget, one after the other.

    Each schema change adds an attribute and changes the description of the widget, so the save of each step of a
    merge writes the same schema vertex. The second attribute is branch-agnostic. One widget was created on the
    default branch after the branch, so each step of a merge runs its migration on that widget.
    """

    default_branch: Branch
    branch_name: str
    widget_created_after_the_branch: str
    stored_hash: str
    schema_changed_at: str | None
    """The schema hash and its timestamp that the database holds for the default branch before any merge."""


async def build_branch_with_two_schema_changes(
    *, db: InfrahubDatabase, default_branch: Branch, branch_name: str
) -> BranchWithTwoSchemaChanges:
    # A failed merge is checked by comparing the hash of the whole stored schema with its hash before the merge, so the whole schema is stored.
    await store_default_branch_schema(db=db, default_branch=default_branch)
    await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([WIDGET_NAME], description="A part"))
    widget_created_before_the_branch = await Node.init(db=db, schema=WIDGET_KIND, branch=default_branch)
    await widget_created_before_the_branch.new(db=db, name="sprocket")
    await widget_created_before_the_branch.save(db=db)

    branch = await create_branch(branch_name=branch_name, db=db)
    widget_created_after_the_branch = await Node.init(db=db, schema=WIDGET_KIND, branch=default_branch)
    await widget_created_after_the_branch.new(db=db, name="cog")
    await widget_created_after_the_branch.save(db=db)

    await load_schema_file(
        db=db, branch=branch, schema_file=widget_file([WIDGET_NAME, WIDGET_COLOR], description="A part with a color")
    )
    await load_schema_file(
        db=db,
        branch=branch,
        schema_file=widget_file(
            [WIDGET_NAME, WIDGET_COLOR, WIDGET_SERIAL], description="A part with a color and a serial"
        ),
    )
    widget_of_the_branch = await Node.init(db=db, schema=WIDGET_KIND, branch=branch)
    await widget_of_the_branch.new(db=db, name="gear", color="teal")
    await widget_of_the_branch.save(db=db)

    stored_default_branch = await Branch.get_by_name(db=db, name=default_branch.name)
    return BranchWithTwoSchemaChanges(
        default_branch=default_branch,
        branch_name=branch_name,
        widget_created_after_the_branch=widget_created_after_the_branch.id,
        stored_hash=stored_default_branch.active_schema_hash.main,
        schema_changed_at=stored_default_branch.schema_changed_at,
    )


@dataclass(frozen=True)
class DefaultBranchState:
    edges: list[EdgeFingerprint]
    """Every edge of the default branch, then every edge of the global branch."""

    vertex_metadata: list[tuple[str, str, str]]
    """The ID, `updated_at` and `updated_by` of every vertex of a node, an attribute or a relationship; an unset value is an empty string."""


async def read_default_branch_state(*, db: InfrahubDatabase, default_branch: Branch) -> DefaultBranchState:
    """Return what a merge that was rolled back must leave as it was: the edges that the default branch reads, and the metadata of every vertex."""
    results = await db.execute_query(
        query="""
        MATCH (vertex:Node|Attribute|Relationship)
        RETURN elementId(vertex) AS id, vertex.updated_at AS updated_at, vertex.updated_by AS updated_by
        """,
        name="test_vertex_metadata",
    )
    return DefaultBranchState(
        edges=[
            *await branch_edge_fingerprint(db=db, branch_name=default_branch.name),
            *await branch_edge_fingerprint(db=db, branch_name=GLOBAL_BRANCH_NAME),
        ],
        vertex_metadata=sorted(
            (str(row["id"]), str(row["updated_at"] or ""), str(row["updated_by"] or "")) for row in results
        ),
    )
