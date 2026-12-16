from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub import config, lock
from infrahub.core.merge.schema_realigner import DestinationSchemaRealigner
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.cleared_fields import SchemaFieldClearer
from infrahub.core.schema_change.application_migration_recorder import ApplicationMigrationRecorder
from infrahub.core.schema_change.application_runner import SchemaChangeApplicationRunner
from infrahub.core.schema_change.applier import SchemaChangeApplier
from infrahub.core.schema_change.candidate import SchemaCandidateBuilder
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.schema_change.cause_linker import SchemaCauseLinker
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_RECORDS_GRAPH_VERSION,
    SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT,
    SCHEMA_CHANGE_STAGED_IMPACT_CHECK_INTERVAL_SECONDS,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS,
)
from infrahub.core.schema_change.difference_builder import SchemaDifferenceOperationBuilder
from infrahub.core.schema_change.history_reader import SchemaChangeHistoryReader
from infrahub.core.schema_change.impact_repository import SchemaChangeImpactRepository
from infrahub.core.schema_change.kind_node_change_repository import KindNodeChangeRepository
from infrahub.core.schema_change.merge_application_repository import MergeApplicationRepository
from infrahub.core.schema_change.migration_recorder import MigrationRecorder, NoRecordMigrationRecorder
from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
from infrahub.core.schema_change.rebase_updater import RebaseSchemaChangeUpdater
from infrahub.core.schema_change.record_serializer import SchemaChangeRecordSerializer
from infrahub.core.schema_change.recorder import SchemaChangeRecorder
from infrahub.core.schema_change.replay.deciders.addition import AdditionDecider
from infrahub.core.schema_change.replay.deciders.conflict import ConflictDecider
from infrahub.core.schema_change.replay.deciders.kind_reference import KindReferenceDecider
from infrahub.core.schema_change.replay.deciders.number_pool import NumberPoolDecider
from infrahub.core.schema_change.replay.deciders.removal import RemovalDecider
from infrahub.core.schema_change.replay.deciders.rename import RenameDecider
from infrahub.core.schema_change.replay.deciders.renamed_kind_field import RenamedKindFieldDecider
from infrahub.core.schema_change.replay.deciders.taken_name import TakenNameDecider
from infrahub.core.schema_change.replay.kind_renames import PlannedKindRenames
from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineageBuilder
from infrahub.core.schema_change.replay.name_mover import SchemaOperationNameMover
from infrahub.core.schema_change.replay.planner import SchemaReplayPlanner
from infrahub.core.schema_change.replay.refusals import ReplayRefusalWriter
from infrahub.core.schema_change.replay.renamed_field_detector import RenamedFieldChangeDetector
from infrahub.core.schema_change.replay.renamed_kind_node_detector import RenamedKindNodeChangeDetector
from infrahub.core.schema_change.replay.side_reader import SchemaReplaySideReader
from infrahub.core.schema_change.replay.step_builder import SchemaReplayStepBuilder
from infrahub.core.schema_change.replay.step_runner import SchemaReplayStepRunner
from infrahub.core.schema_change.replay.target_namer import SchemaReplayTargetNamer
from infrahub.core.schema_change.repository import SchemaChangeRepository
from infrahub.core.schema_change.schema_processor import SchemaBranchProcessor
from infrahub.core.schema_change.staging.applier import StagedSchemaChangeApplier
from infrahub.core.schema_change.staging.apply_admission import StagedApplyAdmission
from infrahub.core.schema_change.staging.apply_branch_status import StoredStagedApplyBranchStatusWriter
from infrahub.core.schema_change.staging.apply_failure_identifier import StagedApplyFailureIdentifier
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
from infrahub.core.schema_change.staging.apply_lock_reader import StagedApplyLockReader
from infrahub.core.schema_change.staging.apply_locks import StagedApplyLocks
from infrahub.core.schema_change.staging.apply_planner import StagedApplyPlanner
from infrahub.core.schema_change.staging.apply_recoverer import StagedApplyRecoverer
from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyWriteBlocker
from infrahub.core.schema_change.staging.branch_reader import StoredBranchReader
from infrahub.core.schema_change.staging.branch_schema_reader import BranchSchemaReader
from infrahub.core.schema_change.staging.calculation_submitter import StagedImpactCalculationSubmitter
from infrahub.core.schema_change.staging.calculator import StagedImpactCalculator
from infrahub.core.schema_change.staging.candidate_reader import StoredBranchStagingCandidateReader
from infrahub.core.schema_change.staging.data_change_checker import StagedDataChangeChecker
from infrahub.core.schema_change.staging.discarder import StagedSchemaChangeDiscarder
from infrahub.core.schema_change.staging.guard import StagedSchemaChangeGuard
from infrahub.core.schema_change.staging.impact_builder import SchemaChangeImpactBuilder
from infrahub.core.schema_change.staging.impact_data_change_reader import StagedImpactDataChangeReader
from infrahub.core.schema_change.staging.migration_dependency import MigrationCountDependencyDetector
from infrahub.core.schema_change.staging.operation_checker import StagedOperationChecker
from infrahub.core.schema_change.staging.recalculator import StagedImpactRecalculator
from infrahub.core.schema_change.staging.stager import SchemaChangeStager
from infrahub.core.schema_change.version_resolver import SchemaChangeVersionResolver
from infrahub.core.timestamp import Timestamp
from infrahub.locks.cleaner import StaleLockCleaner

if TYPE_CHECKING:
    from infrahub.branch.status_checker import BranchStatusChecker
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.migration_runner import SchemaUpdateMigrationRunner
    from infrahub.core.schema_change.application_runner import SchemaUpdateExecutor
    from infrahub.core.schema_change.protocols import (
        BranchDiffReader,
        BranchRegistrySchemaReader,
        BranchWriteChecker,
        MigrationCounter,
        StagedApplyAnnouncer,
        StepValidator,
        StoredSchemaReader,
    )
    from infrahub.core.schema_change.replay.step_runner import StepSchemaUpdateExecutor
    from infrahub.core.schema_change.staging.branch_schema_reader import BranchRegistryReloader
    from infrahub.database import InfrahubDatabase
    from infrahub.lock import InfrahubLockRegistry
    from infrahub.services import InfrahubServices
    from infrahub.services.adapters.cache import InfrahubCache
    from infrahub.services.adapters.event import InfrahubEventService
    from infrahub.services.adapters.workflow import InfrahubWorkflow
    from infrahub.services.protocols import WorkerLiveness


def build_schema_candidate_builder() -> SchemaCandidateBuilder:
    return SchemaCandidateBuilder(
        clearer=SchemaFieldClearer(),
        operation_builder=SchemaOperationBuilder(),
        applier=SchemaChangeApplier(processor=SchemaBranchProcessor()),
        comparer=SchemaCandidateComparer(),
        linker=SchemaCauseLinker(),
    )


def build_schema_replay_planner() -> SchemaReplayPlanner:
    candidate_builder = build_schema_candidate_builder()
    target_namer = SchemaReplayTargetNamer(name_mover=SchemaOperationNameMover())
    refusal_writer = ReplayRefusalWriter()
    return SchemaReplayPlanner(
        side_reader=SchemaReplaySideReader(lineage_builder=SchemaNameLineageBuilder()),
        # An earlier decider wins where two decide the same operation or schema change.
        deciders=[
            AdditionDecider(
                candidate_builder=candidate_builder,
                target_namer=target_namer,
                refusal_writer=refusal_writer,
            ),
            RemovalDecider(),
            RenameDecider(),
            TakenNameDecider(refusal_writer=refusal_writer),
            ConflictDecider(),
            NumberPoolDecider(),
            KindReferenceDecider(),
            RenamedKindFieldDecider(),
        ],
        step_builder=SchemaReplayStepBuilder(
            candidate_builder=candidate_builder, target_namer=target_namer, refusal_writer=refusal_writer
        ),
    )


def build_renamed_field_change_detector(diff_reader: BranchDiffReader) -> RenamedFieldChangeDetector:
    return RenamedFieldChangeDetector(diff_reader=diff_reader, lineage_builder=SchemaNameLineageBuilder())


def build_planned_kind_renames() -> PlannedKindRenames:
    return PlannedKindRenames(lineage_builder=SchemaNameLineageBuilder())


def build_renamed_kind_node_change_detector(
    db: InfrahubDatabase, default_branch_name: str
) -> RenamedKindNodeChangeDetector:
    return RenamedKindNodeChangeDetector(
        node_change_reader=KindNodeChangeRepository(db=db, default_branch=default_branch_name),
        kind_renames=build_planned_kind_renames(),
    )


def build_schema_replay_step_runner(
    db: InfrahubDatabase,
    executor: StepSchemaUpdateExecutor,
    migration_runner: SchemaUpdateMigrationRunner,
    schema_manager: SchemaManager,
) -> SchemaReplayStepRunner:
    return SchemaReplayStepRunner(
        candidate_builder=build_schema_candidate_builder(),
        executor=executor,
        migration_runner=migration_runner,
        step_records=build_merge_application_repository(db=db),
        schema_manager=schema_manager,
    )


def build_schema_change_repository(db: InfrahubDatabase) -> SchemaChangeRepository:
    return SchemaChangeRepository(db=db, serializer=SchemaChangeRecordSerializer())


def build_schema_change_impact_repository(db: InfrahubDatabase) -> SchemaChangeImpactRepository:
    return SchemaChangeImpactRepository(db=db, serializer=SchemaChangeRecordSerializer())


def build_merge_application_repository(db: InfrahubDatabase) -> MergeApplicationRepository:
    return MergeApplicationRepository(db=db, serializer=SchemaChangeRecordSerializer())


def build_schema_change_version_resolver(db: InfrahubDatabase, default_branch_name: str) -> SchemaChangeVersionResolver:
    return SchemaChangeVersionResolver(
        repository=build_schema_change_repository(db=db), default_branch_name=default_branch_name
    )


def build_rebase_schema_change_updater(
    db: InfrahubDatabase, default_branch_name: str, schema_reader: StoredSchemaReader
) -> RebaseSchemaChangeUpdater:
    repository = build_schema_change_repository(db=db)
    return RebaseSchemaChangeUpdater(
        store=repository,
        version_resolver=SchemaChangeVersionResolver(repository=repository, default_branch_name=default_branch_name),
        schema_reader=schema_reader,
        name_mover=SchemaOperationNameMover(),
        lineage_builder=SchemaNameLineageBuilder(),
        difference_builder=SchemaDifferenceOperationBuilder(operation_builder=SchemaOperationBuilder()),
        records_graph_version=SCHEMA_CHANGE_RECORDS_GRAPH_VERSION,
    )


def build_schema_change_history_reader(db: InfrahubDatabase) -> SchemaChangeHistoryReader:
    return SchemaChangeHistoryReader(db=db, serializer=SchemaChangeRecordSerializer())


def build_schema_change_recorder(db: InfrahubDatabase, default_branch_name: str) -> SchemaChangeRecorder:
    repository = build_schema_change_repository(db=db)
    return SchemaChangeRecorder(
        repository=repository,
        version_resolver=SchemaChangeVersionResolver(repository=repository, default_branch_name=default_branch_name),
    )


def build_schema_change_application_runner(
    db: InfrahubDatabase, executor: SchemaUpdateExecutor, default_branch_name: str
) -> SchemaChangeApplicationRunner:
    return SchemaChangeApplicationRunner(
        recorder=build_schema_change_recorder(db=db, default_branch_name=default_branch_name), executor=executor
    )


def build_migration_recorder(db: InfrahubDatabase, step_id: str | None) -> MigrationRecorder:
    if step_id is None:
        return NoRecordMigrationRecorder()
    return ApplicationMigrationRecorder(store=build_schema_change_repository(db=db), step_id=step_id)


def build_staged_data_change_checker(
    db: InfrahubDatabase, schema_reader: BranchRegistrySchemaReader
) -> StagedDataChangeChecker:
    return StagedDataChangeChecker(
        db=db, schema_reader=schema_reader, edge_limit=SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT
    )


def build_staged_impact_data_change_reader(
    db: InfrahubDatabase,
    schema_manager: SchemaManager,
    lock_registry: InfrahubLockRegistry,
    registry_reloader: BranchRegistryReloader,
) -> StagedImpactDataChangeReader:
    return StagedImpactDataChangeReader(
        record_kinds=build_schema_change_history_reader(db=db),
        staged_schema_changes=build_schema_change_repository(db=db),
        checker=build_staged_data_change_checker(
            db=db,
            schema_reader=build_branch_schema_reader(
                db=db, schema_manager=schema_manager, lock_registry=lock_registry, registry_reloader=registry_reloader
            ),
        ),
    )


def build_branch_schema_reader(
    db: InfrahubDatabase,
    schema_manager: SchemaManager,
    lock_registry: InfrahubLockRegistry,
    registry_reloader: BranchRegistryReloader,
) -> BranchSchemaReader:
    return BranchSchemaReader(
        db=db, schema_manager=schema_manager, lock_registry=lock_registry, registry_reloader=registry_reloader
    )


def build_stored_branch_reader(db: InfrahubDatabase) -> StoredBranchReader:
    return StoredBranchReader(db=db)


def build_staged_operation_checker() -> StagedOperationChecker:
    return StagedOperationChecker(applier=SchemaChangeApplier(processor=SchemaBranchProcessor()))


def build_schema_change_impact_builder(
    validation_runner: StepValidator, migration_counter: MigrationCounter
) -> SchemaChangeImpactBuilder:
    return SchemaChangeImpactBuilder(
        validation_runner=validation_runner,
        migration_counter=migration_counter,
        dependency_detector=MigrationCountDependencyDetector(),
    )


def build_staged_impact_calculator(
    *,
    db: InfrahubDatabase,
    schema_manager: SchemaManager,
    lock_registry: InfrahubLockRegistry,
    registry_reloader: BranchRegistryReloader,
    default_branch_name: str,
    validation_runner: StepValidator,
    migration_counter: MigrationCounter,
) -> StagedImpactCalculator:
    return StagedImpactCalculator(
        impacts=build_schema_change_impact_repository(db=db),
        schema_changes=build_schema_change_repository(db=db),
        schema_reader=build_branch_schema_reader(
            db=db, schema_manager=schema_manager, lock_registry=lock_registry, registry_reloader=registry_reloader
        ),
        operation_checker=build_staged_operation_checker(),
        planner=build_schema_replay_planner(),
        impact_builder=build_schema_change_impact_builder(
            validation_runner=validation_runner, migration_counter=migration_counter
        ),
        lock_registry=lock_registry,
        lock_ttl_seconds=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS,
        impact_check_interval_seconds=SCHEMA_CHANGE_STAGED_IMPACT_CHECK_INTERVAL_SECONDS,
        default_branch_name=default_branch_name,
    )


def build_staged_impact_calculation_submitter(
    db: InfrahubDatabase, workflow: InfrahubWorkflow
) -> StagedImpactCalculationSubmitter:
    return StagedImpactCalculationSubmitter(workflow=workflow, impacts=build_schema_change_impact_repository(db=db))


def build_staged_apply_lock_reader(
    cache: InfrahubCache, lock_registry: InfrahubLockRegistry, worker_liveness: WorkerLiveness
) -> StagedApplyLockReader:
    return StagedApplyLockReader(
        cache=cache,
        lock_registry=lock_registry,
        worker_liveness=worker_liveness,
        grace_period_seconds=config.SETTINGS.main.merge_failure_grace_period_seconds,
        clock=Timestamp,
    )


def build_staged_apply_gate(
    db: InfrahubDatabase, cache: InfrahubCache, lock_registry: InfrahubLockRegistry, worker_liveness: WorkerLiveness
) -> StagedApplyGate:
    return StagedApplyGate(
        schema_changes=build_schema_change_repository(db=db),
        branch_reader=build_stored_branch_reader(db=db),
        lock_reader=build_staged_apply_lock_reader(
            cache=cache, lock_registry=lock_registry, worker_liveness=worker_liveness
        ),
    )


def build_staged_schema_change_discarder(
    db: InfrahubDatabase, cache: InfrahubCache, lock_registry: InfrahubLockRegistry, worker_liveness: WorkerLiveness
) -> StagedSchemaChangeDiscarder:
    return StagedSchemaChangeDiscarder(
        gate=build_staged_apply_gate(db=db, cache=cache, lock_registry=lock_registry, worker_liveness=worker_liveness),
        store=build_schema_change_repository(db=db),
    )


def build_staged_impact_recalculator(
    db: InfrahubDatabase,
    workflow: InfrahubWorkflow,
    cache: InfrahubCache,
    lock_registry: InfrahubLockRegistry,
    worker_liveness: WorkerLiveness,
) -> StagedImpactRecalculator:
    return StagedImpactRecalculator(
        gate=build_staged_apply_gate(db=db, cache=cache, lock_registry=lock_registry, worker_liveness=worker_liveness),
        submitter=build_staged_impact_calculation_submitter(db=db, workflow=workflow),
    )


def build_staged_schema_change_guard(db: InfrahubDatabase) -> StagedSchemaChangeGuard:
    return StagedSchemaChangeGuard(schema_changes=build_schema_change_repository(db=db))


def build_staged_schema_change_applier(
    *,
    db: InfrahubDatabase,
    schema_manager: SchemaManager,
    lock_registry: InfrahubLockRegistry,
    registry_reloader: BranchRegistryReloader,
    default_branch_name: str,
    validation_runner: StepValidator,
    migration_counter: MigrationCounter,
    status_checker: BranchWriteChecker,
    update_executor: SchemaUpdateExecutor,
    announcer: StagedApplyAnnouncer,
    cache: InfrahubCache,
    worker_liveness: WorkerLiveness,
) -> StagedSchemaChangeApplier:
    return StagedSchemaChangeApplier(
        admission=StagedApplyAdmission(
            gate=build_staged_apply_gate(
                db=db, cache=cache, lock_registry=lock_registry, worker_liveness=worker_liveness
            ),
            branch_reader=build_stored_branch_reader(db=db),
            status_checker=status_checker,
            schema_reader=build_branch_schema_reader(
                db=db, schema_manager=schema_manager, lock_registry=lock_registry, registry_reloader=registry_reloader
            ),
        ),
        locks=StagedApplyLocks(
            lock_registry=lock_registry, impact_lock_ttl_seconds=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS
        ),
        planner=StagedApplyPlanner(
            impacts=build_schema_change_impact_repository(db=db),
            calculator=build_staged_impact_calculator(
                db=db,
                schema_manager=schema_manager,
                lock_registry=lock_registry,
                registry_reloader=registry_reloader,
                default_branch_name=default_branch_name,
                validation_runner=validation_runner,
                migration_counter=migration_counter,
            ),
        ),
        store=build_schema_change_repository(db=db),
        version_resolver=build_schema_change_version_resolver(db=db, default_branch_name=default_branch_name),
        update_executor=update_executor,
        announcer=announcer,
        branch_status=build_staged_apply_branch_status_writer(db=db, cache=cache),
        clock=Timestamp,
    )


def build_staged_apply_branch_status_writer(
    db: InfrahubDatabase, cache: InfrahubCache
) -> StoredStagedApplyBranchStatusWriter:
    return StoredStagedApplyBranchStatusWriter(db=db, write_blocker=StagedApplyWriteBlocker(cache=cache))


async def scan_for_stopped_staged_applies(db: InfrahubDatabase, service: InfrahubServices) -> list[str]:
    """Build the detection of a stopped apply from the running service and run one scan."""
    branch_status = build_staged_apply_branch_status_writer(db=db, cache=service.cache)
    identifier = StagedApplyFailureIdentifier(
        db=db,
        lock_reader=build_staged_apply_lock_reader(
            cache=service.cache, lock_registry=lock.registry, worker_liveness=service.component
        ),
        write_blocker=branch_status.write_blocker,
        branch_status=branch_status,
    )
    return await identifier.scan()


def build_staged_apply_recoverer(
    db: InfrahubDatabase,
    schema_manager: SchemaManager,
    cache: InfrahubCache,
    lock_registry: InfrahubLockRegistry,
    worker_liveness: WorkerLiveness,
) -> StagedApplyRecoverer:
    return StagedApplyRecoverer(
        db=db,
        repository=build_schema_change_repository(db=db),
        branch_reader=build_stored_branch_reader(db=db),
        branch_status=build_staged_apply_branch_status_writer(db=db, cache=cache),
        lock_reader=build_staged_apply_lock_reader(
            cache=cache, lock_registry=lock_registry, worker_liveness=worker_liveness
        ),
        rollbacker=GraphRollbacker(db=db),
        schema_realigner=DestinationSchemaRealigner(
            db=db, schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=schema_manager)
        ),
        lock_cleaner=StaleLockCleaner(cache=cache, worker_liveness=worker_liveness),
        worker_liveness=worker_liveness,
    )


def build_stored_branch_staging_candidate_reader(
    *,
    db: InfrahubDatabase,
    candidate_builder: SchemaCandidateBuilder,
    schema_reader: BranchRegistrySchemaReader,
    branch_status_checker: BranchStatusChecker,
    default_branch_name: str,
) -> StoredBranchStagingCandidateReader:
    return StoredBranchStagingCandidateReader(
        db=db,
        candidate_builder=candidate_builder,
        schema_reader=schema_reader,
        branch_status_checker=branch_status_checker,
        default_branch_name=default_branch_name,
    )


def build_schema_change_stager(
    *,
    db: InfrahubDatabase,
    lock_registry: InfrahubLockRegistry,
    candidate_builder: SchemaCandidateBuilder,
    schema_manager: SchemaManager,
    registry_reloader: BranchRegistryReloader,
    branch_status_checker: BranchStatusChecker,
    default_branch_name: str,
    event_service: InfrahubEventService,
    workflow: InfrahubWorkflow,
    apply_gate: StagedApplyGate,
) -> SchemaChangeStager:
    return SchemaChangeStager(
        lock_registry=lock_registry,
        apply_gate=apply_gate,
        candidate_reader=build_stored_branch_staging_candidate_reader(
            db=db,
            candidate_builder=candidate_builder,
            schema_reader=build_branch_schema_reader(
                db=db, schema_manager=schema_manager, lock_registry=lock_registry, registry_reloader=registry_reloader
            ),
            branch_status_checker=branch_status_checker,
            default_branch_name=default_branch_name,
        ),
        schema_changes=build_schema_change_repository(db=db),
        event_service=event_service,
        submitter=build_staged_impact_calculation_submitter(db=db, workflow=workflow),
    )
