from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub import config, lock
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.diff_locker import DiffLocker
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.diff.update_requester import BranchDiffUpdateRequester
from infrahub.core.manager import NodeManager
from infrahub.core.merge.before_merge_check import UnstoredBeforeMergeCheck
from infrahub.core.merge.constraints import MergeConstraintValidator
from infrahub.core.merge.schema_plan_builder import MergeSchemaPlanBuilder, StoredSchemaChangesReader
from infrahub.core.merge.schema_realigner import DestinationSchemaRealigner
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.migrations.schema.node_scope import MigrationNodeScopeResolver, MigrationScopeSelector
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.cleared_fields import SchemaFieldClearer
from infrahub.core.schema_change.application_migration_recorder import ApplicationMigrationRecorder
from infrahub.core.schema_change.application_runner import SchemaChangeApplicationRunner
from infrahub.core.schema_change.applier import SchemaChangeApplier
from infrahub.core.schema_change.before_merge.data_change_reader import BeforeMergeDataChangeReader
from infrahub.core.schema_change.before_merge.merge_task_finder import PrefectBranchMergeTaskFinder
from infrahub.core.schema_change.before_merge.migration_counter import BeforeMergeMigrationCounter
from infrahub.core.schema_change.before_merge.node_id_reader import BeforeMergeNodeIdReader
from infrahub.core.schema_change.before_merge.out_of_date_reader import BeforeMergeOutOfDateReader
from infrahub.core.schema_change.before_merge.reader import BeforeMergeReader
from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecordBuilder
from infrahub.core.schema_change.before_merge.repository import BeforeMergeResultRepository
from infrahub.core.schema_change.before_merge.requester import BeforeMergeResultRequester
from infrahub.core.schema_change.before_merge.result_reader import BeforeMergeResultReader
from infrahub.core.schema_change.before_merge.runner import BeforeMergeCalculationRunner
from infrahub.core.schema_change.before_merge.selection_hash import SchemaConflictSelectionReader
from infrahub.core.schema_change.before_merge.state_reader import BeforeMergeCalculationStateReader
from infrahub.core.schema_change.before_merge.step_validator import BeforeMergeStepValidator
from infrahub.core.schema_change.candidate import SchemaCandidateBuilder
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.schema_change.cause_linker import SchemaCauseLinker
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_TTL_SECONDS,
    SCHEMA_CHANGE_RECORDS_GRAPH_VERSION,
    SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE,
    SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT,
    SCHEMA_CHANGE_STAGED_IMPACT_CHECK_INTERVAL_SECONDS,
    SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS,
)
from infrahub.core.schema_change.difference_builder import SchemaDifferenceOperationBuilder
from infrahub.core.schema_change.enums import SchemaChangeApplicationType
from infrahub.core.schema_change.history_reader import SchemaChangeHistoryReader
from infrahub.core.schema_change.impact.branch_schema_reader import BranchSchemaReader
from infrahub.core.schema_change.impact.impact_builder import PlannedStepMigrationCounter, PlannedStepValidator
from infrahub.core.schema_change.impact.migration_dependency import MigrationCountDependencyDetector
from infrahub.core.schema_change.impact_repository import SchemaChangeImpactRepository
from infrahub.core.schema_change.kind_node_change_repository import KindNodeChangeRepository
from infrahub.core.schema_change.merge_application_repository import (
    ApplicationBranchProperty,
    ApplicationScope,
    MergeApplicationRepository,
)
from infrahub.core.schema_change.migration_recorder import MigrationRecorder, NoRecordMigrationRecorder
from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
from infrahub.core.schema_change.rebase_updater import RebaseSchemaChangeUpdater
from infrahub.core.schema_change.record_serializer import SchemaChangeRecordSerializer
from infrahub.core.schema_change.recorder import SchemaChangeRecorder
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.deciders.addition import AdditionDecider
from infrahub.core.schema_change.replay.deciders.conflict import MERGE_UNRESOLVED_CONFLICT_ADVICE, ConflictDecider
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
from infrahub.core.schema_change.replay.renamed_kind_node_detector import (
    ADDED_ATTRIBUTE_CHANGES,
    RenamedKindNodeChangeDetector,
    UncarriedNodeChanges,
)
from infrahub.core.schema_change.replay.side_reader import SchemaReplaySideReader
from infrahub.core.schema_change.replay.step_builder import SchemaReplayStepBuilder
from infrahub.core.schema_change.replay.step_migrator import StepMigrator
from infrahub.core.schema_change.replay.step_runner import SchemaReplayStepRunner
from infrahub.core.schema_change.replay.step_schema_saver import SchemaCandidateSaver
from infrahub.core.schema_change.replay.target_namer import SchemaReplayTargetNamer
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner, WorkflowMigrationValidator
from infrahub.core.schema_change.repository import SchemaChangeRepository
from infrahub.core.schema_change.schema_processor import SavedSchemaProcessor, SchemaBranchProcessor
from infrahub.core.schema_change.staging.applier import StagedSchemaChangeApplier
from infrahub.core.schema_change.staging.apply_admission import StagedApplyAdmission
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
from infrahub.core.schema_change.staging.apply_locks import StagedApplyLocks
from infrahub.core.schema_change.staging.apply_planner import StagedApplyPlanner
from infrahub.core.schema_change.staging.apply_recoverer import StagedApplyRecoverer
from infrahub.core.schema_change.staging.apply_state import StagedApplyStateReader
from infrahub.core.schema_change.staging.branch_reader import StoredBranchReader
from infrahub.core.schema_change.staging.calculation_submitter import StagedImpactCalculationSubmitter
from infrahub.core.schema_change.staging.calculator import StagedImpactCalculator
from infrahub.core.schema_change.staging.candidate_reader import StoredBranchStagingCandidateReader
from infrahub.core.schema_change.staging.data_change_checker import StagedDataChangeChecker
from infrahub.core.schema_change.staging.discarder import StagedSchemaChangeDiscarder
from infrahub.core.schema_change.staging.guard import StagedSchemaChangeGuard
from infrahub.core.schema_change.staging.impact_data_change_reader import StagedImpactDataChangeReader
from infrahub.core.schema_change.staging.operation_checker import StagedOperationChecker
from infrahub.core.schema_change.staging.recalculator import StagedImpactRecalculator
from infrahub.core.schema_change.staging.staged_schema import StagedSchemaProvider
from infrahub.core.schema_change.staging.stager import SchemaChangeStager
from infrahub.core.schema_change.version_resolver import SchemaChangeVersionResolver
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.constraint_merge import build_constraint_info_merger
from infrahub.core.validators.determiner import build_constraint_validator_determiner
from infrahub.locks.cleaner import StaleLockCleaner
from infrahub.proposed_change.open_reader import OpenProposedChangeReader
from infrahub.task_manager.flow_run.filters import FlowRunFilterBuilder
from infrahub.task_manager.flow_run.prefect_client import PrefectClientAdapter

if TYPE_CHECKING:
    from prefect.client.orchestration import PrefectClient

    from infrahub.branch.status_checker import BranchStatusChecker
    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.merge.before_merge_check import BeforeMergeCheck
    from infrahub.core.merge.schema_plan_builder import CurrentSchemaReader, SchemaChangesReader
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.migration_runner import SchemaUpdateMigrationRunner
    from infrahub.core.schema_change.application_runner import SchemaUpdateExecutor
    from infrahub.core.schema_change.before_merge.protocols import DataConstraintValidator, MergeConstraintReader
    from infrahub.core.schema_change.impact.branch_schema_reader import BranchRegistryReloader
    from infrahub.core.schema_change.protocols import (
        BranchDiffReader,
        BranchRegistrySchemaReader,
        BranchWriteChecker,
        MergeSchemaPlanSource,
        MigrationCounter,
        StagedApplyAnnouncer,
        StepValidator,
        StoredSchemaReader,
    )
    from infrahub.core.schema_change.replay.step_schema_saver import StepSchemaUpdateExecutor
    from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache
    from infrahub.database import InfrahubDatabase
    from infrahub.dependencies.component.registry import ComponentDependencyRegistry
    from infrahub.lock import InfrahubLockRegistry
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


def build_schema_replay_planner(*, unresolved_conflict_advice: str) -> SchemaReplayPlanner:
    """Build the planner of the steps of an operation.

    Args:
        unresolved_conflict_advice: What the user does about a conflict on a schema property that has no selection.

    """
    candidate_builder = build_schema_candidate_builder()
    target_namer = SchemaReplayTargetNamer(name_mover=SchemaOperationNameMover())
    refusal_writer = ReplayRefusalWriter()
    return SchemaReplayPlanner(
        side_reader=SchemaReplaySideReader(lineage_builder=SchemaNameLineageBuilder()),
        # An earlier decider wins where two decide the same operation or schema change.
        deciders=[
            AdditionDecider(
                applier=candidate_builder.applier,
                target_namer=target_namer,
                refusal_writer=refusal_writer,
            ),
            RemovalDecider(),
            RenameDecider(),
            TakenNameDecider(refusal_writer=refusal_writer),
            ConflictDecider(unresolved_conflict_advice=unresolved_conflict_advice),
            NumberPoolDecider(),
            KindReferenceDecider(),
            RenamedKindFieldDecider(),
        ],
        step_builder=SchemaReplayStepBuilder(
            candidate_builder=candidate_builder, target_namer=target_namer, refusal_writer=refusal_writer
        ),
    )


def build_renamed_field_change_detector(
    *, diff_reader: BranchDiffReader, refused_rename_sides: frozenset[ConflictSide]
) -> RenamedFieldChangeDetector:
    """Build the detector of the changed values of the fields that one side of an operation renamed.

    Args:
        refused_rename_sides: The sides whose rename of a field refuses the operation when the other side changed its
            value.

    """
    return RenamedFieldChangeDetector(
        diff_reader=diff_reader,
        lineage_builder=SchemaNameLineageBuilder(),
        refused_rename_sides=refused_rename_sides,
    )


def build_planned_kind_renames() -> PlannedKindRenames:
    return PlannedKindRenames(lineage_builder=SchemaNameLineageBuilder())


def build_renamed_kind_node_change_detector(
    *, db: InfrahubDatabase, default_branch_name: str, branch_changes: UncarriedNodeChanges
) -> RenamedKindNodeChangeDetector:
    """Build the detector of the changed nodes of the kinds that one side of an operation renamed.

    Args:
        branch_changes: The changes of the branch that refuse the operation when the default branch renamed the kind.

    """
    return RenamedKindNodeChangeDetector(
        node_change_reader=KindNodeChangeRepository(db=db, default_branch=default_branch_name),
        kind_renames=build_planned_kind_renames(),
        branch_changes=branch_changes,
    )


def build_schema_replay_step_runner(
    db: InfrahubDatabase,
    executor: StepSchemaUpdateExecutor,
    migration_runner: SchemaUpdateMigrationRunner,
    schema_manager: SchemaManager,
) -> SchemaReplayStepRunner:
    return SchemaReplayStepRunner(
        schema_saver=SchemaCandidateSaver(
            candidate_builder=build_schema_candidate_builder(), executor=executor, schema_manager=schema_manager
        ),
        step_migrator=StepMigrator(migration_runner=migration_runner),
        step_records=build_merge_application_repository(db=db),
    )


def build_schema_change_repository(db: InfrahubDatabase) -> SchemaChangeRepository:
    return SchemaChangeRepository(db=db, serializer=SchemaChangeRecordSerializer())


def build_stored_schema_changes_reader(db: InfrahubDatabase) -> StoredSchemaChangesReader:
    return StoredSchemaChangesReader(records=build_schema_change_repository(db=db))


def build_merge_schema_plan_builder(
    *,
    db: InfrahubDatabase,
    schema_reader: StoredSchemaReader,
    current_schemas: CurrentSchemaReader,
    schema_changes_reader: SchemaChangesReader,
    unresolved_conflict_advice: str,
) -> MergeSchemaPlanBuilder:
    """Build the component that plans the steps of an operation on a branch.

    Args:
        unresolved_conflict_advice: What the user does about a conflict on a schema property that has no selection.

    """
    return MergeSchemaPlanBuilder(
        current_schemas=current_schemas,
        schema_reader=schema_reader,
        schema_changes_reader=schema_changes_reader,
        selection_reader=SchemaConflictSelectionReader(db=db),
        planner=build_schema_replay_planner(unresolved_conflict_advice=unresolved_conflict_advice),
    )


def build_unstored_before_merge_check() -> UnstoredBeforeMergeCheck:
    return UnstoredBeforeMergeCheck(
        step_validator=PlannedStepValidator(
            validation_runner=StepValidationRunner(migration_validator=WorkflowMigrationValidator())
        )
    )


def build_merge_constraint_validator(
    *, db: InfrahubDatabase, source_branch: Branch, diff_repository: DiffRepository
) -> MergeConstraintValidator:
    return MergeConstraintValidator(
        branch=source_branch,
        diff_repository=diff_repository,
        determiner=build_constraint_validator_determiner(db=db, branch=source_branch),
        constraint_info_merger=build_constraint_info_merger(),
        migration_validator=WorkflowMigrationValidator(),
        kind_renames=build_planned_kind_renames(),
    )


async def build_before_merge_calculation_runner(
    *,
    db: InfrahubDatabase,
    source_branch: Branch,
    destination_branch: Branch,
    component_registry: ComponentDependencyRegistry,
    migration_counter: MigrationCounter,
    registry_reloader: BranchRegistryReloader,
) -> BeforeMergeCalculationRunner:
    diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=source_branch)
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=source_branch)
    schema_reader = await component_registry.get_component(DatabaseStoredSchemaReader, db=db, branch=source_branch)
    current_schemas = build_branch_schema_reader(
        db=db, schema_manager=registry.schema, lock_registry=lock.registry, registry_reloader=registry_reloader
    )
    plan_builder = build_merge_schema_plan_builder(
        db=db,
        schema_reader=schema_reader,
        current_schemas=current_schemas,
        schema_changes_reader=build_stored_schema_changes_reader(db=db),
        unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE,
    )
    constraint_validator = build_merge_constraint_validator(
        db=db, source_branch=source_branch, diff_repository=diff_repository
    )
    return BeforeMergeCalculationRunner(
        repository=build_before_merge_result_repository(db=db),
        lock_registry=lock.registry,
        lock_ttl_seconds=SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_TTL_SECONDS,
        current_schemas=current_schemas,
        diff_update_requester=BranchDiffUpdateRequester(diff_coordinator=diff_coordinator),
        diff_locker=DiffLocker(),
        source_branch=source_branch,
        destination_branch=destination_branch,
        reader=build_before_merge_reader(
            db=db,
            diff_repository=diff_repository,
            plan_builder=plan_builder,
            default_branch_name=destination_branch.name,
            constraint_reader=constraint_validator,
        ),
        node_id_reader=build_before_merge_node_id_reader(db=db, diff_repository=diff_repository),
        step_validator=build_before_merge_step_validator(
            before_merge_check=build_unstored_before_merge_check(), constraint_validator=constraint_validator
        ),
        migration_counter=build_before_merge_migration_counter(migration_counter=migration_counter),
        record_builder=BeforeMergeRecordBuilder(),
        clock=Timestamp,
    )


def build_before_merge_reader(
    *,
    db: InfrahubDatabase,
    diff_repository: DiffRepository,
    plan_builder: MergeSchemaPlanSource,
    default_branch_name: str,
    constraint_reader: MergeConstraintReader,
) -> BeforeMergeReader:
    return BeforeMergeReader(
        plan_builder=plan_builder,
        renamed_field_detector=build_renamed_field_change_detector(
            diff_reader=diff_repository, refused_rename_sides=frozenset(ConflictSide)
        ),
        renamed_kind_detector=build_renamed_kind_node_change_detector(
            db=db,
            default_branch_name=default_branch_name,
            branch_changes=ADDED_ATTRIBUTE_CHANGES,
        ),
        schema_changes=build_schema_change_repository(db=db),
        constraint_reader=constraint_reader,
        scope_resolver=MigrationNodeScopeResolver(db=db, diff_repository=diff_repository),
    )


def build_before_merge_node_id_reader(
    *, db: InfrahubDatabase, diff_repository: DiffRepository
) -> BeforeMergeNodeIdReader:
    return BeforeMergeNodeIdReader(
        scope_resolver=MigrationNodeScopeResolver(db=db, diff_repository=diff_repository),
        scope_selector=MigrationScopeSelector(),
    )


def build_before_merge_step_validator(
    *, before_merge_check: BeforeMergeCheck, constraint_validator: DataConstraintValidator
) -> BeforeMergeStepValidator:
    return BeforeMergeStepValidator(before_merge_check=before_merge_check, constraint_validator=constraint_validator)


def build_before_merge_migration_counter(migration_counter: MigrationCounter) -> BeforeMergeMigrationCounter:
    return BeforeMergeMigrationCounter(
        step_counter=build_planned_step_migration_counter(migration_counter=migration_counter),
        scope_selector=MigrationScopeSelector(),
    )


def build_before_merge_out_of_date_reader(
    *, db: InfrahubDatabase, default_branch_name: str
) -> BeforeMergeOutOfDateReader:
    return BeforeMergeOutOfDateReader(
        branch_reader=build_stored_branch_reader(db=db),
        versions=build_schema_change_repository(db=db),
        schema_source=registry.schema,
        selection_reader=SchemaConflictSelectionReader(db=db),
        default_branch_name=default_branch_name,
    )


def build_before_merge_data_change_reader(
    *, db: InfrahubDatabase, default_branch_name: str
) -> BeforeMergeDataChangeReader:
    return BeforeMergeDataChangeReader(
        db=db, default_branch_name=default_branch_name, edge_limit=SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT
    )


def build_before_merge_calculation_state_reader() -> BeforeMergeCalculationStateReader:
    return BeforeMergeCalculationStateReader(
        lock_registry=lock.registry,
        grace_period_seconds=config.SETTINGS.main.merge_failure_grace_period_seconds,
        clock=Timestamp,
    )


def build_before_merge_result_repository(db: InfrahubDatabase) -> BeforeMergeResultRepository:
    return BeforeMergeResultRepository(db=db, serializer=SchemaChangeRecordSerializer())


def build_before_merge_result_reader(db: InfrahubDatabase) -> BeforeMergeResultReader:
    """Bind the first result read and any confirmation to the same session."""
    return BeforeMergeResultReader(
        repository=build_before_merge_result_repository(db=db),
        state_reader=build_before_merge_calculation_state_reader(),
    )


def build_before_merge_result_requester(
    *, db: InfrahubDatabase, workflow: InfrahubWorkflow, prefect_client: PrefectClient, context: InfrahubContext
) -> BeforeMergeResultRequester:
    """Build a requester with the caller's workflow context and task manager connection."""
    return BeforeMergeResultRequester(
        branch_reader=build_stored_branch_reader(db=db),
        merge_task_finder=PrefectBranchMergeTaskFinder(
            client=PrefectClientAdapter(client=prefect_client), filter_builder=FlowRunFilterBuilder()
        ),
        state_reader=build_before_merge_calculation_state_reader(),
        repository=build_before_merge_result_repository(db=db),
        proposed_change_source=OpenProposedChangeReader(db=db, node_manager=NodeManager),
        workflow=workflow,
        context=context,
        clock=Timestamp,
    )


def build_schema_change_impact_repository(db: InfrahubDatabase) -> SchemaChangeImpactRepository:
    return SchemaChangeImpactRepository(db=db, serializer=SchemaChangeRecordSerializer())


def build_merge_application_repository(db: InfrahubDatabase) -> MergeApplicationRepository:
    return MergeApplicationRepository(
        db=db,
        serializer=SchemaChangeRecordSerializer(),
        scope=ApplicationScope(
            application_type=SchemaChangeApplicationType.MERGE,
            branch_property=ApplicationBranchProperty.SOURCE_BRANCH,
        ),
    )


def build_rebase_application_repository(db: InfrahubDatabase) -> MergeApplicationRepository:
    return MergeApplicationRepository(
        db=db,
        serializer=SchemaChangeRecordSerializer(),
        scope=ApplicationScope(
            application_type=SchemaChangeApplicationType.REBASE,
            branch_property=ApplicationBranchProperty.TARGET_BRANCH,
        ),
    )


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


def build_planned_step_migration_counter(migration_counter: MigrationCounter) -> PlannedStepMigrationCounter:
    return PlannedStepMigrationCounter(
        migration_counter=migration_counter, dependency_detector=MigrationCountDependencyDetector()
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
        planner=build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE),
        step_validator=PlannedStepValidator(validation_runner=validation_runner),
        migration_counter=build_planned_step_migration_counter(migration_counter=migration_counter),
        lock_registry=lock_registry,
        lock_ttl_seconds=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS,
        impact_check_interval_seconds=SCHEMA_CHANGE_STAGED_IMPACT_CHECK_INTERVAL_SECONDS,
        default_branch_name=default_branch_name,
    )


def build_staged_impact_calculation_submitter(
    db: InfrahubDatabase, workflow: InfrahubWorkflow
) -> StagedImpactCalculationSubmitter:
    return StagedImpactCalculationSubmitter(workflow=workflow, impacts=build_schema_change_impact_repository(db=db))


def build_staged_apply_state_reader(cache: InfrahubCache, worker_liveness: WorkerLiveness) -> StagedApplyStateReader:
    return StagedApplyStateReader(
        cache=cache,
        worker_liveness=worker_liveness,
        grace_period_seconds=config.SETTINGS.main.merge_failure_grace_period_seconds,
        lock_namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE,
    )


def build_staged_apply_gate(
    db: InfrahubDatabase, cache: InfrahubCache, worker_liveness: WorkerLiveness
) -> StagedApplyGate:
    return StagedApplyGate(
        schema_changes=build_schema_change_repository(db=db),
        apply_state_reader=build_staged_apply_state_reader(cache=cache, worker_liveness=worker_liveness),
        clock=Timestamp,
    )


def build_staged_schema_change_discarder(
    db: InfrahubDatabase, cache: InfrahubCache, worker_liveness: WorkerLiveness
) -> StagedSchemaChangeDiscarder:
    return StagedSchemaChangeDiscarder(
        gate=build_staged_apply_gate(db=db, cache=cache, worker_liveness=worker_liveness),
        store=build_schema_change_repository(db=db),
    )


def build_staged_impact_recalculator(
    db: InfrahubDatabase, workflow: InfrahubWorkflow, cache: InfrahubCache, worker_liveness: WorkerLiveness
) -> StagedImpactRecalculator:
    return StagedImpactRecalculator(
        gate=build_staged_apply_gate(db=db, cache=cache, worker_liveness=worker_liveness),
        submitter=build_staged_impact_calculation_submitter(db=db, workflow=workflow),
    )


def build_staged_schema_change_guard(db: InfrahubDatabase) -> StagedSchemaChangeGuard:
    return StagedSchemaChangeGuard(schema_changes=build_schema_change_repository(db=db))


def build_staged_schema_provider(
    *,
    db: InfrahubDatabase,
    schema_manager: SchemaManager,
    lock_registry: InfrahubLockRegistry,
    registry_reloader: BranchRegistryReloader,
    default_branch_name: str,
    cache: StagedSchemaCache,
    infrahub_cache: InfrahubCache,
    worker_liveness: WorkerLiveness,
) -> StagedSchemaProvider:
    return StagedSchemaProvider(
        versions=build_schema_change_repository(db=db),
        gate=build_staged_apply_gate(db=db, cache=infrahub_cache, worker_liveness=worker_liveness),
        schema_reader=build_branch_schema_reader(
            db=db, schema_manager=schema_manager, lock_registry=lock_registry, registry_reloader=registry_reloader
        ),
        operation_checker=StagedOperationChecker(applier=SchemaChangeApplier(processor=SavedSchemaProcessor())),
        cache=cache,
        default_branch_name=default_branch_name,
    )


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
            gate=build_staged_apply_gate(db=db, cache=cache, worker_liveness=worker_liveness),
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
        clock=Timestamp,
    )


def build_staged_apply_recoverer(
    db: InfrahubDatabase, schema_manager: SchemaManager, cache: InfrahubCache, worker_liveness: WorkerLiveness
) -> StagedApplyRecoverer:
    return StagedApplyRecoverer(
        repository=build_schema_change_repository(db=db),
        state_reader=build_staged_apply_state_reader(cache=cache, worker_liveness=worker_liveness),
        branch_reader=build_stored_branch_reader(db=db),
        rollbacker=GraphRollbacker(db=db),
        schema_realigner=DestinationSchemaRealigner(
            db=db, schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=schema_manager)
        ),
        lock_cleaner=StaleLockCleaner(cache=cache, worker_liveness=worker_liveness),
        clock=Timestamp,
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
