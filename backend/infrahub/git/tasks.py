import asyncio
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, assert_never

from git.exc import InvalidGitRepositoryError
from infrahub_sdk import InfrahubClient
from infrahub_sdk.branch import BranchData
from infrahub_sdk.exceptions import Error as SdkError
from infrahub_sdk.protocols import (
    CoreArtifact,
    CoreArtifactDefinition,
    CoreCheckDefinition,
    CoreCheckInstance,
    CoreFileCheck,
    CoreGenericRepository,
    CoreProposedChange,
    CoreReadOnlyRepository,
    CoreRepository,
    CoreRepositoryValidator,
    CoreStandardCheck,
    CoreUserValidator,
)
from infrahub_sdk.uuidt import UUIDT
from prefect import flow, task
from prefect.cache_policies import NONE
from prefect.client.orchestration import get_client as get_prefect_client
from prefect.client.schemas.objects import State
from prefect.context import TaskRunContext
from prefect.logging import get_run_logger
from prefect.runtime import flow_run
from prefect.states import Completed, Failed

from infrahub import config, lock
from infrahub.auth.session import AnonymousSession
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import (
    GLOBAL_BRANCH_NAME,
    InfrahubKind,
    RepositoryDeliveryStatus,
    RepositoryInternalStatus,
    RepositoryOperationalStatus,
    RepositorySyncStatus,
    Severity,
    ValidatorConclusion,
)
from infrahub.core.manager import NodeManager
from infrahub.core.protocols import CoreGenericAccount
from infrahub.core.regeneration.definitions import selects_repository
from infrahub.core.regeneration.models import MemberRunReason
from infrahub.core.registry import registry
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import (
    BranchNotFoundError,
    CheckError,
    CommitNotFoundError,
    ReimportPendingPushesError,
    RepositoryConnectionError,
    RepositoryCredentialsError,
    RepositoryError,
)
from infrahub.git.graphql_queries import GitRepositoryNodeQuery, StoredUserCheckQuery
from infrahub.message_bus import Meta, messages
from infrahub.message_bus.messages.refresh_git_fetch import BranchCommitPair
from infrahub.services.adapters.message_bus import InfrahubMessageBus
from infrahub.validators.tasks import start_validator
from infrahub.worker import WORKER_IDENTITY
from infrahub.workers.dependencies import (
    get_cache,
    get_client,
    get_database,
    get_event_service,
    get_message_bus,
    get_workflow,
)

from ..core.timestamp import Timestamp
from ..core.validators.checks_runner import run_checks_and_update_validator
from ..log import get_log_data, get_logger
from ..tasks.artifact import define_artifact
from ..workflows.catalogue import (
    GIT_REPOSITORY_IMPORT_STATUS_CHECKS_RUN,
    GIT_REPOSITORY_MERGE_CONFLICTS_CHECKS_RUN,
    GIT_REPOSITORY_USER_CHECK_RUN,
    GIT_REPOSITORY_USER_CHECKS_DEFINITIONS_TRIGGER,
    REQUEST_ARTIFACT_DEFINITION_GENERATE,
    REQUEST_ARTIFACT_GENERATE,
)
from ..workflows.utils import add_branch_tag, add_tags
from .activity.factory import ACTIVE_RUNS, build_repository_activity
from .activity.models import RepositoryActivityBranchOutcome, RepositoryActivityOperation, RepositoryActivityPhase
from .activity.recorder import ActivityRun, RepositoryActivity
from .branch_status import accepts_commit_write
from .commit_id import readable_commit
from .constants import IMPORT_STATUS_CHECK_KIND, IMPORT_STATUS_CHECK_NAME, MERGE_CONFLICT_CHECK_KIND
from .divergence.models import ReconciledBranch
from .divergence.recorder import HistoryRewriteRecorder
from .divergence.store import SdkRepositoryRecordStore, SdkTrackedTargetReader
from .divergence.suppression import RetargetMarkers
from .models import (
    CheckRepositoryImportStatus,
    CheckRepositoryMergeConflicts,
    GitDiffNamesOnly,
    GitDiffNamesOnlyResponse,
    GitReadOnlyRepositoryCheckRefs,
    GitReadOnlyRepositoryImportCommit,
    GitRepositoryAdd,
    GitRepositoryAddReadOnly,
    GitRepositoryDeliveryAbandon,
    GitRepositoryDeliveryRetry,
    GitRepositoryImportObjects,
    GitRepositoryMerge,
    GitRepositoryPullReadOnly,
    GitRepositoryWarmUp,
    RepositoryData,
    RequestArtifactDefinitionGenerate,
    RequestArtifactGenerate,
    TriggerRepositoryInternalChecks,
    TriggerRepositoryUserChecks,
    UserCheckData,
    UserCheckDefinitionData,
)
from .refs_check.checker import ReadOnlyRepositoryRefsChecker
from .refs_check.constants import REFS_CHECK_CONCURRENCY
from .refs_check.factory import (
    build_check_refs_model,
    build_ref_missing_import_gate,
    build_ref_missing_store,
    build_refs_checker,
    build_refs_scheduler,
)
from .refs_check.models import RefsCheckCycleSummary, RefsCheckOutcome, RefsCheckResult
from .refs_check.tracked_commit import GraphTrackedCommitReader
from .repository import (
    ImportStep,
    InfrahubReadOnlyRepository,
    InfrahubRepository,
    PendingObjectImport,
    get_initialized_repo,
)
from .state.warm_up import RepositoryWarmUp
from .sync import (
    RepositoryAdder,
    RepositoryBranchesFailedError,
    RepositoryFileImporter,
    RepositorySyncer,
    SyncOutcome,
    SyncReport,
    import_branch,
    raise_if_branches_failed,
)
from .sync_status import BranchImportVerdict, RepositoryBranchSyncStatusReader, classify_branch_import
from .utils import fetch_artifact_definition_targets, fetch_check_definition_targets, get_repositories_commit_per_branch
from .writeback.constants import DELIVERY_RETRIES, DELIVERY_RETRY_DELAYS_SECONDS
from .writeback.content import read_pending_merge_of_commit, read_pending_merges
from .writeback.factory import build_recovery_check, build_writeback_abandoner, build_writeback_service
from .writeback.models import Actor, DeliveryOutcome, PendingMerge
from .writeback.ports import DeliveryStatePort, RepositoryRef
from .writeback.runs import is_retryable_delivery_failure, next_retry_delay
from .writeback.service import RepositoryWritebackService
from .writeback.store import build_intent_store


def log_skipped_branches(repo: InfrahubRepository, report: SyncReport) -> None:
    """Record every skipped remote branch of the run as a warning in the current flow run's log."""
    log = get_run_logger()
    for branch_name in report.skipped_branches:
        log.warning(
            f"Skipped remote branch '{branch_name}' of repository {repo.name}: its name collides with the "
            f"Infrahub default branch, which is mapped to this repository's default branch '{repo.default_branch}'."
        )


def format_check_log_entry(entry: dict[str, Any]) -> str:
    """Render one user-check log record as a single line for the Prefect flow logger."""
    parts = [f"[{entry['level']}] {entry['message']}"]
    object_type = entry.get("object_type")
    object_id = entry.get("object_id")
    if object_type or object_id:
        details = []
        if object_type:
            details.append(f"object_type={object_type}")
        if object_id:
            details.append(f"object_id={object_id}")
        parts.append(f"({', '.join(details)})")
    return " ".join(parts)


@dataclass(frozen=True, kw_only=True)
class ImportStatusOutcome:
    """The check result derived from the synchronization status of a repository on a branch."""

    conclusion: ValidatorConclusion
    severity: Severity
    message: str


def evaluate_import_status(
    *,
    sync_status: RepositorySyncStatus | None,
    internal_status: RepositoryInternalStatus,
    repository_name: str,
    branch_name: str,
    tracked_ref: str | None,
) -> ImportStatusOutcome:
    """Decide whether the objects of a repository are usable on a branch.

    `sync_status` is the status written on the branch itself, or None when the branch only inherits one.
    `tracked_ref` is the ref a read-only repository tracks on the branch, or None when it is not known.
    """
    verdict = classify_branch_import(sync_status=sync_status, internal_status=internal_status)
    match verdict:
        case BranchImportVerdict.USABLE:
            message = ""
        case BranchImportVerdict.FAILED:
            message = (
                f"The last import of the objects from repository '{repository_name}' on branch '{branch_name}' "
                f"failed, so the objects registered for this repository do not match the content of the branch. "
                f"Merging would apply the rest of the branch without them. Review the latest 'Import objects' task "
                f"for this repository, resolve the cause and run the checks again."
            )
        case BranchImportVerdict.INCOMPLETE:
            message = (
                f"No completed import of the objects from repository '{repository_name}' is recorded on branch "
                f"'{branch_name}', so the objects registered for this repository may not match the content of the "
                f"branch. Wait for the import to complete, or run 'Reimport current commit' for this repository on "
                f"the branch if it does not, then run the checks again."
            )
        case BranchImportVerdict.REF_MISSING:
            named_ref = f"ref '{tracked_ref}'" if tracked_ref else "ref"
            message = (
                f"The {named_ref} that repository '{repository_name}' tracks on branch '{branch_name}' was missing from the "
                f"remote when Infrahub last checked it, so Infrahub keeps running the commit it imported last. "
                f"Restore the ref on the remote or edit the ref of the repository, then run 'Reimport current "
                f"commit' for this repository on the branch and run the checks again."
            )
        case _ as unreachable:
            assert_never(unreachable)

    if not verdict.blocks_merge:
        return ImportStatusOutcome(conclusion=ValidatorConclusion.SUCCESS, severity=Severity.INFO, message=message)
    return ImportStatusOutcome(conclusion=ValidatorConclusion.FAILURE, severity=Severity.CRITICAL, message=message)


@flow(
    name="git-repository-add-read-write",
    flow_run_name="Adding repository {model.repository_name} in branch {model.infrahub_branch_name}",
)
async def add_git_repository(model: GitRepositoryAdd) -> None:
    """Add a repository, synchronize its branches and notify the other workers.

    A failed default-branch import does not stop the other branches from synchronizing. When they all
    synchronize, the flow notifies the other workers and then fails with the default-branch error.

    Raises:
        RepositoryImportError: When the import of the default branch failed and every other branch
            synchronized.
        RepositoryBranchesFailedError: When at least one other branch failed to synchronize; the other
            workers are not notified, and a failed default-branch import is reported only in the log.

    """
    await add_tags(branches=[model.infrahub_branch_name], nodes=[model.repository_id])

    client = get_client()
    cache = await get_cache()
    database = await get_database()
    importer = RepositoryFileImporter()
    activity = build_repository_activity(cache=cache)
    async with (
        database.start_session() as db,
        activity.track(repository_id=model.repository_id, operation=RepositoryActivityOperation.ADD) as run,
    ):
        syncer = RepositorySyncer(
            lock_registry=lock.registry,
            importer=importer,
            recorder=HistoryRewriteRecorder(store=SdkRepositoryRecordStore(client=client)),
            retarget_markers=RetargetMarkers(cache=cache),
            state=await build_intent_store(db=db, lock_registry=lock.registry),
        )
        added = await RepositoryAdder(lock_registry=lock.registry, importer=importer, client=client).add(
            model, activity=run
        )
        repo = added.repository

        if model.internal_status != RepositoryInternalStatus.ACTIVE.value:
            if added.import_error:
                raise added.import_error
            return

        outcome = await syncer.sync(repo, activity=run)
    log_skipped_branches(repo=repo, report=outcome.report)
    raise_if_branches_failed(repo=repo, outcome=outcome)

    try:
        pinned_commit: str | None = repo.get_commit_value(branch_name=repo.default_branch, remote=False)
    except (ValueError, InvalidGitRepositoryError):
        pinned_commit = None
    # Notify other workers they need to clone the repository and check out the SHA pinned
    # by this initial sync, so the whole pool converges even if upstream advances meanwhile.
    notification = messages.RefreshGitFetch(
        meta=Meta(initiator_id=WORKER_IDENTITY, request_id=get_log_data().get("request_id", "")),
        location=model.location,
        repository_id=model.repository_id,
        repository_name=model.repository_name,
        repository_kind=InfrahubKind.REPOSITORY,
        infrahub_branch_name=model.infrahub_branch_name,
        infrahub_branch_id=model.infrahub_branch_id,
        commit=pinned_commit,
    )
    message_bus = await get_message_bus()
    await message_bus.send(message=notification)

    if added.import_error:
        raise added.import_error


@flow(
    name="git-repository-add-read-only",
    flow_run_name="Adding read only repository {model.repository_name} in branch {model.infrahub_branch_name}",
)
async def add_git_repository_read_only(model: GitRepositoryAddReadOnly) -> None:
    await add_tags(branches=[model.infrahub_branch_name], nodes=[model.repository_id])

    activity = build_repository_activity(cache=await get_cache())
    active = model.internal_status == RepositoryInternalStatus.ACTIVE.value
    async with (
        activity.track(repository_id=model.repository_id, operation=RepositoryActivityOperation.ADD) as run,
        lock.registry.get(name=model.repository_name, namespace="repository"),
    ):
        try:
            await run.set_phase(phase=RepositoryActivityPhase.FETCHING)
            repo = await InfrahubReadOnlyRepository.new(
                id=model.repository_id,
                name=model.repository_name,
                location=model.location,
                client=get_client(),
                ref=model.ref,
                infrahub_branch_name=model.infrahub_branch_name,
            )
            await repo.import_objects_from_files(  # type: ignore[call-overload]
                infrahub_branch_name=model.infrahub_branch_name, activity_run_id=run.run_id
            )
            pinned_commit: str | None = None
            if active:
                await run.set_phase(phase=RepositoryActivityPhase.FETCHING)
                # Resolve the ref to a concrete commit once so the sync and the broadcast share the
                # same SHA; broadcasting nothing would leave workers to re-resolve the ref and diverge.
                if repo.ref:
                    pinned_commit = repo.get_commit_value(branch_name=repo.ref, remote=True)
                await repo.sync_from_remote(commit=pinned_commit, activity=run)
        except Exception:
            run.record_branch(branch_name=model.infrahub_branch_name, outcome=RepositoryActivityBranchOutcome.FAILED)
            raise
        # Recorded before the broadcast, because a broadcast that fails does not undo the import.
        run.record_branch(branch_name=model.infrahub_branch_name, outcome=RepositoryActivityBranchOutcome.IMPORTED)

        if active:
            # Notify other workers they need to clone the repository and check out the resolved commit
            notification = messages.RefreshGitFetch(
                meta=Meta(initiator_id=WORKER_IDENTITY, request_id=get_log_data().get("request_id", "")),
                location=model.location,
                repository_id=model.repository_id,
                repository_name=model.repository_name,
                repository_kind=InfrahubKind.READONLYREPOSITORY,
                infrahub_branch_name=model.infrahub_branch_name,
                infrahub_branch_id=model.infrahub_branch_id,
                commit=pinned_commit,
            )
            message_bus = await get_message_bus()
            await message_bus.send(message=notification)


@flow(name="git-repositories-create-branch", flow_run_name="Create branch '{branch}' in Git Repositories")
async def create_branch(branch: str, branch_id: str) -> None:
    """Request to the creation of git branches in available repositories."""
    await add_tags(branches=[branch])

    client = get_client()
    activity = build_repository_activity(cache=await get_cache())

    repo_query = GitRepositoryNodeQuery()
    response = await client.execute_graphql(query=repo_query.render_query())
    repositories = repo_query.parse_response(response=response)
    batch = await client.create_batch()
    for repository in repositories:
        batch.add(
            task=git_branch_create,
            client=client,
            branch=branch,
            branch_id=branch_id,
            repository_name=repository.name,
            repository_id=repository.id,
            repository_location=repository.location,
            message_bus=await get_message_bus(),
            activity=activity,
        )

    async for _, _ in batch.execute():
        pass


@flow(name="git-repositories-delete-branch", flow_run_name="Delete git branch '{branch}'")
async def delete_git_branch(branch: str) -> None:
    """Fan out branch deletion across all CoreRepository instances."""
    client = get_client()
    repo_query = GitRepositoryNodeQuery()
    response = await client.execute_graphql(query=repo_query.render_query())
    repositories = repo_query.parse_response(response=response)
    batch = await client.create_batch()
    for repository in repositories:
        batch.add(
            task=git_branch_delete,
            client=client,
            branch=branch,
            repository_name=repository.name,
            repository_id=repository.id,
            repository_location=repository.location,
        )
    async for _, _ in batch.execute():
        pass


# Only the in-process caller reads the outcome, so storing it would write one result per repository per cycle.
@flow(name="sync-git-repo-with-origin", flow_run_name="Sync git repo with origin", persist_result=False)
async def sync_git_repo_with_origin_and_tag_on_failure(
    client: InfrahubClient,
    repository_id: str,
    repository_name: str,
    repository_location: str,
    operational_status: str,
    infrahub_branch: str,
    activity_run_id: str,
    staging_branch: str | None = None,
    graph_commits: dict[str, str | None] | None = None,
    reimport_default_branch: bool = False,
) -> SyncOutcome:
    """Synchronize one repository, linking the run to it when there is something to see there.

    A run is linked when it reports a skipped branch and, while the repository is online, when a branch
    fails before its import or the synchronization fails. Each branch import is shown by a run of its
    own, so it does not link this one. A successful run where nothing moved on the remote is not linked.

    Args:
        activity_run_id: The run, started by the caller in this process, that the synchronization reports to.
        reimport_default_branch: Import the default branch even when the graph records its remote head, unless another
            run on the repository started since, or its import already stopped partway too often.

    Raises:
        RepositoryBranchesFailedError: When at least one branch failed to synchronize.
        RepositoryError: When the repository cannot be read or synchronized.
        CommitNotFoundError: When a commit the sync needs cannot be found.
        ActiveRunNotFoundError: When this process tracks no activity run with that id.

    """
    database = await get_database()
    async with database.start_session() as db:
        syncer = RepositorySyncer(
            lock_registry=lock.registry,
            importer=RepositoryFileImporter(),
            recorder=HistoryRewriteRecorder(store=SdkRepositoryRecordStore(client=client)),
            retarget_markers=RetargetMarkers(cache=await get_cache()),
            state=await build_intent_store(db=db, lock_registry=lock.registry),
        )
        activity = ACTIVE_RUNS.get(run_id=activity_run_id)
        online = operational_status == RepositoryOperationalStatus.ONLINE.value
        try:
            # Constructed inside the handler: it reads the repository node, so a failing read has to be
            # tagged with the repository like any other sync failure.
            repo = await InfrahubRepository.init(
                id=repository_id,
                name=repository_name,
                location=repository_location,
                client=client,
                infrahub_branch_name=infrahub_branch,
            )
        except (RepositoryError, CommitNotFoundError):
            if online:
                await add_tags(branches=[infrahub_branch], nodes=[str(repository_id)])
            raise

        try:
            outcome = await syncer.sync(
                repo,
                activity=activity,
                staging_branch=staging_branch,
                graph_commits=graph_commits,
                reimport_default_branch=reimport_default_branch,
            )
        except (RepositoryError, CommitNotFoundError):
            if online:
                await add_tags(branches=[infrahub_branch], nodes=[str(repository_id)])
            raise
    await report_sync_run(repo=repo, outcome=outcome, infrahub_branch=infrahub_branch, online=online)
    raise_if_branches_failed(repo=repo, outcome=outcome)
    return outcome


async def report_sync_run(repo: InfrahubRepository, outcome: SyncOutcome, infrahub_branch: str, online: bool) -> None:
    """Log the run's skipped branches when it moved something, and link the run to the branches it reports on.

    The run is linked to its own branch when it reports skipped branches, and, while the repository is
    online, to each branch that failed before its import. A failed import is not one of them, because it
    is shown on its branch by its own flow run.
    """
    report = outcome.report
    branches = [infrahub_branch] if report.reports_skipped_branches else []
    if report.reports_skipped_branches:
        log_skipped_branches(repo=repo, report=report)
    if online:
        branches.extend(failed.branch_name for failed in outcome.failed if failed.step is not ImportStep.IMPORT)
    if branches:
        await add_tags(branches=branches, nodes=[str(repo.id)])


def select_writable_branch_commits(
    branch_commits: Mapping[str, str | None], branches: Mapping[str, BranchData]
) -> dict[str, str | None]:
    """Keep the commit of each Infrahub branch that can still record one.

    A branch whose status rejects a commit, and a branch Infrahub no longer lists, would be selected
    for one again on every cycle.
    """
    return {
        name: commit
        for name, commit in branch_commits.items()
        if name in branches and accepts_commit_write(branches[name])
    }


def resolve_initial_import_branch(repo: InfrahubRepository, init_failed: bool) -> str | None:
    """Return the git branch whose objects must be seeded after a clone, or None when none is needed.

    A freshly created or re-cloned local copy needs its default branch imported into the graph; an
    already-present clone does not. The branch is taken from the repository's own default branch, which
    is the git branch the clone checks out, rather than the platform default branch which may differ
    and would not exist locally.
    """
    if init_failed or repo.reinitialized:
        return repo.default_branch
    return None


async def has_pending_pushes(state: DeliveryStatePort, repository_id: str) -> bool:
    """Return whether merged changes of the repository wait for their push to the remote."""
    return (await state.read(repository_id=repository_id)).status is not RepositoryDeliveryStatus.NONE


@dataclass(frozen=True)
class BootstrappedRepository:
    """This worker's local copy of a repository, and the commit its bootstrap left recorded on the seeded branch."""

    repository: InfrahubRepository
    recorded_commit: str | None
    """The commit that the bootstrap imported, or found imported or being imported, on the seeded branch; None when it
    imported none, its import failed or the branch refuses a commit write."""


async def bootstrap_local_repository(
    repo_name: str,
    repository: CoreRepository,
    infrahub_branch: str,
    branch_accepts_commit: bool,
    client: InfrahubClient,
    state: DeliveryStatePort,
    activity: ActivityRun,
) -> BootstrappedRepository | None:
    """Ensure this worker has a usable local clone and seed the graph for a freshly created repo.

    The repository lock covers the git working-copy mutations.
    Returns None when the repository should be skipped for this cycle: the clone fails, or the
    default-branch import cannot reach the remote or its credentials are invalid. Any other failed
    default-branch import is already logged and recorded on the branch, so the repository is still
    returned and its other branches still synchronize. A fresh clone records its commit before the
    seed import. While the repository has pending pushes, a fresh clone that seeds the default branch
    records no commit and skips the seed import, because the import would remove the objects of the
    pending merges. A fresh clone of a commit the graph already holds imported, or is importing, skips
    the seed import, because another worker or the add flow imports it. A seed import that records a
    commit on a branch where the graph recorded none sends the event of that commit, which no other
    flow then sends.

    Args:
        branch_accepts_commit: Whether `infrahub_branch` accepts a commit write. When it does not, the clone
            records no commit, so the refused write fails the seed import alone and not the repository.

    """
    log = get_run_logger()
    pending_import: PendingObjectImport | None = None
    recorded_commit: str | None = None
    announces_first_commit = False
    async with lock.registry.get(name=repo_name, namespace="repository"):
        await activity.set_phase(phase=RepositoryActivityPhase.FETCHING)
        init_failed = False
        try:
            repo = await InfrahubRepository.init(
                id=repository.id,
                name=repository.name.value,
                location=repository.location.value,
                client=client,
                infrahub_branch_name=infrahub_branch,
            )
        except RepositoryError as exc:
            get_logger().error(str(exc))
            init_failed = True

        # A seed into a staging branch keeps its path, as the staging sync does.
        seeds_default_branch = infrahub_branch == registry.default_branch
        delivery_pending = False
        if init_failed:
            delivery_pending = seeds_default_branch and await has_pending_pushes(
                state=state, repository_id=repository.id
            )
            try:
                repo = await InfrahubRepository.new(
                    id=repository.id,
                    name=repository.name.value,
                    location=repository.location.value,
                    client=client,
                    infrahub_branch_name=infrahub_branch,
                    # Recorded below, once the graph is known not to hold or import the commit already.
                    update_commit_value=False,
                )
            except RepositoryError as exc:
                log.info(exc.message)
                return None
        elif repo.reinitialized:
            delivery_pending = seeds_default_branch and await has_pending_pushes(
                state=state, repository_id=repository.id
            )

        default_import_git_branch = resolve_initial_import_branch(repo, init_failed=init_failed)

        if default_import_git_branch is not None and delivery_pending:
            log.info(
                f"Deferred the import of the default branch {default_import_git_branch} of repository "
                f"{repo.name} until its pending pushes reach the remote"
            )
        elif default_import_git_branch is not None:
            # Pin the commit while the lock is held so the import below reads an immutable
            # worktree even though it is built after the lock is released.
            seed_commit = repo.get_commit_value(branch_name=default_import_git_branch, remote=False)
            recorded = await repo.read_recorded_import(branch_name=infrahub_branch)
            if recorded.covers(commit=seed_commit):
                log.info(
                    f"Skipped the import of the default branch {default_import_git_branch} of repository "
                    f"{repo.name}: commit {seed_commit} is already imported or being imported"
                )
                recorded_commit = seed_commit
            else:
                pending_import = PendingObjectImport(
                    infrahub_branch_name=infrahub_branch,
                    git_branch_name=default_import_git_branch,
                    commit=seed_commit,
                )
                # The flows that the import starts read the commit from the graph, and the clone recorded none.
                if branch_accepts_commit:
                    await repo.record_commit_for_import(branch_name=infrahub_branch, commit=seed_commit)
                    recorded_commit = seed_commit
                    # The import of a re-cloned copy sends no commit event, unlike that of the fallback clone.
                    announces_first_commit = repo.reinitialized and recorded.commit is None

    if pending_import is not None:
        try:
            import_error = await import_branch(
                lock_registry=lock.registry,
                importer=RepositoryFileImporter(),
                repo=repo,
                pending_import=pending_import,
                activity=activity,
            )
        except (RepositoryConnectionError, RepositoryCredentialsError) as exc:
            log.info(exc.message)
            return None
        # The syncer of this cycle compares against the recorded commit, so a failed import must not be recorded.
        if import_error is not None:
            recorded_commit = None
        # A reinitialized copy announces no commit, and the add flow skips a commit this seed imports.
        elif announces_first_commit:
            await repo.announce_commit_update(infrahub_branch_name=infrahub_branch, commit=pending_import.commit)

    return BootstrappedRepository(repository=repo, recorded_commit=recorded_commit)


def build_cycle_fetch_message(
    location: str,
    repository_id: str,
    repository_name: str,
    repository_kind: str,
    default_branch_id: str,
    trunk_commit: str | None,
    reconciled: Sequence[ReconciledBranch],
) -> messages.RefreshGitFetch:
    """Build the one fetch message of a synchronization cycle: the trunk, then every other branch it advanced.

    The trunk is listed first on every cycle, even when it did not move, so a worker that missed an
    earlier message converges on it again. Without a trunk commit the workers pull the trunk instead.
    """
    trunk = BranchCommitPair(
        infrahub_branch_name=registry.default_branch, infrahub_branch_id=default_branch_id, commit=trunk_commit
    )
    advanced = tuple(
        BranchCommitPair(
            infrahub_branch_name=branch.infrahub_branch_name,
            infrahub_branch_id=branch.infrahub_branch_id,
            commit=branch.commit,
        )
        for branch in reconciled
        if branch.infrahub_branch_name != trunk.infrahub_branch_name
    )
    return messages.RefreshGitFetch(
        meta=Meta(initiator_id=WORKER_IDENTITY, request_id=get_log_data().get("request_id", "")),
        location=location,
        repository_id=repository_id,
        repository_name=repository_name,
        repository_kind=repository_kind,
        infrahub_branch_name=trunk.infrahub_branch_name,
        infrahub_branch_id=trunk.infrahub_branch_id,
        commit=trunk.commit,
        branches=(trunk, *advanced),
    )


async def sync_repository_from_origin(
    repository: CoreRepository,
    repo: InfrahubRepository,
    staging_branch: str | None,
    infrahub_branch: str,
    default_branch_id: str,
    client: InfrahubClient,
    activity: ActivityRun,
    graph_commits: dict[str, str | None] | None = None,
    reimport_default_branch: bool = False,
) -> None:
    """Sync the repository from its origin and send the worker pool the commits of the cycle.

    The message goes out before a failed branch is handled, so the failure never keeps the branches
    that advanced from converging on the other workers. No failed branch is raised from here: a
    failed default branch is logged as an error and recorded on the repository's synchronization
    status, and the tagging flow has already linked and failed its own run.
    """
    log = get_run_logger()
    failure: RepositoryBranchesFailedError | None = None
    try:
        outcome = await sync_git_repo_with_origin_and_tag_on_failure(
            client=client,
            repository_id=repository.id,
            repository_name=repository.name.value,
            repository_location=repository.location.value,
            operational_status=repository.operational_status.value,
            staging_branch=staging_branch,
            infrahub_branch=infrahub_branch,
            activity_run_id=activity.run_id,
            graph_commits=graph_commits,
            reimport_default_branch=reimport_default_branch,
        )
    except RepositoryBranchesFailedError as exc:
        outcome = exc.outcome
        failure = exc
    except (RepositoryError, CommitNotFoundError) as exc:
        log.info(exc.message)
        return

    try:
        trunk_commit: str | None = repo.get_commit_value(branch_name=repo.default_branch, remote=False)
    except (ValueError, InvalidGitRepositoryError) as exc:
        log.debug(f"Could not resolve pinned commit for {repository.name.value}, workers will fall back to pull: {exc}")
        trunk_commit = None
    # Pinned SHAs, so the whole pool converges on the same commits even if upstream advances during fan-out.
    message = build_cycle_fetch_message(
        location=repository.location.value,
        repository_id=repository.id,
        repository_name=repository.name.value,
        repository_kind=repository.get_kind(),
        default_branch_id=default_branch_id,
        trunk_commit=trunk_commit,
        reconciled=outcome.reconciled,
    )
    try:
        message_bus = await get_message_bus()
        await message_bus.send(message=message)
    finally:
        # A broadcast that fails must not also hide a failed default branch.
        if failure is not None:
            await report_failed_branches(repo=repo, failure=failure, infrahub_branch=infrahub_branch)


async def report_failed_branches(
    repo: InfrahubRepository, failure: RepositoryBranchesFailedError, infrahub_branch: str
) -> None:
    """Log the branches a synchronization failed, and record a failed import of the default branch on the repository.

    A failed default branch is loud but never raised, since a raise would stop every repository after
    this one. A failed rewrite record is logged like any other failure of the default branch, but it
    leaves the synchronization status alone, because the objects of the branch were still imported.
    """
    log = get_run_logger()
    default_branch_failures = failure.outcome.default_branch_failures
    for failed in default_branch_failures:
        log.error(
            f"Unable to synchronize the default branch {repo.default_branch} of repository "
            f"{repo.name} at step {failed.step.value}: {failed.reason}"
        )
    if failure.outcome.default_branch_import_failures:
        await repo.record_import_failure(infrahub_branch_name=infrahub_branch)
    if len(default_branch_failures) < len(failure.outcome.failed):
        log.info(failure.message)


async def import_stopped_partway(
    repo: InfrahubRepository, branch_name: str, cycle_status: str | None, run: ActivityRun
) -> bool:
    """Whether the branch reads syncing while no other run works on the repository, so its import stopped partway.

    `cycle_status` is the status the cycle read before the bootstrap. The bootstrap can import the branch, so a branch
    the cycle read as syncing is read again.
    """
    if cycle_status != RepositorySyncStatus.SYNCING.value:
        return False
    try:
        recorded = await repo.read_recorded_import(branch_name=branch_name)
    # A status that cannot be read skips the repair for this cycle rather than the synchronization of the repository.
    except SdkError as exc:
        get_run_logger().warning(f"Unable to read the status of branch {branch_name} of repository {repo.name}: {exc}")
        return False
    return recorded.sync_status == RepositorySyncStatus.SYNCING.value and not await run.another_run_is_active()


async def sync_remote_repository(
    repo_name: str,
    repository_data: RepositoryData,
    branches: dict[str, BranchData],
    client: InfrahubClient,
    state: DeliveryStatePort,
    activity: RepositoryActivity,
) -> None:
    """Synchronize one repository with its origin, cloning it on this worker first when needed."""
    repository: CoreRepository = repository_data.repository

    default_internal_status = repository_data.branch_info[registry.default_branch].internal_status
    staging_branch = None
    if default_internal_status != RepositoryInternalStatus.ACTIVE.value:
        staging_branch = repository_data.get_staging_branch()

    infrahub_branch = staging_branch or registry.default_branch

    async with activity.track(repository_id=repository.id, operation=RepositoryActivityOperation.SYNC) as run:
        bootstrapped = await bootstrap_local_repository(
            repo_name=repo_name,
            repository=repository,
            infrahub_branch=infrahub_branch,
            branch_accepts_commit=infrahub_branch in branches and accepts_commit_write(branches[infrahub_branch]),
            client=client,
            state=state,
            activity=run,
        )
        if bootstrapped is None:
            return

        graph_commits = select_writable_branch_commits(branch_commits=repository_data.branches, branches=branches)
        # Only a missing commit is replaced: with it the syncer imports the seeded commit again, while an earlier
        # commit is what the syncer classifies a rewrite of the remote against.
        if (
            bootstrapped.recorded_commit is not None
            and infrahub_branch in graph_commits
            and readable_commit(graph_commits[infrahub_branch]) is None
        ):
            graph_commits[infrahub_branch] = bootstrapped.recorded_commit

        # In a repository that is not active, dropping the trunk's commit would import the trunk into the staging branch.
        reimport_default_branch = (
            default_internal_status == RepositoryInternalStatus.ACTIVE.value
            and infrahub_branch in graph_commits
            and await import_stopped_partway(
                repo=bootstrapped.repository,
                branch_name=infrahub_branch,
                cycle_status=repository_data.branch_info[infrahub_branch].sync_status,
                run=run,
            )
        )

        await sync_repository_from_origin(
            repository=repository,
            repo=bootstrapped.repository,
            staging_branch=staging_branch,
            infrahub_branch=infrahub_branch,
            default_branch_id=branches[registry.default_branch].id,
            client=client,
            activity=run,
            graph_commits=graph_commits,
            reimport_default_branch=reimport_default_branch,
        )


async def _check_lost_delivery(db: InfrahubDatabase, repository_data: RepositoryData) -> None:
    log = get_run_logger()
    repository: CoreRepository = repository_data.repository
    try:
        async with db.start_session() as dbs, get_prefect_client(sync_client=False) as prefect_client:
            recovery = await build_recovery_check(db=dbs, prefect_client=prefect_client)
            await recovery.run(
                repository=RepositoryRef(
                    id=repository_data.repository_id,
                    name=repository_data.repository_name,
                    destination_git_branch=repository.default_branch.value,
                )
            )
    # A failed check must not stop the synchronization of this repository or of the others.
    except Exception:
        log.exception(
            f"Unable to check repository {repository_data.repository_name} for a lost delivery, "
            "continuing with its synchronization"
        )


@flow(name="git_repositories_sync", flow_run_name="Sync Git Repositories", persist_result=False)
async def sync_remote_repositories() -> None:
    db = await get_database()

    client = get_client()
    activity = build_repository_activity(cache=await get_cache())
    log = get_run_logger()

    branches = await client.branch.all()
    async with db.start_session() as dbs:
        repositories = await get_repositories_commit_per_branch(db=dbs, kind=InfrahubKind.REPOSITORY)
        state = await build_intent_store(db=dbs, lock_registry=lock.registry)

        for repo_name, repository_data in repositories.items():
            await _check_lost_delivery(db=db, repository_data=repository_data)
            try:
                await sync_remote_repository(
                    repo_name=repo_name,
                    repository_data=repository_data,
                    branches=branches,
                    client=client,
                    state=state,
                    activity=activity,
                )
            # One repository that fails must not stop the cycle for the repositories after it.
            except Exception:
                log.exception(f"Unable to synchronize repository {repo_name}, continuing with the other repositories")


@task(
    name="git-branch-create",
    task_run_name="Create branch '{branch}' in repository {repository_name}",
    cache_policy=NONE,
)
async def git_branch_create(
    client: InfrahubClient,
    branch: str,
    branch_id: str,
    repository_id: str,
    repository_name: str,
    repository_location: str,
    message_bus: InfrahubMessageBus,
    activity: RepositoryActivity,
) -> None:
    log = get_run_logger()
    async with activity.track(repository_id=repository_id, operation=RepositoryActivityOperation.BRANCH_CREATE) as run:
        # Read on the default branch: the branch being created is not guaranteed to be visible to this
        # worker's client yet.
        try:
            repo = await InfrahubRepository.init(
                id=repository_id,
                name=repository_name,
                location=repository_location,
                client=client,
                infrahub_branch_name=registry.default_branch,
            )
        except RepositoryError as exc:
            log.warning(f"Skipping branch creation for repository '{repository_name}' - {exc.message}")
            # The git branch is not created on a skipped repository.
            run.record_branch(branch_name=branch, outcome=RepositoryActivityBranchOutcome.FAILED)
            return
        except Exception:
            run.record_branch(branch_name=branch, outcome=RepositoryActivityBranchOutcome.FAILED)
            raise

        async with lock.registry.get(name=repository_name, namespace="repository"):
            try:
                created = await repo.create_branch_in_git(branch_name=branch, branch_id=branch_id, push_origin=True)
            except Exception:
                run.record_branch(branch_name=branch, outcome=RepositoryActivityBranchOutcome.FAILED)
                raise
            # Recorded before the commit write and the broadcast, because neither undoes the pushed branch.
            if created:
                run.record_branch(branch_name=branch, outcome=RepositoryActivityBranchOutcome.IMPORTED)

            try:
                pinned_commit: str | None = repo.get_commit_value(branch_name=branch, remote=False)
            except (ValueError, InvalidGitRepositoryError):
                pinned_commit = None
            # Unwritten, the branch reads its origin branch's commit, and a sync would classify against that.
            if created and pinned_commit is not None:
                try:
                    await repo.update_commit_value(branch_name=branch, commit=pinned_commit)
                except SdkError as exc:
                    # The next sync records a commit the graph lacks, but nothing resends the broadcast below.
                    log.warning(
                        f"Unable to record commit {pinned_commit} of the new branch '{branch}' for repository "
                        f"'{repository_name}', the next synchronization records it - {exc.message}"
                    )
            # New branch has been pushed remotely, tell workers to fetch it and check out the SHA it
            # was created at so the pool converges even if upstream advances during fan-out.
            message = messages.RefreshGitFetch(
                meta=Meta(initiator_id=WORKER_IDENTITY, request_id=get_log_data().get("request_id", "")),
                location=repo.get_location(),
                repository_id=str(repo.id),
                repository_name=repo.name,
                repository_kind=InfrahubKind.REPOSITORY,
                infrahub_branch_name=branch,
                infrahub_branch_id=branch_id,
                commit=pinned_commit,
            )
            await message_bus.send(message=message)
            log.debug("Sent message to all workers to fetch the latest version of the repository (RefreshGitFetch)")


@task(
    name="git-branch-delete",
    task_run_name="Delete branch '{branch}' in repository {repository_name}",
    cache_policy=NONE,
)
async def git_branch_delete(
    client: InfrahubClient,
    branch: str,
    repository_id: str,
    repository_name: str,
    repository_location: str,
) -> None:
    log = get_run_logger()
    await add_branch_tag(branch_name=branch)
    # Read on the default branch: this fan-out runs after the Infrahub branch has been deleted, so
    # reading the node on it would raise.
    try:
        repo = await InfrahubRepository.init(
            id=repository_id,
            name=repository_name,
            location=repository_location,
            client=client,
            infrahub_branch_name=registry.default_branch,
        )
    except RepositoryError as exc:
        log.warning(f"Skipping branch deletion for repository '{repository_name}' - {exc.message}")
        return

    async with lock.registry.get(name=repository_name, namespace="repository"):
        if not repo.origin_has_branch(branch):
            return

        try:
            database = await get_database()
            async with database.start_session() as db:
                store = await build_intent_store(db=db, lock_registry=lock.registry)
                kept = await store.request_branch_deletion(repository_id=repository_id, git_branch=branch)
        except Exception:
            # One repository must not stop the deletion in the others, and keeping the branch loses no content.
            log.exception(
                f"Did not delete the Git branch '{branch}' from repository '{repository_name}', because the check for "
                "a pending delivery that needs the branch failed. Delete the branch from the remote by hand when the "
                "repository has no pending delivery."
            )
            return
        if kept:
            log.warning(
                f"Did not delete the Git branch '{branch}' from repository '{repository_name}', because a pending "
                "delivery of the repository needs it. The delivery deletes the branch after it pushes the merge, unless "
                "another queued merge comes from it. If the delivery is abandoned, the branch stays."
            )
            return

        try:
            await repo.delete_remote_branch(branch_name=branch)
        except Exception as exc:
            log.exception(f"Failed to delete Git branch '{branch}' from repository '{repository_name}' - {exc!s}")
            return

        message_bus = await get_message_bus()
        message = messages.RefreshGitRepositoryBranchDeleted(
            meta=Meta(initiator_id=WORKER_IDENTITY, request_id=get_log_data().get("request_id", "")),
            repository_id=str(repo.id),
            repository_name=repo.name,
            repository_kind=InfrahubKind.REPOSITORY,
            branch_name=branch,
        )
        await message_bus.send(message=message)
        log.info("Sent message to all workers to delete local branch")


@flow(name="artifact-definition-generate", flow_run_name="Generate all artifacts")
async def generate_artifact_definition(
    branch: str,
    context: InfrahubContext,
    exclude_repository_ids: list[str] | None = None,
    include_repository_ids: list[str] | None = None,
) -> None:
    await add_branch_tag(branch_name=branch)

    client = get_client()
    client.request_context = context.to_request_context()
    artifact_definitions = await client.all(kind=CoreArtifactDefinition, branch=branch, include=["transformation"])

    for artifact_definition in artifact_definitions:
        if not selects_repository(
            repository_id=artifact_definition.transformation.peer.repository.id,
            exclude_repository_ids=exclude_repository_ids,
            include_repository_ids=include_repository_ids,
        ):
            continue
        model = RequestArtifactDefinitionGenerate(
            branch=branch,
            artifact_definition_id=artifact_definition.id,
            artifact_definition_name=artifact_definition.name.value,
        )
        await get_workflow().submit_workflow(
            workflow=REQUEST_ARTIFACT_DEFINITION_GENERATE, context=context, parameters={"model": model}
        )


@flow(name="artifact-generate", flow_run_name="Generate artifact {model.artifact_name}")
async def generate_artifact(model: RequestArtifactGenerate) -> None:
    await add_tags(branches=[model.branch_name], nodes=[model.target_id])
    log = get_run_logger()
    client = get_client()
    client.request_context = model.context.to_request_context()
    repo = await get_initialized_repo(
        client=client,
        repository_id=model.repository_id,
        name=model.repository_name,
        repository_kind=model.repository_kind,
        infrahub_branch_name=model.branch_name,
        commit=model.commit,
    )

    artifact, artifact_created = await define_artifact(model=model)

    try:
        result = await repo.render_artifact(artifact=artifact, artifact_created=artifact_created, message=model)
        log.debug(
            f"Generated artifact | changed: {result.changed} | {result.checksum} | {result.storage_id}",
        )
    except Exception:
        log.exception("Failed to generate artifact")
        artifact.status.value = "Error"
        await artifact.save()
        raise


@flow(
    name="request_artifact_definitions_generate",
    flow_run_name="Trigger Generation of Artifacts for {model.artifact_definition_name}",
)
async def generate_request_artifact_definition(
    model: RequestArtifactDefinitionGenerate, context: InfrahubContext
) -> None:
    await add_tags(branches=[model.branch])

    client = get_client()
    client.request_context = context.to_request_context()

    # Needs to be fetched before fetching group members otherwise `object` relationship would override
    # existing node in client store without the `name` attribute due to #521
    existing_artifacts = await client.filters(
        kind=CoreArtifact,
        definition__ids=[model.artifact_definition_id],
        include=["object"],
        branch=model.branch,
    )

    artifact_definition = await client.get(
        kind=CoreArtifactDefinition, id=model.artifact_definition_id, branch=model.branch
    )

    group = await fetch_artifact_definition_targets(client=client, branch=model.branch, definition=artifact_definition)

    current_members = {member.id for member in group.members.peers}

    artifacts_by_member = {}
    stale_artifacts = []
    for artifact in existing_artifacts:
        if artifact.object.id in current_members:
            artifacts_by_member[artifact.object.peer.id] = artifact.id
        else:
            stale_artifacts.append(artifact)

    await artifact_definition.transformation.fetch()
    transformation_repository = artifact_definition.transformation.peer.repository

    await transformation_repository.fetch()

    transform = artifact_definition.transformation.peer
    await transform.query.fetch()
    query = transform.query.peer
    repository = transformation_repository.peer
    branch = await client.branch.get(branch_name=model.branch)
    if branch.sync_with_git:
        repository = await client.get(kind=CoreGenericRepository, id=repository.id, branch=model.branch, fragment=True)
    transform_location = ""

    convert_query_response = False
    if transform.typename == InfrahubKind.TRANSFORMJINJA2:
        transform_location = transform.template_path.value
    elif transform.typename == InfrahubKind.TRANSFORMPYTHON:
        transform_location = f"{transform.file_path.value}::{transform.class_name.value}"
        convert_query_response = transform.convert_query_response.value

    batch = await client.create_batch()
    member_filter = model.get_member_filter()
    for relationship in group.members.peers:
        member = relationship.peer
        artifact_id = artifacts_by_member.get(member.id)
        if not member_filter.selects(member_id=member.id, artifact_id=artifact_id):
            continue

        request_artifact_generate_model = RequestArtifactGenerate(
            artifact_name=artifact_definition.artifact_name.value,
            artifact_id=artifact_id,
            artifact_definition=model.artifact_definition_id,
            artifact_definition_name=model.artifact_definition_name,
            commit=repository.commit.value,
            content_type=artifact_definition.content_type.value,
            transform_type=str(transform.typename),
            transform_location=transform_location,
            repository_id=repository.id,
            repository_name=repository.name.value,
            repository_kind=repository.get_kind(),
            branch_name=model.branch,
            query=query.name.value,
            query_id=query.id,
            variables=await member.extract(params=artifact_definition.parameters.value),
            target_id=member.id,
            target_name=member.display_label,
            target_kind=member.get_kind(),
            timeout=transform.timeout.value,
            convert_query_response=convert_query_response,
            context=context,
            check_stored_file=bool(model.limit),
        )

        batch.add(
            task=get_workflow().submit_workflow,
            workflow=REQUEST_ARTIFACT_GENERATE,
            context=context,
            parameters={"model": request_artifact_generate_model},
        )

    async for _, _ in batch.execute():
        pass

    # A full pass over the definition also cleans up artifacts whose target is no
    # longer a member of the target group; a limited run only regenerates the
    # requested artifacts and must not delete anything else. The cleanup runs
    # after the regeneration is dispatched and tolerates individual failures:
    # a stale artifact that cannot be deleted must not block the regeneration
    # of current members.
    if model.evaluates_every_member:
        log = get_run_logger()
        for artifact in stale_artifacts:
            try:
                await artifact.delete()
                log.info(
                    f"Deleted artifact {artifact.id} ({artifact.name.value}) on branch {model.branch}: "
                    f"its target {artifact.object.id} is no longer a member of the definition's targets"
                )
            except Exception:
                log.warning(
                    f"Failed to delete stale artifact {artifact.id} ({artifact.name.value}) on branch {model.branch}",
                    exc_info=True,
                )


@flow(name="git-repository-pull-read-only", flow_run_name="Pull latest commit on {model.repository_name}")
async def pull_read_only(model: GitRepositoryPullReadOnly) -> None:
    await add_tags(branches=[model.infrahub_branch_name], nodes=[model.repository_id])
    log = get_run_logger()
    activity = build_repository_activity(cache=await get_cache())

    if not model.ref and not model.commit:
        log.warning("No commit or ref in GitRepositoryPullReadOnly message")
        return
    async with (
        activity.track(repository_id=model.repository_id, operation=RepositoryActivityOperation.PULL) as run,
        lock.registry.get(name=model.repository_name, namespace="repository"),
    ):
        try:
            await run.set_phase(phase=RepositoryActivityPhase.FETCHING)
            init_failed = False
            try:
                repo = await InfrahubReadOnlyRepository.init(
                    id=model.repository_id,
                    name=model.repository_name,
                    location=model.location,
                    client=get_client(),
                    ref=model.ref,
                    infrahub_branch_name=model.infrahub_branch_name,
                )
            except RepositoryError:
                init_failed = True

            if init_failed:
                repo = await InfrahubReadOnlyRepository.new(
                    id=model.repository_id,
                    name=model.repository_name,
                    location=model.location,
                    client=get_client(),
                    ref=model.ref,
                    infrahub_branch_name=model.infrahub_branch_name,
                )

            # Resolve the ref to a concrete commit once so the sync and the broadcast share the same
            # SHA. model.commit may be None for a ref-only pull, in which case broadcasting it would
            # leave workers to re-resolve the ref independently and diverge.
            pinned_commit = model.commit
            if pinned_commit is None and repo.ref:
                pinned_commit = repo.get_commit_value(branch_name=repo.ref, remote=True)

            await repo.import_objects_from_files(  # type: ignore[call-overload]
                infrahub_branch_name=model.infrahub_branch_name, commit=pinned_commit, activity_run_id=run.run_id
            )
            await repo.sync_from_remote(commit=pinned_commit, activity=run)
        except Exception:
            run.record_branch(branch_name=model.infrahub_branch_name, outcome=RepositoryActivityBranchOutcome.FAILED)
            raise
        # Recorded before the broadcast, because a broadcast that fails does not undo the import.
        run.record_branch(branch_name=model.infrahub_branch_name, outcome=RepositoryActivityBranchOutcome.IMPORTED)

        # Tell workers to fetch and check out the resolved commit to stay in sync
        message = messages.RefreshGitFetch(
            meta=Meta(initiator_id=WORKER_IDENTITY, request_id=get_log_data().get("request_id", "")),
            location=model.location,
            repository_id=model.repository_id,
            repository_name=model.repository_name,
            repository_kind=InfrahubKind.READONLYREPOSITORY,
            infrahub_branch_name=model.infrahub_branch_name,
            infrahub_branch_id=model.infrahub_branch_id,
            commit=pinned_commit,
        )
        message_bus = await get_message_bus()
        await message_bus.send(message=message)


# A run queued before the flow took a context carries none, and must still push its merge.
_NO_MERGE_CONTEXT = InfrahubContext(branch=BranchContext(name=GLOBAL_BRANCH_NAME), account=AnonymousSession())


@flow(
    name="git-repository-merge",
    flow_run_name="Merge {model.source_branch} > {model.destination_branch} in git repository",
)
async def merge_git_repository(model: GitRepositoryMerge, context: InfrahubContext = _NO_MERGE_CONTEXT) -> State | None:
    await add_tags(branches=[model.source_branch, model.destination_branch], nodes=[model.repository_id])

    client = get_client()
    activity = build_repository_activity(cache=await get_cache())

    async with activity.track(repository_id=model.repository_id, operation=RepositoryActivityOperation.MERGE) as run:
        return await _merge_into_destination(client=client, model=model, context=context, run=run)


async def _merge_into_destination(
    client: InfrahubClient, model: GitRepositoryMerge, context: InfrahubContext, run: ActivityRun
) -> State | None:
    """Merge the source branch of a repository into its destination, recording the outcome of the destination.

    A read-write repository delivers the merge through its push queue, so the destination is recorded as imported only
    when the delivery pushed to the remote, and as failed when the run fails.
    """
    log = get_run_logger()
    try:
        # A read-only repository merges by copying two attributes between branches and never touches a
        # local clone, so it must not build a read-write repository object: its node is not a
        # CoreRepository, and resolving one would raise.
        if model.repository_kind == InfrahubKind.READONLYREPOSITORY:
            repo_destination = await client.get(
                kind=CoreReadOnlyRepository, id=model.repository_id, branch=model.destination_branch
            )
            source_ref, source_commit = model.source_ref, model.source_commit
            # Only a merge that an older version queued carries neither value.
            if source_ref is None and source_commit is None:
                repo_source = await client.get(
                    kind=CoreReadOnlyRepository, id=model.repository_id, branch=model.source_branch
                )
                source_ref, source_commit = repo_source.ref.value, repo_source.commit.value

            if repo_destination.ref.value == source_ref and repo_destination.commit.value == source_commit:
                return None

            log.info(f"Merging {model.repository_kind}")
            repo_destination.ref.value = source_ref
            repo_destination.commit.value = source_commit
            await repo_destination.save()
            log.info(f"Finished merging {model.repository_kind}")
            run.record_branch(branch_name=model.destination_branch, outcome=RepositoryActivityBranchOutcome.IMPORTED)
            return None

        # The merge lands on the destination branch, and the staging decision below comes from the model
        # rather than from the object, so the destination is the branch to resolve on.
        repo = await InfrahubRepository.init(
            id=model.repository_id,
            name=model.repository_name,
            client=client,
            infrahub_branch_name=model.destination_branch,
        )

        if model.internal_status == RepositoryInternalStatus.STAGING.value:
            log.info(f"Merging {model.repository_kind}")
            repo_source = await client.get(
                kind=CoreGenericRepository, id=model.repository_id, branch=model.source_branch
            )
            repo_main = await client.get(kind=CoreGenericRepository, id=model.repository_id)
            repo_main.internal_status.value = RepositoryInternalStatus.ACTIVE.value
            repo_main.sync_status.value = repo_source.sync_status.value

            commit = repo.get_commit_value(branch_name=repo.default_branch, remote=False)
            repo_main.commit.value = commit

            await repo_main.save()
            log.info(f"Finished merging {model.repository_kind}")
            run.record_branch(branch_name=model.destination_branch, outcome=RepositoryActivityBranchOutcome.IMPORTED)
            return None

        database = await get_database()
        lost_merge: str | None = None
        async with database.start_session() as db:
            entry = None
            # Once the branch merge queued the entry, a user can abandon it while this run waits, so it is not queued
            # again.
            if not model.pending_merge_enqueued:
                try:
                    entry = model.pending_merge or await _read_unqueued_merge(db=db, model=model)
                except BranchNotFoundError:
                    lost_merge = _describe_lost_merge(repo=repo, model=model)
                    log.error(lost_merge)
            service = await build_writeback_service(db=db, repository=repo, context=context, log=log)
            outcome = await deliver_pending_merges(service=service, manual=False, entry=entry)
    except Exception:
        run.record_branch(branch_name=model.destination_branch, outcome=RepositoryActivityBranchOutcome.FAILED)
        raise

    message = f"The delivery to repository {model.repository_name} ended with the outcome {outcome.value}."
    log.info(message)
    failure = message if outcome in {DeliveryOutcome.FAILED, DeliveryOutcome.UNREPLAYABLE} else lost_merge
    if failure is not None:
        run.record_branch(branch_name=model.destination_branch, outcome=RepositoryActivityBranchOutcome.FAILED)
        return Failed(message=failure)
    if outcome is DeliveryOutcome.DELIVERED:
        run.record_branch(branch_name=model.destination_branch, outcome=RepositoryActivityBranchOutcome.IMPORTED)
    return Completed(message=message)


def _describe_lost_merge(repo: InfrahubRepository, model: GitRepositoryMerge) -> str:
    """Say which merge the remote never receives, and how to push it by hand."""
    try:
        commit = repo.get_commit_value(branch_name=model.source_branch)
    except Exception:  # noqa: BLE001
        # The commit only completes the message, so a clone that cannot answer must not hide the lost merge.
        commit = "unknown"
    return (
        f"The branch {model.source_branch} was deleted before its merge was queued, so repository "
        f"{model.repository_name} does not push that merge to its remote. The last commit of the branch on this "
        f"worker is {commit}. Merge the branch {model.source_branch} into the branch {repo.default_branch} on the "
        "remote by hand."
    )


async def _read_unqueued_merge(db: InfrahubDatabase, model: GitRepositoryMerge) -> PendingMerge | None:
    """Build the queue entry that the submission did not carry, or return None when the merge changes no content.

    Raises:
        BranchNotFoundError: The source branch no longer exists, and the submission carries no source commit.

    """
    log = get_run_logger()
    default_branch = await registry.get_branch(db=db)
    try:
        source_branch = await registry.get_branch(db=db, branch=model.source_branch)
    except BranchNotFoundError:
        if model.source_commit is None:
            raise
        # The branch can be deleted before this runs, so the submission carries the commit that it held.
        entry = await read_pending_merge_of_commit(
            db=db,
            source_branch_name=model.source_branch,
            source_commit=model.source_commit,
            default_branch=default_branch,
            repository_id=model.repository_id,
        )
    else:
        pending_merges = await read_pending_merges(
            db=db, source_branch=source_branch, default_branch=default_branch, repository_ids=[model.repository_id]
        )
        entry = pending_merges.get(model.repository_id)
    if entry is None:
        log.info(
            f"The merge of branch {model.source_branch} changes no content of repository {model.repository_name}, "
            "so nothing is pushed to its remote."
        )
    return entry


@task(
    name="git-repository-deliver",
    task_run_name="Deliver the queued merges to the remote",
    cache_policy=NONE,
    retries=DELIVERY_RETRIES,
    retry_delay_seconds=DELIVERY_RETRY_DELAYS_SECONDS,
    retry_condition_fn=is_retryable_delivery_failure,
)
async def deliver_pending_merges(
    service: RepositoryWritebackService, manual: bool, entry: PendingMerge | None
) -> DeliveryOutcome:
    """Run delivery attempts for the repository of the service, and return what the last attempt did.

    A failure that a later attempt can fix raises, and the task runs the attempt again after its retry delay. The
    attempt with no retry left records such a failure as final.
    """
    context = TaskRunContext.get()
    # Outside a task run, no retry follows the attempt.
    retry_delay = (
        None
        if context is None
        else next_retry_delay(
            run_count=context.task_run.run_count,
            retries=context.task.retries,
            retry_delay_seconds=context.task.retry_delay_seconds,
        )
    )
    result = await service.deliver(
        final_attempt=retry_delay is None,
        manual=manual,
        entry=entry,
        retry_delay=retry_delay,
        first_attempt=context is None or context.task_run.run_count == 1,
    )
    return result.outcome


@flow(
    name="git-repository-delivery-retry",
    flow_run_name="Retry the delivery of the pending merges of repository {model.repository_name}",
)
async def retry_repository_delivery(model: GitRepositoryDeliveryRetry, context: InfrahubContext) -> State:
    log = get_run_logger()
    await add_tags(branches=[registry.default_branch], nodes=[model.repository_id])

    repo = await InfrahubRepository.init(
        id=model.repository_id,
        name=model.repository_name,
        client=get_client(),
        infrahub_branch_name=registry.default_branch,
    )
    database = await get_database()
    async with database.start_session() as db:
        service = await build_writeback_service(db=db, repository=repo, context=context, log=log)
        outcome = await deliver_pending_merges(service=service, manual=model.manual, entry=None)

    message = f"The delivery to repository {model.repository_name} ended with the outcome {outcome.value}."
    log.info(message)
    if outcome in {DeliveryOutcome.FAILED, DeliveryOutcome.UNREPLAYABLE}:
        return Failed(message=message)
    return Completed(message=message)


@flow(
    name="git-repository-delivery-abandon",
    flow_run_name="Abandon the pending pushes of git repository {model.repository_name}",
)
async def abandon_repository_delivery(model: GitRepositoryDeliveryAbandon, context: InfrahubContext) -> State:
    log = get_run_logger()
    await add_tags(branches=[registry.default_branch], nodes=[model.repository_id])

    # The abandonment must work when the remote is gone, so it never clones it.
    repo = await InfrahubRepository.from_graph(
        id=model.repository_id,
        name=model.repository_name,
        client=get_client(),
        infrahub_branch_name=registry.default_branch,
    )
    database = await get_database()
    async with database.start_session() as db:
        account = await NodeManager.get_one(
            db=db, kind=CoreGenericAccount, id=context.account.account_id, raise_on_error=True
        )
        abandoner = await build_writeback_abandoner(db=db, repository=repo, context=context, log=log)
        record = await abandoner.abandon(
            queue_version=model.queue_version,
            actor=Actor(account_id=context.account.account_id, account_name=account.name.value),
        )

    return Completed(message=f"Abandoned the merges {sorted(record.entry_ids)} of repository {model.repository_name}.")


@flow(name="git-repository-import-object", flow_run_name="Import objects from git repository")
async def import_objects_from_git_repository(model: GitRepositoryImportObjects) -> None:
    await add_branch_tag(model.infrahub_branch_name)

    client = get_client()
    activity = build_repository_activity(cache=await get_cache())
    database = await get_database()
    gate = build_ref_missing_import_gate(db=database, client=client)

    async with activity.track(repository_id=model.repository_id, operation=RepositoryActivityOperation.REIMPORT) as run:
        try:
            repo = await get_initialized_repo(
                client=client,
                repository_id=model.repository_id,
                name=model.repository_name,
                repository_kind=model.repository_kind,
                infrahub_branch_name=model.infrahub_branch_name,
                commit=model.commit,
            )
            await repo.ensure_location_is_defined()
            # Read before the plan is built, which replaces the branch's status with a syncing one.
            sync_status = await gate.status_after_import(model=model, location=repo.location)
            await run.set_phase(phase=RepositoryActivityPhase.BUILDING, branch_name=model.infrahub_branch_name)
            plan = await repo.build_import_plan(infrahub_branch_name=model.infrahub_branch_name, commit=model.commit)
            async with lock.registry.get(name=model.repository_name, namespace="repository"):
                # A merge queued after the reimport was accepted must still stop it.
                if model.repository_kind == InfrahubKind.REPOSITORY:
                    async with database.start_session() as db:
                        state = await build_intent_store(db=db, lock_registry=lock.registry)
                        pending_pushes = await has_pending_pushes(state=state, repository_id=model.repository_id)
                    if pending_pushes:
                        raise ReimportPendingPushesError(repository_name=model.repository_name)
                await run.set_phase(phase=RepositoryActivityPhase.APPLYING, branch_name=model.infrahub_branch_name)
                await repo.apply_import_plan(plan, sync_status=sync_status)
        except Exception:
            run.record_branch(branch_name=model.infrahub_branch_name, outcome=RepositoryActivityBranchOutcome.FAILED)
            raise
        run.record_branch(branch_name=model.infrahub_branch_name, outcome=RepositoryActivityBranchOutcome.IMPORTED)


@flow(
    name="git-read-only-repository-import-last-commit", flow_run_name="Import last commit from read only git repository"
)
async def import_read_only_repository_last_commit(model: GitReadOnlyRepositoryImportCommit) -> None:
    await add_tags(branches=[model.infrahub_branch_name], nodes=[model.repository_id])

    if not model.repository_kind == InfrahubKind.READONLYREPOSITORY:
        raise RepositoryError(identifier=model.repository_name, message="Repository is not a read only repository")

    client = get_client()
    activity = build_repository_activity(cache=await get_cache())

    async with activity.track(repository_id=model.repository_id, operation=RepositoryActivityOperation.REIMPORT) as run:
        try:
            async with lock.registry.get(name=model.repository_name, namespace="repository"):
                await run.set_phase(phase=RepositoryActivityPhase.FETCHING)
                repo = await InfrahubReadOnlyRepository.init(
                    id=model.repository_id,
                    name=model.repository_name,
                    client=client,
                    infrahub_branch_name=model.infrahub_branch_name,
                    ref=model.ref,
                )
                # The commit update this writes submits a pull that broadcasts the new commit to the pool.
                imported = await repo.update_latest_commit(
                    tracked_targets=SdkTrackedTargetReader(client=client),
                    recorder=HistoryRewriteRecorder(store=SdkRepositoryRecordStore(client=client)),
                    # Two mutations submit this flow, and only the submitter knows whether it re-pointed the repository.
                    target_changed=model.target_changed,
                    activity=run,
                )
        except Exception:
            run.record_branch(branch_name=model.infrahub_branch_name, outcome=RepositoryActivityBranchOutcome.FAILED)
            raise
        if imported:
            run.record_branch(branch_name=model.infrahub_branch_name, outcome=RepositoryActivityBranchOutcome.IMPORTED)
        else:
            run.keep_last_run()


@flow(name="git-repository-warm-up", flow_run_name="Warm up the local copy of repository {model.repository_name}")
async def warm_up_git_repository(model: GitRepositoryWarmUp) -> None:
    # A read starts this, not a person, so it stays out of the namespace-filtered task list.
    await add_tags(nodes=[model.repository_id], namespace=False)

    warm_up = RepositoryWarmUp(
        client=get_client(),
        message_bus=await get_message_bus(),
        lock_registry=lock.registry,
        worker_identity=WORKER_IDENTITY,
    )
    await warm_up.warm_up(model=model)


@task(
    name="git-read-only-repository-refs-check",
    task_run_name="Check remote refs of repository {model.repository_name}",
    cache_policy=NONE,
)
async def check_repository_refs(
    model: GitReadOnlyRepositoryCheckRefs, checker: ReadOnlyRepositoryRefsChecker, run_id: str
) -> RefsCheckResult:
    return await checker.check(model, run_id=run_id)


async def _check_due_repository(
    *,
    semaphore: asyncio.Semaphore,
    model: GitReadOnlyRepositoryCheckRefs,
    checker: ReadOnlyRepositoryRefsChecker,
    run_id: str,
) -> RefsCheckResult:
    # The semaphore is taken outside the task so a repository waiting its turn does not spend the
    # check's own budget queueing.
    async with semaphore:
        return await check_repository_refs(model=model, checker=checker, run_id=run_id)


@flow(
    name="git-read-only-repositories-check-refs",
    flow_run_name="Check remote refs of read only git repositories",
    persist_result=False,
)
async def check_read_only_repositories_refs() -> RefsCheckCycleSummary:
    log = get_run_logger()

    db = await get_database()
    cache = await get_cache()
    client = get_client()
    scheduler = build_refs_scheduler(cache=cache, interval_mins=config.SETTINGS.git.read_only_refs_check_interval_mins)
    checker = build_refs_checker(
        cache=cache,
        message_bus=await get_message_bus(),
        lock_registry=lock.registry,
        client=client,
        scheduler=scheduler,
        tracked_commit_reader=GraphTrackedCommitReader(db=db),
        ref_missing_store=build_ref_missing_store(db=db, client=client),
    )
    run_id = flow_run.id or str(UUIDT())

    async with db.start_session() as dbs:
        repositories = await get_repositories_commit_per_branch(db=dbs, kind=InfrahubKind.READONLYREPOSITORY)

    # The branch UUID, not get_id()'s database element id: it travels in the convergence broadcast
    # and a worker missing the worktree creates it under whatever it is given.
    branch_ids = {name: str(branch.get_uuid()) for name, branch in registry.branch.items()}

    started = time.monotonic()
    models = []
    for repository_data in repositories.values():
        model = build_check_refs_model(repository_data=repository_data, branch_ids=branch_ids)
        if model is not None:
            models.append(model)

    due_models = await scheduler.select_due(models)

    semaphore = asyncio.Semaphore(REFS_CHECK_CONCURRENCY)
    outcomes = await asyncio.gather(
        *(
            _check_due_repository(semaphore=semaphore, model=model, checker=checker, run_id=run_id)
            for model in due_models
        ),
        return_exceptions=True,
    )

    results = []
    for model, outcome in zip(due_models, outcomes, strict=True):
        if isinstance(outcome, RefsCheckResult):
            results.append(outcome)
            continue
        if not isinstance(outcome, Exception):
            # Cancellation and interpreter shutdown belong to whoever raised them.
            raise outcome
        reason = repr(outcome)
        log.warning(f"Refs check of {model.repository_name} did not complete: {reason}")
        await scheduler.retry_soon(model.repository_id)
        results.append(
            RefsCheckResult(
                repository_id=model.repository_id,
                repository_name=model.repository_name,
                outcome=RefsCheckOutcome.FAILED,
                failure_reason=reason,
                # The check was dispatched and did not report back, so whether it reached the
                # remote is unknown; counting it as checked is the honest reading.
                contacted_remote=True,
            )
        )

    summary = RefsCheckCycleSummary(
        results=tuple(results),
        not_due=len(models) - len(due_models),
        duration_seconds=time.monotonic() - started,
    )
    log.info(
        f"Checked the remote refs of {summary.checked_count} read only repositories in "
        f"{summary.duration_seconds:.1f}s: {summary.moved_count} moved, {summary.failed_count} failed, "
        f"{summary.claimed_elsewhere_count} already running, {summary.not_due} not due"
    )
    return summary


@flow(
    name="git-read-only-repository-check-refs",
    flow_run_name="Check remote refs of repository {model.repository_name}",
)
async def check_read_only_repository_refs(model: GitReadOnlyRepositoryCheckRefs) -> RefsCheckResult:
    await add_tags(nodes=[model.repository_id])

    cache = await get_cache()
    db = await get_database()
    client = get_client()
    checker = build_refs_checker(
        cache=cache,
        message_bus=await get_message_bus(),
        lock_registry=lock.registry,
        client=client,
        scheduler=build_refs_scheduler(
            cache=cache, interval_mins=config.SETTINGS.git.read_only_refs_check_interval_mins
        ),
        tracked_commit_reader=GraphTrackedCommitReader(db=db),
        ref_missing_store=build_ref_missing_store(db=db, client=client),
    )
    return await checker.check(model, run_id=flow_run.id or str(UUIDT()))


@flow(
    name="git-repository-diff-names-only",
    flow_run_name="Collecting modifications between commits {model.first_commit} and {model.second_commit}",
    persist_result=True,
)
async def git_repository_diff_names_only(model: GitDiffNamesOnly) -> GitDiffNamesOnlyResponse:
    repo = await get_initialized_repo(
        client=get_client(),
        repository_id=model.repository_id,
        name=model.repository_name,
        repository_kind=model.repository_kind,
        infrahub_branch_name=model.infrahub_branch_name,
    )
    files_changed: list[str] = []
    files_removed: list[str] = []

    if model.second_commit:
        files_changed, files_added, files_removed = await repo.calculate_diff_between_commits(
            first_commit=model.first_commit, second_commit=model.second_commit
        )
    else:
        files_added = await repo.list_all_files(commit=model.first_commit)

    return GitDiffNamesOnlyResponse(files_added=files_added, files_changed=files_changed, files_removed=files_removed)


@flow(
    name="git-repository-user-checks-definition-trigger",
    flow_run_name="Trigger user defined checks for repository {model.repository_name}",
)
async def trigger_repository_user_checks_definitions(model: UserCheckDefinitionData, context: InfrahubContext) -> None:
    await add_tags(branches=[model.branch_name], nodes=[model.proposed_change])

    log = get_run_logger()
    client = get_client()
    client.request_context = context.to_request_context()

    definition = await client.get(kind=CoreCheckDefinition, id=model.check_definition_id, branch=model.branch_name)
    proposed_change = await client.get(kind=CoreProposedChange, id=model.proposed_change)
    validator_execution_id = str(UUIDT())
    check_execution_ids: list[str] = []
    await proposed_change.validations.fetch()

    previous_validator: CoreUserValidator | None = None
    for relationship in proposed_change.validations.peers:
        existing_validator = relationship.peer

        if (
            existing_validator.typename == InfrahubKind.USERVALIDATOR
            and existing_validator.repository.id == model.repository_id
            and existing_validator.check_definition.id == model.check_definition_id
        ):
            previous_validator = existing_validator
            get_logger().info("Found the same validator", validator=previous_validator)

    validator = await start_validator(
        client=client,
        validator=previous_validator,
        validator_type=CoreUserValidator,
        proposed_change=model.proposed_change,
        data={
            "label": f"Check: {definition.name.value}",
            "repository": model.repository_id,
            "check_definition": model.check_definition_id,
        },
        context=context,
    )

    if definition.targets.id:
        # Check against a group of targets
        group = await fetch_check_definition_targets(client=client, branch=model.branch_name, definition=definition)
        check_models = []
        for relationship in group.members.peers:
            member = relationship.peer

            check_execution_id = str(UUIDT())
            check_execution_ids.append(check_execution_id)
            check_model = UserCheckData(
                name=member.display_label,
                validator_id=validator.id,
                validator_execution_id=validator_execution_id,
                check_execution_id=check_execution_id,
                repository_id=model.repository_id,
                repository_name=model.repository_name,
                repository_kind=model.repository_kind,
                commit=model.commit,
                file_path=model.file_path,
                class_name=model.class_name,
                branch_name=model.branch_name,
                check_definition_id=model.check_definition_id,
                proposed_change=model.proposed_change,
                variables=await member.extract(params=definition.parameters.value),
                branch_diff=model.branch_diff,
                timeout=definition.timeout.value,
                check_instance_id=None,
                run_reason=MemberRunReason.EVERY_MEMBER,
            )
            check_models.append(check_model)
    else:
        check_execution_id = str(UUIDT())
        check_execution_ids.append(check_execution_id)
        check_models = [
            UserCheckData(
                name=definition.name.value,
                validator_id=validator.id,
                validator_execution_id=validator_execution_id,
                check_execution_id=check_execution_id,
                repository_id=model.repository_id,
                repository_name=model.repository_name,
                repository_kind=model.repository_kind,
                commit=model.commit,
                file_path=model.file_path,
                class_name=model.class_name,
                branch_name=model.branch_name,
                check_definition_id=model.check_definition_id,
                proposed_change=model.proposed_change,
                branch_diff=model.branch_diff,
                timeout=definition.timeout.value,
                check_instance_id=None,
                run_reason=MemberRunReason.EVERY_MEMBER,
            )
        ]

    checks_in_execution = ",".join(check_execution_ids)
    log.info(f"Checks in execution {checks_in_execution}")

    workflow = get_workflow()
    checks_coroutines = [
        workflow.execute_workflow(
            workflow=GIT_REPOSITORY_USER_CHECK_RUN,
            context=context,
            parameters={"model": model},
            expected_return=ValidatorConclusion,
        )
        for model in check_models
    ]

    event_service = await get_event_service()
    await run_checks_and_update_validator(
        event_service=event_service,
        checks=checks_coroutines,
        validator=validator,
        context=context,
        proposed_change_id=model.proposed_change,
    )


@flow(
    name="git-repository-trigger-user-checks",
    flow_run_name="Evaluating user-defined checks on repository {model.repository_name}",
)
async def trigger_user_checks(model: TriggerRepositoryUserChecks, context: InfrahubContext) -> None:
    """Request to start validation checks on a specific repository for User-defined checks."""
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change])

    log = get_run_logger()
    client = get_client()
    client.request_context = context.to_request_context()

    repository = await client.get(
        kind=CoreGenericRepository, id=model.repository_id, branch=model.source_branch, fragment=True
    )
    await repository.checks.fetch()

    workflow = get_workflow()
    for relationship in repository.checks.peers:
        log.info("Adding check for user defined check")
        check_definition = relationship.peer
        user_check_definition_model = UserCheckDefinitionData(
            check_definition_id=check_definition.id,
            repository_id=repository.id,
            repository_name=repository.name.value,
            repository_kind=model.repository_kind,
            commit=repository.commit.value,
            file_path=check_definition.file_path.value,
            class_name=check_definition.class_name.value,
            branch_name=model.source_branch,
            proposed_change=model.proposed_change,
            branch_diff=model.branch_diff,
        )
        await workflow.submit_workflow(
            workflow=GIT_REPOSITORY_USER_CHECKS_DEFINITIONS_TRIGGER,
            context=context,
            parameters={"model": user_check_definition_model},
        )


@flow(
    name="git-repository-trigger-internal-checks",
    flow_run_name="Running repository checks for repository {model.repository}",
)
async def trigger_internal_checks(model: TriggerRepositoryInternalChecks, context: InfrahubContext) -> None:
    """Request to start validation checks on a specific repository."""
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change])

    log = get_run_logger()
    client = get_client()
    client.request_context = context.to_request_context()

    repository = await client.get(kind=CoreGenericRepository, id=model.repository, branch=model.source_branch)
    proposed_change = await client.get(kind=CoreProposedChange, id=model.proposed_change)

    validator_execution_id = str(UUIDT())
    check_execution_ids: list[str] = []
    await proposed_change.validations.fetch()
    await repository.checks.fetch()

    validator_name = f"Repository Validator: {repository.name.value}"
    previous_validator: CoreRepositoryValidator | None = None
    for relationship in proposed_change.validations.peers:
        existing_validator = relationship.peer

        if (
            existing_validator.typename == InfrahubKind.REPOSITORYVALIDATOR
            and existing_validator.repository.id == model.repository
            and existing_validator.label.value == validator_name
        ):
            previous_validator = existing_validator

    validator = await start_validator(
        client=client,
        validator=previous_validator,
        validator_type=CoreRepositoryValidator,
        proposed_change=model.proposed_change,
        data={"label": validator_name, "repository": model.repository},
        context=context,
    )

    check_execution_id = str(UUIDT())
    check_execution_ids.append(check_execution_id)
    log.info("Adding check for import status")

    check_import_status_model = CheckRepositoryImportStatus(
        validator_id=validator.id,
        validator_execution_id=validator_execution_id,
        check_execution_id=check_execution_id,
        proposed_change=model.proposed_change,
        repository_id=model.repository,
        repository_name=repository.name.value,
        repository_internal_status=repository.internal_status.value,
        source_branch=model.source_branch,
    )
    check_coroutines = [
        get_workflow().execute_workflow(
            workflow=GIT_REPOSITORY_IMPORT_STATUS_CHECKS_RUN,
            context=context,
            parameters={"model": check_import_status_model},
            expected_return=ValidatorConclusion,
        )
    ]

    if model.check_merge_conflicts:
        check_execution_id = str(UUIDT())
        check_execution_ids.append(check_execution_id)
        log.info("Adding check for merge conflict")

        check_merge_conflict_model = CheckRepositoryMergeConflicts(
            validator_id=validator.id,
            validator_execution_id=validator_execution_id,
            check_execution_id=check_execution_id,
            proposed_change=model.proposed_change,
            repository_id=model.repository,
            repository_name=repository.name.value,
            source_branch=model.source_branch,
            target_branch=model.target_branch,
        )
        check_coroutines.append(
            get_workflow().execute_workflow(
                workflow=GIT_REPOSITORY_MERGE_CONFLICTS_CHECKS_RUN,
                context=context,
                parameters={"model": check_merge_conflict_model},
                expected_return=ValidatorConclusion,
            )
        )
    else:
        await validator.checks.fetch()
        for relationship in validator.checks.peers:
            check_peer = relationship.peer
            if check_peer.typename == InfrahubKind.FILECHECK and check_peer.kind.value == MERGE_CONFLICT_CHECK_KIND:
                log.info(f"Removing merge conflict check '{check_peer.name.value}', which no longer applies")
                await check_peer.delete()

    checks_in_execution = ",".join(check_execution_ids)
    log.info(f"Checks in execution {checks_in_execution}")

    event_service = await get_event_service()
    await run_checks_and_update_validator(
        event_service=event_service,
        checks=check_coroutines,
        validator=validator,
        context=context,
        proposed_change_id=model.proposed_change,
    )


@flow(
    name="git-repository-check-import-status",
    flow_run_name="Check the import status of {model.repository_name} on {model.source_branch}",
)
async def run_check_repository_import_status(model: CheckRepositoryImportStatus) -> ValidatorConclusion:
    """Runs a check to see if the last import of the objects of a repository on a branch failed."""
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change])

    log = get_run_logger()
    client = get_client()
    database = await get_database()

    validator = await client.get(kind=CoreRepositoryValidator, id=model.validator_id)
    await validator.checks.fetch()

    async with database.start_session(read_only=True) as db:
        source_branch = await registry.get_branch(db=db, branch=model.source_branch)
        status_reader = RepositoryBranchSyncStatusReader(db=db)
        sync_status = await status_reader.get_status_written_on_branch(
            repository_id=model.repository_id, branch=source_branch
        )
        tracked_ref = None
        if sync_status == RepositorySyncStatus.ERROR_REF_MISSING:
            tracked_ref = await status_reader.get_tracked_ref(repository_id=model.repository_id, branch=source_branch)

    outcome = evaluate_import_status(
        sync_status=sync_status,
        internal_status=RepositoryInternalStatus(model.repository_internal_status),
        repository_name=model.repository_name,
        branch_name=model.source_branch,
        tracked_ref=tracked_ref,
    )
    if outcome.conclusion is ValidatorConclusion.FAILURE:
        log.warning(outcome.message)
    else:
        log.info(f"No import error reported for {model.repository_name} on {model.source_branch}")

    existing_check = None
    for relationship in validator.checks.peers:
        check_peer = relationship.peer
        if check_peer.typename == InfrahubKind.STANDARDCHECK and check_peer.kind.value == IMPORT_STATUS_CHECK_KIND:
            existing_check = check_peer

    if existing_check:
        existing_check.created_at.value = Timestamp().to_string()
        existing_check.message.value = outcome.message
        existing_check.conclusion.value = outcome.conclusion.value
        existing_check.severity.value = outcome.severity.value
        await existing_check.save()
    else:
        check = await client.create(
            kind=CoreStandardCheck,
            data={
                "name": IMPORT_STATUS_CHECK_NAME,
                "origin": model.repository_id,
                "kind": IMPORT_STATUS_CHECK_KIND,
                "validator": model.validator_id,
                "created_at": Timestamp().to_string(),
                "message": outcome.message,
                "conclusion": outcome.conclusion.value,
                "severity": outcome.severity.value,
            },
        )
        await check.save()

    return outcome.conclusion


@flow(
    name="git-repository-check-merge-conflict",
    flow_run_name="Check for merge conflicts between {model.source_branch} and {model.target_branch}",
)
async def run_check_merge_conflicts(model: CheckRepositoryMergeConflicts) -> ValidatorConclusion:
    """Runs a check to see if there are merge conflicts between two branches."""
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change])

    client = get_client()

    success_condition = "-"
    validator = await client.get(kind=CoreRepositoryValidator, id=model.validator_id)
    await validator.checks.fetch()

    repo = await get_initialized_repo(
        client=client,
        repository_id=model.repository_id,
        name=model.repository_name,
        repository_kind=InfrahubKind.REPOSITORY,
        # Merge-conflict checks only run for active read-write repositories, so the node is readable
        # on the proposed change's source branch.
        infrahub_branch_name=model.source_branch,
    )
    async with lock.registry.get(name=model.repository_name, namespace="repository"):
        conflicts = await repo.get_conflicts(source_branch=model.source_branch, dest_branch=model.target_branch)

    existing_checks = {}
    for relationship in validator.checks.peers:
        existing_check = relationship.peer
        if existing_check.typename == InfrahubKind.FILECHECK and existing_check.kind.value == MERGE_CONFLICT_CHECK_KIND:
            check_key = ""
            if existing_check.files.value:
                check_key = "".join(existing_check.files.value)
            check_key = f"-{check_key}"
            existing_checks[check_key] = existing_check

    if conflicts:
        validator_conclusion = ValidatorConclusion.FAILURE
        for conflict in conflicts:
            conflict_key = f"-{conflict}"
            if conflict_key in existing_checks:
                existing_checks[conflict_key].created_at.value = Timestamp().to_string()
                await existing_checks[conflict_key].save()
                existing_checks.pop(conflict_key)
            else:
                check = await client.create(
                    kind=CoreFileCheck,
                    data={
                        "name": conflict,
                        "origin": "ConflictCheck",
                        "kind": MERGE_CONFLICT_CHECK_KIND,
                        "validator": model.validator_id,
                        "created_at": Timestamp().to_string(),
                        "files": [conflict],
                        "conclusion": "failure",
                        "severity": "critical",
                    },
                )
                await check.save()

    elif success_condition in existing_checks:
        validator_conclusion = ValidatorConclusion.SUCCESS
        existing_checks[success_condition].created_at.value = Timestamp().to_string()
        await existing_checks[success_condition].save()
        existing_checks.pop(success_condition)

    else:
        validator_conclusion = ValidatorConclusion.SUCCESS
        check = await client.create(
            kind=CoreFileCheck,
            data={
                "name": "Merge Conflict Check",
                "origin": "ConflictCheck",
                "kind": MERGE_CONFLICT_CHECK_KIND,
                "validator": model.validator_id,
                "created_at": Timestamp().to_string(),
                "conclusion": validator_conclusion.value,
                "severity": "info",
            },
        )
        await check.save()

    database = await get_database()
    for check in existing_checks.values():
        async with database.start_transaction() as dbt:
            await NodeManager.delete(db=dbt, nodes=[check])

    return validator_conclusion


@flow(name="git-repository-run-user-check", flow_run_name="Execute user defined Check '{model.name}'")
async def run_user_check(model: UserCheckData) -> ValidatorConclusion:
    await add_tags(
        branches=[model.branch_name],
        nodes=[node_id for node_id in (model.check_instance_id, model.proposed_change) if node_id is not None],
    )

    log = get_run_logger()
    log.info(f"The check of {model.name!r} runs because of: {model.run_reason}")
    client = get_client()

    stored_check_id: str | None = None
    if model.validator_id is not None:
        stored_check_query = StoredUserCheckQuery(
            validator_id=model.validator_id, name=model.name, check_instance_id=model.check_instance_id
        )
        stored_check_id = stored_check_query.parse_response(
            response=await client.execute_graphql(
                query=stored_check_query.render_query(), variables=stored_check_query.variables()
            )
        )

    repo = await get_initialized_repo(
        client=client,
        repository_id=model.repository_id,
        name=model.repository_name,
        repository_kind=model.repository_kind,
        infrahub_branch_name=model.branch_name,
        commit=model.commit,
    )
    conclusion = ValidatorConclusion.FAILURE
    severity = "critical"
    try:
        check_run = await repo.execute_python_check.with_options(timeout_seconds=model.timeout)(
            branch_name=model.branch_name,
            location=model.file_path,
            class_name=model.class_name,
            client=client,
            commit=model.commit,
            params=model.variables,
            check_instance_id=model.check_instance_id,
        )  # type: ignore[call-overload]
        if check_run.passed:
            conclusion = ValidatorConclusion.SUCCESS
            severity = "info"
            log.info("The check passed")
        else:
            log.warning("The check reported failures")
            for entry in check_run.logs:
                log.warning(format_check_log_entry(entry))
        log_entries = check_run.log_entries
    except CheckError as exc:
        log.warning("The check failed to run")
        log.error(exc.message)
        log_entries = f"FATAL Error/n:{exc.message}"

    run_at = Timestamp().to_string()

    if model.check_instance_id is not None:
        # The check instance only exists on the branch of the run.
        check_instance = await client.get(
            kind=CoreCheckInstance, id=model.check_instance_id, branch=model.branch_name, raise_when_missing=False
        )
        if check_instance is None:
            log.warning(
                f"The check instance {model.check_instance_id} no longer exists on branch {model.branch_name!r}, "
                "so the outcome of this run is not stored on it"
            )
        else:
            check_instance.conclusion.value = conclusion.value
            check_instance.severity.value = severity
            check_instance.message.value = log_entries
            check_instance.last_run_at.value = run_at
            await check_instance.save()

    if model.validator_id is None:
        return conclusion

    if stored_check_id:
        check = await client.get(kind=CoreStandardCheck, id=stored_check_id)
        check.created_at.value = run_at
        check.message.value = log_entries
        check.conclusion.value = conclusion.value
        check.severity.value = severity
        if model.check_instance_id is not None:
            check.check_instance_id.value = model.check_instance_id
        await check.save()
    else:
        check = await client.create(
            kind=CoreStandardCheck,
            data={
                "name": model.name,
                "origin": model.repository_id,
                "kind": "CheckDefinition",
                "validator": model.validator_id,
                "created_at": run_at,
                "message": log_entries,
                "conclusion": conclusion.value,
                "severity": severity,
            }
            | ({"check_instance_id": model.check_instance_id} if model.check_instance_id is not None else {}),
        )
        await check.save()

    return conclusion
