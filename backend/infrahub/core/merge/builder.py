from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING

from infrahub import lock
from infrahub.core.changelog.builder import build_diff_changelog_collector
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.diff_locker import DiffLocker
from infrahub.core.diff.ipam_diff_parser import IpamDiffParser
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.diff.summary_cache import DiffSummaryCache
from infrahub.core.diff.summary_serializer import DiffSummarySerializer
from infrahub.core.merge.schema_plan_builder import MergeRegistrySchemaReader
from infrahub.core.migrations.schema.node_scope import MigrationNodeScopeResolver
from infrahub.core.regeneration.impact import FieldLevelImpactResolver
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator
from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecordBuilder
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_IMPACT_COUNT_CONCURRENCY
from infrahub.core.schema_change.factory import (
    build_before_merge_migration_counter,
    build_before_merge_node_id_reader,
    build_before_merge_reader,
    build_before_merge_result_repository,
    build_before_merge_step_validator,
    build_merge_application_repository,
    build_merge_constraint_validator,
    build_merge_schema_plan_builder,
    build_schema_change_repository,
    build_schema_change_version_resolver,
    build_schema_replay_step_runner,
    build_staged_schema_change_guard,
    build_stored_schema_changes_reader,
    build_unstored_before_merge_check,
)
from infrahub.core.schema_change.impact.migration_counter import MigrationImpactCounter
from infrahub.core.schema_change.replay.deciders.conflict import MERGE_UNRESOLVED_CONFLICT_ADVICE
from infrahub.core.schema_change.replay.validation_runner import StepValidationRunner, WorkflowMigrationValidator
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import MERGE_DETAILS_NOT_SAVED_ADVICE, ValidationError
from infrahub.git.sync_status import RepositoryBranchSyncStatusReader
from infrahub.git.writeback.constants import NARROWED_HOLD_MAX_BYTES, NARROWED_HOLD_TTL_SECONDS
from infrahub.git.writeback.store import WritebackIntentStore
from infrahub.log import get_logger
from infrahub.profiles.replay import ProfileReplayRefresher
from infrahub.workers.dependencies import get_cache, get_client, get_event_service, get_workflow

from .application_closer import MergeApplicationCloser
from .gate_validation_recorder import MergeValidationRecorder
from .graph_merger import GraphMerger
from .operation_branches import OperationBranches
from .orchestrator import BranchMergeOrchestrator
from .post_merge import PostMergeDispatcher
from .python_target_sources import build_python_target_resolver
from .recompute_coalescing import CoalescedRecomputeSubmitter
from .regeneration_barrier import NarrowedHoldCache, RegenerationBarrier
from .regeneration_dispatcher import PostMergeRegenerationDispatcher
from .regeneration_release import HeldDefinitionResolver, HeldRegenerationReleaser
from .repository_import_guard import RepositoryImportGuard
from .repository_merge_dispatcher import RepositoryMergeDispatcher
from .rollback_handler import MergeRollbackHandler
from .schema_gate import MERGE_REFUSED_BY_VALIDATIONS_ADVICE, MergeSchemaGate, refuse_merge_for_data_constraints
from .schema_realigner import DestinationSchemaRealigner
from .schema_step_applier import MergeSchemaStepApplier
from .schema_vertex_metadata import SchemaVertexMetadataRepository
from .selective_regen.definition_selector.artifact_selector import ArtifactSelector
from .selective_regen.definition_selector.check_selector import CheckSelector
from .selective_regen.definition_selector.generator_selector import GeneratorSelector
from .selective_regen.gate import DefinitionGate
from .selective_regen.generator_output import GeneratorCascadeOutput, GeneratorTrackingGroupDiffCapturer
from .selective_regen.orchestrator import build_merge_selective_regeneration
from .start_gate import MergeStartGate
from .state_restorer import MergeStateRestorer
from .steps_completion import MergeCompletion
from .steps_final_check import MergeFinalCheck
from .stored_schema_reader import DatabaseStoredSchemaReader
from .write_blocker import MergeWriteBlocker

if TYPE_CHECKING:
    from logging import Logger, LoggerAdapter

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema_change.replay.step_runner import SchemaReplayStepRunner
    from infrahub.database import InfrahubDatabase
    from infrahub.git.writeback.ports import DeliveryStatePort
    from infrahub.lock import InfrahubLockRegistry
    from infrahub.services.adapters.workflow import InfrahubWorkflow

    from .before_merge_check import BeforeMergeCheck
    from .conflict_gate import DataConflictGate
    from .schema_plan_builder import MergeSchemaPlanBuilder


def build_repository_import_guard(*, db: InfrahubDatabase) -> RepositoryImportGuard:
    return RepositoryImportGuard(status_reader=RepositoryBranchSyncStatusReader(db=db))


def build_merge_schema_gate(
    *,
    db: InfrahubDatabase,
    plan_builder: MergeSchemaPlanBuilder,
    diff_repository: DiffRepository,
    conflict_gate: DataConflictGate,
    before_merge_check: BeforeMergeCheck,
    branches: OperationBranches,
) -> MergeSchemaGate:
    constraint_validator = build_merge_constraint_validator(
        db=db, source_branch=branches.user_branch, diff_repository=diff_repository
    )
    return MergeSchemaGate(
        reader=build_before_merge_reader(
            db=db,
            diff_repository=diff_repository,
            plan_builder=plan_builder,
            default_branch_name=branches.default_branch.name,
            constraint_reader=constraint_validator,
        ),
        step_validator=build_before_merge_step_validator(
            before_merge_check=before_merge_check, constraint_validator=constraint_validator
        ),
        validation_recorder=MergeValidationRecorder(
            node_id_reader=build_before_merge_node_id_reader(db=db, diff_repository=diff_repository),
            migration_counter=build_before_merge_migration_counter(
                migration_counter=MigrationImpactCounter(
                    database=db, concurrency=SCHEMA_CHANGE_IMPACT_COUNT_CONCURRENCY
                )
            ),
            record_builder=BeforeMergeRecordBuilder(),
            result_store=build_before_merge_result_repository(db=db),
        ),
        conflict_gate=conflict_gate,
        records=build_merge_application_repository(db=db),
        branches=branches,
        validations_advice=MERGE_REFUSED_BY_VALIDATIONS_ADVICE,
        details_not_saved_advice=MERGE_DETAILS_NOT_SAVED_ADVICE,
        data_constraints_refusal=refuse_merge_for_data_constraints,
    )


def build_merge_schema_step_applier(
    *,
    db: InfrahubDatabase,
    diff_repository: DiffRepository,
    step_runner: SchemaReplayStepRunner,
    lock_registry: InfrahubLockRegistry,
    schema_manager: SchemaManager,
    branches: OperationBranches,
) -> MergeSchemaStepApplier:
    records = build_merge_application_repository(db=db)
    return MergeSchemaStepApplier(
        step_runner=step_runner,
        scope_resolver=MigrationNodeScopeResolver(db=db, diff_repository=diff_repository),
        records=records,
        metadata_store=SchemaVertexMetadataRepository(db=db),
        final_check=MergeFinalCheck(
            validation_runner=StepValidationRunner(migration_validator=WorkflowMigrationValidator()),
            records=records,
            schema_manager=schema_manager,
            target_branch=branches.target,
        ),
        completion=MergeCompletion(
            records=records,
            version_resolver=build_schema_change_version_resolver(
                db=db, default_branch_name=branches.default_branch.name
            ),
            lock_registry=lock_registry,
            target_branch=branches.target,
        ),
        schema_manager=schema_manager,
        branches=branches,
        clock=Timestamp,
    )


async def build_branch_merge_orchestrator(
    *,
    db: InfrahubDatabase,
    source_branch: Branch,
    destination_branch: Branch,
    conflict_gate: DataConflictGate,
    logger: Logger | LoggerAdapter[Logger] | None = None,
) -> BranchMergeOrchestrator:
    """Wire a fully-injected branch merge orchestrator for a single merge of the source branch.

    When invoked inside a Prefect flow, pass the flow-run logger so it is used through the whole merge.

    Args:
        conflict_gate: Refuses the merge for the conflicts of the diff that the entry point of the merge does not
            accept.

    Raises:
        ValidationError: When the two branches are the same one.
        ValueError: When not exactly one of the two branches is the default branch.

    """
    if source_branch.name == destination_branch.name:
        raise ValidationError(f"Unable to merge the branch '{source_branch.name}' into itself")
    branches = OperationBranches(source=source_branch, target=destination_branch)

    component_registry = get_component_registry()
    workflow = get_workflow()
    event_service = await get_event_service()
    cache = await get_cache()
    merge_write_blocker = MergeWriteBlocker(cache=cache)
    merge_applications = build_merge_application_repository(db=db)
    diff_summary_serializer = DiffSummarySerializer()

    diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=source_branch)
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=source_branch)
    if logger is not None:
        diff_coordinator.set_logger(logger)
    diff_merger = await component_registry.get_component(DiffMerger, db=db, branch=source_branch)
    ipam_diff_parser = await component_registry.get_component(IpamDiffParser, db=db, branch=source_branch)

    schema_reader = await component_registry.get_component(DatabaseStoredSchemaReader, db=db, branch=source_branch)

    schema_plan_builder = build_merge_schema_plan_builder(
        current_schemas=MergeRegistrySchemaReader(schema_source=registry.schema),
        db=db,
        schema_reader=schema_reader,
        schema_changes_reader=build_stored_schema_changes_reader(db=db),
        unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE,
    )
    graph_merger = GraphMerger(
        source_branch=source_branch,
        destination_branch=destination_branch,
        diff_coordinator=diff_coordinator,
        diff_merger=diff_merger,
        diff_locker=DiffLocker(),
        schema_gate=build_merge_schema_gate(
            db=db,
            plan_builder=schema_plan_builder,
            diff_repository=diff_repository,
            conflict_gate=conflict_gate,
            before_merge_check=build_unstored_before_merge_check(),
            branches=branches,
        ),
        logger=logger,
    )
    repository_merge_dispatcher = RepositoryMergeDispatcher(
        db=db,
        source_branch=source_branch,
        destination_branch=destination_branch,
        workflow=workflow,
        state_for_session=lambda session: WritebackIntentStore(
            db=session, lock_registry=lock.registry, default_branch=destination_branch, clock=partial(datetime.now, UTC)
        ),
        sleep=asyncio.sleep,
        logger=logger,
    )
    migration_runner = SchemaUpdateMigrationRunner(
        executor=MigrationExecutor.WORKFLOW, record_store=build_schema_change_repository(db=db), workflow=workflow
    )
    schema_step_applier = build_merge_schema_step_applier(
        db=db,
        diff_repository=diff_repository,
        step_runner=build_schema_replay_step_runner(
            db=db,
            executor=SchemaUpdateCoordinator(
                db=db,
                schema_manager=registry.schema,
                rollbacker=GraphRollbacker(db=db),
                migration_runner=migration_runner,
                logger=logger,
            ),
            migration_runner=migration_runner,
            schema_manager=registry.schema,
        ),
        lock_registry=lock.registry,
        schema_manager=registry.schema,
        branches=branches,
    )
    rollback_handler = MergeRollbackHandler(
        target_branch=branches.target,
        graph_reverter=diff_merger,
        schema_manager=registry.schema,
        schema_realigner=DestinationSchemaRealigner(db=db, schema_reader=schema_reader),
        application_closer=MergeApplicationCloser(merge_applications=merge_applications),
        state_restorer=MergeStateRestorer(
            db=db,
            source_branch=branches.source,
            merge_write_blocker=merge_write_blocker,
            logger=logger or get_logger(),
        ),
        logger=logger,
    )
    post_merge_dispatcher = PostMergeDispatcher(
        repository_merge_dispatcher=repository_merge_dispatcher,
        workflow=workflow,
        event_service=event_service,
        default_branch=destination_branch,
        python_resolver=await build_python_target_resolver(db=db),
        barrier=await build_regeneration_barrier(
            state=WritebackIntentStore(
                db=db, lock_registry=lock.registry, default_branch=destination_branch, clock=partial(datetime.now, UTC)
            ),
            default_branch_name=destination_branch.name,
        ),
        profile_replay_refresher=ProfileReplayRefresher(workflow=workflow),
        logger=logger,
    )

    return BranchMergeOrchestrator(
        db=db,
        source_branch=source_branch,
        destination_branch=destination_branch,
        graph_merger=graph_merger,
        schema_step_applier=schema_step_applier,
        merge_applications=merge_applications,
        schema_manager=registry.schema,
        rollback_handler=rollback_handler,
        post_merge_dispatcher=post_merge_dispatcher,
        merge_write_blocker=merge_write_blocker,
        merge_start_gate=MergeStartGate(
            merge_write_blocker=merge_write_blocker,
            repository_import_guard=build_repository_import_guard(db=db),
            lock_registry=lock.registry,
        ),
        staged_change_guard=build_staged_schema_change_guard(db=db),
        ipam_diff_parser=ipam_diff_parser,
        diff_repository=diff_repository,
        diff_serializer=diff_summary_serializer,
        diff_summary_cache=DiffSummaryCache(
            cache=cache, serializer=diff_summary_serializer, key_namespace="branch_merge"
        ),
        changelog_collector_factory=partial(build_diff_changelog_collector, excluded_kinds=INTERNAL_SCHEMA_NODE_KINDS),
        logger=logger,
    )


async def build_regeneration_barrier(*, state: DeliveryStatePort, default_branch_name: str) -> RegenerationBarrier:
    return RegenerationBarrier(
        state=state,
        narrowed=NarrowedHoldCache(
            cache=await get_cache(), ttl_seconds=NARROWED_HOLD_TTL_SECONDS, max_bytes=NARROWED_HOLD_MAX_BYTES
        ),
        default_branch_name=default_branch_name,
        sleep=asyncio.sleep,
    )


async def build_default_branch_barrier(*, db: InfrahubDatabase) -> RegenerationBarrier:
    """Wire the barrier with a delivery state that reads through `db`."""
    default_branch = registry.get_branch_from_registry()
    return await build_regeneration_barrier(
        state=WritebackIntentStore(
            db=db, lock_registry=lock.registry, default_branch=default_branch, clock=partial(datetime.now, UTC)
        ),
        default_branch_name=default_branch.name,
    )


async def build_post_merge_regeneration_dispatcher(
    *,
    db: InfrahubDatabase,
    branch: Branch,
    barrier: RegenerationBarrier,
    workflow: InfrahubWorkflow,
    log: Logger | LoggerAdapter[Logger],
) -> PostMergeRegenerationDispatcher:
    component_registry = get_component_registry()
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
    output_capturer = GeneratorTrackingGroupDiffCapturer(
        diff_coordinator=diff_coordinator,
        serializer=DiffSummarySerializer(),
        client=get_client(),
        branch=branch,
    )
    generator_output = GeneratorCascadeOutput(capturer=output_capturer)
    return PostMergeRegenerationDispatcher(
        workflow=workflow,
        planner=build_merge_selective_regeneration(
            db=db, client=get_client(), log=log, generator_output=generator_output
        ),
        summary_cache=DiffSummaryCache(
            cache=await get_cache(), serializer=DiffSummarySerializer(), key_namespace="branch_merge"
        ),
        barrier=barrier,
        log=log,
    )


async def build_held_regeneration_releaser(
    *,
    db: InfrahubDatabase,
    state: DeliveryStatePort,
    default_branch: Branch,
    context: InfrahubContext,
    log: Logger | LoggerAdapter[Logger],
) -> HeldRegenerationReleaser:
    """Wire the release of the regeneration held for a repository, which dispatches on the default branch only."""
    client = get_client()
    workflow = get_workflow()
    barrier = await build_regeneration_barrier(state=state, default_branch_name=default_branch.name)
    gate = DefinitionGate(log=log)
    impacted_resolver = FieldLevelImpactResolver(db=db, client=client)
    return HeldRegenerationReleaser(
        dispatcher=await build_post_merge_regeneration_dispatcher(
            db=db, branch=default_branch, barrier=barrier, workflow=workflow, log=log
        ),
        python_submitter=CoalescedRecomputeSubmitter(workflow=workflow),
        barrier=barrier,
        definitions=HeldDefinitionResolver(
            artifact_selector=ArtifactSelector(client=client, gate=gate, impacted_resolver=impacted_resolver, log=log),
            generator_selector=GeneratorSelector(
                client=client, gate=gate, impacted_resolver=impacted_resolver, log=log
            ),
            check_selector=CheckSelector(client=client, gate=gate, impacted_resolver=impacted_resolver, log=log),
            client=client,
            schema_manager=registry.schema,
        ),
        narrowed=barrier.narrowed,
        default_branch_name=default_branch.name,
        context=context,
    )
