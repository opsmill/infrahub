from __future__ import annotations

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
from infrahub.core.changelog.diff import MigrationTracker
from infrahub.core.constants import (
    PROFILES_RELATIONSHIP_NAME,
    SYSTEM_USER_ID,
    DiffAction,
    FullRegenerationReason,
    MutationAction,
)
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.ipam_diff_parser import IpamDiffParser
from infrahub.core.diff.merger.exclusion_plan import MergeExclusionPlanBuilder
from infrahub.core.diff.model.path import (
    BranchTrackingId,
    ConflictLevel,
    ConflictSelection,
    EnrichedDiffConflict,
    EnrichedDiffRoot,
)
from infrahub.core.diff.models import RequestDiffUpdate
from infrahub.core.diff.query.filters import EnrichedDiffQueryFilters
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.graph import GRAPH_VERSION
from infrahub.core.merge.builder import (
    build_branch_merge_orchestrator,
    build_default_branch_barrier,
    build_post_merge_regeneration_dispatcher,
)
from infrahub.core.merge.cleared_value_resolver import ClearedValueResolver
from infrahub.core.merge.conflict_gate import RefuseEveryConflictGate, RefuseUnresolvedConflictGate
from infrahub.core.merge.constraints import report_validation_error, without_constraints
from infrahub.core.merge.merge_locker import MergeLocker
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
from infrahub.core.merge.schema_analyzer import MergeSchemaAnalyzer
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.migrations.exceptions import MigrationFailureError
from infrahub.core.migrations.runner import MigrationRunner
from infrahub.core.ownership.fields import is_owner_list_path
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.query.node_agnostic_retirement import NodesToCheckForGlobalEdgesQuery, RetireNodeAgnosticFieldsQuery
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator
from infrahub.core.schema_change.factory import (
    build_rebase_schema_change_updater,
    build_schema_change_repository,
    build_staged_schema_change_guard,
)
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.constraint_merge import build_constraint_info_merger
from infrahub.core.validators.determiner import build_constraint_validator_determiner
from infrahub.core.validators.models.validate_migration import SchemaValidateMigrationData
from infrahub.core.validators.tasks import schema_validate_migrations
from infrahub.dependencies.registry import get_component_registry
from infrahub.events.branch_action import (
    BranchMigratedEvent,
    BranchRebasedEvent,
)
from infrahub.events.constants import NodeMutationOrigin
from infrahub.events.models import EventMeta, InfrahubEvent
from infrahub.events.node_action import get_node_event
from infrahub.exceptions import BranchNotFoundError, ValidationError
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
from infrahub.utils import log_exception_guard
from infrahub.workers.dependencies import (
    get_cache,
    get_component,
    get_database,
    get_event_service,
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
    from infrahub.core.diff.merger.exclusion_plan import OwnerDiffResolution
    from infrahub.core.merge.conflict_gate import DataConflictGate
    from infrahub.core.merge.recompute_coalescing import PythonTargetResolver
    from infrahub.core.models import SchemaUpdateConstraintInfo, SchemaUpdateMigrationInfo
    from infrahub.core.ownership.models import HolderKey, StoredOwnerState
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.validators.models.validate_migration import SchemaValidatorPathResponseData
    from infrahub.database import InfrahubDatabase

RETIREMENT_BATCH_SIZE = 500
"""How many deleted-node uuids one retirement query evaluates at a time."""


def _rebase_keeps_branch_side(conflict_level: ConflictLevel, conflict: EnrichedDiffConflict) -> bool:
    """Whether a rebase, which keeps the branch's edges, leaves the branch with its side of the conflict.

    The default branch can disconnect a relationship's vertex, which the branch's edges on that relationship hang
    from, and an attribute it removed leaves the branch's value edge on nothing.
    """
    return conflict_level is ConflictLevel.ATTRIBUTE_PROPERTY and conflict.base_branch_action is not DiffAction.REMOVED


def _build_unrebasable_conflicts_message(
    branch_name: str, conflicts_to_resolve: list[str], conflicts_to_update: list[str]
) -> str:
    """Tell the user what each conflict blocking a rebase of the branch needs."""
    message = f"Branch {branch_name} contains conflicts with the default branch that must be addressed before rebasing."
    if conflicts_to_resolve:
        message += (
            " Resolve these conflicts in favor of the branch, in a proposed change or with the ResolveDiffConflict"
            " mutation, or update the data so that both branches agree:"
            f" {', '.join(sorted(conflicts_to_resolve))}."
        )
    if conflicts_to_update:
        message += f" Update the data so that both branches agree on these conflicts: {', '.join(sorted(conflicts_to_update))}."
    return message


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
    db: InfrahubDatabase,
    branch: Branch,
    branch_diff: EnrichedDiffRoot | None,
    default_branch_diff: EnrichedDiffRoot | None,
    migrations: list[SchemaUpdateMigrationInfo],
) -> tuple[Sequence[tuple[DiffAction, NodeChangelog]], Sequence[tuple[DiffAction, NodeChangelog]]]:
    """Return the changelogs of the branch's own changes and of the default-branch changes a rebase absorbs."""
    branch_changelogs: Sequence[tuple[DiffAction, NodeChangelog]] = []
    if branch_diff is not None:
        branch_changelogs = await build_diff_changelog_collector(
            diff=branch_diff, db=db, branch=branch
        ).collect_changelogs()
    default_branch_changelogs: Sequence[tuple[DiffAction, NodeChangelog]] = []
    if default_branch_diff is not None:
        default_branch_changelogs = await build_diff_changelog_collector(
            diff=default_branch_diff,
            db=db,
            branch=branch,
            migration_tracker=MigrationTracker(migrations=migrations),
        ).collect_changelogs()
    return branch_changelogs, default_branch_changelogs


async def _validate_rebase_constraints(
    branch: Branch,
    candidate_schema: SchemaBranch,
    constraints: list[SchemaUpdateConstraintInfo],
    current_data_constraints: list[SchemaUpdateConstraintInfo],
) -> None:
    """Check the constraints, reading the default branch's current data for ``current_data_constraints``.

    Raises:
        ValidationError: When a node violates one of the constraints, or when the validation of one of them raised.

    """
    responses: list[SchemaValidatorPathResponseData] = []
    for batch, is_isolated in ((constraints, True), (current_data_constraints, False)):
        if batch:
            responses.extend(
                await schema_validate_migrations(
                    message=SchemaValidateMigrationData(
                        branch=branch, schema_branch=candidate_schema, constraints=batch, is_isolated=is_isolated
                    )
                )
            )
    error_messages = _rebase_constraint_error_messages(responses=responses)
    if error_messages:
        raise ValidationError(",\n".join(error_messages))


def _rebase_constraint_error_messages(responses: Sequence[SchemaValidatorPathResponseData]) -> list[str]:
    """Return one message for each validation that raised, without its error, and for each node that violates a constraint."""
    error_messages: list[str] = []
    for response in responses:
        path = response.schema_path
        constraint = f"constraint {response.constraint_name} {path.field_name} {path.property_name}"
        if response.error is not None:
            error_messages.append(report_validation_error(response=response))
        error_messages.extend(
            f"{violation.message} for {constraint} and node {violation.node_id} {violation.node_kind}"
            for violation in response.violations
        )
    return error_messages


@flow(name="branch-rebase", flow_run_name="Rebase branch {branch}", persist_result=True)
async def rebase_branch(branch: str, context: InfrahubContext, send_events: bool = True) -> None:  # noqa: PLR0915
    workflow = get_workflow()
    database = await get_database()
    merge_write_blocker = MergeWriteBlocker(cache=await get_cache())
    barrier = await build_default_branch_barrier(db=database)

    medium_context = context.model_copy(update={"priority": WorkflowPriority.MEDIUM})
    low_context = context.model_copy(update={"priority": WorkflowPriority.LOW})
    user_id = context.account.account_id or SYSTEM_USER_ID

    async with database.start_session() as db:
        log = get_run_logger()
        await add_tags(branches=[branch])

        protection = await merge_write_blocker.get()
        if protection is not None:
            raise ValidationError("Cannot rebase a branch while a merge is in progress.")

        user_branch = await Branch.get_by_name(db=db, name=branch)
        base_branch = await Branch.get_by_name(db=db, name=registry.default_branch)
        component_registry = get_component_registry()
        diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=user_branch)
        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=user_branch)
        diff_coordinator.set_logger(log)
        initial_from_time = Timestamp(user_branch.get_branched_from())
        schema_analyzer = MergeSchemaAnalyzer(
            db=db,
            source_branch=user_branch,
            destination_branch=base_branch,
            diff_repository=diff_repository,
            schema_manager=registry.schema,
            cleared_value_resolver=ClearedValueResolver(),
        )
        schema_update_coordinator = SchemaUpdateCoordinator(
            db=db,
            schema_manager=registry.schema,
            rollbacker=GraphRollbacker(db=db),
            migration_runner=SchemaUpdateMigrationRunner(
                executor=MigrationExecutor.WORKFLOW if send_events else MigrationExecutor.DIRECT,
                record_store=build_schema_change_repository(db=db),
                workflow=workflow,
            ),
            logger=log,
        )

        enriched_diff_metadata = await diff_coordinator.update_branch_diff(
            base_branch=base_branch, diff_branch=user_branch
        )
        # A rebase keeps the branch's edges, so it cannot apply a resolution in favor of the default branch.
        conflicts_to_resolve: list[str] = []
        conflicts_to_update: list[str] = []
        has_owner_list_conflicts = False
        async for conflict_path, conflict_level, conflict in diff_repository.get_all_conflicts_with_level_for_diff(
            diff_branch_name=enriched_diff_metadata.diff_branch_name, diff_id=enriched_diff_metadata.uuid
        ):
            has_owner_list_conflicts = has_owner_list_conflicts or is_owner_list_path(path=conflict_path)
            if not _rebase_keeps_branch_side(conflict_level=conflict_level, conflict=conflict):
                conflicts_to_update.append(conflict_path)
            elif conflict.selected_branch is not ConflictSelection.DIFF_BRANCH:
                conflicts_to_resolve.append(conflict_path)
        if conflicts_to_resolve or conflicts_to_update:
            raise ValidationError(
                _build_unrebasable_conflicts_message(
                    branch_name=user_branch.name,
                    conflicts_to_resolve=conflicts_to_resolve,
                    conflicts_to_update=conflicts_to_update,
                )
            )
        owner_list_resolutions: list[OwnerDiffResolution] = []
        if has_owner_list_conflicts:
            owner_list_resolutions = await _get_owner_list_resolutions(
                diff_repository=diff_repository,
                diff_branch_name=enriched_diff_metadata.diff_branch_name,
                diff_id=enriched_diff_metadata.uuid,
                branch=user_branch,
            )

        # rebase to the end time of the diff in case conflicting changes happen on
        # either branch while rebasing and migrating
        rebase_at = enriched_diff_metadata.to_time
        # Only the events sent below read the branch's changes, and a diff update after the rebase replaces this diff.
        branch_diff: EnrichedDiffRoot | None = None
        if send_events:
            branch_diff = await diff_repository.get_one(
                diff_branch_name=enriched_diff_metadata.diff_branch_name, diff_id=enriched_diff_metadata.uuid
            )
        node_diff_field_summaries = await diff_repository.get_node_field_summaries(
            diff_branch_name=enriched_diff_metadata.diff_branch_name, diff_id=enriched_diff_metadata.uuid
        )

        candidate_schema = await schema_analyzer.get_candidate_schema()
        determiner = build_constraint_validator_determiner(db=db, branch=user_branch, at=rebase_at)
        data_diff_constraints = await determiner.get_constraints(
            schema_branch=candidate_schema, node_diffs=node_diff_field_summaries
        )

        # If there are some changes related to the schema between this branch and main, we need to
        #  - Run all the validations to ensure everything is correct before rebasing the branch
        #  - Run all the migrations after the rebase
        schema_diff_constraints: list[SchemaUpdateConstraintInfo] = []
        source_constraints: list[SchemaUpdateConstraintInfo] = []
        if user_branch.schema_differs_from_default_branch:
            schema_diff_constraints = await schema_analyzer.calculate_validations(target_schema=candidate_schema)
            source_constraints = await schema_analyzer.calculate_source_validations(target_schema=candidate_schema)
        merger = build_constraint_info_merger()
        current_data_constraints = merger.merge(candidate_schema, source_constraints)
        constraints = without_constraints(
            constraints=merger.merge(candidate_schema, data_diff_constraints, schema_diff_constraints),
            excluded=current_data_constraints,
        )
        await _validate_rebase_constraints(
            branch=user_branch,
            candidate_schema=candidate_schema,
            constraints=constraints,
            current_data_constraints=current_data_constraints,
        )

        migrations = []
        async with lock.registry.global_graph_lock():
            nodes_to_check_query = await NodesToCheckForGlobalEdgesQuery.init(
                db=db, branch_name=base_branch.name, from_time=initial_from_time, to_time=rebase_at
            )
            await nodes_to_check_query.execute(db=db)
            node_uuids_to_check = nodes_to_check_query.get_node_uuids()
            # Both baselines are resolved under the lock and before the rebase: the common ancestor
            # resolves against branched_from, which the rebase advances, and the rollback snapshot
            # must not predate a schema update that landed while the pre-lock validation ran.
            migration_baseline_schema: SchemaBranch | None = None
            pre_rebase_schema: SchemaBranch | None = None
            if user_branch.schema_differs_from_default_branch:
                migration_baseline_schema = (await schema_analyzer.get_common_ancestor_schema()).duplicate()
                pre_rebase_schema = registry.schema.get_schema_branch(name=user_branch.name).duplicate()

            async with db.start_transaction() as dbt:
                branch_owner_lists = await _read_branch_owner_lists(
                    db=dbt, branch=user_branch, resolutions=owner_list_resolutions, at=rebase_at
                )
                await user_branch.rebase(db=dbt, user_id=user_id, at=rebase_at)
                log.info("Branch graph rebased")
                await _write_branch_owner_lists(
                    db=dbt, branch=user_branch, owner_lists=branch_owner_lists, at=rebase_at, user_id=user_id, log=log
                )
                schema_change_updater = build_rebase_schema_change_updater(
                    db=dbt,
                    default_branch_name=base_branch.name,
                    schema_reader=DatabaseStoredSchemaReader(db=dbt, schema_manager=registry.schema),
                )
                await schema_change_updater.update(
                    branch=user_branch,
                    default_branch=base_branch,
                    previous_branched_from=initial_from_time,
                    rebase_at=rebase_at,
                )
                await _retire_agnostic_fields_of_base_changes(
                    db=dbt,
                    node_uuids=node_uuids_to_check,
                    at=rebase_at,
                    user_id=user_id,
                    log=log,
                )

            # Only update registry after txn commit. Otherwise, branch status and branched_from
            # could diverge between registry and database during a failed txn commit.
            # The cache holds this object itself, since the schema update below changes its hash with the cached schema.
            registry.refresh_cached_branch(user_branch)

            if migration_baseline_schema is not None and pre_rebase_schema is not None:
                # A registry refresh also writes this process's schema registry, so it must not run alongside.
                async with lock.registry.local_schema_lock():
                    # Update the registry and run migrations after the rebase, with rollback on failure.
                    # Schema nodes were already written by the rebase, so load that schema and apply only
                    # the migrations it implies.
                    log.info("Running migrations")
                    rebased_schema = await registry.schema.load_schema_from_db(db=db, branch=user_branch)
                    migrations = await schema_analyzer.calculate_migrations(target_schema=rebased_schema)
                    # The schema migrations need a unique timestamp so that a rollback on failure will
                    # not try to erase changes made during the graph rebase and destroy the branch.
                    migration_at = rebase_at.add(microseconds=1)
                    await schema_update_coordinator.execute(
                        branch=user_branch,
                        origin_schema=migration_baseline_schema,
                        rollback_schema=pre_rebase_schema,
                        candidate_schema=rebased_schema,
                        at=migration_at,
                        context=context,
                        migrations=migrations,
                        update_db=False,
                        user_id=user_id,
                        manage_rollback=True,
                        step_id=None,
                    )
                    log.info("Migrations completed")

        # Replay the default branch's changes to the kinds whose schema this branch changed, so their derived values
        # are computed again with the branch's schema.
        default_branch_diff: EnrichedDiffRoot | None = None
        if send_events and user_branch.name in registry.get_altered_schema_branches():
            branch_schema_kinds = registry.schema.get_schema_branch(
                name=user_branch.name
            ).get_object_kinds_different_from(registry.schema.get_schema_branch(name=registry.default_branch))
            if branch_schema_kinds:
                default_branch_diff = await diff_coordinator.calculate_arbitrary_timeframe_diff(
                    base_branch=base_branch,
                    diff_branch=base_branch,
                    from_time=initial_from_time,
                    to_time=rebase_at,
                    node_kinds=branch_schema_kinds,
                )

        # -------------------------------------------------------------
        # Trigger the reconciliation of IPAM data after the rebase
        # -------------------------------------------------------------
        diff_parser = await component_registry.get_component(IpamDiffParser, db=db, branch=user_branch)
        ipam_node_details = await diff_parser.get_changed_ipam_node_details(
            source_branch_name=user_branch.name,
            target_branch_name=registry.default_branch,
        )
        if ipam_node_details:
            await workflow.submit_workflow(
                workflow=IPAM_RECONCILIATION,
                context=medium_context,
                parameters={"branch": user_branch.name, "ipam_node_details": ipam_node_details},
            )

    await migrate_branch(branch=branch, context=context, send_events=send_events)
    await workflow.submit_workflow(
        workflow=DIFF_REFRESH_ALL, context=low_context, parameters={"branch_name": user_branch.name}
    )

    if not send_events:
        return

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
                db=changelog_db,
                branch=user_branch,
                branch_diff=branch_diff,
                default_branch_diff=default_branch_diff,
                migrations=migrations,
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

    event_service = await get_event_service()
    for event in events:
        await event_service.send(event)

    # The rebase session closed further up, and this pass runs queries of its own.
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
                submitter=CoalescedRecomputeSubmitter(workflow=get_workflow()),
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


@flow(name="branch-merge", flow_run_name="Merge branch {branch} into main", persist_result=True)
async def merge_branch(branch: str, context: InfrahubContext, proposed_change_id: str | None = None) -> None:
    """Merge the branch into the default branch.

    Raises:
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


@flow(name="branch-delete", flow_run_name="Delete branch {branch}", persist_result=True)
async def delete_branch(
    branch: str,
    branch_id: str,
    context: InfrahubContext,
    delete_from_git: bool = False,
    proposed_change_id: str | None = None,
) -> None:
    # No branch tag: this run can settle after the branch's runs lose their tag, and a re-created branch would list it.
    await add_tags(nodes=[proposed_change_id] if proposed_change_id else None)
    database = await get_database()
    workflow = get_workflow()
    event_service = await get_event_service()
    async with database.start_session() as db:
        # ignore_deleting=False so that a delete which failed part way through can be run again:
        obj = await Branch.get_by_name(db=db, name=str(branch), ignore_deleting=False)
        if str(obj.uuid) != branch_id:
            raise BranchNotFoundError(
                identifier=branch,
                message=f"Branch: {branch} was already deleted, and another branch now has the same name.",
            )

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
            lock_registry=lock.registry,
            event_service=event_service,
            workflow=workflow,
            log=log,
            global_branch=registry.get_global_branch(),
            delete_git_branch_after_merge=config.SETTINGS.git.delete_git_branch_after_merge,
        )
        low_context = context.model_copy(update={"priority": WorkflowPriority.LOW})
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


@flow(name="create-branch", flow_run_name="Create branch {model.name}", persist_result=True)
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


async def _get_owner_list_resolutions(
    diff_repository: DiffRepository, diff_branch_name: str, diff_id: str, branch: Branch
) -> list[OwnerDiffResolution]:
    """Return the holders whose conflict on an owner list or a source list is resolved for the branch."""
    conflicted_diff = await diff_repository.get_one(
        diff_branch_name=diff_branch_name, diff_id=diff_id, filters=EnrichedDiffQueryFilters(only_conflicted=True)
    )
    plan = MergeExclusionPlanBuilder().build(
        diff=conflicted_diff, schema_branch=registry.schema.get_schema_branch(name=branch.name), excluded_kinds=()
    )
    return plan.owner_diff_resolutions


async def _read_branch_owner_lists(
    db: InfrahubDatabase, branch: Branch, resolutions: list[OwnerDiffResolution], at: Timestamp
) -> list[tuple[str, HolderKey, StoredOwnerState]]:
    """Return the owner state that the branch stores for each holder, with the mark of a copy from a template."""
    if not resolutions:
        return []
    stored = await OwnershipRepository(db=db, branch=branch, at=at).read(
        node_ids=sorted({resolution.node_uuid for resolution in resolutions}), attributes=True
    )
    return [
        (resolution.node_uuid, resolution.holder, stored[resolution.node_uuid].get(resolution.holder))
        for resolution in resolutions
        if resolution.node_uuid in stored
    ]


async def _write_branch_owner_lists(
    db: InfrahubDatabase,
    branch: Branch,
    owner_lists: list[tuple[str, HolderKey, StoredOwnerState]],
    at: Timestamp,
    user_id: str,
    log: Logger | LoggerAdapter[Logger],
) -> None:
    """Write the owner lists of the branch again after the rebase.

    An owner list is a set of edges, so after the rebase the branch also reads the owners that the default branch
    added. The write hides them on the branch.
    """
    if not owner_lists:
        return
    log.info(f"Writing again {len(owner_lists)} owner or source lists that the branch keeps")
    repository = OwnershipRepository(db=db, branch=branch, at=None)
    for node_id, holder, state in owner_lists:
        await repository.write(
            node_id=node_id,
            holder=holder,
            state=state,
            write_branch=branch,
            at=at,
            user_id=user_id,
            skip_inactive=True,
        )


async def _retire_agnostic_fields_of_base_changes(
    db: InfrahubDatabase,
    node_uuids: list[str],
    at: Timestamp,
    user_id: str,
    log: Logger | LoggerAdapter[Logger],
) -> None:
    """Re-evaluate branch-agnostic retention for the base-branch changes this rebase absorbs.

    Look at every object deleted, or whose pool-reserved attribute lost its owning edge, as part of this
    rebase and check the global edges of each object's fields, closing them on the global branch if the
    field is no longer reachable from any branch.

    Must run after the branch has been rebased.

    Args:
        db: The transaction the rebase itself runs in.
        node_uuids: The nodes deleted on the base branch within the rebased window, and those whose
            pool-reserved attribute lost its owning edge there.
        at: The rebase timestamp; closed edges are stamped with it.
        user_id: The account the rebase runs as, recorded on the edges the re-evaluation closes.
        log: The flow's run logger.

    """
    if not node_uuids:
        return
    log.info(f"Re-evaluating branch-agnostic retirement for {len(node_uuids)} nodes changed on the base branch")
    for batch_start in range(0, len(node_uuids), RETIREMENT_BATCH_SIZE):
        batch_uuids = node_uuids[batch_start : batch_start + RETIREMENT_BATCH_SIZE]
        retirement_query = await RetireNodeAgnosticFieldsQuery.init(
            db=db, node_uuids=batch_uuids, at=at, user_id=user_id
        )
        await retirement_query.execute(db=db)
        retired = retirement_query.get_data()
        log.info(
            "Branch-agnostic retirement re-evaluated for base-branch changes: "
            f"candidates={len(batch_uuids)} edges_closed={retired.edges_closed} at={at.to_string()}"
        )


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
