from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from opentelemetry import trace
from prefect import flow, get_run_logger
from prefect.client.schemas.objects import State  # noqa: TC002
from prefect.states import Completed, Failed

from infrahub import config, lock
from infrahub.branch.status_checker import BranchStatusChecker
from infrahub.context import InfrahubContext  # noqa: TC001  needed for prefect flow
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.branch.creator import BranchCreator
from infrahub.core.branch.data_deleter import BranchDataDeleter
from infrahub.core.branch.delete_coordinator import BranchDeleteOrchestrator
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.changelog.builder import build_diff_changelog_collector
from infrahub.core.constants import (
    PROFILES_RELATIONSHIP_NAME,
    SYSTEM_USER_ID,
    DiffAction,
    FullRegenerationReason,
    MutationAction,
)
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.ipam_diff_parser import IpamDiffParser
from infrahub.core.diff.model.path import (
    BranchTrackingId,
    EnrichedDiffRoot,
)
from infrahub.core.diff.models import RequestDiffUpdate
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.graph import GRAPH_VERSION
from infrahub.core.merge.builder import (
    build_branch_merge_orchestrator,
    build_default_branch_barrier,
    build_post_merge_regeneration_dispatcher,
)
from infrahub.core.merge.conflict_gate import RefuseEveryConflictGate, RefuseUnresolvedConflictGate
from infrahub.core.merge.merge_locker import MergeLocker
from infrahub.core.merge.orchestrator import MERGE_REFUSAL_ERRORS
from infrahub.core.merge.python_target_sources import (
    UnavailablePythonTargetResolver,
    build_python_target_resolver,
)
from infrahub.core.merge.recompute_coalescing import (
    CoalescedRecomputeBuilder,
    CoalescedRecomputeSubmitter,
    MergeChange,
    MergeRecomputeCoordinator,
)
from infrahub.core.merge.regeneration_dispatcher import submit_blanket_regeneration
from infrahub.core.merge.repository_merge_dispatcher import list_git_merge_targets
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.migrations.exceptions import MigrationFailureError
from infrahub.core.migrations.runner import MigrationRunner
from infrahub.core.rebase.branch_changes_reader import NoBranchChangesReader, StoredDiffBranchChangesReader
from infrahub.core.rebase.constants import GLOBAL_LOCKS_OF_A_REBASE, UPGRADE_REBASE_GRACE_PERIOD_SECONDS
from infrahub.core.rebase.factory import (
    build_branch_deletion_guard,
    build_rebase_orchestrator,
    build_stopped_rebase_ender,
)
from infrahub.core.rebase.gate import RebaseGate
from infrahub.core.rebase.refresh_announcer import MessageBusBranchRefreshAnnouncer, SilentBranchRefreshAnnouncer
from infrahub.core.rebase.refusals import (
    describe_validations_that_could_not_run,
    describe_work_left_out_of_finished_rebase,
)
from infrahub.core.rebase.stopped_rebase_ender import StoppedRebaseOutcome
from infrahub.core.schema_change.factory import (
    build_schema_change_repository,
    build_staged_schema_change_guard,
)
from infrahub.core.schema_change.impact.impact_builder import ImpactValidationError
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from infrahub.events.branch_action import (
    BranchMigratedEvent,
    BranchRebasedEvent,
)
from infrahub.events.constants import NodeMutationOrigin
from infrahub.events.models import EventMeta, InfrahubEvent
from infrahub.events.node_action import get_node_event
from infrahub.exceptions import BranchNotFoundError, RebaseRefusedError, ValidationError
from infrahub.git.constants import (
    REMOTE_HEADS_DEADLINE_SECONDS,
    REMOTE_HEADS_PARALLEL_READS,
    REMOTE_HEADS_TIMEOUT_SECONDS,
)
from infrahub.git.merge_readiness import RemoteHeadsMergeCheck
from infrahub.git.remote_refs import GitRemoteHeadReader
from infrahub.graphql.mutations.models import BranchCreateModel  # noqa: TC001
from infrahub.profiles.replay import ProfileReplayRefresher
from infrahub.profiles.submission import submit_profile_refresh
from infrahub.services.component import WorkerHeartbeatReader
from infrahub.utils import log_exception_guard
from infrahub.workers.dependencies import (
    get_cache,
    get_component,
    get_database,
    get_event_service,
    get_message_bus,
    get_workflow,
)
from infrahub.workflows.catalogue import (
    DIFF_REFRESH_ALL,
    DIFF_UPDATE,
    IPAM_RECONCILIATION,
)
from infrahub.workflows.constants import WorkflowPriority
from infrahub.workflows.utils import add_tags

if TYPE_CHECKING:
    from collections.abc import Sequence
    from logging import Logger, LoggerAdapter

    from infrahub.core.changelog.models import NodeChangelog
    from infrahub.core.merge.conflict_gate import DataConflictGate
    from infrahub.core.merge.recompute_coalescing import PythonTargetResolver
    from infrahub.core.merge.regeneration_barrier import RegenerationBarrier
    from infrahub.core.rebase.orchestrator import RebaseResult
    from infrahub.core.rebase.protocols import BranchChangesReader, BranchRefreshAnnouncer
    from infrahub.database import InfrahubDatabase
    from infrahub.dependencies.component.registry import ComponentDependencyRegistry
    from infrahub.services.adapters.cache import InfrahubCache
    from infrahub.services.adapters.event import InfrahubEventService
    from infrahub.services.adapters.workflow import InfrahubWorkflow
    from infrahub.services.protocols import WorkerLiveness


@flow(name="branch-migrate", flow_run_name="Apply migrations to branch {branch}")
async def migrate_branch(branch: str, context: InfrahubContext, send_events: bool = True) -> None:
    await add_tags(branches=[branch])

    database = await get_database()
    async with database.start_session() as db:
        log = get_run_logger()

        obj = await Branch.get_by_name(db=db, name=branch)

        if obj.graph_version == GRAPH_VERSION:
            log.info(f"Branch '{obj.name}' has graph version {obj.graph_version}, no migrations to apply")
            return

        migration_runner = MigrationRunner(branch=obj)
        if not migration_runner.has_migrations():
            log.info(f"No migrations detected for branch '{obj.name}'")
            obj.graph_version = GRAPH_VERSION
            await obj.save(db=db)
            registry.refresh_cached_branch(obj)
            return

        # Branch status will remain as so if the migration process fails
        # This will help user to know that a branch is in an invalid state to be used properly and that actions need to be taken
        if obj.status != BranchStatus.NEED_UPGRADE_REBASE:
            obj.status = BranchStatus.NEED_UPGRADE_REBASE
            await obj.save(db=db)
            # The migration goes on changing this object, so the cache gets a copy.
            registry.refresh_cached_branch(obj.model_copy(deep=True))

        try:
            log.info(f"Running migrations for branch '{obj.name}'")
            await migration_runner.run(db=db, at=Timestamp())
        except MigrationFailureError as exc:
            log.error(f"Failed to run migrations for branch '{obj.name}': {exc.errors}")
            raise

        if obj.status == BranchStatus.NEED_UPGRADE_REBASE:
            obj.status = BranchStatus.OPEN
        obj.graph_version = GRAPH_VERSION
        await obj.save(db=db)
        registry.refresh_cached_branch(obj)

    if send_events:
        event_context = context.to_event_context()
        event_service = await get_event_service()
        await event_service.send(
            BranchMigratedEvent(
                branch_name=obj.name,
                branch_id=str(obj.uuid),
                meta=EventMeta(branch=obj, context=event_context),
            )
        )


async def _collect_rebase_changelogs(
    db: InfrahubDatabase, rebased_branch: RebasedBranch
) -> tuple[Sequence[tuple[DiffAction, NodeChangelog]], Sequence[tuple[DiffAction, NodeChangelog]]]:
    """Return the changelogs of the branch's own changes and of the default-branch changes a rebase absorbs.

    Each changelog names the attributes as the rebased branch does.
    """
    branch = rebased_branch.branch
    rebase_result = rebased_branch.result
    branch_changelogs: Sequence[tuple[DiffAction, NodeChangelog]] = []
    if rebase_result.branch_diff is not None:
        branch_changelogs = await build_diff_changelog_collector(
            diff=rebase_result.branch_diff,
            db=db,
            branch=branch,
            attribute_renames=rebase_result.attributes_renamed_by_default_branch,
        ).collect_changelogs()
    default_branch_changelogs: Sequence[tuple[DiffAction, NodeChangelog]] = []
    if rebased_branch.default_branch_diff is not None:
        default_branch_changelogs = await build_diff_changelog_collector(
            diff=rebased_branch.default_branch_diff,
            db=db,
            branch=branch,
            attribute_renames=rebase_result.attributes_renamed_by_branch,
        ).collect_changelogs()
    return branch_changelogs, default_branch_changelogs


@dataclass(frozen=True)
class RebasedBranch:
    """A branch that a rebase moved and migrated, with what the events of the rebase are built from."""

    branch: Branch
    result: RebaseResult
    default_branch_diff: EnrichedDiffRoot | None
    """The changes of the default branch to the kinds whose schema the branch changed; none when no event is sent."""


@flow(name="branch-rebase", flow_run_name="Rebase branch {branch}")
async def rebase_branch(branch: str, context: InfrahubContext, send_events: bool = True) -> None:
    workflow = get_workflow()
    database = await get_database()
    cache = await get_cache()
    worker_liveness = await get_component()
    component_registry = get_component_registry()
    refresh_announcer: BranchRefreshAnnouncer = SilentBranchRefreshAnnouncer()
    if send_events:
        refresh_announcer = MessageBusBranchRefreshAnnouncer(message_bus=await get_message_bus())
    barrier = await build_default_branch_barrier(db=database)

    async with database.start_session() as db:
        await add_tags(branches=[branch])
        await _refuse_rebase_during_merge(cache=cache)
        user_branch = await Branch.get_by_name(db=db, name=branch)
        diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=user_branch)
        # Only the events of the rebase use the changes of the branch.
        branch_changes_reader: BranchChangesReader = NoBranchChangesReader()
        if send_events:
            branch_changes_reader = StoredDiffBranchChangesReader(diff_repository=diff_repository)
        rebased_branch = await _rebase_branch(
            branch=user_branch,
            context=context,
            send_events=send_events,
            db=db,
            cache=cache,
            workflow=workflow,
            component_registry=component_registry,
            worker_liveness=worker_liveness,
            grace_period_seconds=config.SETTINGS.main.merge_failure_grace_period_seconds,
            global_locks_to_clear=(),
            diff_repository=diff_repository,
            refresh_announcer=refresh_announcer,
            branch_changes_reader=branch_changes_reader,
        )
    await _migrate_rebased_branch(branch=branch, context=context, send_events=send_events, workflow=workflow)
    if send_events:
        await _send_rebase_events(
            rebased_branch=rebased_branch,
            context=context,
            database=database,
            workflow=workflow,
            event_service=await get_event_service(),
            barrier=barrier,
        )


@flow(name="branch-rebase-during-upgrade", flow_run_name="Rebase branch {branch} during an upgrade")
async def rebase_branch_during_upgrade(branch: str, context: InfrahubContext) -> None:
    """Rebase a branch from a process that has no worker component, and that sends no event and no message.

    The active workers are read from the heartbeats that the workers write in the cache. A rebase of the branch
    whose lock no active worker holds reads as stopped, whatever its start time, so this rebase first ends it. The
    global graph lock and the global schema lock are deleted when their holder is not an active worker, and this
    rebase waits for a lock that an active worker holds.

    Raises:
        ValidationError: When an active worker runs a rebase of the branch, for each other refusal of a rebase, when
            the validations of the rebase could not run, and when the rebase failed and could not be ended.
        RebaseRolledBackError: When the rebase failed after its first write to the graph and was undone.
        RebaseEndedByAnotherWorkerError: When another worker ended the rebase while it still ran.
        MigrationFailureError: When a graph migration of the branch failed after the rebase, which is not undone.

    """
    workflow = get_workflow()
    database = await get_database()
    cache = await get_cache()
    component_registry = get_component_registry()

    async with database.start_session() as db:
        await add_tags(branches=[branch])
        await _refuse_rebase_during_merge(cache=cache)
        user_branch = await Branch.get_by_name(db=db, name=branch)
        await _rebase_branch(
            branch=user_branch,
            context=context,
            send_events=False,
            db=db,
            cache=cache,
            workflow=workflow,
            component_registry=component_registry,
            worker_liveness=WorkerHeartbeatReader(cache=cache),
            grace_period_seconds=UPGRADE_REBASE_GRACE_PERIOD_SECONDS,
            global_locks_to_clear=GLOBAL_LOCKS_OF_A_REBASE,
            diff_repository=await component_registry.get_component(DiffRepository, db=db, branch=user_branch),
            refresh_announcer=SilentBranchRefreshAnnouncer(),
            branch_changes_reader=NoBranchChangesReader(),
        )
    await _migrate_rebased_branch(branch=branch, context=context, send_events=False, workflow=workflow)


@flow(name="branch-rebase-end-stopped", flow_run_name="End the stopped rebase")
async def end_stopped_rebase(branch: str) -> None:
    """End the rebase of a branch whose worker stopped, so that the branch leaves the status `NEED_REBASE`.

    The flow changes nothing when the branch no longer exists, holds no start time of a rebase, or a worker still
    runs its rebase. An error of the end leaves the branch `NEED_REBASE` with its start time, so a later run ends
    the rebase. Once the rebase is ended, the other workers are told to read the branches again.
    """
    database = await get_database()
    cache = await get_cache()
    component = await get_component()
    refresh_announcer = MessageBusBranchRefreshAnnouncer(message_bus=await get_message_bus())
    log = get_run_logger()
    await add_tags(branches=[branch])

    async with database.start_session() as db:
        stopped_rebase_ender = build_stopped_rebase_ender(
            db=db,
            cache=cache,
            worker_liveness=component,
            grace_period_seconds=config.SETTINGS.main.merge_failure_grace_period_seconds,
            refresh_announcer=refresh_announcer,
        )
        try:
            stopped_branch = await Branch.get_by_name(db=db, name=branch)
        except BranchNotFoundError:
            log.info(f"Branch '{branch}' no longer exists, so it has no rebase to end")
            return
        try:
            outcome = await stopped_rebase_ender.end_if_stopped(branch=stopped_branch, user_id=SYSTEM_USER_ID)
        # Every error of the end needs the same statement in the log, then the error is raised again.
        except Exception:
            log.exception(
                f"The end of the stopped rebase of branch '{branch}' raised an error. A branch that still has the "
                "status 'NEED_REBASE' keeps it until a later run of this task or the next rebase of the branch ends "
                "the stopped rebase"
            )
            raise
        if outcome is StoppedRebaseOutcome.NOTHING_TO_END:
            log.info(f"Branch '{branch}' holds no rebase that stopped, so nothing is ended")
            return
        log.info(
            f"Ended the stopped rebase of branch '{branch}': {outcome.value}. "
            f"The branch has the status '{stopped_branch.status.value}'"
        )
        if outcome is StoppedRebaseOutcome.FINISHED:
            log.warning(describe_work_left_out_of_finished_rebase(branch_name=branch))


async def _refuse_rebase_during_merge(*, cache: InfrahubCache) -> None:
    """Refuse a rebase while a merge is in progress.

    Raises:
        ValidationError: When a merge is in progress.

    """
    if await MergeWriteBlocker(cache=cache).get() is not None:
        raise ValidationError("Cannot rebase a branch while a merge is in progress.")


async def _rebase_branch(
    *,
    branch: Branch,
    context: InfrahubContext,
    send_events: bool,
    db: InfrahubDatabase,
    cache: InfrahubCache,
    workflow: InfrahubWorkflow,
    component_registry: ComponentDependencyRegistry,
    worker_liveness: WorkerLiveness,
    grace_period_seconds: int,
    global_locks_to_clear: Sequence[str],
    diff_repository: DiffRepository,
    refresh_announcer: BranchRefreshAnnouncer,
    branch_changes_reader: BranchChangesReader,
) -> RebasedBranch:
    """Rebase a branch, and return what the events of the rebase are built from.

    Args:
        branch: The branch to rebase, as the database holds it.
        send_events: Whether the events of the rebase are sent afterwards, which need the changes of the default
            branch.
        db: A database session that is not in a transaction.

    Raises:
        RebaseRefusedError: When a schema change, a conflict or the data refuses the rebase.
        ValidationError: For each other refusal of the rebase, and when its validations could not run.
        RebaseRolledBackError: When the rebase failed after its first write to the graph and was undone.
        RebaseEndedByAnotherWorkerError: When another worker ended this rebase before it was complete.
        RebaseNotEndedError: When the rebase, or an earlier one of the branch that stopped, could not be ended.

    """
    medium_context = context.model_copy(update={"priority": WorkflowPriority.MEDIUM})
    user_id = context.account.account_id or SYSTEM_USER_ID
    log = get_run_logger()

    base_branch = await Branch.get_by_name(db=db, name=registry.default_branch)
    diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
    diff_coordinator.set_logger(log)
    rebase_orchestrator = build_rebase_orchestrator(
        db=db,
        branch=branch,
        default_branch=base_branch,
        cache=cache,
        worker_liveness=worker_liveness,
        grace_period_seconds=grace_period_seconds,
        global_locks_to_clear=global_locks_to_clear,
        diff_repository=diff_repository,
        diff_coordinator=diff_coordinator,
        refresh_announcer=refresh_announcer,
        branch_changes_reader=branch_changes_reader,
        log=log,
    )
    try:
        rebase_result = await rebase_orchestrator.rebase(context=context, user_id=user_id)
    except MERGE_REFUSAL_ERRORS as exc:
        raise RebaseRefusedError(exc.message) from exc
    except ImpactValidationError as exc:
        raise ValidationError(describe_validations_that_could_not_run(branch_name=branch.name)) from exc

    # Replay the default branch's changes to the kinds whose schema this branch changed, so their derived values
    # are computed again with the branch's schema.
    default_branch_diff: EnrichedDiffRoot | None = None
    if send_events and branch.name in registry.get_altered_schema_branches():
        branch_schema_kinds = registry.schema.get_schema_branch(name=branch.name).get_object_kinds_different_from(
            registry.schema.get_schema_branch(name=registry.default_branch)
        )
        if branch_schema_kinds:
            default_branch_diff = await diff_coordinator.calculate_arbitrary_timeframe_diff(
                base_branch=base_branch,
                diff_branch=base_branch,
                from_time=rebase_result.previous_branched_from,
                to_time=rebase_result.rebase_at,
                node_kinds=branch_schema_kinds,
            )

    # -------------------------------------------------------------
    # Trigger the reconciliation of IPAM data after the rebase
    # -------------------------------------------------------------
    diff_parser = await component_registry.get_component(IpamDiffParser, db=db, branch=branch)
    ipam_node_details = await diff_parser.get_changed_ipam_node_details(
        source_branch_name=branch.name,
        target_branch_name=registry.default_branch,
    )
    if ipam_node_details:
        await workflow.submit_workflow(
            workflow=IPAM_RECONCILIATION,
            context=medium_context,
            parameters={"branch": branch.name, "ipam_node_details": ipam_node_details},
        )
    return RebasedBranch(branch=branch, result=rebase_result, default_branch_diff=default_branch_diff)


async def _migrate_rebased_branch(
    *, branch: str, context: InfrahubContext, send_events: bool, workflow: InfrahubWorkflow
) -> None:
    """Run the graph migrations of a rebased branch, then submit the refresh of its diffs."""
    await migrate_branch(branch=branch, context=context, send_events=send_events)
    await workflow.submit_workflow(
        workflow=DIFF_REFRESH_ALL,
        context=context.model_copy(update={"priority": WorkflowPriority.LOW}),
        parameters={"branch_name": branch},
    )


async def _send_rebase_events(
    *,
    rebased_branch: RebasedBranch,
    context: InfrahubContext,
    database: InfrahubDatabase,
    workflow: InfrahubWorkflow,
    event_service: InfrahubEventService,
    barrier: RegenerationBarrier,
) -> None:
    """Send the events of a rebase, and submit the recomputes and the profile refreshes that follow its changes."""
    log = get_run_logger()
    user_branch = rebased_branch.branch
    low_context = context.model_copy(update={"priority": WorkflowPriority.LOW})

    # -------------------------------------------------------------
    # Generate an event to indicate that a branch has been rebased
    # -------------------------------------------------------------
    event_context = context.to_event_context()
    rebase_event = BranchRebasedEvent(
        branch_name=user_branch.name,
        branch_id=str(user_branch.uuid),
        meta=EventMeta(branch=user_branch, context=event_context),
    )
    events: list[InfrahubEvent] = [rebase_event]
    changes: list[MergeChange] = []
    # The database session used for the rebase has already closed here, so open a fresh one for the
    # changelog's own database reads.
    async with database.start_session() as changelog_db:
        with trace.get_tracer(__name__).start_as_current_span("rebase.collect_changelogs") as span:
            branch_changelogs, default_branch_changelogs = await _collect_rebase_changelogs(
                db=changelog_db, rebased_branch=rebased_branch
            )
            span.set_attribute("changelog.changelog_count", len(branch_changelogs) + len(default_branch_changelogs))
    for action, node_changelog in [*branch_changelogs, *default_branch_changelogs]:
        mutation_action = MutationAction.from_diff_action(diff_action=action)
        meta = EventMeta.from_parent(parent=rebase_event, branch=user_branch)
        meta.origin = NodeMutationOrigin.REBASE
        mutate_event = get_node_event(mutation_action)(
            kind=node_changelog.node_kind,
            node_id=node_changelog.node_id,
            changelog=node_changelog,
            fields=node_changelog.updated_fields,
            meta=meta,
        )
        events.append(mutate_event)
        changes.append(
            MergeChange(
                node_id=node_changelog.node_id,
                kind=node_changelog.node_kind,
                action=mutation_action.value,
                changed_fields=frozenset(node_changelog.updated_fields),
            )
        )
    # Refresh the nodes whose profiles the branch changed, since the profile values they applied predate the rebase.
    profile_refresh_node_ids = [
        node_changelog.node_id
        for action, node_changelog in branch_changelogs
        if action is not DiffAction.REMOVED and PROFILES_RELATIONSHIP_NAME in node_changelog.relationships
    ]

    for event in events:
        await event_service.send(event)

    # The session of the rebase is closed, and this pass runs queries of its own.
    async with database.start_session() as recompute_db:
        python_resolver: PythonTargetResolver
        try:
            python_resolver = await build_python_target_resolver(db=recompute_db, refresh_updated_nodes=True)
        except Exception:
            # Handed on as a resolver that raises, which widens every declared attribute. Skipping
            # the family instead would leave the replayed changes with nothing to refresh them.
            log.exception("Widening the post-rebase Python recompute: its resolver could not be built")
            python_resolver = UnavailablePythonTargetResolver()

        schema_name = (
            user_branch.name if user_branch.name in registry.get_altered_schema_branches() else registry.default_branch
        )
        schema_branch = registry.schema.get_schema_branch(name=schema_name)
        with log_exception_guard(log, "Failed to submit the coalesced post-rebase recompute"):
            coordinator = MergeRecomputeCoordinator(
                builder=CoalescedRecomputeBuilder(schema_branch=schema_branch, refresh_updated_nodes=True),
                submitter=CoalescedRecomputeSubmitter(workflow=workflow),
                python_resolver=python_resolver,
                barrier=barrier,
            )
            await coordinator.run(changes=changes, branch=user_branch.name, context=event_context)

    with log_exception_guard(log, "Failed to submit the post-rebase refresh of the replayed profiles"):
        await ProfileReplayRefresher(workflow=workflow).refresh(
            branch_name=user_branch.name,
            schema_branch=schema_branch,
            changelogs=[*default_branch_changelogs, *branch_changelogs],
            context=low_context.to_event_context(),
        )

    if profile_refresh_node_ids:
        with log_exception_guard(log, "Failed to submit the post-rebase profile refresh"):
            await submit_profile_refresh(
                workflow=workflow,
                branch_name=user_branch.name,
                node_ids=profile_refresh_node_ids,
                context=low_context.to_event_context(),
            )


@flow(name="branch-merge", flow_run_name="Merge branch {branch} into main")
async def merge_branch(branch: str, context: InfrahubContext, proposed_change_id: str | None = None) -> None:
    """Merge the branch into the default branch.

    Raises:
        MergeRefusedError: When the branch holds the start time of a rebase, which a rebase that runs or that stopped
            leaves; the branch is not changed.
        StagedSchemaChangeRefusedError: When a schema change is staged on the branch; the branch stays open, and the
            text names the proposed change when `proposed_change_id` is given.

    """
    log = get_run_logger()
    await add_tags(branches=[branch, registry.default_branch])

    database = await get_database()
    check = RemoteHeadsMergeCheck(
        reader=GitRemoteHeadReader(timeout_seconds=REMOTE_HEADS_TIMEOUT_SECONDS),
        log=log,
        parallel_reads=REMOTE_HEADS_PARALLEL_READS,
        deadline_seconds=REMOTE_HEADS_DEADLINE_SECONDS,
    )
    async with database.start_session() as db:
        await check_remote_heads_imported(db=db, branch_name=branch, check=check)

        # Hold the global merge lock for the whole flow and load the branch under it, so the merge
        # decision and the orchestrator operate on branch state that cannot change mid-merge.
        log.info("Acquiring global merge lock")
        async with MergeLocker().acquire_global_lock():
            log.info("Global merge lock acquired")
            source_branch = await Branch.get_by_name(db=db, name=branch)
            # A rebase can start after the request was accepted, and a skipped merge leaves its proposed change merged.
            RebaseGate.refuse_merge(branch=source_branch)
            if source_branch.status != BranchStatus.OPEN:
                log.info(f"Branch '{branch}' is not open (status={source_branch.status}), skipping merge")
                return
            # Refused before the write block so that the refusal blocks no write; the merge checks again under the graph lock.
            await build_staged_schema_change_guard(db=db).refuse_merge(
                branch=source_branch.name, proposed_change_id=proposed_change_id
            )

            destination_branch = await registry.get_branch(db=db, branch=registry.default_branch)
            diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=source_branch)
            # A merge with no proposed change cannot record the resolution of a conflict, so it accepts none.
            conflict_gate: DataConflictGate = (
                RefuseEveryConflictGate(diff_reader=diff_repository)
                if proposed_change_id is None
                else RefuseUnresolvedConflictGate(diff_reader=diff_repository)
            )
            await _do_merge_branch(
                db=db,
                source_branch=source_branch,
                destination_branch=destination_branch,
                context=context,
                proposed_change_id=proposed_change_id,
                conflict_gate=conflict_gate,
                log=log,
            )


async def check_remote_heads_imported(db: InfrahubDatabase, branch_name: str, check: RemoteHeadsMergeCheck) -> None:
    """Refuse the merge while a Git repository holds a remote head that the graph has not imported.

    It runs before the global merge lock, so a remote that is slow to answer delays this merge only.

    Raises:
        RepositoryCredentialsRefusedError: When a remote refuses the credentials of a repository that needs a Git
            merge.
        RepositoryNotSynchronizedError: When a remote head differs from the commit the graph records.

    """
    source_branch = await Branch.get_by_name(db=db, name=branch_name)
    if source_branch.status != BranchStatus.OPEN:
        return
    await check.check(
        source_branch=source_branch.name, targets=await list_git_merge_targets(db=db, source_branch=source_branch)
    )


async def _do_merge_branch(
    *,
    db: InfrahubDatabase,
    source_branch: Branch,
    destination_branch: Branch,
    context: InfrahubContext,
    proposed_change_id: str | None,
    conflict_gate: DataConflictGate,
    log: Logger | LoggerAdapter[Logger],
) -> None:
    """Run the merge body for an OPEN source branch."""
    orchestrator = await build_branch_merge_orchestrator(
        db=db,
        source_branch=source_branch,
        destination_branch=destination_branch,
        conflict_gate=conflict_gate,
        logger=log,
    )
    await orchestrator.merge(context=context, proposed_change_id=proposed_change_id)


@flow(name="branch-delete", flow_run_name="Delete branch {branch}")
async def delete_branch(
    branch: str, context: InfrahubContext, delete_from_git: bool = False, proposed_change_id: str | None = None
) -> None:
    """Delete the branch, under the rebase lock of the branch.

    Raises:
        BranchNotFoundError: When the database holds no branch of that name.
        ValidationError: When a rebase of the branch runs, or stopped and was not ended yet; nothing is deleted.

    """
    # No branch tag: deleting the branch purges its settled runs, and a caller can still be waiting on this one.
    await add_tags(nodes=[proposed_change_id] if proposed_change_id else None)
    database = await get_database()
    workflow = get_workflow()
    event_service = await get_event_service()
    cache = await get_cache()
    worker_liveness = await get_component()
    async with database.start_session() as db:
        # ignore_deleting=False so that a delete which failed part way through can be run again:
        obj = await Branch.get_by_name(db=db, name=str(branch), ignore_deleting=False)

        component_registry = get_component_registry()
        diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=obj)

        log = get_run_logger()
        orchestrator = BranchDeleteOrchestrator(
            data_deleter=BranchDataDeleter(
                db=db,
                batch_size=config.SETTINGS.database.query_size_limit,
                schema_change_records=build_schema_change_repository(db=db),
                log=log,
            ),
            diff_freezer=diff_repository,
            event_service=event_service,
            workflow=workflow,
            log=log,
            global_branch=registry.get_global_branch(),
            delete_git_branch_after_merge=config.SETTINGS.git.delete_git_branch_after_merge,
        )
        low_context = context.model_copy(update={"priority": WorkflowPriority.LOW})
        deletion_guard = build_branch_deletion_guard(db=db, cache=cache, worker_liveness=worker_liveness)
        # A rebase can start after the request was accepted, and it writes the edges that the deletion removes.
        async with deletion_guard.hold(branch=obj):
            await orchestrator.delete(
                branch=obj,
                context=low_context,
                delete_from_git=delete_from_git,
                proposed_change_id=proposed_change_id,
            )


@flow(
    name="branch-validate",
    flow_run_name="Validate branch {branch} for conflicts",
    description="Validate if the branch has some conflicts",
    persist_result=True,
)
async def validate_branch(branch: str) -> State:
    await add_tags(branches=[branch])

    database = await get_database()
    async with database.start_session() as db:
        obj = await Branch.get_by_name(db=db, name=branch)

        component_registry = get_component_registry()
        diff_repo = await component_registry.get_component(DiffRepository, db=db, branch=obj)
        has_conflicts = await diff_repo.diff_has_conflicts(
            diff_branch_name=obj.name, tracking_id=BranchTrackingId(name=obj.name)
        )
        if has_conflicts:
            return Failed(message="branch has some conflicts")
        return Completed(message="branch is valid")


@flow(name="create-branch", flow_run_name="Create branch {model.name}")
async def create_branch(model: BranchCreateModel, context: InfrahubContext) -> None:
    await add_tags(branches=[model.name])

    database = await get_database()
    component = await get_component()
    event_service = await get_event_service()
    workflow = get_workflow()
    cache = await get_cache()

    async with database.start_session() as db:
        creator = BranchCreator(
            db=db,
            lock_registry=lock.registry,
            component=component,
            event_service=event_service,
            workflow=workflow,
            branch_status_checker=BranchStatusChecker(db=db, merge_write_blocker=MergeWriteBlocker(cache=cache)),
        )
        await creator.create(model=model, context=context)


@flow(
    name="branch-merge-post-process",
    flow_run_name="Run additional tasks after merging {source_branch} in {target_branch}",
)
async def post_process_branch_merge(
    source_branch: str,
    target_branch: str,
    context: InfrahubContext,
    merge_diff_cache_key: str | None = None,
) -> None:
    database = await get_database()
    async with database.start_session() as db:
        await add_tags(branches=[source_branch])
        log = get_run_logger()
        log.info(f"Running additional tasks after merging {source_branch} within {target_branch}")

        component_registry = get_component_registry()
        default_branch = registry.get_branch_from_registry()
        diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=default_branch)

        barrier = await build_default_branch_barrier(db=db)
        if config.SETTINGS.main.selective_execution_after_merge:
            target_branch_obj = await Branch.get_by_name(db=db, name=target_branch)
            dispatcher = await build_post_merge_regeneration_dispatcher(
                db=db, branch=target_branch_obj, barrier=barrier, workflow=get_workflow(), log=log
            )
            await dispatcher.dispatch(
                context=context,
                target_branch=target_branch,
                merge_diff_cache_key=merge_diff_cache_key,
                releasing=None,
            )
        else:
            await submit_blanket_regeneration(
                workflow=get_workflow(),
                barrier=barrier,
                context=context,
                target_branch=target_branch,
                reason=FullRegenerationReason.FEATURE_DISABLED,
                releasing=None,
            )

        if not config.SETTINGS.main.diff_update_after_merge:
            return

        # send diff update requests for every active branch-tracking diff
        active_branches = await Branch.get_list(db=db, limit=None)
        active_branch_names = {branch.name for branch in active_branches}
        diff_roots = await diff_repository.get_roots_metadata(base_branch_names=[target_branch])
        for diff_root in diff_roots:
            if (
                diff_root.base_branch_name != diff_root.diff_branch_name
                and diff_root.diff_branch_name in active_branch_names
                and isinstance(diff_root.tracking_id, BranchTrackingId)
                and not diff_root.is_frozen
            ):
                request_diff_update_model = RequestDiffUpdate(branch_name=diff_root.diff_branch_name)
                await get_workflow().submit_workflow(
                    workflow=DIFF_UPDATE, context=context, parameters={"model": request_diff_update_model}
                )
