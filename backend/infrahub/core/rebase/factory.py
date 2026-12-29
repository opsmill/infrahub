from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from infrahub import config, lock
from infrahub.core.diff.diff_locker import DiffLocker
from infrahub.core.diff.merger.exclusion_plan import MergeExclusionPlanBuilder
from infrahub.core.diff.update_requester import BranchDiffUpdateRequester
from infrahub.core.merge.application_closer import MergeApplicationCloser
from infrahub.core.merge.operation_branches import OperationBranches
from infrahub.core.merge.rollback_handler import MergeRollbackHandler
from infrahub.core.merge.schema_gate import MergeSchemaGate
from infrahub.core.merge.schema_realigner import DestinationSchemaRealigner
from infrahub.core.merge.schema_step_applier import MergeSchemaStepApplier
from infrahub.core.merge.steps_final_check import MergeFinalCheck
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.migrations.schema.node_scope import MigrationNodeScopeResolver
from infrahub.core.rebase.branched_from_mover import BranchedFromMover
from infrahub.core.rebase.completion import RebaseCompletion
from infrahub.core.rebase.conflict_gate import RebaseConflictGate
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE, REBASE_EDGE_BATCH_SIZE
from infrahub.core.rebase.current_schema_reader import StoredHashSchemaReader
from infrahub.core.rebase.deletion_guard import BranchDeletionGuard, DeletionBranchRefresher
from infrahub.core.rebase.final_check import RebaseFinalCheck
from infrahub.core.rebase.gate import RebaseGate
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.rebase.orchestrator import RebaseOrchestrator
from infrahub.core.rebase.owner_list_resolution_reader import DiffOwnerListResolutionReader
from infrahub.core.rebase.rebase_locker import RebaseLocker
from infrahub.core.rebase.refusals import (
    REBASE_DETAILS_NOT_SAVED_ADVICE,
    REBASE_REFUSED_BY_VALIDATIONS_ADVICE,
    REBASE_UNRESOLVED_CONFLICT_ADVICE,
    refuse_rebase_for_data_constraints,
)
from infrahub.core.rebase.replaced_kind_deleter import ReplacedKindDeleter
from infrahub.core.rebase.rollback_parts import RebaseGraphReverter, RebaseStateRestorer
from infrahub.core.rebase.schema_before_rebase_reader import SchemaBeforeRebaseReader
from infrahub.core.rebase.schema_difference_saver import DatabaseStoredSchemaStore, SchemaDifferenceSaver
from infrahub.core.rebase.schema_vertex_metadata import NoSchemaVertexMetadataStore
from infrahub.core.rebase.scope_resolver import RebaseScopeResolver
from infrahub.core.rebase.staged_reader import NoStagedSchemaChangeReader
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.rebase.step_migrator import RebaseStepMigrator
from infrahub.core.rebase.stopped_rebase_ender import StoppedRebaseEnder
from infrahub.core.rebase.stopped_rebase_scanner import StoppedRebaseScanner
from infrahub.core.rebase.stored_schema_updater import StoredSchemaUpdater
from infrahub.core.rebase.upgrade_schema_changes import UpgradeSchemaChangesReader
from infrahub.core.rebase.validation_recorder import RebaseValidationRecorder
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema_change.before_merge.reader import BeforeMergeReader
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_RECORDS_GRAPH_VERSION
from infrahub.core.schema_change.difference_builder import SchemaDifferenceOperationBuilder
from infrahub.core.schema_change.factory import (
    build_before_merge_step_validator,
    build_merge_constraint_validator,
    build_merge_schema_plan_builder,
    build_rebase_application_repository,
    build_renamed_field_change_detector,
    build_renamed_kind_node_change_detector,
    build_schema_change_repository,
    build_staged_apply_gate,
    build_stored_schema_changes_reader,
    build_unstored_before_merge_check,
)
from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide
from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineageBuilder
from infrahub.core.schema_change.replay.renamed_kind_node_detector import EVERY_NODE_CHANGE
from infrahub.core.schema_change.replay.step_runner import SchemaReplayStepRunner
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner, WorkflowMigrationValidator
from infrahub.core.schema_change.schema_processor import SavedSchemaProcessor
from infrahub.core.schema_change.staging.apply_state import StagedApplyStateReader
from infrahub.core.timestamp import Timestamp
from infrahub.locks.cleaner import StaleLockCleaner

if TYPE_CHECKING:
    from collections.abc import Sequence
    from logging import Logger, LoggerAdapter

    from infrahub.core.branch import Branch
    from infrahub.core.diff.coordinator import DiffCoordinator
    from infrahub.core.diff.repository.repository import DiffRepository
    from infrahub.core.rebase.protocols import (
        BranchChangesReader,
        BranchRefreshAnnouncer,
        BranchRefresher,
        GraphRebaser,
        RebaseStateStore,
    )
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema_change.protocols import MergeApplicationStore
    from infrahub.database import InfrahubDatabase
    from infrahub.lock import InfrahubLockRegistry
    from infrahub.services.adapters.cache import InfrahubCache
    from infrahub.services.adapters.workflow import InfrahubWorkflow
    from infrahub.services.protocols import WorkerLiveness


def build_rebase_gate(*, cache: InfrahubCache, worker_liveness: WorkerLiveness) -> RebaseGate:
    """Build the gate of a request on a branch, with the grace period of the settings.

    Args:
        cache: The cache that holds the locks of the workers.
        worker_liveness: Tells which workers are active.

    """
    return _build_rebase_gate(
        cache=cache,
        worker_liveness=worker_liveness,
        grace_period_seconds=config.SETTINGS.main.merge_failure_grace_period_seconds,
    )


def build_branch_deletion_guard(
    *, db: InfrahubDatabase, cache: InfrahubCache, worker_liveness: WorkerLiveness
) -> BranchDeletionGuard:
    """Build the guard that keeps the deletion of a branch from running beside a rebase of the branch.

    The grace period of the settings tells how long a rebase reads as running after it started.

    Args:
        db: The database session that reads the branch again once the rebase lock is taken.
        cache: The cache that holds the locks of the workers.
        worker_liveness: Tells which workers are active.

    """
    return BranchDeletionGuard(
        rebase_gate=build_rebase_gate(cache=cache, worker_liveness=worker_liveness),
        rebase_locker=_build_rebase_locker(
            lock_cleaner=StaleLockCleaner(cache=cache, worker_liveness=worker_liveness),
            branch_refresher=DeletionBranchRefresher(db=db),
        ),
    )


def build_stopped_rebase_ender(
    *,
    db: InfrahubDatabase,
    cache: InfrahubCache,
    worker_liveness: WorkerLiveness,
    grace_period_seconds: int,
    refresh_announcer: BranchRefreshAnnouncer,
) -> StoppedRebaseEnder:
    """Build the component that ends a rebase whose worker stopped.

    Args:
        db: A database session that is not in a transaction, because the passes over the edges of a branch commit in
            batches.
        cache: The cache that holds the locks of the workers.
        worker_liveness: Tells which workers are active.
        grace_period_seconds: How long a rebase reads as running after it started, whatever holds its lock.
        refresh_announcer: Tells the other workers that the status of a branch changed.

    """
    lock_cleaner = StaleLockCleaner(cache=cache, worker_liveness=worker_liveness)
    state_store = RebaseBranchStateStore(db=db, branch_registry=registry)
    return _build_stopped_rebase_ender(
        db=db,
        rebase_gate=_build_rebase_gate(
            cache=cache, worker_liveness=worker_liveness, grace_period_seconds=grace_period_seconds
        ),
        rebase_locker=_build_rebase_locker(lock_cleaner=lock_cleaner, branch_refresher=state_store),
        lock_cleaner=lock_cleaner,
        refresh_announcer=refresh_announcer,
        graph_rebaser=BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE),
        state_store=state_store,
        merge_applications=build_rebase_application_repository(db=db),
        log=None,
    )


def build_stopped_rebase_scanner(
    *,
    db: InfrahubDatabase,
    cache: InfrahubCache,
    worker_liveness: WorkerLiveness,
    grace_period_seconds: int,
    workflow: InfrahubWorkflow,
    log: Logger | LoggerAdapter[Logger],
) -> StoppedRebaseScanner:
    """Build the component that submits the end of each rebase whose worker stopped.

    Args:
        db: The database session that reads the branches.
        cache: The cache that holds the locks of the workers.
        worker_liveness: Tells which workers are active.
        grace_period_seconds: How long a rebase reads as running after it started, whatever holds its lock.
        workflow: Submits the task that ends one stopped rebase.
        log: The logger of the flow that runs the scan.

    """
    return StoppedRebaseScanner(
        state_store=RebaseBranchStateStore(db=db, branch_registry=registry),
        rebase_gate=_build_rebase_gate(
            cache=cache, worker_liveness=worker_liveness, grace_period_seconds=grace_period_seconds
        ),
        workflow=workflow,
        log=log,
    )


def build_rebase_orchestrator(
    *,
    db: InfrahubDatabase,
    branch: Branch,
    default_branch: Branch,
    cache: InfrahubCache,
    worker_liveness: WorkerLiveness,
    grace_period_seconds: int,
    global_locks_to_clear: Sequence[str],
    diff_repository: DiffRepository,
    diff_coordinator: DiffCoordinator,
    refresh_announcer: BranchRefreshAnnouncer,
    branch_changes_reader: BranchChangesReader,
    log: Logger | LoggerAdapter[Logger],
) -> RebaseOrchestrator:
    """Build the orchestrator of the rebase of one branch on the default branch.

    The migrations of the rebase run in the process that runs the rebase, so they stop when the rebase stops.

    Args:
        db: A database session that is not in a transaction, because the passes over the edges of the branch commit
            in batches.
        branch: The branch to rebase. The rebase changes and saves this object.
        default_branch: The branch that the rebase reads the changes of.
        cache: The cache that holds the locks of the workers.
        worker_liveness: Tells which workers are active, for the holder of a lock of a rebase and of an apply of a
            staged schema change.
        grace_period_seconds: How long an earlier rebase of the branch reads as running after it started, whatever
            holds its lock. A rebase that an upgrade runs gives 0.
        global_locks_to_clear: The names of the global locks that the rebase deletes before it starts, when their
            holder is not an active worker. A rebase that an upgrade runs gives them, because no worker then runs the
            task that deletes the locks of a stopped worker.
        diff_repository: Reads the stored diff of the branch.
        diff_coordinator: Updates the diff of the branch.
        refresh_announcer: Tells the other workers that the status of the branch changed.
        branch_changes_reader: Reads the changes of the branch that the events of the rebase describe.
        log: The logger of the flow that runs the rebase.

    """
    graph_rebaser = BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE)
    state_store = RebaseBranchStateStore(db=db, branch_registry=registry)
    merge_applications = build_rebase_application_repository(db=db)
    lock_cleaner = StaleLockCleaner(cache=cache, worker_liveness=worker_liveness)
    rebase_gate = _build_rebase_gate(
        cache=cache, worker_liveness=worker_liveness, grace_period_seconds=grace_period_seconds
    )
    rebase_locker = _build_rebase_locker(lock_cleaner=lock_cleaner, branch_refresher=state_store)
    return RebaseOrchestrator(
        branch=branch,
        default_branch=default_branch,
        apply_gate=build_staged_apply_gate(db=db, cache=cache, worker_liveness=worker_liveness),
        rebase_gate=rebase_gate,
        rebase_locker=rebase_locker,
        stopped_rebase_ender=_build_stopped_rebase_ender(
            db=db,
            rebase_gate=rebase_gate,
            rebase_locker=rebase_locker,
            lock_cleaner=lock_cleaner,
            refresh_announcer=refresh_announcer,
            graph_rebaser=graph_rebaser,
            state_store=state_store,
            merge_applications=merge_applications,
            log=log,
        ),
        lock_cleaner=lock_cleaner,
        global_locks_to_clear=global_locks_to_clear,
        lock_registry=lock.registry,
        diff_locker=DiffLocker(),
        state_store=state_store,
        refresh_announcer=refresh_announcer,
        diff_update_requester=BranchDiffUpdateRequester(diff_coordinator=diff_coordinator),
        diff_reader=diff_repository,
        branch_changes_reader=branch_changes_reader,
        merge_applications=merge_applications,
        schema_gate=build_rebase_schema_gate(
            db=db,
            branch=branch,
            default_branch=default_branch,
            diff_repository=diff_repository,
            schema_manager=registry.schema,
        ),
        build_step_applier=partial(
            build_rebase_step_applier,
            db=db,
            branch=branch,
            default_branch=default_branch,
            diff_repository=diff_repository,
            schema_manager=registry.schema,
            lock_registry=lock.registry,
        ),
        schema_manager=registry.schema,
        lineage_builder=SchemaNameLineageBuilder(),
        graph_rebaser=graph_rebaser,
        branched_from_mover=BranchedFromMover(
            db=db,
            default_branch=default_branch,
            owner_list_resolution_reader=DiffOwnerListResolutionReader(
                diff_reader=diff_repository,
                schema_manager=registry.schema,
                exclusion_plan_builder=MergeExclusionPlanBuilder(),
            ),
            log=log,
        ),
        replaced_kind_deleter=ReplacedKindDeleter(
            schema_store=DatabaseStoredSchemaStore(db=db, schema_manager=registry.schema)
        ),
        clock=Timestamp,
        log=log,
    )


def build_rebase_schema_gate(
    *,
    db: InfrahubDatabase,
    branch: Branch,
    default_branch: Branch,
    diff_repository: DiffRepository,
    schema_manager: SchemaManager,
) -> MergeSchemaGate:
    """Build the gate that plans the steps of a rebase, checks them, and stores the application of the rebase.

    Args:
        branch: The branch to rebase, which the rebase has not moved when the gate checks it.
        diff_repository: Reads the stored diff of the branch.

    """
    constraint_validator = build_merge_constraint_validator(
        db=db, source_branch=branch, diff_repository=diff_repository
    )
    records = build_rebase_application_repository(db=db)
    schema_reader = DatabaseStoredSchemaReader(db=db, schema_manager=schema_manager)
    return MergeSchemaGate(
        reader=BeforeMergeReader(
            plan_builder=build_merge_schema_plan_builder(
                db=db,
                schema_reader=schema_reader,
                current_schemas=StoredHashSchemaReader(
                    db=db, schema_manager=schema_manager, schema_reader=schema_reader
                ),
                schema_changes_reader=UpgradeSchemaChangesReader(
                    stored_schema_changes_reader=build_stored_schema_changes_reader(db=db),
                    schema_reader=schema_reader,
                    difference_builder=SchemaDifferenceOperationBuilder(operation_builder=SchemaOperationBuilder()),
                    records_graph_version=SCHEMA_CHANGE_RECORDS_GRAPH_VERSION,
                ),
                unresolved_conflict_advice=REBASE_UNRESOLVED_CONFLICT_ADVICE,
            ),
            # The conflict rule of a rebase decides on a value whose attribute the branch renamed.
            renamed_field_detector=build_renamed_field_change_detector(
                diff_reader=diff_repository, refused_rename_sides=frozenset({ConflictSide.DEFAULT_BRANCH})
            ),
            renamed_kind_detector=build_renamed_kind_node_change_detector(
                db=db, default_branch_name=default_branch.name, branch_changes=EVERY_NODE_CHANGE
            ),
            schema_changes=NoStagedSchemaChangeReader(),
            constraint_reader=constraint_validator,
            scope_resolver=MigrationNodeScopeResolver(db=db, diff_repository=diff_repository),
        ),
        step_validator=build_before_merge_step_validator(
            before_merge_check=build_unstored_before_merge_check(), constraint_validator=constraint_validator
        ),
        validation_recorder=RebaseValidationRecorder(records=records),
        conflict_gate=RebaseConflictGate(conflict_reader=diff_repository),
        records=records,
        branches=OperationBranches(source=default_branch, target=branch),
        validations_advice=REBASE_REFUSED_BY_VALIDATIONS_ADVICE,
        details_not_saved_advice=REBASE_DETAILS_NOT_SAVED_ADVICE,
        data_constraints_refusal=refuse_rebase_for_data_constraints,
    )


def build_rebase_step_applier(
    *,
    db: InfrahubDatabase,
    branch: Branch,
    default_branch: Branch,
    branched_from: Timestamp,
    diff_repository: DiffRepository,
    schema_manager: SchemaManager,
    lock_registry: InfrahubLockRegistry,
) -> MergeSchemaStepApplier:
    """Build the component that runs the steps of a rebase on the branch once the branch has moved.

    The migrations of the steps run in the process that runs the rebase, so they stop when the rebase stops.

    Args:
        db: A database session that is not in a transaction, because the completion of the rebase opens its own.
        branch: The branch to rebase, whose `branched_from` is the rebase time when the steps run.
        branched_from: The `branched_from` of the branch from before the rebase.
        diff_repository: Reads the stored diff of the branch.

    """
    records = build_rebase_application_repository(db=db)
    step_migrator = RebaseStepMigrator(migration_runner=_build_migration_runner(db=db), schema_manager=schema_manager)
    return MergeSchemaStepApplier(
        step_runner=SchemaReplayStepRunner(
            schema_saver=SchemaDifferenceSaver(
                schema_store=DatabaseStoredSchemaStore(db=db, schema_manager=schema_manager),
                schema_updater=StoredSchemaUpdater(),
                step_migrator=step_migrator,
            ),
            step_migrator=step_migrator,
            step_records=records,
        ),
        scope_resolver=RebaseScopeResolver(
            scope_resolver=MigrationNodeScopeResolver(db=db, diff_repository=diff_repository),
            branched_from=branched_from,
        ),
        records=records,
        metadata_store=NoSchemaVertexMetadataStore(),
        final_check=RebaseFinalCheck(
            schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=schema_manager),
            schema_processor=SavedSchemaProcessor(),
            schema_comparer=SchemaCandidateComparer(),
            schema_manager=schema_manager,
            branch=branch,
            data_check=MergeFinalCheck(
                validation_runner=StepValidationRunner(migration_validator=WorkflowMigrationValidator()),
                records=records,
                schema_manager=schema_manager,
                target_branch=branch,
            ),
        ),
        completion=RebaseCompletion(
            db=db,
            lock_registry=lock_registry,
            branch=branch,
            default_branch=default_branch,
        ),
        schema_manager=schema_manager,
        branches=OperationBranches(source=default_branch, target=branch),
        clock=Timestamp,
    )


def build_rebase_rollback_handler(
    *,
    db: InfrahubDatabase,
    branch: Branch,
    branched_from: Timestamp,
    graph_rebaser: GraphRebaser,
    state_store: RebaseStateStore,
    schema_manager: SchemaManager,
    log: Logger | LoggerAdapter[Logger] | None,
) -> MergeRollbackHandler:
    """Build the component that reverts a rebase of the branch and closes its application.

    Args:
        branched_from: The `branched_from` of the branch from before the rebase. The handler loads the schema of the
            branch at that time before it restores the property on the branch.
        log: The logger of the flow that runs the rebase, or none for the logger of the server.

    """
    return MergeRollbackHandler(
        target_branch=branch,
        graph_reverter=RebaseGraphReverter(
            rollbacker=GraphRollbacker(db=db), graph_rebaser=graph_rebaser, branch=branch
        ),
        schema_manager=schema_manager,
        schema_realigner=DestinationSchemaRealigner(
            db=db,
            schema_reader=SchemaBeforeRebaseReader(
                schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=schema_manager),
                branched_from=branched_from,
            ),
        ),
        application_closer=MergeApplicationCloser(merge_applications=build_rebase_application_repository(db=db)),
        state_restorer=RebaseStateRestorer(state_store=state_store, branch=branch),
        logger=log,
    )


def _build_stopped_rebase_ender(
    *,
    db: InfrahubDatabase,
    rebase_gate: RebaseGate,
    rebase_locker: RebaseLocker,
    lock_cleaner: StaleLockCleaner,
    refresh_announcer: BranchRefreshAnnouncer,
    graph_rebaser: GraphRebaser,
    state_store: RebaseStateStore,
    merge_applications: MergeApplicationStore,
    log: Logger | LoggerAdapter[Logger] | None,
) -> StoppedRebaseEnder:
    return StoppedRebaseEnder(
        rebase_gate=rebase_gate,
        rebase_locker=rebase_locker,
        lock_cleaner=lock_cleaner,
        lock_registry=lock.registry,
        diff_locker=DiffLocker(),
        default_branch_name=registry.default_branch,
        refresh_announcer=refresh_announcer,
        graph_rebaser=graph_rebaser,
        state_store=state_store,
        merge_applications=merge_applications,
        build_rollback_handler=partial(
            build_rebase_rollback_handler,
            db=db,
            graph_rebaser=graph_rebaser,
            state_store=state_store,
            schema_manager=registry.schema,
            log=log,
        ),
        schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema),
        schema_manager=registry.schema,
    )


def _build_migration_runner(*, db: InfrahubDatabase) -> SchemaUpdateMigrationRunner:
    return SchemaUpdateMigrationRunner(
        executor=MigrationExecutor.DIRECT, record_store=build_schema_change_repository(db=db)
    )


def _build_rebase_gate(
    *, cache: InfrahubCache, worker_liveness: WorkerLiveness, grace_period_seconds: int
) -> RebaseGate:
    return RebaseGate(
        state_reader=StagedApplyStateReader(
            cache=cache,
            worker_liveness=worker_liveness,
            grace_period_seconds=grace_period_seconds,
            lock_namespace=BRANCH_REBASE_LOCK_NAMESPACE,
        ),
        clock=Timestamp,
    )


def _build_rebase_locker(*, lock_cleaner: StaleLockCleaner, branch_refresher: BranchRefresher) -> RebaseLocker:
    return RebaseLocker(lock_cleaner=lock_cleaner, lock_registry=lock.registry, branch_refresher=branch_refresher)
