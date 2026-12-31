"""Integration tests for InfrahubRepository and InfrahubReadOnlyRepository against a live remote."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import socket
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn
from uuid import uuid4

import git
import pytest
import yaml
from infrahub_sdk.branch import BranchStatus
from infrahub_sdk.exceptions import GraphQLError
from infrahub_sdk.protocols import CoreReadOnlyRepository as SdkCoreReadOnlyRepository
from infrahub_sdk.protocols import CoreRepository as SdkCoreRepository
from infrahub_sdk.task.models import TaskFilter, TaskState
from prefect.client.schemas.objects import StateType

from infrahub import config, lock
from infrahub.auth.session import AnonymousSession
from infrahub.checks.models import CheckDefinitionRunSource
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import (
    FullRegenerationReason,
    InfrahubKind,
    RepositoryDeliveryFailureCause,
    RepositoryDeliveryStatus,
    RepositoryInternalStatus,
    RepositoryOperationalStatus,
    RepositorySyncStatus,
)
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreReadOnlyRepository
from infrahub.core.registry import registry
from infrahub.exceptions import (
    RepositoryCredentialsError,
    RepositoryError,
    RepositoryPermissionError,
)
from infrahub.generators.constants import GeneratorDefinitionRunSource
from infrahub.git.constants import WRITE_ACCESS_PROBE_REF
from infrahub.git.convergence import WorktreeConverger
from infrahub.git.divergence.gateway import GitAncestryGateway
from infrahub.git.divergence.recorder import HistoryRewriteRecorder
from infrahub.git.divergence.store import SdkRepositoryRecordStore
from infrahub.git.models import GitRepositoryDeliveryRetry, GitRepositoryMerge
from infrahub.git.remote_refs import ensure_write_access, list_remote_refs
from infrahub.git.repository import InfrahubReadOnlyRepository, InfrahubRepository
from infrahub.git.tasks import (
    deliver_pending_merges,
    merge_git_repository,
    retry_repository_delivery,
    select_writable_branch_commits,
    sync_remote_repositories,
)
from infrahub.git.utils import get_repositories_commit_per_branch
from infrahub.git.writeback.constants import STALE_AFTER_SECONDS
from infrahub.git.writeback.models import AbandonmentRecord, DeliveryStage, HeldRegeneration, HeldWiden, PendingMerge
from infrahub.git.writeback.store import WritebackIntentStore
from infrahub.message_bus.messages import RefreshGitFetch
from infrahub.message_bus.messages.refresh_git_fetch import BranchCommitPair
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from infrahub.workflows.catalogue import (
    GIT_READ_ONLY_REPOSITORY_IMPORT_LAST_COMMIT,
    GIT_REPOSITORIES_PULL_READ_ONLY,
    GIT_REPOSITORY_DELIVERY_RETRY,
    TRIGGER_ARTIFACT_DEFINITION_GENERATE,
    TRIGGER_CHECK_DEFINITION_RUN,
    TRIGGER_GENERATOR_DEFINITION_RUN,
)
from tests.adapters.delivery_state import build_idle_delivery_state
from tests.constants import TestKind
from tests.helpers.schema import CAR_SCHEMA, load_schema
from tests.helpers.test_app import TestInfrahubApp, TestInfrahubAppHoldingWorkflows
from tests.helpers.workflow_override import override_workflow
from tests.integration.git.conftest import (
    GOGS_ADMIN,
    TrackedBranchRepository,
    bad_credentials_clone_url,
    commit_to_remote_branch,
    create_gogs_repo,
    create_remote_ref,
    gogs_branches_containing,
    gogs_clone_url,
    gogs_commit_parents,
    gogs_repo_branch_commit,
    gogs_repo_tag,
    grant_read_access,
    readonly_clone_url,
    tracked_branch_files,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator

    from fast_depends import Provider
    from infrahub_sdk import InfrahubClient
    from prefect.client.schemas.objects import State
    from testcontainers.core.container import DockerContainer

    from infrahub.core.protocols import CoreAccount, CoreArtifact, CoreGraphQLQuery, CoreRepository
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext
    from infrahub.git.repository import CollectedImports
    from infrahub.git.writeback.models import WritebackIntent
    from infrahub.workflows.constants import WorkflowPriority
    from infrahub.workflows.models import WorkflowDefinition, WorkflowInfo
    from tests.adapters.message_bus import BusSimulator
    from tests.adapters.workflow import HoldingWorkflowExecution
    from tests.helpers.git import GogsServer

SYNC_LOGGER = "infrahub.tasks"
RETRY_DELIVERY = """
mutation RetryDelivery($id: String!) {
    InfrahubRepositoryDeliveryRetry(data: {id: $id}) {
        ok
    }
}
"""

ABANDON_DELIVERY = """
mutation AbandonDelivery($id: String!, $queue_version: Int!) {
    InfrahubRepositoryDeliveryAbandon(data: {id: $id, queue_version: $queue_version}) {
        ok
    }
}
"""

ABANDONMENT_WRITER = """
query AbandonmentWriter($id: ID!) {
    CoreRepository(ids: [$id]) {
        edges { node { delivery_last_abandonment { updated_by { id } } } }
    }
}
"""


DELIVERY_STATE = """
query DeliveryState($id: ID!) {
    CoreRepository(ids: [$id]) {
        edges { node { delivery_status { value } delivery_failure_cause { value } delivery_progress { value } } }
    }
}
"""


def _push_commit_to_remote(container: DockerContainer, repo_name: str, filename: str, branch: str = "main") -> None:
    """Make a new commit directly in the remote server container and push it.

    Reuses the working clone that create_gogs_repo() left in /tmp/{repo_name}.
    """
    script = (
        f"set -e && "
        f"cd /tmp/{repo_name} && "
        f"git checkout {branch} && "
        f"git pull origin {branch} && "
        f"echo 'remote change' > {filename} && "
        f"git add {filename} && "
        f"git commit -m 'Remote-only commit [{filename}]' && "
        f"git push origin {branch}"
    )
    result = container.get_wrapped_container().exec_run(["bash", "-c", script], user="git")
    assert result.exit_code == 0, f"Remote commit failed (exit {result.exit_code}): {result.output.decode()}"


def _install_remote_branch_rejection_hook(container: DockerContainer, repo_name: str, branch: str = "main") -> None:
    """Install a pre-receive hook in the remote bare repository that rejects updates to one branch.

    Reproduces server-side branch protection or a missing push permission: the push is accepted
    at the transport level and the rejection arrives as a per-ref status.
    """
    script = f"""set -e
cd /data/git/repositories/{GOGS_ADMIN}/{repo_name}.git/hooks
if [ -f pre-receive ] && [ ! -f pre-receive.orig ]; then mv pre-receive pre-receive.orig; fi
cat > pre-receive <<'HOOK'
#!/bin/sh
while read old new ref; do
    if [ "$ref" = "refs/heads/{branch}" ]; then
        echo "branch {branch} is protected" >&2
        exit 1
    fi
done
exit 0
HOOK
chmod +x pre-receive
"""
    result = container.get_wrapped_container().exec_run(["bash", "-c", script], user="git")
    assert result.exit_code == 0, f"Hook install failed (exit {result.exit_code}): {result.output.decode()}"


def _remove_remote_branch_rejection_hook(container: DockerContainer, repo_name: str) -> None:
    """Remove the rejecting pre-receive hook, restoring the hook that was in place before."""
    script = f"""set -e
cd /data/git/repositories/{GOGS_ADMIN}/{repo_name}.git/hooks
rm -f pre-receive
if [ -f pre-receive.orig ]; then mv pre-receive.orig pre-receive; fi
"""
    result = container.get_wrapped_container().exec_run(["bash", "-c", script], user="git")
    assert result.exit_code == 0, f"Hook removal failed (exit {result.exit_code}): {result.output.decode()}"


def _remote_branch_contains(container: DockerContainer, repo_name: str, branch: str, commit: str) -> bool:
    """Return whether the history of a branch of the remote holds the commit."""
    result = container.get_wrapped_container().exec_run(
        [
            "git",
            f"--git-dir=/data/git/repositories/{GOGS_ADMIN}/{repo_name}.git",
            "merge-base",
            "--is-ancestor",
            commit,
            branch,
        ],
        user="git",
    )
    # Any other exit code means that Git could not answer, which is not a "no".
    assert result.exit_code in {0, 1}, f"Ancestry check failed (exit {result.exit_code}): {result.output.decode()}"
    return result.exit_code == 0


def _merge_on_remote(container: DockerContainer, repo_name: str, branch: str) -> str:
    """Merge a branch into main in the remote, as a user does by hand, and return the new head of main.

    The merge keeps the content of main, because a delivery checks only that main holds the commits of the branch.
    """
    script = (
        f"set -e && "
        f"cd /tmp/{repo_name} && "
        f"git fetch origin && "
        f"git checkout -B main origin/main && "
        f"git merge --no-edit -s ours origin/{branch} && "
        f"git push origin main"
    )
    result = container.get_wrapped_container().exec_run(["bash", "-c", script], user="git")
    assert result.exit_code == 0, f"Remote merge failed (exit {result.exit_code}): {result.output.decode()}"
    return gogs_repo_branch_commit(container, repo_name, "main")


async def _delivery_store(db: InfrahubDatabase) -> WritebackIntentStore:
    """Return the store of the delivery state of the repositories, which lives on the default branch."""
    return WritebackIntentStore(
        db=db,
        lock_registry=lock.registry,
        default_branch=await registry.get_branch(db=db),
        clock=partial(datetime.now, UTC),
    )


async def _delivery_state(db: InfrahubDatabase, repository_id: str) -> WritebackIntent:
    """Return the delivery state of the repository."""
    return await (await _delivery_store(db=db)).read(repository_id=repository_id)


async def _recorded_commit(db: InfrahubDatabase, repository_id: str) -> str | None:
    """Return the commit that the default branch records for the repository."""
    repository: CoreRepository = await NodeManager.get_one(
        db=db, id=repository_id, kind=InfrahubKind.REPOSITORY, raise_on_error=True
    )
    return repository.commit.value


class _OnLogLine(logging.Handler):
    """Run the action each time the logger emits a line that starts with the prefix."""

    def __init__(self, *, prefix: str, action: Callable[[], object]) -> None:
        super().__init__()
        self.prefix = prefix
        self.action = action

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage().startswith(self.prefix):
            self.action()


@contextmanager
def _on_log_line(prefix: str, action: Callable[[], object]) -> Generator[None]:
    """Run the action inside each logging call of the run logger whose line matches, so an exception stops the caller."""
    handler = _OnLogLine(prefix=prefix, action=action)
    logger = logging.getLogger(SYNC_LOGGER)
    logger.addHandler(handler)
    try:
        yield
    finally:
        logger.removeHandler(handler)


class _KilledAttemptError(Exception):
    """Ends a delivery attempt at a point where its worker can die."""


def _delivery_log_lines(caplog: pytest.LogCaptureFixture, repository_name: str) -> list[str]:
    """Return the start line of each delivery attempt of the repository, and every warning or error of the run logger."""
    start = f"Delivery attempt of repository {repository_name} starts"
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == SYNC_LOGGER and (record.levelno >= logging.WARNING or record.getMessage().startswith(start))
    ]


async def _sync_new_branch(
    *,
    db: InfrahubDatabase,
    client: InfrahubClient,
    container: DockerContainer,
    repo_name: str,
    repository_id: str,
    branch_name: str,
    import_branch: bool = True,
) -> str:
    """Create a branch that syncs with Git and adds a file that main lacks, and return the head of its remote branch.

    Args:
        import_branch: Record the head of the remote branch on the branch. Otherwise the branch keeps the commit of main.

    """
    await client.branch.create(branch_name=branch_name, sync_with_git=True)
    source_commit = commit_to_remote_branch(
        container, repo_name, branch=branch_name, files={f"{branch_name}.txt": f"{branch_name}\n"}
    )
    if not import_branch:
        return source_commit

    await _import_branch(client=client, repo_name=repo_name, repository_id=repository_id, branch_name=branch_name)
    on_branch: CoreRepository = await NodeManager.get_one(
        db=db, id=repository_id, kind=InfrahubKind.REPOSITORY, branch=branch_name, raise_on_error=True
    )
    assert on_branch.commit.value == source_commit, "the branch does not record the commit of its file"
    return source_commit


async def _import_branch(*, client: InfrahubClient, repo_name: str, repository_id: str, branch_name: str) -> None:
    """Pull the head of the remote branch into Infrahub for this repository only."""
    # A synchronisation visits every repository of the stack, so only this repository pulls the branch.
    repo = await InfrahubRepository.init(
        id=repository_id, name=repo_name, client=client, infrahub_branch_name=registry.default_branch
    )
    await repo.fetch()
    await repo.pull(branch_name=branch_name)


async def _retry_states(client: InfrahubClient, repository_id: str) -> list[TaskState]:
    """Return the state of each retry run of the repository's pending pushes."""
    tasks = await client.task.filter(
        filter=TaskFilter(workflow=[GIT_REPOSITORY_DELIVERY_RETRY.name], related_node__ids=[repository_id])
    )
    return [task.state for task in tasks]


CARD_GROUP = "delivery-remote-advanced-people"
CARD_DEFINITION = "delivery-remote-advanced-card"


def _card_files(version: int, extra_query: str | None = None) -> dict[str, str]:
    """Return a repository configuration whose artifact definition renders a card of each person, at a version."""
    queries = [{"name": "delivery_remote_advanced_person", "file_path": "person.gql"}]
    extra_files = {}
    if extra_query:
        queries.append({"name": extra_query, "file_path": "extra.gql"})
        extra_files["extra.gql"] = f"query {extra_query} {{ TestingPerson {{ count }} }}\n"
    repository_config = {
        "queries": queries,
        "jinja2_transforms": [
            {
                "name": "delivery_remote_advanced_card",
                "query": "delivery_remote_advanced_person",
                "template_path": "card.j2",
            }
        ],
        "artifact_definitions": [
            {
                "name": CARD_DEFINITION,
                "artifact_name": f"card-v{version}",
                "parameters": {"name": "name__value"},
                "content_type": "text/plain",
                "targets": CARD_GROUP,
                "transformation": "delivery_remote_advanced_card",
            }
        ],
    }
    return {
        ".infrahub.yml": yaml.safe_dump(repository_config),
        "person.gql": (
            "query delivery_remote_advanced_person($name: String!) "
            "{ TestingPerson(name__value: $name) { edges { node { name { value } } } } }\n"
        ),
        "card.j2": f"Card v{version} of {{{{ data.TestingPerson.edges[0].node.name.value }}}}",
        **extra_files,
    }


async def _card_artifacts(db: InfrahubDatabase, client: InfrahubClient) -> list[tuple[str | None, str]]:
    """Return the name and the stored content of each artifact of the card definition on the default branch."""
    artifacts: list[CoreArtifact] = await NodeManager.query(
        db=db, schema=InfrahubKind.ARTIFACT, filters={"definition__name__value": CARD_DEFINITION}
    )
    return [
        (artifact.name.value, await client.object_store.get(identifier=str(artifact.storage_id.value)))
        for artifact in artifacts
    ]


async def _query_names(db: InfrahubDatabase, repository_id: str) -> set[str]:
    queries: list[CoreGraphQLQuery] = await NodeManager.query(
        db=db, schema=InfrahubKind.GRAPHQLQUERY, filters={"repository__ids": [repository_id]}
    )
    return {query.name.value for query in queries}


class RecordingLocalWorkflow(WorkflowLocalExecution):
    """Run each workflow in this process, as the test stack does, and keep each submission in order."""

    def __init__(self) -> None:
        self.submitted: list[tuple[str, dict[str, Any]]] = []

    async def submit_workflow(
        self,
        workflow: WorkflowDefinition,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> WorkflowInfo:
        self.submitted.append((workflow.name, dict(parameters or {})))
        return await super().submit_workflow(
            workflow=workflow, context=context, parameters=parameters, tags=tags, priority=priority
        )


@dataclass(frozen=True)
class TransientFaultCase:
    name: str
    stage: DeliveryStage
    """The step of the first attempt that finds the remote closed."""
    fault_from: str
    """The start of the log line from which the clone points at a closed port, with a `{repository}` field."""
    error: str
    """The message of the failed step, with a `{repository}` field."""


TRANSIENT_FAULT_CASES: list[TransientFaultCase] = [
    TransientFaultCase(
        name="fault_at_fetch",
        stage=DeliveryStage.FETCH,
        fault_from="Delivery attempt of repository {repository} starts",
        error="Unable to fetch from the remote of repository {repository}, please check that the remote is reachable.",
    ),
    # The attempt writes this line after its fetch, so only its push finds the remote closed.
    TransientFaultCase(
        name="fault_at_push",
        stage=DeliveryStage.PUSH,
        fault_from="The remote branch main of repository {repository} is at",
        error="Unable to push to the remote of repository {repository}, please check that the remote is reachable.",
    ),
]


@dataclass(frozen=True)
class SyncedBranchRepository:
    """A repository on a remote of its own, with a branch that syncs with Git and holds a file that main lacks."""

    name: str
    node_id: str
    branch_name: str
    trunk_commit: str
    """The head of the default branch of the remote, which Infrahub records."""
    source_commit: str
    """The head of the branch on the remote, which Infrahub records on the branch unless the import was skipped."""


async def _sync_another_branch(
    *,
    db: InfrahubDatabase,
    client: InfrahubClient,
    container: DockerContainer,
    repository: SyncedBranchRepository,
    branch_name: str,
) -> SyncedBranchRepository:
    """Return the repository with another branch that syncs with Git and adds a file of its own."""
    source_commit = await _sync_new_branch(
        db=db,
        client=client,
        container=container,
        repo_name=repository.name,
        repository_id=repository.node_id,
        branch_name=branch_name,
    )
    return replace(repository, branch_name=branch_name, source_commit=source_commit)


def _deferral_messages(caplog: pytest.LogCaptureFixture, repository: SyncedBranchRepository) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == SYNC_LOGGER
        and record.getMessage().startswith("Deferred the synchronization of ")
        and f" of repository {repository.name} " in record.getMessage()
    ]


class LiveDeliveryFixtures:
    @pytest.fixture
    def reject_pushes_to_main(self, gogs_server: GogsServer) -> Generator[Callable[[str], Callable[[], None]]]:
        """Yield a callable that makes a remote reject pushes to main, and returns a callable that lifts the rejection."""
        rejected: list[str] = []

        def reject(repo_name: str) -> Callable[[], None]:
            _install_remote_branch_rejection_hook(container=gogs_server.container, repo_name=repo_name)
            rejected.append(repo_name)
            return partial(_remove_remote_branch_rejection_hook, container=gogs_server.container, repo_name=repo_name)

        yield reject
        for repo_name in rejected:
            _remove_remote_branch_rejection_hook(container=gogs_server.container, repo_name=repo_name)

    @pytest.fixture
    def immediate_delivery_retries(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Run the retries of the delivery task with no wait, so a retry shows at once and costs no real delay."""
        monkeypatch.setattr(
            "infrahub.git.tasks.deliver_pending_merges", deliver_pending_merges.with_options(retry_delay_seconds=0)
        )

    @pytest.fixture
    def synced_branch_repository(
        self,
        initialize_registry: None,
        git_repos_dir_module_scope: Path,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
    ) -> Callable[..., Awaitable[SyncedBranchRepository]]:
        """Return a factory for a repository whose branch adds a file that the default branch does not have.

        Each test gets a remote and a repository of its own, so a queued merge of one test never reaches another.
        The files of `trunk_files` are on the default branch before the repository and its branch exist. With
        `import_branch` off, the branch keeps the commit of main, as before a synchronisation imports its new commit.
        """

        async def create(
            branch_name: str, trunk_files: dict[str, str] | None = None, import_branch: bool = True
        ) -> SyncedBranchRepository:
            repo_name = f"{branch_name}-repo"
            location = create_gogs_repo(gogs_server.base_url, gogs_server.token, repo_name, gogs_server.container)
            if trunk_files:
                commit_to_remote_branch(gogs_server.container, repo_name, branch="main", files=trunk_files)
            node = await client.create(kind=InfrahubKind.REPOSITORY, data={"name": repo_name, "location": location})
            await node.save()
            source_commit = await _sync_new_branch(
                db=db,
                client=client,
                container=gogs_server.container,
                repo_name=repo_name,
                repository_id=node.id,
                branch_name=branch_name,
                import_branch=import_branch,
            )
            return SyncedBranchRepository(
                name=repo_name,
                node_id=node.id,
                branch_name=branch_name,
                trunk_commit=gogs_repo_branch_commit(gogs_server.container, repo_name, "main"),
                source_commit=source_commit,
            )

        return create

    async def _retry_delivery(self, client: InfrahubClient, repository: SyncedBranchRepository) -> None:
        """Ask for a retry of the pending pushes of the repository, as a user does, on the default branch.

        The local workflow runs the retry inside the request, so a retry run that fails comes back as the error of the
        mutation.
        """
        await client.execute_graphql(
            query=RETRY_DELIVERY, variables={"id": repository.node_id}, branch_name=registry.default_branch
        )


class TestRepositoryRemoteOperations(LiveDeliveryFixtures, TestInfrahubApp):
    """Live-remote tests for InfrahubRepository and InfrahubReadOnlyRepository.

    Each fixture sets up an isolated Gogs repository and Infrahub node for its
    scenario.  Tests are isolated by repo name and node ID; they share the same
    Infrahub stack instance to avoid paying per-class setup costs.
    """

    @pytest.fixture(scope="class")
    async def auth_failure_dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        git_repos_dir_module_scope: Path,
        gogs_server: GogsServer,
    ) -> dict:
        repo_name = "auth-failure-repo"
        # Create the repo as *private* so the server requires authentication even
        # for clone operations.  Public repos allow anonymous read access, which means
        # the embedded bad credentials are never presented to the server and the clone
        # succeeds — defeating the purpose of this test.
        create_gogs_repo(
            gogs_server.base_url,
            gogs_server.token,
            repo_name,
            gogs_server.container,
            private=True,
        )
        bad_url = bad_credentials_clone_url(gogs_server.base_url, repo_name)

        # Pre-create the Infrahub node directly in the DB — not via the HTTP API — so
        # that no automatic sync is triggered and _update_operational_status() has a
        # node to write to when the clone fails.
        obj = await Node.init(schema=InfrahubKind.REPOSITORY, db=db)
        await obj.new(db=db, name=repo_name, location=bad_url)
        await obj.save(db=db)
        return {"repo_name": repo_name, "node_id": obj.id, "bad_url": bad_url}

    @pytest.fixture(scope="class")
    async def push_rejection_dataset(
        self,
        initialize_registry: None,
        git_repos_dir_module_scope: Path,
        client: InfrahubClient,
        gogs_server: GogsServer,
    ) -> dict:
        repo_name = "push-rejection-repo"
        repo_url = create_gogs_repo(gogs_server.base_url, gogs_server.token, repo_name, gogs_server.container)
        node = await client.create(
            kind=InfrahubKind.REPOSITORY,
            data={"name": repo_name, "location": repo_url},
        )
        await node.save()
        return {"repo_name": repo_name, "node_id": node.id}

    @pytest.fixture
    def block_commit_worktree(self) -> Generator[Callable[[Path], Callable[[], None]]]:
        """Yield a callable that occupies a commit worktree directory, returning a callable that releases it."""
        blocked: list[Path] = []

        def block(directory: Path) -> Callable[[], None]:
            directory.mkdir()
            (directory / "blocker.txt").write_text("blocking worktree creation\n")
            blocked.append(directory)

            def release() -> None:
                shutil.rmtree(directory, ignore_errors=True)

            return release

        yield block
        for directory in blocked:
            shutil.rmtree(directory, ignore_errors=True)

    @pytest.fixture(scope="class")
    async def readonly_sync_dataset(
        self,
        initialize_registry: None,
        git_repos_dir_module_scope: Path,
        client: InfrahubClient,
        gogs_server: GogsServer,
    ) -> dict:
        repo_name = "readonly-sync-repo"
        repo_url = create_gogs_repo(gogs_server.base_url, gogs_server.token, repo_name, gogs_server.container)
        branch = await client.branch.create(branch_name="ro_sync_test", sync_with_git=False)
        node = await client.create(
            kind=InfrahubKind.READONLYREPOSITORY,
            branch=branch.name,
            name=repo_name,
            location=repo_url,
            ref="main",
        )
        await node.save()
        return {"repo_name": repo_name, "node_id": node.id, "branch_name": branch.name}

    @pytest.fixture(scope="class")
    async def master_only_dataset(
        self,
        initialize_registry: None,
        git_repos_dir_module_scope: Path,
        gogs_server: GogsServer,
    ) -> dict:
        repo_name = "master-only-repo"
        repo_url = create_gogs_repo(
            gogs_server.base_url,
            gogs_server.token,
            repo_name,
            gogs_server.container,
            create_main=False,
        )
        return {
            "repo_name": repo_name,
            "repo_url": repo_url,
            "master_commit": gogs_repo_branch_commit(gogs_server.container, repo_name, "master"),
        }

    @pytest.fixture(scope="class")
    async def tag_pinned_dataset(
        self,
        initialize_registry: None,
        git_repos_dir_module_scope: Path,
        gogs_server: GogsServer,
    ) -> dict:
        repo_name = "tag-pinned-repo"
        tag_name = "v1.0.0"
        repo_url = create_gogs_repo(
            gogs_server.base_url,
            gogs_server.token,
            repo_name,
            gogs_server.container,
            create_main=False,
        )
        gogs_repo_tag(gogs_server.container, repo_name, tag_name)

        return {"repo_name": repo_name, "repo_url": repo_url, "tag_name": tag_name}

    async def test_connecting_with_a_default_branch_absent_from_the_remote_is_rejected(
        self,
        master_only_dataset: dict,
        db: InfrahubDatabase,
        client: InfrahubClient,
    ) -> None:
        """A default branch the remote does not have is rejected, leaves nothing behind, and a corrected retry connects."""
        repo_name = master_only_dataset["repo_name"]
        repo_url = master_only_dataset["repo_url"]

        rejected = await client.create(
            kind=InfrahubKind.REPOSITORY,
            data={"name": repo_name, "location": repo_url},
        )
        with pytest.raises(GraphQLError) as exc:
            await rejected.save()

        assert [error["message"] for error in exc.value.errors] == [
            f"Branch 'main' does not exist on the remote repository {repo_name}; "
            "the remote's default branch is 'master'."
        ]
        assert await NodeManager.query(db=db, schema=InfrahubKind.REPOSITORY, filters={"name__value": repo_name}) == []

        retried = await client.create(
            kind=InfrahubKind.REPOSITORY,
            data={"name": repo_name, "location": repo_url, "default_branch": "master"},
        )
        await retried.save()

        repository: CoreRepository = await NodeManager.get_one(
            db=db, id=retried.id, kind=InfrahubKind.REPOSITORY, raise_on_error=True
        )
        assert repository.default_branch.value == "master"
        assert repository.commit.value == master_only_dataset["master_commit"]
        assert repository.internal_status.value == RepositoryInternalStatus.ACTIVE.value
        assert repository.operational_status.value == RepositoryOperationalStatus.ONLINE.value

    async def test_connecting_a_read_only_repository_pinned_to_a_tag_is_not_branch_checked(
        self,
        tag_pinned_dataset: dict,
        db: InfrahubDatabase,
        client: InfrahubClient,
    ) -> None:
        """A read-only repository tracks a ref no branch listing can confirm, so it is connected unchecked."""
        node = await client.create(
            kind=InfrahubKind.READONLYREPOSITORY,
            data={
                "name": tag_pinned_dataset["repo_name"],
                "location": tag_pinned_dataset["repo_url"],
                "ref": tag_pinned_dataset["tag_name"],
            },
        )
        await node.save()

        repository: CoreReadOnlyRepository = await NodeManager.get_one(
            db=db, id=node.id, kind=InfrahubKind.READONLYREPOSITORY, raise_on_error=True
        )
        assert repository.ref.value == tag_pinned_dataset["tag_name"]
        assert repository.operational_status.value == RepositoryOperationalStatus.ONLINE.value

    async def test_unreachable_remote_reports_a_connectivity_error(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
    ) -> None:
        """An unreachable remote is reported as a connectivity failure, never as a missing-branch failure."""
        repo_name = "unreachable-repo"

        node = await client.create(
            kind=InfrahubKind.REPOSITORY,
            data={
                "name": repo_name,
                "location": "http://localhost:1/nonexistent.git",
                "default_branch": "master",
            },
        )
        with pytest.raises(GraphQLError) as exc:
            await node.save()

        assert [error["message"] for error in exc.value.errors] == [
            f"Unable to clone the repository {repo_name}, please check the address and the credential"
        ]
        assert await NodeManager.query(db=db, schema=InfrahubKind.REPOSITORY, filters={"name__value": repo_name}) == []

    async def test_clone_with_wrong_credentials_raises_credentials_error(
        self,
        auth_failure_dataset: dict,
        db: InfrahubDatabase,
        client: InfrahubClient,
    ) -> None:
        """Cloning with invalid credentials raises RepositoryCredentialsError and persists ERROR_CRED status.

        Uses a fresh clone against a real server so the bad credentials are always
        presented directly, bypassing any cached credential state.
        """
        with pytest.raises(
            RepositoryCredentialsError,
            match=r"^Authentication failed for auth-failure-repo, please validate the credentials\.$",
        ):
            await InfrahubRepository.new(
                id=auth_failure_dataset["node_id"],
                name=auth_failure_dataset["repo_name"],
                location=auth_failure_dataset["bad_url"],
                client=client,
                infrahub_branch_name="main",
            )

        updated: CoreRepository = await NodeManager.get_one(
            db=db,
            id=auth_failure_dataset["node_id"],
            kind=InfrahubKind.REPOSITORY,
            raise_on_error=True,
        )
        assert updated.operational_status.value == RepositoryOperationalStatus.ERROR_CRED.value

    async def test_failed_connectivity_check_persists_error_status(
        self,
        auth_failure_dataset: dict,
        db: InfrahubDatabase,
        client: InfrahubClient,
    ) -> None:
        """A failed connectivity check writes an error operational status back to the repository node.

        The check used to report the failure only to the caller, leaving operational_status stuck on
        its last value, so an unreachable repository kept showing as online.
        """
        node_id = auth_failure_dataset["node_id"]

        # Start from a known-good status so the assertion proves the check flipped it.
        repo_before: CoreRepository = await NodeManager.get_one(
            db=db, id=node_id, kind=InfrahubKind.REPOSITORY, raise_on_error=True
        )
        repo_before.operational_status.value = RepositoryOperationalStatus.ONLINE.value
        await repo_before.save(db=db)

        query = """
        mutation InfrahubRepositoryConnectivity($id: String!) {
            InfrahubRepositoryConnectivity(data: {id: $id}) {
                ok
                message
            }
        }
        """
        result = await client.execute_graphql(query=query, variables={"id": node_id})
        assert result["InfrahubRepositoryConnectivity"]["ok"] is False

        repo_after: CoreRepository = await NodeManager.get_one(
            db=db, id=node_id, kind=InfrahubKind.REPOSITORY, raise_on_error=True
        )
        assert repo_after.operational_status.value == RepositoryOperationalStatus.ERROR_CRED.value

    async def test_push_rejected_non_fast_forward(
        self,
        push_rejection_dataset: dict,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
    ) -> None:
        """push() raises RepositoryError when the remote rejects a non-fast-forward push.

        The remote is left unchanged: the rejected local commit is not delivered.
        """
        repo_name = push_rejection_dataset["repo_name"]

        repository: CoreRepository = await NodeManager.get_one(
            db=db,
            id=push_rejection_dataset["node_id"],
            kind=InfrahubKind.REPOSITORY,
            raise_on_error=True,
        )
        infrahub_repo = await InfrahubRepository.init(
            id=repository.id,
            name=repo_name,
            client=client,
            infrahub_branch_name="main",
        )

        _push_commit_to_remote(gogs_server.container, repo_name, "remote_advance.txt")

        # Without fetching first, our local history diverges from the remote.
        git_repo = infrahub_repo.get_git_repo_main()
        local_file = Path(str(git_repo.working_dir)) / "local_diverge.txt"
        local_file.write_text("local only")
        git_repo.index.add(["local_diverge.txt"])
        local_commit = str(git_repo.index.commit("Local-only commit"))

        with pytest.raises(
            RepositoryError,
            match=(
                rf"^Unable to push the branch main to the remote for repository {repo_name}: "
                r"the remote branch has commits that are missing locally \(non-fast-forward\): "
                r"\[rejected\] \(fetch first\)$"
            ),
        ):
            await infrahub_repo.push("main")

        git_repo.remotes.origin.fetch()
        remote_main_commit = str(git_repo.commit("origin/main"))
        assert remote_main_commit != local_commit

    async def test_sync_from_remote_detects_new_commit(
        self,
        readonly_sync_dataset: dict,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
    ) -> None:
        """sync_from_remote() returns True and performs the sync when the remote has advanced."""
        repo_name = readonly_sync_dataset["repo_name"]
        branch_name = readonly_sync_dataset["branch_name"]

        repository: CoreReadOnlyRepository = await NodeManager.get_one(
            db=db,
            id=readonly_sync_dataset["node_id"],
            kind=InfrahubKind.READONLYREPOSITORY,
            branch=branch_name,
            raise_on_error=True,
        )
        infrahub_repo = await InfrahubReadOnlyRepository.init(
            id=repository.id,
            name=repo_name,
            ref=repository.ref.value,
            infrahub_branch_name=branch_name,
            client=client,
        )

        commit_before = str(infrahub_repo.get_git_repo_main().head.commit)

        _push_commit_to_remote(gogs_server.container, repo_name, "new_remote_file.txt")

        git_repo = infrahub_repo.get_git_repo_main()
        git_repo.remotes.origin.fetch()
        commit_after_remote = str(git_repo.commit("origin/main"))
        assert commit_after_remote != commit_before

        synced = await infrahub_repo.sync_from_remote(commit=commit_after_remote)

        assert synced is True

    async def test_sync_from_remote_returns_false_when_up_to_date(
        self,
        readonly_sync_dataset: dict,
        db: InfrahubDatabase,
        client: InfrahubClient,
    ) -> None:
        """sync_from_remote() returns False when local already matches the given commit."""
        repo_name = readonly_sync_dataset["repo_name"]
        branch_name = readonly_sync_dataset["branch_name"]

        repository: CoreReadOnlyRepository = await NodeManager.get_one(
            db=db,
            id=readonly_sync_dataset["node_id"],
            kind=InfrahubKind.READONLYREPOSITORY,
            branch=branch_name,
            raise_on_error=True,
        )
        infrahub_repo = await InfrahubReadOnlyRepository.init(
            id=repository.id,
            name=repo_name,
            ref=repository.ref.value,
            infrahub_branch_name=branch_name,
            client=client,
        )

        current_commit = str(infrahub_repo.get_git_repo_main().head.commit)
        synced = await infrahub_repo.sync_from_remote(commit=current_commit)

        assert synced is False

    @pytest.fixture(scope="class")
    async def write_probe_dataset(
        self,
        initialize_registry: None,
        git_repos_dir_module_scope: Path,
        gogs_server: GogsServer,
    ) -> dict:
        repo_name = "write-probe-repo"
        # Private repo + a read-only collaborator: the collaborator can clone but not push,
        # which is the shape of a read-write repository whose credentials lack write access.
        create_gogs_repo(gogs_server.base_url, gogs_server.token, repo_name, gogs_server.container, private=True)
        grant_read_access(gogs_server.base_url, gogs_server.token, repo_name)
        return {
            "repo_name": repo_name,
            "writable_url": gogs_clone_url(gogs_server.base_url, repo_name),
            "readonly_url": readonly_clone_url(gogs_server.base_url, repo_name),
        }

    async def test_write_probe_discriminates_read_from_write_access(self, write_probe_dataset: dict) -> None:
        """The write probe rejects a read-only credential while the read-only check accepts it.

        Asserting both directions on the same URL is what proves the probe, not the URL, makes the
        difference: read access alone passes the ref listing but not the write probe.
        """
        repo_name = write_probe_dataset["repo_name"]
        readonly_url = write_probe_dataset["readonly_url"]

        # Read access alone satisfies the read-gated check.
        list_remote_refs(name=repo_name, url=readonly_url)

        # The same credential is rejected once write access is required.
        with pytest.raises(
            RepositoryPermissionError,
            match=(
                rf"^Write access to repository {repo_name} was denied\. The credentials can read but not push; "
                r"grant the token write access to the repository\.$"
            ),
        ):
            ensure_write_access(name=repo_name, url=readonly_url)

        # A credential that can write passes the write probe on the same repository.
        ensure_write_access(name=repo_name, url=write_probe_dataset["writable_url"])

    async def test_write_probe_never_mutates_remote(self, write_probe_dataset: dict, gogs_server: GogsServer) -> None:
        """The write probe leaves the remote's refs untouched, even when the probe ref already exists.

        This is the assertion that stops a later refactor from dropping --dry-run: a non-dry-run
        delete of the probe ref would remove it here.
        """
        repo_name = write_probe_dataset["repo_name"]
        writable_url = write_probe_dataset["writable_url"]

        create_remote_ref(gogs_server.container, repo_name, WRITE_ACCESS_PROBE_REF)
        cmd = git.cmd.Git()
        refs_before = cmd.ls_remote(writable_url)
        assert f"refs/heads/{WRITE_ACCESS_PROBE_REF}" in refs_before

        ensure_write_access(name=repo_name, url=writable_url)

        refs_after = cmd.ls_remote(writable_url)
        assert refs_after == refs_before

    async def test_create_read_write_repository_without_push_access_is_rejected(
        self,
        initialize_registry: None,
        git_repos_dir_module_scope: Path,
        gogs_server: GogsServer,
        db: InfrahubDatabase,
        client: InfrahubClient,
    ) -> None:
        """Creating a read-write repository whose credentials cannot push fails and leaves no node behind."""
        repo_name = "reject-write-repo"
        create_gogs_repo(gogs_server.base_url, gogs_server.token, repo_name, gogs_server.container, private=True)
        grant_read_access(gogs_server.base_url, gogs_server.token, repo_name)
        readonly_url = readonly_clone_url(gogs_server.base_url, repo_name)

        node = await client.create(kind=InfrahubKind.REPOSITORY, data={"name": repo_name, "location": readonly_url})
        with pytest.raises(
            GraphQLError,
            match=(
                rf"Write access to repository {repo_name} was denied\. The credentials can read but not push; "
                r"grant the token write access to the repository\."
            ),
        ):
            await node.save()

        leftover = await NodeManager.query(db=db, schema=InfrahubKind.REPOSITORY, filters={"name__value": repo_name})
        assert leftover == []

    async def test_create_read_only_repository_with_read_only_credentials_succeeds(
        self,
        initialize_registry: None,
        git_repos_dir_module_scope: Path,
        gogs_server: GogsServer,
        db: InfrahubDatabase,
        client: InfrahubClient,
    ) -> None:
        """A read-only repository created with read-only credentials succeeds; it is never write-probed."""
        repo_name = "readonly-creds-repo"
        create_gogs_repo(gogs_server.base_url, gogs_server.token, repo_name, gogs_server.container, private=True)
        grant_read_access(gogs_server.base_url, gogs_server.token, repo_name)
        readonly_url = readonly_clone_url(gogs_server.base_url, repo_name)

        branch = await client.branch.create(branch_name="ro_readonly_creds", sync_with_git=False)
        node = await client.create(
            kind=InfrahubKind.READONLYREPOSITORY,
            branch=branch.name,
            name=repo_name,
            location=readonly_url,
            ref="main",
        )
        await node.save()

        created: CoreReadOnlyRepository = await NodeManager.get_one(
            db=db,
            id=node.id,
            kind=InfrahubKind.READONLYREPOSITORY,
            branch=branch.name,
            raise_on_error=True,
        )
        assert created.name.value == repo_name

    async def _run_merge_flow(
        self, client: InfrahubClient, repository: SyncedBranchRepository, entry: PendingMerge, enqueued: bool
    ) -> State:
        """Run the Git merge flow that the merge of the branch of the repository submits.

        Args:
            enqueued: The branch merge queued `entry`, so the flow does not queue it again.

        """
        main = await client.branch.get(branch_name=registry.default_branch)
        model = GitRepositoryMerge(
            repository_id=repository.node_id,
            repository_name=repository.name,
            internal_status=RepositoryInternalStatus.ACTIVE.value,
            source_branch=repository.branch_name,
            destination_branch=main.name,
            destination_branch_id=main.id,
            repository_kind=InfrahubKind.REPOSITORY,
            pending_merge=entry,
            pending_merge_enqueued=enqueued,
        )
        context = InfrahubContext(branch=BranchContext(name=main.name), account=AnonymousSession())
        return await merge_git_repository(model=model, context=context, return_state=True)

    async def test_a_merge_that_the_remote_refuses_stays_queued_with_the_remote_message(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
    ) -> None:
        """A merge that the remote refuses stays queued, and the repository shows why in the words of the remote."""
        repository = await synced_branch_repository("delivery-visible")
        reject_pushes_to_main(repository.name)

        await client.branch.merge(branch_name=repository.branch_name)

        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (state.status, state.cause, state.error) == (
            RepositoryDeliveryStatus.ACTION_REQUIRED,
            RepositoryDeliveryFailureCause.PERMISSION,
            "remote: branch main is protected\n"
            "Unable to push the branch main to the remote for repository delivery-visible-repo: "
            "the remote refused the update (for example missing push permission or branch protection): "
            "[remote rejected] (pre-receive hook declined)",
        )
        assert [
            (entry.source_branch, entry.source_git_branch, entry.source_commit) for entry in state.queue.entries
        ] == [(repository.branch_name, repository.branch_name, repository.source_commit)]
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.trunk_commit
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.trunk_commit

    async def test_a_merge_is_pushed_recorded_and_broadcast_on_its_first_attempt(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        bus_simulator: BusSimulator,
        fast_forward_merges: None,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
    ) -> None:
        """A merge that the remote accepts leaves nothing pending, and the workers fetch the commit it pushed.

        The merge fast-forwards the default branch, so the pushed commit is the head of the branch.
        """
        repository = await synced_branch_repository("delivery-first-attempt")
        main = await client.branch.get(branch_name=registry.default_branch)
        sent_before = len(bus_simulator.messages)

        await client.branch.merge(branch_name=repository.branch_name)

        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (state.status, state.cause, state.error, state.queue.entries, state.last_delivered_commit) == (
            RepositoryDeliveryStatus.NONE,
            None,
            None,
            (),
            repository.source_commit,
        )
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.source_commit
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.source_commit
        assert [
            (message.infrahub_branch_name, message.infrahub_branch_id, message.commit)
            for message in bus_simulator.messages[sent_before:]
            if isinstance(message, RefreshGitFetch) and message.repository_id == repository.node_id
        ] == [(main.name, main.id, repository.source_commit)]

    async def test_a_merge_waits_for_the_sync_to_import_the_new_commit_of_its_branch(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        fast_forward_merges: None,
        synced_branch_repository: Callable[..., Awaitable[SyncedBranchRepository]],
    ) -> None:
        """The branch records the commit of main, so only its remote head shows the commit that the merge would lose."""
        repository = await synced_branch_repository("unimported-commit", import_branch=False)
        on_branch: CoreRepository = await NodeManager.get_one(
            db=db,
            id=repository.node_id,
            kind=InfrahubKind.REPOSITORY,
            branch=repository.branch_name,
            raise_on_error=True,
        )
        assert on_branch.commit.value == repository.trunk_commit

        with pytest.raises(GraphQLError) as exc:
            await client.branch.merge(branch_name=repository.branch_name)

        assert [error["message"] for error in exc.value.errors] == [
            f"Unable to merge branch {repository.branch_name}, because Infrahub has not recorded the latest commit "
            f"of branch {repository.branch_name} of repository {repository.name} ({repository.source_commit} on the "
            f"remote, {repository.trunk_commit} in Infrahub). Merge again after Infrahub records the latest commit "
            "of that branch."
        ]
        assert (await client.branch.get(branch_name=repository.branch_name)).status == BranchStatus.OPEN
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.trunk_commit
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.trunk_commit

        await _import_branch(
            client=client,
            repo_name=repository.name,
            repository_id=repository.node_id,
            branch_name=repository.branch_name,
        )
        await client.branch.merge(branch_name=repository.branch_name)

        assert (await client.branch.get(branch_name=repository.branch_name)).status == BranchStatus.MERGED
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.source_commit
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.source_commit

    async def test_a_merge_whose_source_commit_the_remote_discarded_is_refused(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
    ) -> None:
        """A retry pushes nothing when the remote branch of a queued merge no longer holds its commit.

        This worker still holds the discarded commit, so only the check of the source branch keeps it off the remote.
        """
        repository = await synced_branch_repository("delivery-source-discarded")
        lift_rejection = reject_pushes_to_main(repository.name)
        await client.branch.merge(branch_name=repository.branch_name)
        assert (await _delivery_state(db=db, repository_id=repository.node_id)).cause == (
            RepositoryDeliveryFailureCause.PERMISSION
        )
        rewritten = commit_to_remote_branch(
            gogs_server.container,
            repository.name,
            branch=repository.branch_name,
            files={"rewritten.txt": "rewritten\n"},
            amend=True,
        )
        lift_rejection()

        with pytest.raises(GraphQLError) as exc:
            await self._retry_delivery(client=client, repository=repository)

        assert [error["message"] for error in exc.value.errors] == [
            f"The delivery to repository {repository.name} ended with the outcome unreplayable."
        ]
        assert await _retry_states(client=client, repository_id=repository.node_id) == [TaskState.FAILED]
        state = await _delivery_state(db=db, repository_id=repository.node_id)
        entry_ids = [entry.entry_id for entry in state.queue.entries]
        assert [(entry.source_branch, entry.source_commit) for entry in state.queue.entries] == [
            (repository.branch_name, repository.source_commit)
        ]
        assert (state.status, state.cause, state.error) == (
            RepositoryDeliveryStatus.ACTION_REQUIRED,
            RepositoryDeliveryFailureCause.SOURCE_DISCARDED,
            f"The remote branch {repository.branch_name} of repository {repository.name} is at {rewritten}, "
            f"which does not contain the commit {repository.source_commit} of the merge {entry_ids[0]} of branch "
            f"{repository.branch_name}, so nothing was pushed.",
        )
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.trunk_commit
        assert not _remote_branch_contains(
            gogs_server.container, repository.name, branch="main", commit=repository.source_commit
        )

    async def test_a_merge_onto_a_rewritten_trunk_is_refused(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
    ) -> None:
        """A retry pushes nothing when the default branch of the remote no longer holds the commit that Infrahub records.

        A branch forked from the old history holds that history, so a replay would push the discarded commits back.
        """
        repository = await synced_branch_repository("delivery-destination-rewritten")
        lift_rejection = reject_pushes_to_main(repository.name)
        await client.branch.merge(branch_name=repository.branch_name)
        assert (await _delivery_state(db=db, repository_id=repository.node_id)).cause == (
            RepositoryDeliveryFailureCause.PERMISSION
        )
        lift_rejection()
        rewritten = commit_to_remote_branch(
            gogs_server.container, repository.name, branch="main", files={"rewritten.txt": "rewritten\n"}, amend=True
        )

        with pytest.raises(GraphQLError) as exc:
            await self._retry_delivery(client=client, repository=repository)

        assert [error["message"] for error in exc.value.errors] == [
            f"The delivery to repository {repository.name} ended with the outcome unreplayable."
        ]
        assert await _retry_states(client=client, repository_id=repository.node_id) == [TaskState.FAILED]
        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert [(entry.source_branch, entry.source_commit) for entry in state.queue.entries] == [
            (repository.branch_name, repository.source_commit)
        ]
        assert (state.status, state.cause, state.error) == (
            RepositoryDeliveryStatus.ACTION_REQUIRED,
            RepositoryDeliveryFailureCause.DESTINATION_REWRITTEN,
            f"The remote branch main of repository {repository.name} is at {rewritten}, which does not contain "
            f"the commit {repository.trunk_commit} that Infrahub records, so nothing was pushed.",
        )
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == rewritten
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.trunk_commit

    async def test_one_retry_delivers_both(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        fast_forward_merges: None,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
    ) -> None:
        """A retry fails while the remote refuses, and one retry after that delivers every pending merge in order."""
        first = await synced_branch_repository("delivery-one-retry")
        second = await _sync_another_branch(
            db=db,
            client=client,
            container=gogs_server.container,
            repository=first,
            branch_name="delivery-one-retry-second",
        )
        lift_rejection = reject_pushes_to_main(first.name)
        await client.branch.merge(branch_name=first.branch_name)
        await client.branch.merge(branch_name=second.branch_name)
        queued = await _delivery_state(db=db, repository_id=first.node_id)
        assert [(entry.source_branch, entry.source_commit) for entry in queued.queue.entries] == [
            (first.branch_name, first.source_commit),
            (second.branch_name, second.source_commit),
        ]

        with pytest.raises(GraphQLError) as exc:
            await self._retry_delivery(client=client, repository=first)

        assert [error["message"] for error in exc.value.errors] == [
            f"The delivery to repository {first.name} ended with the outcome failed."
        ]
        assert await _retry_states(client=client, repository_id=first.node_id) == [TaskState.FAILED]
        refused = await _delivery_state(db=db, repository_id=first.node_id)
        assert (refused.status, refused.cause, refused.queue.entries) == (
            RepositoryDeliveryStatus.ACTION_REQUIRED,
            RepositoryDeliveryFailureCause.PERMISSION,
            queued.queue.entries,
        )
        assert gogs_repo_branch_commit(gogs_server.container, first.name, "main") == first.trunk_commit
        lift_rejection()

        await self._retry_delivery(client=client, repository=first)

        assert sorted(await _retry_states(client=client, repository_id=first.node_id)) == [
            TaskState.COMPLETED,
            TaskState.FAILED,
        ]
        head = gogs_repo_branch_commit(gogs_server.container, first.name, "main")
        state = await _delivery_state(db=db, repository_id=first.node_id)
        assert (
            state.status,
            state.cause,
            state.error,
            state.queue.entries,
            state.queue.import_owed_commit,
            state.last_delivered_commit,
        ) == (RepositoryDeliveryStatus.NONE, None, None, (), None, head)
        assert await _recorded_commit(db=db, repository_id=first.node_id) == head
        # The first merge fast-forwards main, so the head merges the second source commit into the first one.
        parents = [gogs_repo_branch_commit(gogs_server.container, first.name, f"main^{number}") for number in (1, 2)]
        assert parents == [first.source_commit, second.source_commit]

    async def test_remote_advanced_is_imported(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        caplog: pytest.LogCaptureFixture,
        synced_branch_repository: Callable[..., Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
    ) -> None:
        """A retry replays a merge onto a remote that moved meanwhile, records the result, then imports it.

        Until then, the synchronisation leaves the default branch, so it imports nothing of the remote change.
        """
        await load_schema(db=db, schema=CAR_SCHEMA, update_db=True)
        person = await Node.init(schema=TestKind.PERSON, db=db)
        await person.new(db=db, name="Ada")
        await person.save(db=db)
        group = await Node.init(schema=InfrahubKind.STANDARDGROUP, db=db)
        await group.new(db=db, name=CARD_GROUP, members=[person])
        await group.save(db=db)
        # The artifact definition is on the default branch before the branch forks, so only the remote changes it.
        repository = await synced_branch_repository("delivery-remote-advanced", trunk_files=_card_files(version=1))
        lift_rejection = reject_pushes_to_main(repository.name)
        await client.branch.merge(branch_name=repository.branch_name)
        assert (await _delivery_state(db=db, repository_id=repository.node_id)).cause == (
            RepositoryDeliveryFailureCause.PERMISSION
        )
        assert await _card_artifacts(db=db, client=client) == [("card-v1", "Card v1 of Ada")]
        # Someone else pushes to the default branch of the remote while the merge waits.
        lift_rejection()
        advanced = commit_to_remote_branch(
            gogs_server.container,
            repository.name,
            branch="main",
            files=_card_files(version=2, extra_query="delivery_remote_advanced_count"),
        )

        with caplog.at_level(logging.INFO, logger=SYNC_LOGGER):
            await sync_remote_repositories()

        assert _deferral_messages(caplog=caplog, repository=repository) == [
            f"Deferred the synchronization of main of repository {repository.name} until its pending pushes reach "
            "the remote"
        ]
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.trunk_commit
        assert await _query_names(db=db, repository_id=repository.node_id) == {"delivery_remote_advanced_person"}

        with caplog.at_level(logging.INFO, logger=SYNC_LOGGER):
            await self._retry_delivery(client=client, repository=repository)

        assert await _retry_states(client=client, repository_id=repository.node_id) == [TaskState.COMPLETED]
        head = gogs_repo_branch_commit(gogs_server.container, repository.name, "main")
        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (
            state.status,
            state.cause,
            state.error,
            state.queue.entries,
            state.queue.import_owed_commit,
            state.last_delivered_commit,
        ) == (RepositoryDeliveryStatus.NONE, None, None, (), None, head)
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == head
        parents = [
            gogs_repo_branch_commit(gogs_server.container, repository.name, f"main^{number}") for number in (1, 2)
        ]
        assert parents == [advanced, repository.source_commit]
        assert [
            record.getMessage()
            for record in caplog.records
            if record.name == SYNC_LOGGER
            and record.getMessage().startswith(("An import of ", "Recorded ", "Imported "))
            and record.getMessage().endswith(f" for repository {repository.name}.")
        ] == [
            f"An import of {head} is owed for repository {repository.name}.",
            f"Recorded {head} for repository {repository.name}.",
            f"Imported {head} for repository {repository.name}.",
        ]
        # The import renders at the recorded commit, so a render before the record would give the first card.
        assert await _card_artifacts(db=db, client=client) == [("card-v2", "Card v2 of Ada")]
        assert await _query_names(db=db, repository_id=repository.node_id) == {
            "delivery_remote_advanced_person",
            "delivery_remote_advanced_count",
        }

    async def test_observed_after_record_failure(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        caplog: pytest.LogCaptureFixture,
        fast_forward_merges: None,
        immediate_delivery_retries: None,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        block_commit_worktree: Callable[[Path], Callable[[], None]],
    ) -> None:
        """A retry after a push whose record failed records the commit that the remote holds and pushes nothing again."""
        repository = await synced_branch_repository("delivery-observed")
        repo = await InfrahubRepository.init(
            id=repository.node_id, name=repository.name, client=client, infrahub_branch_name=registry.default_branch
        )
        # The pull of the branch made the worktree of the commit that the merge fast-forwards to, and a record reuses it.
        blocked_directory = repo.directory_commits / repository.source_commit
        repo.get_git_repo_main().git.worktree("remove", "--force", str(blocked_directory))
        release_blocked_directory = block_commit_worktree(blocked_directory)

        await client.branch.merge(branch_name=repository.branch_name)

        failed = await _delivery_state(db=db, repository_id=repository.node_id)
        assert [(entry.source_branch, entry.source_commit) for entry in failed.queue.entries] == [
            (repository.branch_name, repository.source_commit)
        ]
        assert (failed.status, failed.cause, failed.error) == (
            RepositoryDeliveryStatus.ACTION_REQUIRED,
            RepositoryDeliveryFailureCause.RECORD_FAILED,
            "The record step of the delivery failed with RepositoryError.",
        )
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.trunk_commit
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.source_commit
        release_blocked_directory()

        with caplog.at_level(logging.INFO, logger=SYNC_LOGGER):
            await self._retry_delivery(client=client, repository=repository)

        assert await _retry_states(client=client, repository_id=repository.node_id) == [TaskState.COMPLETED]
        assert [
            record.getMessage()
            for record in caplog.records
            if record.name == SYNC_LOGGER
            and record.getMessage().startswith(f"The remote of repository {repository.name} ")
        ] == [
            f"The remote of repository {repository.name} already holds the merges ['{failed.queue.entries[0].entry_id}']."
        ]
        state = await _delivery_state(db=db, repository_id=repository.node_id)
        # The first attempt stopped before it settled and the retry pushed nothing, so no delivered commit is set.
        assert (
            state.status,
            state.cause,
            state.error,
            state.queue.entries,
            state.queue.import_owed_commit,
            state.last_delivered_commit,
        ) == (RepositoryDeliveryStatus.NONE, None, None, (), None, None)
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.source_commit
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.source_commit

    async def test_concurrent_attempts(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        fast_forward_merges: None,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
    ) -> None:
        """A retry run after the queue was delivered finds nothing pending and changes only its progress times."""
        repository = await synced_branch_repository("delivery-concurrent-attempts")
        await client.branch.merge(branch_name=repository.branch_name)
        delivered = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (delivered.status, delivered.queue.entries, delivered.last_delivered_commit) == (
            RepositoryDeliveryStatus.NONE,
            (),
            repository.source_commit,
        )

        # A retry sent while the merge was queued waits for the repository lock, so it runs after the merge's attempt.
        final_state = await retry_repository_delivery(
            model=GitRepositoryDeliveryRetry(repository_id=repository.node_id, repository_name=repository.name),
            context=InfrahubContext(branch=BranchContext(name=registry.default_branch), account=AnonymousSession()),
            return_state=True,
        )

        assert (final_state.type, final_state.message) == (
            StateType.COMPLETED,
            f"The delivery to repository {repository.name} ended with the outcome nothing-pending.",
        )
        # The attempt stamps its start before it reads the queue, so only its progress times move.
        after = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (replace(after, progress=delivered.progress), after.progress.retry_due_at) == (delivered, None)
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.source_commit
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.source_commit

    async def test_conflict_then_abandon(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        admin_account: CoreAccount,
        dependency_provider: Provider,
        tmp_path: Path,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
    ) -> None:
        """A merge that conflicts with the remote pushes nothing, and its abandonment records who dropped it.

        The abandonment empties the queue, releases the held regeneration once and leaves the remote as it is. It runs
        on a worker with no clone and makes none, so it works when the remote is gone.
        """
        repository = await synced_branch_repository("delivery-conflict-abandon")
        lift_rejection = reject_pushes_to_main(repository.name)
        await client.branch.merge(branch_name=repository.branch_name)
        lift_rejection()
        # Someone else pushes a conflicting change to the default branch of the remote while the merge waits.
        remote_head = commit_to_remote_branch(
            gogs_server.container, repository.name, branch="main", files={f"{repository.branch_name}.txt": "remote\n"}
        )

        with pytest.raises(GraphQLError) as exc:
            await self._retry_delivery(client=client, repository=repository)

        assert [error["message"] for error in exc.value.errors] == [
            f"The delivery to repository {repository.name} ended with the outcome unreplayable."
        ]
        # A blanket regeneration of the default branch holds this marker under each repository with queued merges.
        await (await _delivery_store(db=db)).hold(
            repository_id=repository.node_id,
            held=HeldRegeneration(
                widen=HeldWiden(scope="all", reason=FullRegenerationReason.SUMMARY_UNAVAILABLE, hold_seq=0)
            ),
        )
        pending = await _delivery_state(db=db, repository_id=repository.node_id)
        assert pending.held.widen is not None
        entries = pending.queue.entries
        assert [(entry.source_branch, entry.source_git_branch, entry.source_commit) for entry in entries] == [
            (repository.branch_name, repository.branch_name, repository.source_commit)
        ]
        assert (pending.status, pending.cause, pending.error) == (
            RepositoryDeliveryStatus.ACTION_REQUIRED,
            RepositoryDeliveryFailureCause.REPLAY_CONFLICT,
            f"The merge {entries[0].entry_id} of branch {repository.branch_name} at commit {repository.source_commit} "
            f"conflicts with the remote branch main of repository {repository.name} at {remote_head}, "
            "so nothing was pushed.",
        )
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == remote_head
        abandon_started = datetime.now(UTC)
        fresh_worker = tmp_path / "fresh-worker-repositories"
        fresh_worker.mkdir()

        with (
            repositories_directory(fresh_worker),
            override_workflow(RecordingLocalWorkflow(), dependency_provider=dependency_provider) as workflow,
        ):
            await client.execute_graphql(
                query=ABANDON_DELIVERY, variables={"id": repository.node_id, "queue_version": pending.queue.version}
            )

        assert list(fresh_worker.iterdir()) == []
        abandoned = await _delivery_state(db=db, repository_id=repository.node_id)
        assert workflow.submitted == [
            (
                TRIGGER_ARTIFACT_DEFINITION_GENERATE.name,
                {"branch": registry.default_branch, "include_repository_ids": [repository.node_id]},
            ),
            (
                TRIGGER_GENERATOR_DEFINITION_RUN.name,
                {
                    "branch": registry.default_branch,
                    "source": GeneratorDefinitionRunSource.MERGE,
                    "include_repository_ids": [repository.node_id],
                },
            ),
            (
                TRIGGER_CHECK_DEFINITION_RUN.name,
                {
                    "branch": registry.default_branch,
                    "source": CheckDefinitionRunSource.MERGE,
                    "include_repository_ids": [repository.node_id],
                },
            ),
        ]
        record = abandoned.last_abandonment
        assert record is not None
        assert abandon_started <= record.abandoned_at <= datetime.now(UTC)
        assert record == AbandonmentRecord(
            abandoned_at=record.abandoned_at,
            account_id=admin_account.id,
            account_name=admin_account.name.value,
            queue_version=pending.queue.version,
            recorded_commit=repository.trunk_commit,
            entries=entries,
        )
        assert (abandoned.status, abandoned.cause, abandoned.error, abandoned.queue.entries) == (
            RepositoryDeliveryStatus.NONE,
            None,
            None,
            (),
        )
        assert (abandoned.held.is_empty, abandoned.held.release_leases) == (True, ())
        written = await client.execute_graphql(query=ABANDONMENT_WRITER, variables={"id": repository.node_id})
        [repository_edge] = written["CoreRepository"]["edges"]
        assert repository_edge["node"]["delivery_last_abandonment"]["updated_by"] == {"id": admin_account.id}
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == remote_head
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, repository.branch_name) == (
            repository.source_commit
        )

    async def test_conflict_resolved_on_remote(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        caplog: pytest.LogCaptureFixture,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
    ) -> None:
        """A retry clears a conflicting merge that a user merged by hand on the remote, with no replay and no push."""
        repository = await synced_branch_repository("delivery-conflict-resolved")
        lift_rejection = reject_pushes_to_main(repository.name)
        await client.branch.merge(branch_name=repository.branch_name)
        lift_rejection()
        commit_to_remote_branch(
            gogs_server.container, repository.name, branch="main", files={f"{repository.branch_name}.txt": "remote\n"}
        )
        with pytest.raises(GraphQLError):
            await self._retry_delivery(client=client, repository=repository)
        conflicting = await _delivery_state(db=db, repository_id=repository.node_id)
        assert conflicting.cause == RepositoryDeliveryFailureCause.REPLAY_CONFLICT
        merged = _merge_on_remote(gogs_server.container, repository.name, branch=repository.branch_name)

        with caplog.at_level(logging.INFO, logger=SYNC_LOGGER):
            await self._retry_delivery(client=client, repository=repository)

        assert sorted(await _retry_states(client=client, repository_id=repository.node_id)) == [
            TaskState.COMPLETED,
            TaskState.FAILED,
        ]
        assert [
            record.getMessage()
            for record in caplog.records
            if record.name == SYNC_LOGGER
            and record.getMessage().startswith(f"The remote of repository {repository.name} ")
        ] == [
            f"The remote of repository {repository.name} already holds the merges "
            f"['{conflicting.queue.entries[0].entry_id}']."
        ]
        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (state.status, state.cause, state.error, state.queue.entries, state.queue.import_owed_commit) == (
            RepositoryDeliveryStatus.NONE,
            None,
            None,
            (),
            None,
        )
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == merged
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == merged

    async def test_late_first_attempt_does_not_resurrect(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
    ) -> None:
        """A merge flow that starts after its queued merge was abandoned queues nothing and pushes nothing."""
        repository = await synced_branch_repository("delivery-late-first-attempt")
        lift_rejection = reject_pushes_to_main(repository.name)
        await client.branch.merge(branch_name=repository.branch_name)
        pending = await _delivery_state(db=db, repository_id=repository.node_id)
        await client.execute_graphql(
            query=ABANDON_DELIVERY, variables={"id": repository.node_id, "queue_version": pending.queue.version}
        )
        abandoned = await _delivery_state(db=db, repository_id=repository.node_id)
        lift_rejection()

        flow_state = await self._run_merge_flow(
            client=client, repository=repository, entry=pending.queue.entries[0], enqueued=True
        )

        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert flow_state.message == (
            f"The delivery to repository {repository.name} ended with the outcome nothing-pending."
        )
        assert (state.status, state.queue, state.last_abandonment) == (
            RepositoryDeliveryStatus.NONE,
            abandoned.queue,
            abandoned.last_abandonment,
        )
        assert abandoned.queue.entries == ()
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.trunk_commit
        assert not _remote_branch_contains(
            gogs_server.container, repository.name, branch="main", commit=repository.source_commit
        )

    async def test_first_attempt_queues_a_merge_never_queued(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        fast_forward_merges: None,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
    ) -> None:
        """A merge flow queues the merge that the branch merge could not queue, and delivers it."""
        repository = await synced_branch_repository("delivery-unqueued-first-attempt")
        entry = PendingMerge(
            entry_id=str(uuid4()),
            source_branch=repository.branch_name,
            source_git_branch=repository.branch_name,
            source_commit=repository.source_commit,
            merged_at=datetime.now(UTC),
        )

        flow_state = await self._run_merge_flow(client=client, repository=repository, entry=entry, enqueued=False)

        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert flow_state.message == f"The delivery to repository {repository.name} ended with the outcome delivered."
        assert (state.status, state.queue.entries, state.queue.removed_entry_ids, state.last_delivered_commit) == (
            RepositoryDeliveryStatus.NONE,
            (),
            (entry.entry_id,),
            repository.source_commit,
        )
        assert (state.held.is_empty, state.held.release_leases) == (True, ())
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.source_commit
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.source_commit

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in TRANSIENT_FAULT_CASES])
    async def test_transient_fault_heals(
        self,
        case: TransientFaultCase,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        fast_forward_merges: None,
        immediate_delivery_retries: None,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A merge whose first attempt cannot reach the remote is delivered by the automatic retry, with no user action."""
        repository = await synced_branch_repository(f"transient-fault-at-{case.stage}")
        clone = (
            await InfrahubRepository.init(
                id=repository.node_id, name=repository.name, client=client, infrahub_branch_name=registry.default_branch
            )
        ).get_git_repo_main()
        location = clone.remotes.origin.url
        caplog.set_level(logging.INFO, logger=SYNC_LOGGER)

        # A port that is bound but not listening refuses every connection, so the step fails at once.
        with socket.socket() as closed_port:
            closed_port.bind(("127.0.0.1", 0))
            blocked_location = gogs_clone_url(f"http://127.0.0.1:{closed_port.getsockname()[1]}", repository.name)
            first_attempt_location = iter([blocked_location])
            # The merge flow points the clone at the location before its first attempt, so the switches wait for it.
            with (
                _on_log_line(
                    prefix=f"Delivery attempt of repository {repository.name} starts",
                    action=lambda: clone.remotes.origin.set_url(location),
                ),
                _on_log_line(
                    prefix=case.fault_from.format(repository=repository.name),
                    action=lambda: clone.remotes.origin.set_url(next(first_attempt_location, location)),
                ),
            ):
                await client.branch.merge(branch_name=repository.branch_name)

        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (state.status, state.cause, state.error, state.queue.entries, state.last_delivered_commit) == (
            RepositoryDeliveryStatus.NONE,
            None,
            None,
            (),
            repository.source_commit,
        )
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.source_commit
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.source_commit
        assert _delivery_log_lines(caplog=caplog, repository_name=repository.name) == [
            f"Delivery attempt of repository {repository.name} starts (final attempt: False, manual: False).",
            f"The {case.stage} step of the delivery to repository {repository.name} failed, and a later attempt "
            f"retries it: {case.error.format(repository=repository.name)}",
            f"Delivery attempt of repository {repository.name} starts (final attempt: False, manual: False).",
        ]

    async def test_policy_failure_is_not_retried(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        immediate_delivery_retries: None,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A push that the remote refuses on policy gets one attempt, and the delivery then waits for a user."""
        repository = await synced_branch_repository("policy-failure")
        reject_pushes_to_main(repository.name)
        caplog.set_level(logging.INFO, logger=SYNC_LOGGER)

        await client.branch.merge(branch_name=repository.branch_name)

        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (state.status, state.cause) == (
            RepositoryDeliveryStatus.ACTION_REQUIRED,
            RepositoryDeliveryFailureCause.PERMISSION,
        )
        assert _delivery_log_lines(caplog=caplog, repository_name=repository.name) == [
            f"Delivery attempt of repository {repository.name} starts (final attempt: False, manual: False).",
            f"The push step of the delivery to repository {repository.name} failed: remote: branch main is protected\n"
            f"Unable to push the branch main to the remote for repository {repository.name}: "
            "the remote refused the update (for example missing push permission or branch protection): "
            "[remote rejected] (pre-receive hook declined)",
        ]

    async def test_lost_attempt_recovers(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        fast_forward_merges: None,
        immediate_delivery_retries: None,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A merge whose attempt died after its snapshot is delivered by the first synchronisation cycle after it is stale."""
        repository = await synced_branch_repository("lost-attempt")
        caplog.set_level(logging.INFO, logger=SYNC_LOGGER)

        def kill() -> NoReturn:
            raise _KilledAttemptError

        # The kill unwinds through the repository lock and frees it, as the deadlock cleanup frees the lock of a dead worker.
        # The task retries an error that escapes an attempt, so each retry dies the same way, with no wait.
        with _on_log_line(prefix=f"Delivery attempt of repository {repository.name} works on the merges", action=kill):
            await client.branch.merge(branch_name=repository.branch_name)
        lost = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (lost.status, [entry.source_commit for entry in lost.queue.entries]) == (
            RepositoryDeliveryStatus.PENDING,
            [repository.source_commit],
        )
        stale_store = WritebackIntentStore(
            db=db,
            lock_registry=lock.registry,
            default_branch=await registry.get_branch(db=db),
            clock=lambda: datetime.now(UTC) - timedelta(seconds=STALE_AFTER_SECONDS + 60),
        )
        await stale_store.touch(repository_id=repository.node_id)

        await sync_remote_repositories()

        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (state.status, state.cause, state.error, state.queue.entries, state.last_delivered_commit) == (
            RepositoryDeliveryStatus.NONE,
            None,
            None,
            (),
            repository.source_commit,
        )
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.source_commit
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.source_commit
        assert [
            record.getMessage()
            for record in caplog.records
            if record.getMessage().startswith("Submitted a delivery run of repository ")
        ] == [f"Submitted a delivery run of repository {repository.name}, whose delivery lost its attempt."]


class TestPushQueueEndToEnd(LiveDeliveryFixtures, TestInfrahubApp):
    """Live tests of the push queue, its recovery and its abandonment, through the API."""

    async def test_the_merge_after_a_fixed_cause_delivers_the_whole_queue(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        fast_forward_merges: None,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
    ) -> None:
        """Once the remote accepts pushes again, the attempt of the next merge delivers the merge queued before it."""
        first = await synced_branch_repository("delivery-next-merge")
        second = await _sync_another_branch(
            db=db,
            client=client,
            container=gogs_server.container,
            repository=first,
            branch_name="delivery-next-merge-second",
        )
        lift_rejection = reject_pushes_to_main(first.name)
        await client.branch.merge(branch_name=first.branch_name)
        assert (await _delivery_state(db=db, repository_id=first.node_id)).cause == (
            RepositoryDeliveryFailureCause.PERMISSION
        )
        lift_rejection()

        await client.branch.merge(branch_name=second.branch_name)

        head = gogs_repo_branch_commit(gogs_server.container, first.name, "main")
        state = await _delivery_state(db=db, repository_id=first.node_id)
        assert (
            state.status,
            state.cause,
            state.error,
            state.queue.entries,
            state.queue.import_owed_commit,
            state.last_delivered_commit,
        ) == (RepositoryDeliveryStatus.NONE, None, None, (), None, head)
        assert await _recorded_commit(db=db, repository_id=first.node_id) == head
        # The first merge fast-forwards main, so the head merges the second source commit into the first one.
        assert gogs_commit_parents(gogs_server.container, first.name, head) == [
            first.source_commit,
            second.source_commit,
        ]

    async def test_a_remote_branch_kept_while_pending_is_not_imported_and_is_deleted_after_the_delivery(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        caplog: pytest.LogCaptureFixture,
        delete_branch_after_merge_reset_config: None,
        delete_git_branch_after_merge_reset_config: None,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
    ) -> None:
        """The branch deletion after a merge keeps the remote branch that the queued merge needs, until it delivers."""
        config.SETTINGS.main.delete_branch_after_merge = True
        config.SETTINGS.git.delete_git_branch_after_merge = True
        repository = await synced_branch_repository("delivery-branch-kept")
        lift_rejection = reject_pushes_to_main(repository.name)

        await client.branch.merge(branch_name=repository.branch_name)

        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert [(entry.source_git_branch, entry.delete_source_git_branch) for entry in state.queue.entries] == [
            (repository.branch_name, True)
        ]
        assert repository.branch_name not in await client.branch.all()
        assert gogs_branches_containing(gogs_server.container, repository.name, repository.source_commit) == [
            repository.branch_name
        ]
        # A worker that does not hold the branch reads it as new, which is the import the synchronisation must skip.
        clone = await InfrahubRepository.init(
            id=repository.node_id, name=repository.name, client=client, infrahub_branch_name=registry.default_branch
        )
        await clone.delete_local_branch(branch_name=repository.branch_name)

        with caplog.at_level(logging.INFO, logger=SYNC_LOGGER):
            await sync_remote_repositories()

        assert _deferral_messages(caplog=caplog, repository=repository) == [
            f"Deferred the synchronization of {repository.branch_name} of repository {repository.name} until its "
            "pending pushes reach the remote"
        ]
        assert repository.branch_name not in await client.branch.all()
        lift_rejection()

        await self._retry_delivery(client=client, repository=repository)

        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (state.status, state.queue.entries) == (RepositoryDeliveryStatus.NONE, ())
        assert gogs_branches_containing(gogs_server.container, repository.name, repository.source_commit) == ["main"]

    async def test_a_merge_with_files_is_refused_until_a_retry_delivers_onto_the_moved_remote_trunk(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
    ) -> None:
        """The merge check compares the remote trunk with the recorded commit, which only a delivery moves while a push waits."""
        first = await synced_branch_repository("delivery-trunk-moved")
        second = await _sync_another_branch(
            db=db,
            client=client,
            container=gogs_server.container,
            repository=first,
            branch_name="delivery-trunk-moved-second",
        )
        lift_rejection = reject_pushes_to_main(first.name)
        await client.branch.merge(branch_name=first.branch_name)
        assert (await _delivery_state(db=db, repository_id=first.node_id)).cause == (
            RepositoryDeliveryFailureCause.PERMISSION
        )
        lift_rejection()
        moved = commit_to_remote_branch(
            gogs_server.container, first.name, branch="main", files={"moved.txt": "moved\n"}
        )

        with pytest.raises(GraphQLError) as exc:
            await client.branch.merge(branch_name=second.branch_name)

        assert [error["message"] for error in exc.value.errors] == [
            f"Unable to merge branch {second.branch_name}, because Infrahub has not recorded the latest commit of "
            f"branch main of repository {first.name} ({moved} on the remote, {first.trunk_commit} in Infrahub). "
            "Merge again after Infrahub records the latest commit of that branch."
        ]
        assert (await client.branch.get(branch_name=second.branch_name)).status == BranchStatus.OPEN
        refused = await _delivery_state(db=db, repository_id=first.node_id)
        assert [(entry.source_branch, entry.source_commit) for entry in refused.queue.entries] == [
            (first.branch_name, first.source_commit)
        ]

        await self._retry_delivery(client=client, repository=first)

        delivered = gogs_repo_branch_commit(gogs_server.container, first.name, "main")
        assert gogs_commit_parents(gogs_server.container, first.name, delivered) == [moved, first.source_commit]
        assert await _recorded_commit(db=db, repository_id=first.node_id) == delivered

        await client.branch.merge(branch_name=second.branch_name)

        assert (await client.branch.get(branch_name=second.branch_name)).status == BranchStatus.MERGED
        head = gogs_repo_branch_commit(gogs_server.container, first.name, "main")
        state = await _delivery_state(db=db, repository_id=first.node_id)
        assert (state.status, state.queue.entries, state.last_delivered_commit) == (
            RepositoryDeliveryStatus.NONE,
            (),
            head,
        )
        assert await _recorded_commit(db=db, repository_id=first.node_id) == head
        assert gogs_commit_parents(gogs_server.container, first.name, head) == [delivered, second.source_commit]

    async def test_a_transient_fault_that_outlasts_every_retry_waits_for_a_user_and_a_retry_delivers(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        fast_forward_merges: None,
        immediate_delivery_retries: None,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A merge whose four attempts all find the remote unreachable waits for a user, and a manual retry delivers it."""
        repository = await synced_branch_repository("transient-fault-every-attempt")
        clone = (
            await InfrahubRepository.init(
                id=repository.node_id, name=repository.name, client=client, infrahub_branch_name=registry.default_branch
            )
        ).get_git_repo_main()
        location = clone.remotes.origin.url
        caplog.set_level(logging.INFO, logger=SYNC_LOGGER)

        with socket.socket() as closed_port:
            closed_port.bind(("127.0.0.1", 0))
            blocked_location = gogs_clone_url(f"http://127.0.0.1:{closed_port.getsockname()[1]}", repository.name)
            # The merge flow points the clone at the location before its first attempt, so each attempt blocks it again.
            with _on_log_line(
                prefix=f"Delivery attempt of repository {repository.name} starts",
                action=lambda: clone.remotes.origin.set_url(blocked_location),
            ):
                await client.branch.merge(branch_name=repository.branch_name)

        failed = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (
            failed.status,
            failed.cause,
            failed.error,
            [entry.source_commit for entry in failed.queue.entries],
            failed.progress.retry_due_at,
        ) == (
            RepositoryDeliveryStatus.ACTION_REQUIRED,
            RepositoryDeliveryFailureCause.REMOTE_UNREACHABLE,
            f"Unable to fetch from the remote of repository {repository.name}, please check that the remote is reachable.",
            [repository.source_commit],
            None,
        )
        retried = (
            f"The fetch step of the delivery to repository {repository.name} failed, and a later attempt retries it: "
            f"Unable to fetch from the remote of repository {repository.name}, please check that the remote is reachable."
        )
        assert _delivery_log_lines(caplog=caplog, repository_name=repository.name) == [
            f"Delivery attempt of repository {repository.name} starts (final attempt: False, manual: False).",
            retried,
            f"Delivery attempt of repository {repository.name} starts (final attempt: False, manual: False).",
            retried,
            f"Delivery attempt of repository {repository.name} starts (final attempt: False, manual: False).",
            retried,
            f"Delivery attempt of repository {repository.name} starts (final attempt: True, manual: False).",
            f"The fetch step of the delivery to repository {repository.name} failed: "
            f"Unable to fetch from the remote of repository {repository.name}, please check that the remote is reachable.",
        ]
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.trunk_commit
        clone.remotes.origin.set_url(location)

        await self._retry_delivery(client=client, repository=repository)

        assert await _retry_states(client=client, repository_id=repository.node_id) == [TaskState.COMPLETED]
        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (state.status, state.cause, state.error, state.queue.entries, state.last_delivered_commit) == (
            RepositoryDeliveryStatus.NONE,
            None,
            None,
            (),
            repository.source_commit,
        )
        assert await _recorded_commit(db=db, repository_id=repository.node_id) == repository.source_commit
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.source_commit

    async def test_a_delivery_reads_pending_through_graphql_while_its_automatic_retry_waits(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        fast_forward_merges: None,
        monkeypatch: pytest.MonkeyPatch,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """While an automatic retry waits, the repository reads `pending`, with the cause and the due time of the retry."""
        # The wait leaves the test time to read the state before the retry runs.
        monkeypatch.setattr(
            "infrahub.git.tasks.deliver_pending_merges", deliver_pending_merges.with_options(retry_delay_seconds=10)
        )
        repository = await synced_branch_repository("pending-while-retry-waits")
        clone = (
            await InfrahubRepository.init(
                id=repository.node_id, name=repository.name, client=client, infrahub_branch_name=registry.default_branch
            )
        ).get_git_repo_main()
        location = clone.remotes.origin.url
        caplog.set_level(logging.INFO, logger=SYNC_LOGGER)

        with socket.socket() as closed_port:
            closed_port.bind(("127.0.0.1", 0))
            blocked_location = gogs_clone_url(f"http://127.0.0.1:{closed_port.getsockname()[1]}", repository.name)
            first_attempt_location = iter([blocked_location])
            with _on_log_line(
                prefix=f"Delivery attempt of repository {repository.name} starts",
                action=lambda: clone.remotes.origin.set_url(next(first_attempt_location, location)),
            ):
                merge = asyncio.create_task(client.branch.merge(branch_name=repository.branch_name))
                async with asyncio.timeout(120):
                    waiting = await _graphql_delivery_state(client=client, repository=repository)
                    while not merge.done() and not (waiting["delivery_progress"]["value"] or {}).get("retry_due_at"):
                        await asyncio.sleep(0.1)
                        waiting = await _graphql_delivery_state(client=client, repository=repository)
                read_at = datetime.now(UTC)
                await merge

        assert (waiting["delivery_status"]["value"], waiting["delivery_failure_cause"]["value"]) == (
            RepositoryDeliveryStatus.PENDING.value,
            RepositoryDeliveryFailureCause.REMOTE_UNREACHABLE.value,
        )
        assert datetime.fromisoformat(waiting["delivery_progress"]["value"]["retry_due_at"]) > read_at
        state = await _delivery_state(db=db, repository_id=repository.node_id)
        assert (state.status, state.cause, state.queue.entries, state.last_delivered_commit) == (
            RepositoryDeliveryStatus.NONE,
            None,
            (),
            repository.source_commit,
        )
        assert gogs_repo_branch_commit(gogs_server.container, repository.name, "main") == repository.source_commit

    async def test_an_abandonment_lets_the_repository_sync_and_merge_again_and_its_kept_branch_comes_back(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        caplog: pytest.LogCaptureFixture,
        delete_branch_after_merge_reset_config: None,
        delete_git_branch_after_merge_reset_config: None,
        synced_branch_repository: Callable[[str], Awaitable[SyncedBranchRepository]],
        reject_pushes_to_main: Callable[[str], Callable[[], None]],
    ) -> None:
        """After an abandonment, the sync records the moved remote trunk, a refused merge goes through, and the kept branch comes back."""
        config.SETTINGS.main.delete_branch_after_merge = True
        config.SETTINGS.git.delete_git_branch_after_merge = True
        first = await synced_branch_repository("abandon-then-sync")
        second = await _sync_another_branch(
            db=db, client=client, container=gogs_server.container, repository=first, branch_name="abandon-then-merge"
        )
        lift_rejection = reject_pushes_to_main(first.name)
        await client.branch.merge(branch_name=first.branch_name)
        queued = await _delivery_state(db=db, repository_id=first.node_id)
        assert [(entry.source_git_branch, entry.delete_source_git_branch) for entry in queued.queue.entries] == [
            (first.branch_name, True)
        ]
        lift_rejection()
        moved = commit_to_remote_branch(gogs_server.container, first.name, branch="main", files={"moved.txt": "m\n"})

        with caplog.at_level(logging.INFO, logger=SYNC_LOGGER):
            await sync_remote_repositories()
        assert _deferral_messages(caplog=caplog, repository=first) == [
            f"Deferred the synchronization of main of repository {first.name} until its pending pushes reach the remote"
        ]
        assert await _recorded_commit(db=db, repository_id=first.node_id) == first.trunk_commit
        with pytest.raises(GraphQLError) as refused:
            await client.branch.merge(branch_name=second.branch_name)
        assert [error["message"] for error in refused.value.errors] == [
            f"Unable to merge branch {second.branch_name}, because Infrahub has not recorded the latest commit of "
            f"branch main of repository {first.name} ({moved} on the remote, {first.trunk_commit} in Infrahub). "
            "Merge again after Infrahub records the latest commit of that branch."
        ]
        # A blanket regeneration of the default branch holds this marker under each repository with queued merges.
        await (await _delivery_store(db=db)).hold(
            repository_id=first.node_id,
            held=HeldRegeneration(
                widen=HeldWiden(scope="all", reason=FullRegenerationReason.SUMMARY_UNAVAILABLE, hold_seq=0)
            ),
        )
        pending = await _delivery_state(db=db, repository_id=first.node_id)

        await client.execute_graphql(
            query=ABANDON_DELIVERY, variables={"id": first.node_id, "queue_version": pending.queue.version}
        )

        abandoned = await _delivery_state(db=db, repository_id=first.node_id)
        assert abandoned.last_abandonment is not None
        assert (
            abandoned.status,
            abandoned.queue.entries,
            abandoned.held.is_empty,
            abandoned.last_abandonment.entries,
        ) == (RepositoryDeliveryStatus.NONE, (), True, queued.queue.entries)
        assert gogs_repo_branch_commit(gogs_server.container, first.name, first.branch_name) == first.source_commit
        assert first.branch_name not in await client.branch.all()
        worker = await InfrahubRepository.init(
            id=first.node_id, name=first.name, client=client, infrahub_branch_name=registry.default_branch
        )
        assert sorted(worker.get_branches_from_local()) == [second.branch_name, "main", "master"]

        caplog.clear()
        with caplog.at_level(logging.INFO, logger=SYNC_LOGGER):
            await sync_remote_repositories()

        assert _deferral_messages(caplog=caplog, repository=first) == []
        assert await _recorded_commit(db=db, repository_id=first.node_id) == moved
        returned: CoreRepository = await NodeManager.get_one(
            db=db, id=first.node_id, kind=InfrahubKind.REPOSITORY, branch=first.branch_name, raise_on_error=True
        )
        assert returned.commit.value == first.source_commit

        await client.branch.merge(branch_name=second.branch_name)

        assert second.branch_name not in await client.branch.all()
        head = gogs_repo_branch_commit(gogs_server.container, first.name, "main")
        state = await _delivery_state(db=db, repository_id=first.node_id)
        assert (state.status, state.queue.entries, state.last_delivered_commit) == (
            RepositoryDeliveryStatus.NONE,
            (),
            head,
        )
        assert await _recorded_commit(db=db, repository_id=first.node_id) == head
        assert _remote_branch_contains(gogs_server.container, first.name, branch="main", commit=moved)
        assert _remote_branch_contains(gogs_server.container, first.name, branch="main", commit=second.source_commit)
        assert not _remote_branch_contains(gogs_server.container, first.name, branch="main", commit=first.source_commit)


async def _graphql_delivery_state(client: InfrahubClient, repository: SyncedBranchRepository) -> dict[str, Any]:
    result = await client.execute_graphql(
        query=DELIVERY_STATE, variables={"id": repository.node_id}, branch_name=registry.default_branch
    )
    [edge] = result["CoreRepository"]["edges"]
    return edge["node"]


async def _tracked_graph_state(db: InfrahubDatabase, tracked: TrackedBranchRepository) -> tuple[str | None, str | None]:
    """Return the commit and the synchronisation status the graph records for the tracked branch."""
    repository: CoreRepository = await NodeManager.get_one(
        db=db, id=tracked.node_id, kind=InfrahubKind.REPOSITORY, branch=tracked.branch_name, raise_on_error=True
    )
    return repository.commit.value, repository.sync_status.value


async def _tracked_query_names(db: InfrahubDatabase, tracked: TrackedBranchRepository) -> set[str]:
    queries: list[CoreGraphQLQuery] = await NodeManager.query(
        db=db,
        schema=InfrahubKind.GRAPHQLQUERY,
        branch=tracked.branch_name,
        filters={"repository__ids": [tracked.node_id]},
    )
    return {query.name.value for query in queries}


async def _advance_and_import_the_trunk(container: DockerContainer, tracked: TrackedBranchRepository) -> str:
    """Commit on the trunk and run a cycle, so that the graph and this worker both hold the new commit."""
    advanced = commit_to_remote_branch(container, tracked.name, branch="main", files={"trunk.txt": "trunk v1\n"})
    await sync_remote_repositories()
    return advanced


def _rewrite_the_branch(container: DockerContainer, tracked: TrackedBranchRepository) -> str:
    """Replace the commit the tracked branch was imported at with a second version of its query."""
    return commit_to_remote_branch(
        container,
        tracked.name,
        branch=tracked.branch_name,
        files=tracked_branch_files(repo_name=tracked.name, version=2),
        amend=True,
    )


def _rewrite_the_trunk(container: DockerContainer, tracked: TrackedBranchRepository) -> str:
    """Replace the last commit of the trunk, which the tracked branch does not hold, so the two still merge."""
    return commit_to_remote_branch(
        container, tracked.name, branch="main", files={"trunk.txt": "trunk v2\n"}, amend=True
    )


async def _merge_into_the_trunk(
    db: InfrahubDatabase, tracked: TrackedBranchRepository, trunk_id: str
) -> GitRepositoryMerge:
    """Build the Git merge of the tracked branch with the commit the graph records now, as a branch merge does."""
    on_branch: CoreRepository = await NodeManager.get_one(
        db=db, id=tracked.node_id, kind=InfrahubKind.REPOSITORY, branch=tracked.branch_name, raise_on_error=True
    )
    return GitRepositoryMerge(
        repository_id=tracked.node_id,
        repository_name=tracked.name,
        internal_status=RepositoryInternalStatus.ACTIVE.value,
        source_branch=tracked.branch_name,
        destination_branch=registry.default_branch,
        destination_branch_id=trunk_id,
        repository_kind=InfrahubKind.REPOSITORY,
        source_commit=on_branch.commit.value,
    )


def _refusal_log_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == SYNC_LOGGER and record.levelno == logging.ERROR and "was refused" in record.getMessage()
    ]


async def _rewrite_record(
    db: InfrahubDatabase, tracked: TrackedBranchRepository, branch_name: str
) -> tuple[str | None, str | None, str | None, int | None]:
    """Return the previous commit, the new commit, the time and the count of the last rewrite of a branch."""
    repository: CoreRepository = await NodeManager.get_one(
        db=db, id=tracked.node_id, kind=InfrahubKind.REPOSITORY, branch=branch_name, raise_on_error=True
    )
    return (
        repository.last_rewrite_previous_commit.value,
        repository.last_rewrite_commit.value,
        repository.last_rewrite_at.value,
        repository.rewrite_count.value,
    )


async def _open_clone(client: InfrahubClient, tracked: TrackedBranchRepository) -> InfrahubRepository:
    return await InfrahubRepository.init(
        id=tracked.node_id, name=tracked.name, client=client, infrahub_branch_name=registry.default_branch
    )


async def _collect_one_repository(
    db: InfrahubDatabase, client: InfrahubClient, tracked: TrackedBranchRepository
) -> CollectedImports:
    """Run the collection the periodic cycle runs for one repository, which moves the worktrees and records.

    A whole cycle visits every repository of the stack, which a worker with an empty directory would
    clone and import first.
    """
    branches = await client.branch.all()
    repositories = await get_repositories_commit_per_branch(db=db, kind=InfrahubKind.REPOSITORY)
    clone = await _open_clone(client=client, tracked=tracked)
    async with lock.registry.get(name=tracked.name, namespace="repository"):
        return await clone.collect_pending_imports(
            state=build_idle_delivery_state(repository_id=str(clone.id)),
            graph_commits=select_writable_branch_commits(
                branch_commits=repositories[tracked.name].branches, branches=branches
            ),
            recorder=HistoryRewriteRecorder(store=SdkRepositoryRecordStore(client=client)),
        )


async def _clone_on_another_worker(client: InfrahubClient, tracked: TrackedBranchRepository, tmp_path: Path) -> Path:
    """Clone the repository and its tracked branch, as they stand now, and return the directory of that worker."""
    directory = tmp_path / "second-worker-repositories"
    directory.mkdir()
    branch = await client.branch.get(branch_name=tracked.branch_name)
    with repositories_directory(directory):
        clone = await _open_clone(client=client, tracked=tracked)
        await clone.create_branch_in_git(branch_name=tracked.branch_name, branch_id=branch.id, push_origin=False)
    return directory


def _tracked_reconciliation_messages(caplog: pytest.LogCaptureFixture, tracked: TrackedBranchRepository) -> list[str]:
    prefix = f"Reconciled branch {tracked.branch_name} of repository {tracked.name} "
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == SYNC_LOGGER and record.getMessage().startswith(prefix)
    ]


@contextmanager
def repositories_directory(directory: Path) -> Generator[None]:
    """Run the block as a worker whose clones live in ``directory``."""
    original = config.SETTINGS.git.repositories_directory
    config.SETTINGS.git.repositories_directory = str(directory)
    try:
        yield
    finally:
        config.SETTINGS.git.repositories_directory = original


class FreshRepositoryLoader:
    """Builds the repository from the current repositories directory, as a worker with a disk of its own does."""

    def __init__(self, client: InfrahubClient) -> None:
        self._client = client

    async def load(self, message: RefreshGitFetch) -> InfrahubRepository:
        return await InfrahubRepository.init(
            id=message.repository_id,
            name=message.repository_name,
            client=self._client,
            infrahub_branch_name=message.infrahub_branch_name,
        )


class TestRewrittenBranchSynchronisation(TestInfrahubApp):
    """Periodic synchronisation cycles against a remote whose branches move or are rewritten.

    The cycle visits every repository of the stack, so these tests run in a stack of their own.
    """

    @pytest.fixture(autouse=True)
    def capture_sync_logs(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO, logger=SYNC_LOGGER)

    async def test_a_force_pushed_branch_is_reconciled_and_imported_again(
        self,
        db: InfrahubDatabase,
        gogs_server: GogsServer,
        caplog: pytest.LogCaptureFixture,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        tracked = await tracked_branch_repository("force-pushed-repo", "force-pushed-branch")
        rewritten = commit_to_remote_branch(
            gogs_server.container,
            tracked.name,
            branch=tracked.branch_name,
            files=tracked_branch_files(repo_name=tracked.name, version=2),
            amend=True,
        )

        await sync_remote_repositories()

        assert await _tracked_graph_state(db=db, tracked=tracked) == (rewritten, RepositorySyncStatus.IN_SYNC.value)
        assert await _tracked_query_names(db=db, tracked=tracked) == {"force_pushed_repo_v2"}
        main: CoreRepository = await NodeManager.get_one(
            db=db, id=tracked.node_id, kind=InfrahubKind.REPOSITORY, raise_on_error=True
        )
        assert main.operational_status.value == RepositoryOperationalStatus.ONLINE.value
        assert _tracked_reconciliation_messages(caplog=caplog, tracked=tracked) == [
            f"Reconciled branch {tracked.branch_name} of repository {tracked.name} with the remote history: "
            f"{tracked.imported_commit} was discarded and replaced by {rewritten}"
        ]

    async def test_a_force_pushed_branch_is_recorded_once_however_many_cycles_run(
        self,
        db: InfrahubDatabase,
        gogs_server: GogsServer,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        """The record has attributes of its own, so the synchronisation status does not change."""
        tracked = await tracked_branch_repository("recorded-rewrite-repo", "recorded-rewrite-branch")
        _, sync_status_before = await _tracked_graph_state(db=db, tracked=tracked)
        rewritten = commit_to_remote_branch(
            gogs_server.container,
            tracked.name,
            branch=tracked.branch_name,
            files=tracked_branch_files(repo_name=tracked.name, version=2),
            amend=True,
        )
        started_at = datetime.now(tz=UTC)

        for _ in range(3):
            await sync_remote_repositories()

        finished_at = datetime.now(tz=UTC)
        on_branch: CoreRepository = await NodeManager.get_one(
            db=db, id=tracked.node_id, kind=InfrahubKind.REPOSITORY, branch=tracked.branch_name, raise_on_error=True
        )
        assert (
            on_branch.last_rewrite_previous_commit.value,
            on_branch.last_rewrite_commit.value,
            on_branch.rewrite_count.value,
        ) == (tracked.imported_commit, rewritten, 1)
        assert on_branch.last_rewrite_at.value is not None
        assert started_at <= datetime.fromisoformat(on_branch.last_rewrite_at.value) <= finished_at
        assert (sync_status_before, on_branch.sync_status.value) == (
            RepositorySyncStatus.IN_SYNC.value,
            RepositorySyncStatus.IN_SYNC.value,
        )
        on_trunk: CoreRepository = await NodeManager.get_one(
            db=db, id=tracked.node_id, kind=InfrahubKind.REPOSITORY, raise_on_error=True
        )
        assert (
            on_trunk.last_rewrite_previous_commit.value,
            on_trunk.last_rewrite_commit.value,
            on_trunk.last_rewrite_at.value,
            on_trunk.rewrite_count.value,
        ) == (None, None, None, None)

    async def test_a_fast_forwarded_branch_is_imported_without_a_reconciliation(
        self,
        db: InfrahubDatabase,
        gogs_server: GogsServer,
        caplog: pytest.LogCaptureFixture,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        tracked = await tracked_branch_repository("fast-forward-repo", "fast-forward-branch")
        advanced = commit_to_remote_branch(
            gogs_server.container,
            tracked.name,
            branch=tracked.branch_name,
            files=tracked_branch_files(repo_name=tracked.name, version=2),
        )

        await sync_remote_repositories()

        assert await _tracked_graph_state(db=db, tracked=tracked) == (advanced, RepositorySyncStatus.IN_SYNC.value)
        assert await _tracked_query_names(db=db, tracked=tracked) == {"fast_forward_repo_v2"}
        assert _tracked_reconciliation_messages(caplog=caplog, tracked=tracked) == []

    async def test_a_cycle_records_the_commit_a_worktree_already_holds(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        """Nothing moved in git, so only the commits the cycle reads from the graph can show the gap."""
        tracked = await tracked_branch_repository("graph-behind-repo", "graph-behind-branch")
        repo = await InfrahubRepository.init(
            id=tracked.node_id, name=tracked.name, client=client, infrahub_branch_name=registry.default_branch
        )
        await repo.update_commit_value(branch_name=tracked.branch_name, commit=tracked.trunk_commit)

        await sync_remote_repositories()

        assert await _tracked_graph_state(db=db, tracked=tracked) == (
            tracked.imported_commit,
            RepositorySyncStatus.IN_SYNC.value,
        )

    async def test_a_branch_created_in_infrahub_records_the_commit_it_was_created_at(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        """This worker's trunk is ahead of the commit the graph records for it when the branch is created.

        The new branch therefore starts at a commit its origin branch never recorded, which is the one
        it must read.
        """
        tracked = await tracked_branch_repository("created-branch-repo", "created-branch-tracked")
        repo = await InfrahubRepository.init(
            id=tracked.node_id, name=tracked.name, client=client, infrahub_branch_name=registry.default_branch
        )
        commit_to_remote_branch(
            gogs_server.container, tracked.name, branch="main", files={"trunk_ahead.txt": "trunk ahead\n"}
        )
        await repo.fetch()
        await repo.pull(branch_name="main", update_commit_value=False)

        branch = await client.branch.create(branch_name="created-in-infrahub", sync_with_git=True)

        created_at = gogs_repo_branch_commit(gogs_server.container, tracked.name, branch.name)
        assert created_at != tracked.trunk_commit
        repository: CoreRepository = await NodeManager.get_one(
            db=db, id=tracked.node_id, kind=InfrahubKind.REPOSITORY, branch=branch.name, raise_on_error=True
        )
        assert repository.commit.value == created_at

    async def test_a_failed_branch_does_not_keep_another_worker_off_a_healthy_branch(
        self,
        client: InfrahubClient,
        gogs_server: GogsServer,
        bus_simulator: BusSimulator,
        tmp_path: Path,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        """A second worker with a clone of its own converges the healthy branch from the cycle's message alone."""
        tracked = await tracked_branch_repository("partly-failing-cycle-repo", "healthy-cycle-branch")
        main = await client.branch.get(branch_name=registry.default_branch)
        healthy = await client.branch.get(branch_name=tracked.branch_name)
        second_worker = tmp_path / "second-worker-repositories"
        second_worker.mkdir()
        with repositories_directory(second_worker):
            clone = await InfrahubRepository.init(
                id=tracked.node_id, name=tracked.name, client=client, infrahub_branch_name=registry.default_branch
            )
            await clone.create_branch_in_git(branch_name=tracked.branch_name, branch_id=healthy.id, push_origin=False)
            assert clone.get_commit_value(branch_name=tracked.branch_name, remote=False) == tracked.imported_commit

        await client.branch.create(branch_name="broken-cycle-branch", sync_with_git=True)
        commit_to_remote_branch(
            gogs_server.container,
            tracked.name,
            branch="broken-cycle-branch",
            files={".infrahub.yml": "schemas: [unclosed\n"},
        )
        advanced = commit_to_remote_branch(
            gogs_server.container,
            tracked.name,
            branch=tracked.branch_name,
            files=tracked_branch_files(repo_name=tracked.name, version=2),
        )
        sent_before = len(bus_simulator.messages)

        await sync_remote_repositories()

        cycle_messages = [
            message
            for message in bus_simulator.messages[sent_before:]
            if isinstance(message, RefreshGitFetch) and message.repository_id == tracked.node_id
        ]
        assert [message.branches for message in cycle_messages] == [
            (
                BranchCommitPair(infrahub_branch_name="main", infrahub_branch_id=main.id, commit=tracked.trunk_commit),
                BranchCommitPair(
                    infrahub_branch_name=tracked.branch_name, infrahub_branch_id=healthy.id, commit=advanced
                ),
            )
        ]

        with repositories_directory(second_worker):
            converger = WorktreeConverger(
                lock_registry=lock.registry,
                loader=FreshRepositoryLoader(client=client),
                worker_identity="second-worker",
            )
            await converger.converge(cycle_messages[0])
            converged = await InfrahubRepository.init(
                id=tracked.node_id, name=tracked.name, client=client, infrahub_branch_name=registry.default_branch
            )
            assert converged.get_commit_value(branch_name=tracked.branch_name, remote=False) == advanced

    async def test_a_merge_from_a_branch_rewritten_since_the_last_cycle_is_refused(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Merging the discarded branch would put the commits the rewrite removed back on the remote trunk."""
        tracked = await tracked_branch_repository("refused-source-merge-repo", "refused-source-merge-branch")
        rewritten = _rewrite_the_branch(container=gogs_server.container, tracked=tracked)
        trunk = await client.branch.get(branch_name=registry.default_branch)

        with caplog.at_level(logging.ERROR, logger=SYNC_LOGGER):
            state = await merge_git_repository(
                model=await _merge_into_the_trunk(db=db, tracked=tracked, trunk_id=trunk.id), return_state=True
            )

        assert state.is_failed()
        assert state.message == f"The delivery to repository {tracked.name} ended with the outcome unreplayable."
        delivery = await _delivery_state(db=db, repository_id=tracked.node_id)
        [entry] = delivery.queue.entries
        refusal = (
            f"The remote branch {tracked.branch_name} of repository {tracked.name} is at {rewritten}, which does "
            f"not contain the commit {tracked.imported_commit} of the merge {entry.entry_id} of branch "
            f"{tracked.branch_name}, so nothing was pushed."
        )
        assert (delivery.status, delivery.cause, delivery.error, entry.source_commit) == (
            RepositoryDeliveryStatus.ACTION_REQUIRED,
            RepositoryDeliveryFailureCause.SOURCE_DISCARDED,
            refusal,
            tracked.imported_commit,
        )
        assert _refusal_log_lines(caplog=caplog) == [
            f"The delivery to repository {tracked.name} was refused: {refusal} The branches are merged in Infrahub, "
            "and their merges wait in the push queue of the repository. Abandon the push queue to clear it."
        ]
        assert gogs_repo_branch_commit(gogs_server.container, tracked.name, "main") == tracked.trunk_commit
        assert gogs_branches_containing(gogs_server.container, tracked.name, tracked.imported_commit) == []
        clone = await _open_clone(client=client, tracked=tracked)
        assert clone.get_commit_value(branch_name=tracked.branch_name, remote=False) == tracked.imported_commit

    async def test_a_merge_onto_a_trunk_rewritten_since_the_last_cycle_waits_in_the_push_queue(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Merging onto the discarded trunk would push it again, so nothing moves and the merge waits for a user."""
        tracked = await tracked_branch_repository("deferred-trunk-merge-repo", "deferred-trunk-merge-branch")
        imported = await _advance_and_import_the_trunk(container=gogs_server.container, tracked=tracked)
        rewritten = _rewrite_the_trunk(container=gogs_server.container, tracked=tracked)
        trunk = await client.branch.get(branch_name=registry.default_branch)
        model = await _merge_into_the_trunk(db=db, tracked=tracked, trunk_id=trunk.id)

        with caplog.at_level(logging.ERROR, logger=SYNC_LOGGER):
            state = await merge_git_repository(model=model, return_state=True)

        assert state.is_failed()
        assert state.message == f"The delivery to repository {tracked.name} ended with the outcome unreplayable."
        refusal = (
            f"The remote branch main of repository {tracked.name} is at {rewritten}, which does not contain the "
            f"commit {imported} that Infrahub records, so nothing was pushed."
        )
        delivery = await _delivery_state(db=db, repository_id=tracked.node_id)
        assert (delivery.status, delivery.cause, delivery.error) == (
            RepositoryDeliveryStatus.ACTION_REQUIRED,
            RepositoryDeliveryFailureCause.DESTINATION_REWRITTEN,
            refusal,
        )
        assert [entry.source_commit for entry in delivery.queue.entries] == [tracked.imported_commit]
        assert _refusal_log_lines(caplog=caplog) == [
            f"The delivery to repository {tracked.name} was refused: {refusal} The branches are merged in Infrahub, "
            "and their merges wait in the push queue of the repository. Abandon the push queue to clear it."
        ]
        assert gogs_repo_branch_commit(gogs_server.container, tracked.name, "main") == rewritten
        on_trunk: CoreRepository = await NodeManager.get_one(
            db=db, id=tracked.node_id, kind=InfrahubKind.REPOSITORY, raise_on_error=True
        )
        assert on_trunk.commit.value == imported

    async def test_a_merge_on_a_worker_behind_a_reconciled_trunk_resets_the_trunk_and_merges(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        tmp_path: Path,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        """The graph already records the rewrite, so only the clone of the worker that merges is behind."""
        tracked = await tracked_branch_repository("stale-trunk-merge-repo", "stale-trunk-merge-branch")
        imported = await _advance_and_import_the_trunk(container=gogs_server.container, tracked=tracked)
        second_worker = await _clone_on_another_worker(client=client, tracked=tracked, tmp_path=tmp_path)
        rewritten = _rewrite_the_trunk(container=gogs_server.container, tracked=tracked)
        await sync_remote_repositories()
        trunk = await client.branch.get(branch_name=registry.default_branch)

        with repositories_directory(second_worker):
            await merge_git_repository(model=await _merge_into_the_trunk(db=db, tracked=tracked, trunk_id=trunk.id))

        merged = gogs_repo_branch_commit(gogs_server.container, tracked.name, "main")
        assert gogs_commit_parents(gogs_server.container, tracked.name, merged) == [rewritten, tracked.imported_commit]
        assert gogs_branches_containing(gogs_server.container, tracked.name, imported) == []

    async def test_a_merge_that_runs_after_the_source_branch_is_deleted_merges_the_imported_head(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        tmp_path: Path,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        """A plain push the cycle imported, which the worker that merges never heard about.

        A branch merge submits the delete of the source branch without a wait for the Git merge.
        """
        tracked = await tracked_branch_repository("deleted-source-merge-repo", "deleted-source-merge-branch")
        second_worker = await _clone_on_another_worker(client=client, tracked=tracked, tmp_path=tmp_path)
        advanced = commit_to_remote_branch(
            gogs_server.container,
            tracked.name,
            branch=tracked.branch_name,
            files=tracked_branch_files(repo_name=tracked.name, version=2),
        )
        await sync_remote_repositories()
        trunk = await client.branch.get(branch_name=registry.default_branch)
        model = await _merge_into_the_trunk(db=db, tracked=tracked, trunk_id=trunk.id)
        assert await client.branch.delete(branch_name=tracked.branch_name)

        with repositories_directory(second_worker):
            await merge_git_repository(model=model)

        assert gogs_repo_branch_commit(gogs_server.container, tracked.name, "main") == advanced

    async def test_a_merge_on_a_worker_behind_the_merge_before_it_merges_onto_that_merge(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        tmp_path: Path,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        """Two branch merges run back to back, and both Git merges are dispatched before the first one runs."""
        first = await tracked_branch_repository("back-to-back-merge-repo", "back-to-back-first-branch")
        second_head = commit_to_remote_branch(
            gogs_server.container, first.name, "back-to-back-second-branch", files={"second.txt": "second\n"}
        )
        await sync_remote_repositories()
        second = replace(first, branch_name="back-to-back-second-branch", imported_commit=second_head)
        second_worker = await _clone_on_another_worker(client=client, tracked=first, tmp_path=tmp_path)
        second_branch = await client.branch.get(branch_name=second.branch_name)
        with repositories_directory(second_worker):
            clone = await _open_clone(client=client, tracked=second)
            await clone.create_branch_in_git(
                branch_name=second.branch_name, branch_id=second_branch.id, push_origin=False
            )
        trunk = await client.branch.get(branch_name=registry.default_branch)
        first_merge = await _merge_into_the_trunk(db=db, tracked=first, trunk_id=trunk.id)
        second_merge = await _merge_into_the_trunk(db=db, tracked=second, trunk_id=trunk.id)

        await merge_git_repository(model=first_merge)
        with repositories_directory(second_worker):
            await merge_git_repository(model=second_merge)

        assert gogs_branches_containing(gogs_server.container, first.name, first.imported_commit) == [
            "back-to-back-first-branch",
            "main",
        ]
        assert gogs_branches_containing(gogs_server.container, first.name, second_head) == [
            "back-to-back-second-branch",
            "main",
        ]

    async def test_a_worker_that_missed_the_broadcast_resets_in_its_next_cycle_and_records_nothing(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        tmp_path: Path,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        """The graph already holds the remote head, so only the clone of the second worker tells it to move."""
        tracked = await tracked_branch_repository("missed-broadcast-repo", "missed-broadcast-branch")
        second_worker = await _clone_on_another_worker(client=client, tracked=tracked, tmp_path=tmp_path)
        rewritten = _rewrite_the_branch(container=gogs_server.container, tracked=tracked)
        await sync_remote_repositories()
        record = await _rewrite_record(db=db, tracked=tracked, branch_name=tracked.branch_name)
        assert (record[0], record[1], record[3]) == (tracked.imported_commit, rewritten, 1)

        with repositories_directory(second_worker):
            collected = await _collect_one_repository(db=db, client=client, tracked=tracked)
            clone = await _open_clone(client=client, tracked=tracked)
            assert clone.get_commit_value(branch_name=tracked.branch_name, remote=False) == rewritten

        assert collected.failed_imports == []

        assert await _rewrite_record(db=db, tracked=tracked, branch_name=tracked.branch_name) == record

    async def test_a_worker_that_heard_no_broadcast_converges_on_its_first_pull(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        bus_simulator: BusSimulator,
        tmp_path: Path,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        """The second worker does not fetch first, so the pull alone has to find the rewrite."""
        tracked = await tracked_branch_repository("first-pull-repo", "first-pull-branch")
        second_worker = await _clone_on_another_worker(client=client, tracked=tracked, tmp_path=tmp_path)
        rewritten = _rewrite_the_branch(container=gogs_server.container, tracked=tracked)
        await sync_remote_repositories()
        record = await _rewrite_record(db=db, tracked=tracked, branch_name=tracked.branch_name)
        sent_before = len(bus_simulator.messages)

        with repositories_directory(second_worker):
            clone = await _open_clone(client=client, tracked=tracked)
            assert await clone.pull(branch_name=tracked.branch_name) == rewritten
            assert clone.get_commit_value(branch_name=tracked.branch_name, remote=False) == rewritten

        assert bus_simulator.messages[sent_before:] == []
        assert await _rewrite_record(db=db, tracked=tracked, branch_name=tracked.branch_name) == record
        assert await _tracked_graph_state(db=db, tracked=tracked) == (rewritten, RepositorySyncStatus.IN_SYNC.value)

    async def test_a_worker_new_to_the_repository_clones_only_the_rewritten_history(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        tmp_path: Path,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        """The discarded commit never reaches the new clone, so the clone has nothing to reset."""
        tracked = await tracked_branch_repository("new-worker-repo", "new-worker-branch")
        rewritten = _rewrite_the_branch(container=gogs_server.container, tracked=tracked)
        await sync_remote_repositories()
        record = await _rewrite_record(db=db, tracked=tracked, branch_name=tracked.branch_name)
        branch = await client.branch.get(branch_name=tracked.branch_name)
        new_worker = tmp_path / "new-worker-repositories"
        new_worker.mkdir()

        with repositories_directory(new_worker):
            clone = await _open_clone(client=client, tracked=tracked)
            head = await clone.pull(
                branch_name=tracked.branch_name, branch_id=branch.id, create_if_missing=True, update_commit_value=False
            )
            gateway = GitAncestryGateway(repository_name=tracked.name, repo=clone.get_git_repo_main())
            assert (head, gateway.has_commit(commit=tracked.imported_commit)) == (rewritten, False)

        assert await _rewrite_record(db=db, tracked=tracked, branch_name=tracked.branch_name) == record

    async def test_a_branch_merge_waits_for_the_cycle_to_import_a_rewritten_source(
        self,
        client: InfrahubClient,
        gogs_server: GogsServer,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        """The refusal comes before the graph merge, so the branch stays open and merges once the cycle ran."""
        tracked = await tracked_branch_repository("waiting-branch-merge-repo", "waiting-branch-merge-branch")
        rewritten = _rewrite_the_branch(container=gogs_server.container, tracked=tracked)
        refusal = (
            f"Unable to merge branch {tracked.branch_name}, because Infrahub has not recorded the latest commit "
            f"of branch {tracked.branch_name} of repository {tracked.name} ({rewritten} on the remote, "
            f"{tracked.imported_commit} in Infrahub). Merge again after Infrahub records the latest commit of "
            "that branch."
        )

        with pytest.raises(GraphQLError, match=re.escape(refusal)):
            await client.branch.merge(branch_name=tracked.branch_name)

        assert (await client.branch.get(branch_name=tracked.branch_name)).status == BranchStatus.OPEN
        assert gogs_repo_branch_commit(gogs_server.container, tracked.name, "main") == tracked.trunk_commit

        await sync_remote_repositories()
        await client.branch.merge(branch_name=tracked.branch_name)

        assert (await client.branch.get(branch_name=tracked.branch_name)).status == BranchStatus.MERGED
        assert gogs_repo_branch_commit(gogs_server.container, tracked.name, "main") == rewritten
        assert gogs_branches_containing(gogs_server.container, tracked.name, tracked.imported_commit) == []


class TestReadOnlyRepositoryMerge(TestInfrahubApp):
    """The merge of a read-only repository copies the ref and the commit of the source branch to the trunk."""

    async def test_a_merge_that_runs_after_the_source_branch_is_deleted_copies_the_dispatched_values(
        self, db: InfrahubDatabase, client: InfrahubClient, gogs_server: GogsServer
    ) -> None:
        """A branch merge submits the delete of the source branch without a wait for the Git merge."""
        location = create_gogs_repo(
            gogs_server.base_url, gogs_server.token, "dispatched-ref-repo", gogs_server.container
        )
        v2_commit = commit_to_remote_branch(
            gogs_server.container, "dispatched-ref-repo", "v2", files={"v2.txt": "v2\n"}
        )
        node = await client.create(
            kind=InfrahubKind.READONLYREPOSITORY,
            data={"name": "dispatched-ref-repo", "location": location, "ref": "main"},
        )
        await node.save()
        branch = await client.branch.create(branch_name="dispatched-ref-branch", sync_with_git=False)
        trunk = await client.branch.get(branch_name=registry.default_branch)
        model = GitRepositoryMerge(
            repository_id=node.id,
            repository_name="dispatched-ref-repo",
            internal_status=RepositoryInternalStatus.ACTIVE.value,
            source_branch=branch.name,
            destination_branch=registry.default_branch,
            destination_branch_id=trunk.id,
            repository_kind=InfrahubKind.READONLYREPOSITORY,
            source_ref="v2",
            source_commit=v2_commit,
        )
        assert await client.branch.delete(branch_name=branch.name)

        await merge_git_repository(model=model)

        on_trunk: CoreReadOnlyRepository = await NodeManager.get_one(
            db=db, id=node.id, kind=InfrahubKind.READONLYREPOSITORY, raise_on_error=True
        )
        assert (on_trunk.ref.value, on_trunk.commit.value) == ("v2", v2_commit)

    async def test_a_default_branch_edit_records_nothing_however_many_cycles_run(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        tracked_branch_repository: Callable[[str, str], Awaitable[TrackedBranchRepository]],
    ) -> None:
        """The new default branch does not hold the trunk commit the graph records.

        The first cycle clears the marker once the trunk records the new head, so every later cycle must find the
        graph already on it.
        """
        tracked = await tracked_branch_repository("retargeted-repo", "retargeted-branch")
        await _advance_and_import_the_trunk(gogs_server.container, tracked)
        repository = await client.get(kind=SdkCoreRepository, id=tracked.node_id)
        repository.default_branch.value = tracked.branch_name
        await repository.save()

        records = []
        for _ in range(3):
            await sync_remote_repositories()
            records.append(await _rewrite_record(db=db, tracked=tracked, branch_name=registry.default_branch))

        assert records == [(None, None, None, None)] * 3
        trunk: CoreRepository = await NodeManager.get_one(
            db=db, id=tracked.node_id, kind=InfrahubKind.REPOSITORY, raise_on_error=True
        )
        assert trunk.commit.value == tracked.imported_commit


READ_ONLY_IMPORT_LAST_COMMIT = """
mutation ImportLastCommit($id: String!) {
    InfrahubReadOnlyRepositoryImportLastCommit(data: { id: $id }) {
        ok
    }
}
"""


async def _read_only_repository(db: InfrahubDatabase, repository_id: str) -> CoreReadOnlyRepository:
    return await NodeManager.get_one(db=db, id=repository_id, kind=CoreReadOnlyRepository, raise_on_error=True)


async def _read_only_query_names(db: InfrahubDatabase, repository_id: str) -> set[str]:
    queries: list[CoreGraphQLQuery] = await NodeManager.query(
        db=db, schema=InfrahubKind.GRAPHQLQUERY, filters={"repository__ids": [repository_id]}
    )
    return {query.name.value for query in queries}


class TestReadOnlyRepositoryLineage(TestInfrahubAppHoldingWorkflows):
    """A read-only repository whose tracked branch is force-pushed, or which moves to another branch."""

    async def test_a_force_pushed_branch_is_imported_and_recorded_without_a_reset(
        self, db: InfrahubDatabase, client: InfrahubClient, gogs_server: GogsServer, git_repos_dir_module_scope: Path
    ) -> None:
        """The local clone of the branch stays where the import of the repository left it."""
        repo_name = "force-pushed-read-only-repo"
        location = create_gogs_repo(gogs_server.base_url, gogs_server.token, repo_name, gogs_server.container)
        imported = commit_to_remote_branch(
            gogs_server.container, repo_name, "release", files=tracked_branch_files(repo_name=repo_name, version=1)
        )
        repository = await client.create(
            kind=InfrahubKind.READONLYREPOSITORY, name=repo_name, location=location, ref="release"
        )
        await repository.save()
        assert (await _read_only_repository(db=db, repository_id=repository.id)).commit.value == imported
        rewritten = commit_to_remote_branch(
            gogs_server.container,
            repo_name,
            "release",
            files=tracked_branch_files(repo_name=repo_name, version=2),
            amend=True,
        )

        await client.execute_graphql(query=READ_ONLY_IMPORT_LAST_COMMIT, variables={"id": repository.id})

        stored = await _read_only_repository(db=db, repository_id=repository.id)
        assert (
            stored.commit.value,
            stored.last_rewrite_previous_commit.value,
            stored.last_rewrite_commit.value,
            stored.rewrite_count.value,
        ) == (rewritten, imported, rewritten, 1)
        assert await _read_only_query_names(db=db, repository_id=repository.id) == {"force_pushed_read_only_repo_v2"}
        clone = await InfrahubReadOnlyRepository.init(
            id=repository.id,
            name=repo_name,
            client=client,
            infrahub_branch_name=registry.default_branch,
            ref="release",
        )
        assert clone.get_branches_from_local()["release"].commit == imported

    async def test_a_read_only_repository_moved_to_another_branch_records_nothing(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        gogs_server: GogsServer,
        workflow_local: HoldingWorkflowExecution,
        git_repos_dir_module_scope: Path,
    ) -> None:
        """The import of the last commit runs before the pull, so it finds the commit the old branch imported."""
        repo_name = "retargeted-read-only-repo"
        location = create_gogs_repo(gogs_server.base_url, gogs_server.token, repo_name, gogs_server.container)
        release_head = commit_to_remote_branch(
            gogs_server.container, repo_name, branch="release", files={"release.txt": "release v1\n"}
        )
        main_head = commit_to_remote_branch(
            gogs_server.container, repo_name, branch="main", files={"main.txt": "main v2\n"}
        )
        repository = await client.create(kind=SdkCoreReadOnlyRepository, name=repo_name, location=location, ref="main")
        await repository.save()
        assert (await _read_only_repository(db=db, repository_id=repository.id)).commit.value == main_head

        with workflow_local.hold() as held:
            repository.ref.value = "release"
            await repository.save()

        assert [submitted.workflow.name for submitted in held] == [
            GIT_REPOSITORIES_PULL_READ_ONLY.name,
            GIT_READ_ONLY_REPOSITORY_IMPORT_LAST_COMMIT.name,
        ]
        for submitted in reversed(held):
            await workflow_local.run(submitted)

        moved = await _read_only_repository(db=db, repository_id=repository.id)
        assert (
            moved.commit.value,
            moved.last_rewrite_previous_commit.value,
            moved.last_rewrite_commit.value,
            moved.last_rewrite_at.value,
            moved.rewrite_count.value,
        ) == (release_head, None, None, None, None)
