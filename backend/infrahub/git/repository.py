from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any
from uuid import UUID  # noqa: TC003

from cachetools import TTLCache
from cachetools.keys import hashkey
from cachetools_async import cached
from git import PushInfo, RemoteProgress
from git.exc import BadName, GitCommandError
from infrahub_sdk.exceptions import BranchNotFoundError as SdkBranchNotFoundError
from infrahub_sdk.exceptions import GraphQLError
from infrahub_sdk.protocols import CoreReadOnlyRepository, CoreRepository
from prefect import task
from prefect.cache_policies import NONE
from pydantic import Field
from pydantic import ValidationError as PydanticValidationError

from infrahub.core.branch import Branch
from infrahub.core.constants import (
    InfrahubKind,
    RepositoryDeliveryStatus,
    RepositoryInternalStatus,
    RepositoryOperationalStatus,
    RepositorySyncStatus,
)
from infrahub.core.registry import registry
from infrahub.exceptions import (
    BranchNotFoundError,
    CommitNotFoundError,
    Error,
    RepositoryError,
    RepositoryPushRejectedError,
)
from infrahub.git.base import stalled_transfer_limit
from infrahub.git.branch_mapping import get_mapped_remote_branch, infrahub_branch_receives_imports
from infrahub.git.branch_status import accepts_commit_write
from infrahub.git.commit_id import readable_commit
from infrahub.git.constants import RECORD_COMMIT_FOR_IMPORT_MUTATION
from infrahub.git.divergence.detector import RemoteDivergenceDetector
from infrahub.git.divergence.models import ReconciledBranch, RefClassification
from infrahub.git.graph_settings import resolve_graph_settings
from infrahub.git.import_errors import describe_import_error
from infrahub.git.integrator import InfrahubRepositoryIntegrator
from infrahub.git.models import PushRejectionReason
from infrahub.log import get_run_logger

if TYPE_CHECKING:
    from collections.abc import Mapping

    from git import Repo
    from infrahub_sdk.branch import BranchData
    from infrahub_sdk.client import InfrahubClient

    from infrahub.git.activity.recorder import ActivityRun
    from infrahub.git.divergence.models import RefDivergence
    from infrahub.git.divergence.protocols import TrackedTargetReader
    from infrahub.git.divergence.recorder import HistoryRewriteRecorder
    from infrahub.git.divergence.suppression import RetargetMarkers
    from infrahub.git.writeback.ports import DeliveryStatePort

log = get_run_logger()

STAGING_SKIP_REASON = "the repository is staging, which imports only its default branch"
STAGING_WITHOUT_BRANCH_SKIP_REASON = "the repository is staging but has no staging branch, so it imports no branch"


def _describe_push_rejection(summary: str) -> str:
    """Prefix a per-ref push rejection summary with the likely reason the remote refused it.

    A rejected ref is not a failed ``git push`` command, so the ref's status summary is the
    only signal available to classify.
    """
    lowered = summary.lower()
    if any(marker in lowered for marker in ("hook declined", "protected branch", "permission denied", "not allowed")):
        return f"the remote refused the update (for example missing push permission or branch protection): {summary}"
    if any(marker in lowered for marker in ("non-fast-forward", "fetch first")):
        return f"the remote branch has commits that are missing locally (non-fast-forward): {summary}"
    return summary


# The reasons that the remote's Git, depending on its version, gives when it cannot lock or update the ref, as when
# another push changed the ref first.
GIT_REF_UPDATE_FAILURES = (
    "failed to lock",
    "failed to update ref",
    "reference already exists",
    "incorrect old value provided",
)


def _push_rejection_reason(push_info: PushInfo) -> PushRejectionReason:
    # The remote itself refuses a ref with "[remote rejected]", while Git refuses a non-fast-forward with
    # "[rejected]" before it sends anything.
    if push_info.flags & PushInfo.REMOTE_REJECTED:
        if any(failure in push_info.summary for failure in GIT_REF_UPDATE_FAILURES):
            return PushRejectionReason.REF_UPDATE_FAILED
        return PushRejectionReason.POLICY
    if push_info.flags & PushInfo.REJECTED:
        return PushRejectionReason.NON_FAST_FORWARD
    return PushRejectionReason.UNKNOWN


class _RemoteLineCollector(RemoteProgress):
    """Keeps, in order, the ``remote:`` lines that are not known progress steps, those GitPython drops included."""

    __slots__ = ("remote_lines",)

    def __init__(self) -> None:
        super().__init__()
        self.remote_lines: list[str] = []

    def line_dropped(self, line: str) -> None:
        if line.startswith("remote:"):
            self.remote_lines.append(line)


@dataclass
class PendingObjectImport:
    """A repository object import waiting to run: which commit to import from and which Infrahub branch to import into."""

    infrahub_branch_name: str
    commit: str
    git_branch_name: str | None = None
    reconciled: ReconciledBranch | None = None
    """The branch a sync advanced to produce this import, None for an import no sync collected.

    It names the branch whose commit the sync wrote, which differs from ``infrahub_branch_name`` when
    the objects of a staging repository's trunk go to the staging branch.
    """

    on_default_branch: bool = False
    """Whether the import comes from the repository's configured default branch."""


@dataclass(frozen=True)
class RecordedImport:
    """The commit the graph records for a branch of a repository, and the synchronization status of that branch."""

    commit: str | None
    sync_status: str | None

    def covers(self, commit: str) -> bool:
        """Whether the objects of `commit` are imported, or their import is under way, so a clone need not import it.

        A branch that failed to import the commit, or whose status is still unknown, answers no, so the
        caller imports the commit itself.
        """
        return self.commit == commit and self.sync_status in {
            RepositorySyncStatus.IN_SYNC.value,
            RepositorySyncStatus.SYNCING.value,
        }


class ImportStep(StrEnum):
    """The phase of a branch synchronization in which a failure occurred."""

    COLLECTION = "collection"
    IMPORT = "import"
    RECORD = "record"
    """A record of the rewrite that the branch reconciled failed, while its import still runs."""


@dataclass
class FailedImport:
    """A branch that could not be synchronized, with the phase that failed and why."""

    branch_name: str
    infrahub_branch_name: str
    """The Infrahub branch the objects go to, which differs from a git branch name for a trunk named unlike
    Infrahub's default branch and for a repository in staging."""

    step: ImportStep
    reason: str
    on_default_branch: bool = False
    """Whether the branch is the repository's configured default branch."""


@dataclass
class CollectedImports:
    """Outcome of the git/branch-setup phase of a sync.

    ``imports`` are the branches ready to have their objects imported. ``failed_imports`` are the
    branches whose git or branch setup failed, each carrying the phase that failed and the reason.
    ``skipped_branches`` are the remote branches left out because their name collides with Infrahub's
    default branch, and ``advanced_skipped_branches`` the subset of them whose remote head moved
    during this run's fetch.
    """

    imports: list[PendingObjectImport] = field(default_factory=list)
    failed_imports: list[FailedImport] = field(default_factory=list)
    skipped_branches: list[str] = field(default_factory=list)
    advanced_skipped_branches: list[str] = field(default_factory=list)
    repairs_default_branch: bool = False
    """Whether the collection imports the default branch again because its import stopped partway."""

    @property
    def reconciled(self) -> list[ReconciledBranch]:
        """The branch each collected import advanced, and the commit it advanced to."""
        return [pending_import.reconciled for pending_import in self.imports if pending_import.reconciled is not None]


class InfrahubRepository(InfrahubRepositoryIntegrator):
    """Primary type of Git repository, with deep integration within Infrahub.

    Eventually we should rename this class InfrahubIntegratedRepository
    """

    default_branch: str = Field(
        ..., description="Remote branch this repository maps onto Infrahub's own default branch"
    )
    internal_status: RepositoryInternalStatus = Field(..., description="Internal status: Active, Inactive, Staging")

    @classmethod
    async def init(
        cls,
        *,
        id: str | UUID,
        name: str,
        client: InfrahubClient,
        infrahub_branch_name: str,
        commit: str | None = None,
        location: str | None = None,
    ) -> InfrahubRepository:
        """Build the repository object for an operation running on a given Infrahub branch."""
        self = await cls._build(
            id=id,
            name=name,
            client=client,
            infrahub_branch_name=infrahub_branch_name,
            location=location,
        )
        await self.initialize_local(commit=commit)
        return self

    @classmethod
    async def from_graph(
        cls, *, id: str | UUID, name: str, client: InfrahubClient, infrahub_branch_name: str
    ) -> InfrahubRepository:
        """Build the repository object without a local clone, for an operation that runs no Git command."""
        return await cls._build(
            id=id, name=name, client=client, infrahub_branch_name=infrahub_branch_name, location=None
        )

    @classmethod
    async def new(
        cls,
        *,
        id: str | UUID,
        name: str,
        client: InfrahubClient,
        infrahub_branch_name: str,
        location: str | None = None,
        update_commit_value: bool = True,
    ) -> InfrahubRepository:
        """Clone the repository locally for an operation running on a given Infrahub branch."""
        self = await cls._build(
            id=id,
            name=name,
            client=client,
            infrahub_branch_name=infrahub_branch_name,
            location=location,
        )
        await self.create_locally(
            checkout_ref=self.default_branch,
            infrahub_branch_name=infrahub_branch_name,
            update_commit_value=update_commit_value,
        )
        log.info("Created new repository locally: %s", self.name)
        return self

    @classmethod
    async def _build(
        cls,
        *,
        id: str | UUID,
        name: str,
        client: InfrahubClient,
        infrahub_branch_name: str,
        location: str | None,
    ) -> InfrahubRepository:
        """Resolve the repository's graph-held configuration once, then construct the object with it.

        A caller-supplied location wins over the node's: it is the one value a caller can
        legitimately know better, and both a local test remote and the add flow rely on that.
        """
        settings = await resolve_graph_settings(
            client=client,
            repository_id=str(id),
            repository_name=name,
            infrahub_branch_name=infrahub_branch_name,
        )
        return cls(
            id=id,
            name=name,
            client=client,
            infrahub_branch_name=infrahub_branch_name,
            default_branch=settings.default_branch,
            internal_status=settings.internal_status,
            location=location or settings.location,
        )

    async def resolve_checkout_ref(self) -> str:
        return self.default_branch

    def _get_mapped_remote_branch(self, branch_name: str) -> str:
        return get_mapped_remote_branch(
            branch_name=branch_name,
            repository_default_branch=self.default_branch,
            infrahub_default_branch=registry.default_branch,
        )

    def _get_mapped_target_branch(self, branch_name: str) -> str:
        if branch_name == self.default_branch and branch_name != registry.default_branch:
            return registry.default_branch
        return branch_name

    def _resolve_worktree_identifier(self, branch_name: str) -> str:
        if branch_name == self.default_branch and branch_name != registry.default_branch:
            return "main"
        return branch_name

    def _collides_with_infrahub_default_branch(self, branch_name: str) -> bool:
        """Whether the branch is named like Infrahub's default branch while that name maps to another branch."""
        return branch_name == registry.default_branch and branch_name != self.default_branch

    def validate_remote_branch(self, branch_name: str) -> bool:
        """Process a remote branch to validate that we can use it safely.

        - Make sure that the branch name won't conflict with infrahub's default branch
        - Make sure that a representation of the branch can be created in the database
        - Warn (but do not block) when the branch would conflict with the default branch on merge
        """
        if self._collides_with_infrahub_default_branch(branch_name=branch_name):
            # If the default branch of Infrahub and the git repository differs we map the repository
            # default branch to that of Infrahub. In that scenario we can't import a branch from the
            # repository if it matches the default branch of Infrahub
            log.warning("Ignoring import of mismatched default branch %s of repository %s", branch_name, self.name)
            return False

        try:
            # Check if the branch can be created in the database
            Branch(name=branch_name)
        except PydanticValidationError as e:
            log.warning(
                "Git branch %s failed validation: %s",
                branch_name,
                ", ".join(error["msg"] for error in e.errors()),
            )
            return False

        # Surface a warning when the branch conflicts with the default branch so users
        # know a future merge will be rejected, but still allow the import to proceed.
        try:
            has_conflicts = self.has_conflicting_changes(target_branch=self.default_branch, source_branch=branch_name)
        except GitCommandError as exc:
            log.error(
                "Unable to determine merge conflicts for branch %s of repository %s: %s",
                branch_name,
                self.name,
                exc,
            )
            return True

        if has_conflicts:
            log.warning(
                f"Remote branch {branch_name} conflicts with {self.default_branch}; "
                "the merge will be rejected until the conflict is resolved upstream"
            )

        return True

    def get_commit_value(self, branch_name: str, remote: bool = False) -> str:
        branches = {}
        if remote:
            branches = self.get_branches_from_remote()
        else:
            branches = self.get_branches_from_local(include_worktree=False)

        if branch_name not in branches:
            raise ValueError(f"Branch {branch_name} not found.")

        return str(branches[branch_name].commit)

    async def create_branch_in_git(
        self, branch_name: str, branch_id: str | None = None, push_origin: bool = True
    ) -> bool:
        """Create new branch in the repository, assuming the branch has been created in the graph already."""
        response = await super().create_branch_in_git(branch_name=branch_name, branch_id=branch_id)
        if push_origin:
            await self.push(branch_name)

        return response

    async def record_import_failure(self, infrahub_branch_name: str) -> None:
        """Mark the synchronization status of the repository as failed to import on an Infrahub branch."""
        await self._update_sync_status(branch_name=infrahub_branch_name, status=RepositorySyncStatus.ERROR_IMPORT)

    async def record_commit_for_import(self, branch_name: str, commit: str) -> None:
        """Record `commit` for the branch and mark the branch syncing in one write, ahead of importing the commit.

        Run under the repository lock, so a flow that checks the branch under the same lock afterwards
        finds the import under way rather than a recorded commit next to the status of an earlier one.
        The write goes on `branch_name` as named, the branch whose status the import sets when it ends.
        """
        await self.sdk.execute_graphql(
            branch_name=branch_name,
            query=RECORD_COMMIT_FOR_IMPORT_MUTATION,
            variables={"repo_id": str(self.id), "commit": commit, "status": RepositorySyncStatus.SYNCING.value},
            tracker="mutation-repository-record-commit-for-import",
        )

    async def read_recorded_import(self, branch_name: str) -> RecordedImport:
        """Read the commit the graph records for the branch, and the synchronization status of the branch."""
        repository = await self.sdk.get(
            kind=CoreRepository,
            id=str(self.id),
            branch=branch_name,
            exclude=["tags", "credential"],
            raise_when_missing=True,
        )
        return RecordedImport(commit=readable_commit(repository.commit.value), sync_status=repository.sync_status.value)

    def raise_if_branches_failed(self, failed_imports: list[FailedImport]) -> None:
        """Log every branch that failed before its import and surface every failed branch as a single error.

        A branch whose import or rewrite record failed is not logged again here, because that step already
        logged it once.

        Raises:
            RepositoryError: When at least one branch failed to synchronize.

        """
        if not failed_imports:
            return

        for failed in failed_imports:
            if failed.step in (ImportStep.IMPORT, ImportStep.RECORD):
                continue
            # extra= preserves step and reason as discrete LogRecord fields so log shippers
            # and alert rules can filter on them, even though the message already contains them.
            log.warning(
                "Failed to synchronize branch %s of repository %s at step %s: %s",
                failed.branch_name,
                self.name,
                failed.step.value,
                failed.reason,
                extra={
                    "repository": self.name,
                    "branch": failed.branch_name,
                    "step": failed.step.value,
                    "reason": failed.reason,
                },
            )

        branch_summaries = "; ".join(
            f"{failed.branch_name} (step={failed.step.value}): {failed.reason}" for failed in failed_imports
        )
        raise RepositoryError(
            identifier=self.name,
            message=f"Unable to synchronize the following branches of repository {self.name}: {branch_summaries}",
        )

    async def collect_pending_imports(
        self,
        state: DeliveryStatePort,
        staging_branch: str | None = None,
        graph_commits: Mapping[str, str | None] | None = None,
        recorder: HistoryRewriteRecorder | None = None,
        retarget_markers: RetargetMarkers | None = None,
        reimport_default_branch: bool = False,
    ) -> CollectedImports:
        """Run the git and branch-setup side of a sync and return the imports it produced.

        Brings the local clone in line with the remote and records the affected branches and their
        commits in the database, pinning a per-commit worktree for each. Returns one entry per branch
        whose objects still need importing into the graph, alongside the branches whose git setup
        failed and the reason each one failed.

        A branch worktree that moves is hard-reset onto the remote head, whatever the graph records, and
        a worktree that does not lead to that head loses the commits it held. Each branch is also
        classified against the commit the graph records for it, which is what tells a rewritten history
        apart from a fast-forward.

        Args:
            state: While an active repository has pending pushes, its default branch and the source
                branch of each pending merge are left out. When a rewrite of the default branch
                discards the last pushed commit, the reverted push is recorded in it.
            graph_commits: The commit the graph records for this repository, per Infrahub branch that
                can still record one. Without it no branch is classified, and a branch whose worktree
                already matches the remote is left alone even when the graph records another commit.
            recorder: Records each rewrite the classification finds, right after the branch's new
                commit is written. Without it no rewrite is recorded.
            retarget_markers: Tell a deliberate change of the default branch apart from a rewrite of
                the trunk. A marker that applied to this cycle is cleared when the collection ends with
                the trunk on the remote head of the default branch. Without them, every lineage break of
                the trunk is a rewrite.
            reimport_default_branch: Import the default branch even when the graph records its remote head,
                for a default branch whose import stopped partway.

        Raises:
            RepositoryConnectionError: When the remote repository is unreachable.
            RepositoryCredentialsError: When the credentials for the remote repository are invalid.
            GraphQLError: When a branch or commit update against the database fails.

        """
        trunk_retargeted = False
        if graph_commits is not None and retarget_markers is not None:
            trunk_retargeted = await retarget_markers.is_retargeted(
                repository_id=str(self.id), target=self.default_branch
            )

        collected = await self._collect_pending_imports(
            staging_branch=staging_branch,
            graph_commits=graph_commits,
            recorder=recorder,
            trunk_retargeted=trunk_retargeted,
            state=state,
            reimport_default_branch=reimport_default_branch,
        )

        # A marker written after the read is left alone here, and the next cycle reads it.
        if (
            trunk_retargeted
            and graph_commits is not None
            and retarget_markers is not None
            and self._trunk_is_on_remote_head(graph_commits=graph_commits, collected=collected)
        ):
            # This also sweeps a marker no branch needed, which would hide a genuine trunk rewrite until it expires.
            await retarget_markers.clear(repository_id=str(self.id), target=self.default_branch)
        return collected

    def _trunk_is_on_remote_head(self, graph_commits: Mapping[str, str | None], collected: CollectedImports) -> bool:
        """Whether the trunk records the remote head of the default branch once the collection ends.

        A trunk that failed, an inactive repository, or a default branch the remote does not hold yet
        leaves the trunk on another commit.
        """
        if not self.has_origin:
            return False
        remote_head = self._get_remote_tracking_commit(self.default_branch)
        if remote_head is None:
            return False
        trunk_commit = graph_commits.get(registry.default_branch)
        for reconciled in collected.reconciled:
            if reconciled.infrahub_branch_name == registry.default_branch:
                trunk_commit = reconciled.commit
        return trunk_commit == remote_head

    async def _collect_pending_imports(
        self,
        staging_branch: str | None,
        graph_commits: Mapping[str, str | None] | None,
        recorder: HistoryRewriteRecorder | None,
        trunk_retargeted: bool,
        state: DeliveryStatePort,
        reimport_default_branch: bool = False,
    ) -> CollectedImports:
        log.info("Starting the synchronization of %s.", self.name)

        # The remote-tracking ref still holds the previous fetch's head, which is what tells a skipped
        # branch that received a commit apart from one that is merely skipped again.
        colliding_branch = self._get_colliding_branch_name()
        head_before_fetch = self._get_remote_tracking_commit(colliding_branch) if colliding_branch else None

        await self.fetch()

        # Decided from the remote alone: a clone whose remote HEAD is the colliding branch holds it as a
        # local branch too, so the local/remote comparison below does not list it until it moves.
        skipped_branches, advanced_skipped_branches = self._find_skipped_branches(
            colliding_branch=colliding_branch, head_before_fetch=head_before_fetch
        )
        collected = CollectedImports(
            skipped_branches=skipped_branches, advanced_skipped_branches=advanced_skipped_branches
        )
        new_branches, updated_branches = await self.compare_local_remote()
        if graph_commits is not None:
            graph_commits = self._read_graph_commits(graph_commits=graph_commits)
            trunk_commit = graph_commits.get(registry.default_branch)
            # Dropped only when it is the remote head, so a trunk the remote rewrote since is still classified against it.
            if (
                reimport_default_branch
                and trunk_commit is not None
                and trunk_commit == self._get_remote_tracking_commit(self.default_branch)
            ):
                graph_commits[registry.default_branch] = None
                collected.repairs_default_branch = True
            behind_in_graph = await self._find_branches_behind_in_graph(graph_commits=graph_commits)
            updated_branches = sorted({*updated_branches, *behind_in_graph})

        if not new_branches and not updated_branches:
            return collected

        # Listing the branches costs a query, which a repository with nothing to import would pay every cycle.
        stages_trunk = (
            self.internal_status == RepositoryInternalStatus.STAGING
            and bool(staging_branch)
            and self.default_branch in updated_branches
        )
        if self.internal_status != RepositoryInternalStatus.ACTIVE and not stages_trunk:
            self._report_skipped_imports(
                branch_names=[*new_branches, *updated_branches],
                reason=self._get_not_active_skip_reason(staging_branch=staging_branch),
            )
            return collected

        log.debug("New Branches %s, Updated Branches %s for %s", new_branches, updated_branches, self.name)
        remote_heads = {name: branch.commit for name, branch in self.get_branches_from_remote().items()}
        graph_branches = await self.sdk.branch.all()

        # TODO need to handle properly the situation when a branch is not valid.
        if self.internal_status == RepositoryInternalStatus.ACTIVE:
            new_branches, updated_branches = self._exclude_unimportable_branches(
                new_branches=new_branches, updated_branches=updated_branches, graph_branches=graph_branches
            )
            new_branches, updated_branches = await self._exclude_pending_delivery_branches(
                state=state, new_branches=new_branches, updated_branches=updated_branches
            )

            for branch_name in new_branches:
                if self.validate_remote_branch(branch_name=branch_name):
                    await self._collect_new_branch(
                        collected=collected,
                        branch_name=branch_name,
                        remote_head=remote_heads.get(branch_name),
                        graph_commits=graph_commits,
                        recorder=recorder,
                        trunk_retargeted=trunk_retargeted,
                    )

            for branch_name in updated_branches:
                if self.validate_remote_branch(branch_name=branch_name):
                    self._report_import(branch_name=branch_name, new_branch=False)
                    await self._collect_updated_branch(
                        collected=collected,
                        branch_name=branch_name,
                        remote_heads=remote_heads,
                        graph_commits=graph_commits,
                        graph_branches=graph_branches,
                        recorder=recorder,
                        trunk_retargeted=trunk_retargeted,
                    )

        elif staging_branch:
            self._report_skipped_imports(
                branch_names=[name for name in [*new_branches, *updated_branches] if name != self.default_branch],
                reason=STAGING_SKIP_REASON,
            )
            self._report_import(branch_name=self.default_branch, new_branch=False)
            await self._collect_updated_branch(
                collected=collected,
                branch_name=self.default_branch,
                remote_heads=remote_heads,
                graph_commits=graph_commits,
                graph_branches=graph_branches,
                recorder=recorder,
                trunk_retargeted=trunk_retargeted,
                import_branch=staging_branch,
                git_branch_name=self.default_branch,
            )

        await self._record_reverted_delivery(collected=collected, state=state)
        return collected

    def _read_graph_commits(self, graph_commits: Mapping[str, str | None]) -> dict[str, str | None]:
        """Read a graph commit that is empty or not a full commit id as no commit recorded.

        The API stores any text as the commit, and git cannot classify a malformed one, so it would
        fail its branch on every cycle without ever being replaced.
        """
        commits: dict[str, str | None] = {}
        for branch_name, commit in graph_commits.items():
            readable = readable_commit(commit)
            if commit and readable is None:
                log.debug(
                    "Reading the commit %r of branch %s of repository %s as none: it is not a commit id",
                    commit,
                    branch_name,
                    self.name,
                )
            commits[branch_name] = readable
        return commits

    async def _collect_new_branch(
        self,
        collected: CollectedImports,
        branch_name: str,
        remote_head: str | None,
        graph_commits: Mapping[str, str | None] | None,
        recorder: HistoryRewriteRecorder | None,
        trunk_retargeted: bool,
    ) -> None:
        """Create a branch this worker does not hold yet and queue its import.

        Git failures are recorded against the branch so the other branches are still collected.

        Raises:
            GraphQLError: When the graph rejects the branch or its commit for a reason other than the
                branch existing already.

        """
        infrahub_branch = self._get_mapped_target_branch(branch_name=branch_name)
        try:
            # Another worker may have imported a history the remote has since discarded.
            divergence = self._classify_against_graph(
                branch_name=branch_name,
                remote_head=remote_head,
                graph_commits=graph_commits,
                trunk_retargeted=trunk_retargeted,
            )
        except RepositoryError as exc:
            # The classification only names a discarded history, so it must not keep the branch from being created.
            log.warning(
                "Unable to classify the new branch %s of repository %s against the graph: %s",
                branch_name,
                self.name,
                exc.message,
            )
            divergence = None

        try:
            try:
                branch = await self.create_branch_in_graph(branch_name=infrahub_branch)
            except GraphQLError as exc:
                if "already exist" not in exc.errors[0]["message"]:
                    raise
                try:
                    branch = await self.sdk.branch.get(branch_name=infrahub_branch)
                except SdkBranchNotFoundError:
                    # Reads hide a branch being deleted, whose name stays taken until the deletion ends.
                    self._report_skipped_imports(
                        branch_names=[branch_name], reason="their Infrahub branch is being deleted"
                    )
                    return
                # The branch can be created after the listing that drops a branch opting out of imports.
                if not infrahub_branch_receives_imports(
                    infrahub_branch_name=infrahub_branch,
                    branch_is_synced_with_git=branch.sync_with_git,
                    infrahub_default_branch=registry.default_branch,
                ):
                    log.debug(
                        "Ignoring branch %s of repository %s, which does not sync with Git", branch_name, self.name
                    )
                    return

            self._report_import(branch_name=branch_name, new_branch=True)
            await self.create_branch_in_git(branch_name=branch.name, branch_id=branch.id, push_origin=True)

            commit = self.get_commit_value(branch_name=branch_name, remote=False)
            self.create_commit_worktree(commit=commit)
            await self.update_commit_value(branch_name=infrahub_branch, commit=commit)
        except (RepositoryError, CommitNotFoundError, GitCommandError, ValueError) as exc:
            collected.failed_imports.append(
                FailedImport(
                    branch_name=branch_name,
                    infrahub_branch_name=infrahub_branch,
                    step=ImportStep.COLLECTION,
                    reason=str(exc),
                    on_default_branch=branch_name == self.default_branch,
                )
            )
            return

        if divergence is not None and divergence.discarded_commit is not None:
            self._log_reconciliation(
                branch_name=branch_name, discarded_commit=divergence.discarded_commit, commit=commit
            )
        await self._queue_import(
            collected=collected,
            pending_import=PendingObjectImport(
                infrahub_branch_name=infrahub_branch,
                commit=commit,
                on_default_branch=branch_name == self.default_branch,
                reconciled=ReconciledBranch(
                    infrahub_branch_name=infrahub_branch,
                    infrahub_branch_id=branch.id,
                    commit=commit,
                    divergence=divergence,
                ),
            ),
            recorder=recorder,
        )

    async def _collect_updated_branch(
        self,
        collected: CollectedImports,
        branch_name: str,
        remote_heads: dict[str, str],
        graph_commits: Mapping[str, str | None] | None,
        graph_branches: dict[str, BranchData],
        recorder: HistoryRewriteRecorder | None,
        trunk_retargeted: bool,
        import_branch: str | None = None,
        git_branch_name: str | None = None,
    ) -> None:
        """Bring a branch this worker already holds onto the remote head and queue its import.

        Git failures, and a commit the graph refuses to record, are recorded against the branch so the
        other branches, and the other repositories of the cycle, are still collected.

        Args:
            import_branch: The Infrahub branch the objects go to, the branch the remote branch maps
                onto when not given.

        """
        target_branch = import_branch or self._get_mapped_target_branch(branch_name=branch_name)
        try:
            await self._queue_advanced_branch(
                collected=collected,
                branch_name=branch_name,
                import_branch=target_branch,
                remote_heads=remote_heads,
                graph_commits=graph_commits,
                graph_branches=graph_branches,
                recorder=recorder,
                trunk_retargeted=trunk_retargeted,
                git_branch_name=git_branch_name,
            )
        # The graph can refuse the commit for a status the branch listing did not show yet, such as a merge.
        except (
            RepositoryError,
            BranchNotFoundError,
            CommitNotFoundError,
            GitCommandError,
            ValueError,
            GraphQLError,
        ) as exc:
            collected.failed_imports.append(
                FailedImport(
                    branch_name=branch_name,
                    infrahub_branch_name=target_branch,
                    step=ImportStep.COLLECTION,
                    reason=str(exc),
                    on_default_branch=branch_name == self.default_branch,
                )
            )

    async def _queue_advanced_branch(
        self,
        collected: CollectedImports,
        branch_name: str,
        import_branch: str,
        remote_heads: dict[str, str],
        graph_commits: Mapping[str, str | None] | None,
        graph_branches: dict[str, BranchData],
        recorder: HistoryRewriteRecorder | None,
        trunk_retargeted: bool,
        git_branch_name: str | None = None,
    ) -> None:
        """Bring the worktree of a branch onto the remote head and queue its import into ``import_branch``.

        The branch is classified first, so a branch that git cannot classify keeps its worktree.

        Raises:
            RepositoryError: When git cannot classify the branch or move its worktree.
            BranchNotFoundError: When the graph has no Infrahub branch for the branch.
            ValueError: When the branch has no worktree here.

        """
        advanced_branch = self._get_mapped_target_branch(branch_name=branch_name)
        branch_id = self._get_branch_id(infrahub_branch=advanced_branch, graph_branches=graph_branches)
        remote_head = remote_heads.get(branch_name)
        divergence = self._classify_against_graph(
            branch_name=branch_name,
            remote_head=remote_head,
            graph_commits=graph_commits,
            trunk_retargeted=trunk_retargeted,
        )
        # Recorded with its syncing mark, a trunk whose sync stops before the import reads syncing, which a later cycle
        # imports again, rather than in-sync next to the objects of the earlier commit.
        marks_import = branch_name == self.default_branch and import_branch == advanced_branch
        commit = await self._advance_branch(
            branch_name=branch_name, remote_head=remote_head, divergence=divergence, record_commit=not marks_import
        )
        if commit is not None:
            if marks_import:
                await self.record_commit_for_import(branch_name=advanced_branch, commit=commit)
            await self._queue_import(
                collected=collected,
                pending_import=PendingObjectImport(
                    infrahub_branch_name=import_branch,
                    commit=commit,
                    git_branch_name=git_branch_name,
                    on_default_branch=branch_name == self.default_branch,
                    reconciled=ReconciledBranch(
                        infrahub_branch_name=advanced_branch,
                        infrahub_branch_id=branch_id,
                        commit=commit,
                        divergence=divergence,
                    ),
                ),
                recorder=recorder,
            )

    async def _queue_import(
        self,
        collected: CollectedImports,
        pending_import: PendingObjectImport,
        recorder: HistoryRewriteRecorder | None,
    ) -> None:
        """Queue the import of a branch whose new commit the graph records, and record the rewrite it reconciled.

        A record that fails fails the branch, but its import stays queued: the graph already records the
        new commit, so no later cycle selects the branch again to import it.
        """
        collected.imports.append(pending_import)
        divergence = pending_import.reconciled.divergence if pending_import.reconciled is not None else None
        if recorder is None or divergence is None:
            return
        try:
            await recorder.record(repository_id=str(self.id), divergence=divergence)
        except RepositoryError as exc:
            collected.failed_imports.append(
                FailedImport(
                    branch_name=divergence.branch_name,
                    infrahub_branch_name=pending_import.infrahub_branch_name,
                    step=ImportStep.RECORD,
                    reason=self._log_record_failure(branch_name=divergence.branch_name, exc=exc),
                    on_default_branch=pending_import.on_default_branch,
                )
            )

    def _log_record_failure(self, branch_name: str, exc: RepositoryError) -> str:
        """Log a failed rewrite record once and return its reason.

        The reason describes the error the store wrapped, and the traceback is logged only when that error
        is not a recognised failure, as for a failed import.
        """
        cause = exc.__cause__ or exc
        reason = describe_import_error(cause)
        recognised = reason is not None
        if reason is None:
            reason = f"{type(cause).__name__}: {cause}"
        log.warning(
            "Failed to record the history rewrite of branch %s of repository %s: %s",
            branch_name,
            self.name,
            reason,
            exc_info=None if recognised else cause,
            extra={"repository": self.name, "branch": branch_name, "step": ImportStep.RECORD.value, "reason": reason},
        )
        return reason

    async def _record_reverted_delivery(self, collected: CollectedImports, state: DeliveryStatePort) -> None:
        """Record the last pushed commit when the default branch no longer holds it after a rewrite.

        Each push fast-forwards the remote, so every earlier pushed commit survived when the last one did. A
        pushed commit that an earlier rewrite discarded is recorded too, as its own record may have failed. A
        re-target forgets the pushed commit, because it names a commit of the previous default branch. A
        failure fails the default branch at the record step and keeps its import, as a failed rewrite record
        does.
        """
        default_import = next(
            (
                pending_import
                for pending_import in collected.imports
                if pending_import.on_default_branch and pending_import.reconciled is not None
            ),
            None,
        )
        if default_import is None or default_import.reconciled is None:
            return
        rewrite = default_import.reconciled.divergence
        # Both classifications always carry the remote head, so the last check only narrows its type.
        if (
            rewrite is None
            or rewrite.classification not in {RefClassification.REWRITE, RefClassification.RETARGET}
            or rewrite.remote_head is None
        ):
            return

        repository_id = str(self.id)
        new_head = rewrite.remote_head
        try:
            if rewrite.classification is RefClassification.RETARGET:
                await state.forget_delivered_commit(repository_id=repository_id)
                return
            pushed_commit = (await state.read(repository_id=repository_id)).last_delivered_commit
            if pushed_commit is None or self._head_holds(head=new_head, commit=pushed_commit):
                return
            if not await state.record_reverted(
                repository_id=repository_id, delivered_commit=pushed_commit, new_head=new_head
            ):
                return
        # The graph already records the new commit, so an error that escapes would lose the imports of the cycle.
        except Exception as exc:
            reason = exc.message if isinstance(exc, Error) else f"{type(exc).__name__}: {exc}"
            log.warning(
                "Failed to update the reverted push record of branch %s of repository %s: %s",
                rewrite.branch_name,
                self.name,
                reason,
                exc_info=None if isinstance(exc, Error) else exc,
                extra={
                    "repository": self.name,
                    "branch": rewrite.branch_name,
                    "step": ImportStep.RECORD.value,
                    "reason": reason,
                },
            )
            collected.failed_imports.append(
                FailedImport(
                    branch_name=rewrite.branch_name,
                    infrahub_branch_name=default_import.infrahub_branch_name,
                    step=ImportStep.RECORD,
                    reason=reason,
                    on_default_branch=True,
                )
            )
            return

        log.warning(
            "The rewrite of branch %s of repository %s discarded the pushed commit %s, the branch now points to %s",
            rewrite.branch_name,
            self.name,
            pushed_commit,
            new_head,
            extra={
                "repository": self.name,
                "branch": rewrite.branch_name,
                "pushed_commit": pushed_commit,
                "commit": new_head,
            },
        )

    def _head_holds(self, head: str, commit: str) -> bool:
        """Whether the commit is in the history of the head.

        A fetch brings every ancestor of the head, so a commit that this clone lacks is not in it.

        Raises:
            RepositoryError: When git could not answer.

        """
        gateway = self._get_ancestry_gateway()
        return gateway.has_commit(commit=commit) and gateway.is_ancestor(ancestor_commit=commit, descendant_commit=head)

    async def _find_branches_behind_in_graph(self, graph_commits: Mapping[str, str | None]) -> list[str]:
        """Return the local branches whose commit in the graph is not the remote head.

        The local heads cannot show these: a worktree already on the remote head can still have its
        commit missing from the graph, and a changed default branch moves no ref at all.
        """
        if not self.has_origin:
            return []

        local_branches = self.get_branches_from_local(include_worktree=False)
        behind: list[str] = []
        for branch_name, remote_branch in (await self.get_filtered_remote_branches()).items():
            infrahub_branch = self._get_mapped_target_branch(branch_name=branch_name)
            if (
                branch_name not in local_branches
                or infrahub_branch not in graph_commits
                or self._collides_with_infrahub_default_branch(branch_name=branch_name)
            ):
                continue
            if graph_commits[infrahub_branch] != remote_branch.commit:
                behind.append(branch_name)
        return behind

    def _classify_against_graph(
        self,
        branch_name: str,
        remote_head: str | None,
        graph_commits: Mapping[str, str | None] | None,
        trunk_retargeted: bool,
    ) -> RefDivergence | None:
        if graph_commits is None:
            return None
        infrahub_branch = self._get_mapped_target_branch(branch_name=branch_name)
        return RemoteDivergenceDetector(gateway=self._get_ancestry_gateway()).classify(
            branch_name=branch_name,
            infrahub_branch_name=infrahub_branch,
            imported_commit=graph_commits.get(infrahub_branch),
            remote_head=remote_head,
            # A change of the default branch is the only re-point, and it only moves what feeds the trunk.
            target_changed=trunk_retargeted and infrahub_branch == registry.default_branch,
        )

    def _get_branch_id(self, infrahub_branch: str, graph_branches: dict[str, BranchData]) -> str:
        """Return the UUID of an Infrahub branch.

        Raises:
            BranchNotFoundError: When the graph has no such branch, so no commit can be recorded for it.

        """
        if infrahub_branch not in graph_branches:
            raise BranchNotFoundError(
                identifier=infrahub_branch,
                message=f"Infrahub has no branch {infrahub_branch} to record the commit of repository {self.name}",
            )
        return graph_branches[infrahub_branch].id

    async def _advance_branch(
        self, branch_name: str, remote_head: str | None, divergence: RefDivergence | None, record_commit: bool = True
    ) -> str | None:
        """Hard-reset this worker's worktree of a branch onto the remote head and return the commit to import.

        The classification decides one case only: a worktree already on the remote head is left alone
        unless the graph records another commit. Returns None when there is nothing to import.

        Args:
            record_commit: Whether the reset records the new commit in the graph.

        Raises:
            ValueError: When the branch has no worktree on this worker.

        """
        if remote_head is None:
            return None

        worktree = self._get_branch_worktree(branch_name)
        worktree_head = str(worktree.head.commit) if worktree is not None else None
        if worktree_head == remote_head and (
            divergence is None or divergence.classification is RefClassification.UNCHANGED
        ):
            return None

        discarded_commit = divergence.discarded_commit if divergence is not None else None
        if (
            worktree_head is not None
            and worktree_head != remote_head
            and not self._get_ancestry_gateway().is_ancestor(
                ancestor_commit=worktree_head, descendant_commit=remote_head
            )
        ):
            discarded_commit = discarded_commit or worktree_head

        await self.reset_to_commit(branch_name=branch_name, commit=remote_head, update_commit_value=record_commit)
        if discarded_commit is not None:
            self._log_reconciliation(branch_name=branch_name, discarded_commit=discarded_commit, commit=remote_head)
        return remote_head

    def _log_reconciliation(self, branch_name: str, discarded_commit: str, commit: str) -> None:
        log.info(
            "Reconciled branch %s of repository %s with the remote history: %s was discarded and replaced by %s",
            branch_name,
            self.name,
            discarded_commit,
            commit,
            extra={
                "repository": self.name,
                "branch": branch_name,
                "discarded_commit": discarded_commit,
                "commit": commit,
            },
        )

    def _get_colliding_branch_name(self) -> str | None:
        """Return the name a remote branch cannot be imported under, or None when no name collides.

        Only an active repository imports branches, so only an active repository has one to skip.
        """
        if not self.has_origin or self.internal_status != RepositoryInternalStatus.ACTIVE:
            return None
        if not self._collides_with_infrahub_default_branch(branch_name=registry.default_branch):
            return None
        return registry.default_branch

    def _get_remote_tracking_commit(self, branch_name: str) -> str | None:
        """Return the commit of the branch's remote-tracking ref, or None when the clone has no such ref."""
        remote_refs = self.get_git_repo_main().remotes.origin.refs
        if branch_name not in remote_refs:
            return None
        return str(remote_refs[branch_name].commit)

    def _find_skipped_branches(
        self, colliding_branch: str | None, head_before_fetch: str | None
    ) -> tuple[list[str], list[str]]:
        """Return the skipped branches the remote holds, and the subset whose head moved during the fetch.

        A branch with no head before the fetch counts as moved: the clone is taken before that read, so a
        head missing from it means the branch was pushed to the remote since this clone last fetched.
        """
        if colliding_branch is None:
            return [], []
        head_after_fetch = self._get_remote_tracking_commit(colliding_branch)
        if head_after_fetch is None:
            return [], []
        advanced = [colliding_branch] if head_after_fetch != head_before_fetch else []
        return [colliding_branch], advanced

    def _get_not_active_skip_reason(self, staging_branch: str | None) -> str:
        if self.internal_status != RepositoryInternalStatus.STAGING:
            return f"the repository is {self.internal_status.value}"
        if staging_branch:
            return STAGING_SKIP_REASON
        return STAGING_WITHOUT_BRANCH_SKIP_REASON

    def _exclude_unimportable_branches(
        self, new_branches: list[str], updated_branches: list[str], graph_branches: dict[str, BranchData]
    ) -> tuple[list[str], list[str]]:
        """Drop the branches whose commit the graph cannot or must not record.

        A branch whose status rejects a commit, such as one that needs a rebase or is merged, would
        fail again on every cycle. An Infrahub branch with `sync_with_git` off opts out of imports,
        except Infrahub's default branch, which the repository's default branch feeds. An updated branch
        whose Infrahub branch is gone has nowhere to record it, and its worktree would never move. A new
        branch with no Infrahub branch is kept, because collecting it creates its Infrahub branch. The
        staging-import path does not go through this filter.
        """
        excluded = {
            name
            for name, branch in graph_branches.items()
            if not accepts_commit_write(branch)
            or not infrahub_branch_receives_imports(
                infrahub_branch_name=name,
                branch_is_synced_with_git=branch.sync_with_git,
                infrahub_default_branch=registry.default_branch,
            )
        }
        orphaned = [
            name for name in updated_branches if self._get_mapped_target_branch(branch_name=name) not in graph_branches
        ]
        if orphaned:
            log.debug("Ignoring branches %s of repository %s, which have no Infrahub branch", orphaned, self.name)
        skipped = {
            name
            for name in [*new_branches, *updated_branches]
            if self._get_mapped_target_branch(branch_name=name) in excluded
        }
        self._report_skipped_imports(
            branch_names=list(skipped),
            reason="their Infrahub branch does not sync with Git or does not accept a commit, such as a merged branch",
        )
        return (
            [name for name in new_branches if name not in skipped],
            [name for name in updated_branches if name not in skipped and name not in orphaned],
        )

    async def _exclude_pending_delivery_branches(
        self, state: DeliveryStatePort, new_branches: list[str], updated_branches: list[str]
    ) -> tuple[list[str], list[str]]:
        """Drop the default branch and the source branch of each merge while the repository has pending pushes.

        An import of the default branch at the remote head would remove the objects of the pending
        merges, and a source branch kept on the remote for them would be imported again, as a new
        Infrahub branch or onto the one still open.
        """
        intent = await state.read(repository_id=str(self.id))
        if intent.status is RepositoryDeliveryStatus.NONE:
            return new_branches, updated_branches

        deferred = {self.default_branch, *(entry.source_git_branch for entry in intent.queue.entries)}
        skipped = sorted(deferred.intersection([*new_branches, *updated_branches]))
        if skipped:
            log.info(
                "Deferred the synchronization of %s of repository %s until its pending pushes reach the remote",
                ", ".join(skipped),
                self.name,
            )
        return (
            [name for name in new_branches if name not in deferred],
            [name for name in updated_branches if name not in deferred],
        )

    async def push(self, branch_name: str, timeout_seconds: float | None = None) -> bool:
        """Push a given branch to the remote Origin repository; a failure never writes the operational status.

        Args:
            timeout_seconds: Passed to GitPython as ``kill_after_timeout``, and ends an HTTP(S) transfer that
                sends no data for that long; ``None`` sets no limit.

        Raises:
            RepositoryPushRejectedError: When the remote rejects the push at the ref level. It carries the
                reason read from the flags of the ref's push result and the remote's own ``remote:`` lines.
            RepositoryConnectionError: When the push fails to reach the remote, or Git ran past
                ``timeout_seconds`` and then failed. The subclasses RepositoryNotFoundError and
                RepositoryTLSError name a missing repository and a refused certificate.
            RepositoryCredentialsError: When authentication fails at push time.
            RepositoryPermissionError: When the credentials authenticate but lack write access.
            RepositoryError: When the lookup of the worktree fails or runs past ``timeout_seconds``.

        """
        if not self.has_origin:
            return False

        log.debug(
            "Pushing the latest update to the remote origin for the branch '%s' of repository %s.",
            branch_name,
            self.name,
        )

        try:
            repo = self.get_git_repo_worktree(identifier=branch_name, timeout_seconds=timeout_seconds)
        except GitCommandError as exc:
            # The lookup is local, so a lookup past its limit does not mean that the remote is unreachable.
            self._raise_enriched_error_static(error=exc, name=self.name, location=self.location)
        remote_branch = self._get_mapped_remote_branch(branch_name=branch_name)
        # The server explains a refusal only in its "remote:" lines.
        progress = _RemoteLineCollector()
        # Push the worktree HEAD, not the bare branch name: the local branch checked out in this
        # worktree may not be named after the remote branch (it differs when the repository's
        # default branch is not the Infrahub default), so a bare refspec would have no local source.
        try:
            with stalled_transfer_limit(repo=repo, timeout_seconds=timeout_seconds):
                push_infos = repo.remotes.origin.push(
                    refspec=f"HEAD:refs/heads/{remote_branch}", progress=progress, kill_after_timeout=timeout_seconds
                )
        except GitCommandError as exc:
            # A transport-level failure raises here with no porcelain status line to classify from flags.
            self._raise_enriched_error_static(
                error=exc, name=self.name, location=self.location, branch_name=branch_name, is_write_operation=True
            )
        for push_info in push_infos:
            if push_info.flags & push_info.ERROR:
                raise RepositoryPushRejectedError(
                    identifier=self.name,
                    reason=_push_rejection_reason(push_info=push_info),
                    remote_message="\n".join(progress.remote_lines),
                    message=(
                        f"Unable to push the branch {remote_branch} to the remote for repository {self.name}: "
                        f"{_describe_push_rejection(summary=push_info.summary.strip())}"
                    ),
                )

        return True

    def _reset_to_pre_merge_commit(
        self, repo: Repo, dest_branch: str, commit_before: str, timeout_seconds: float | None = None
    ) -> None:
        """Best-effort reset of a merge destination worktree while recovering from a failed merge.

        This never raises: the failure being recovered from is the one that explains why the merge
        was not delivered, and it must propagate unmasked. A reset that GitPython kills at
        ``timeout_seconds`` is logged like any other failed reset.
        """
        try:
            repo.git.reset("--hard", commit_before, kill_after_timeout=timeout_seconds)
        except Exception:
            # Raising here would replace the failure being recovered from with a less useful one.
            log.exception(
                "Failed to reset the worktree of branch %s of repository %s to %s while recovering from a "
                "failed merge; manual reconciliation may be required before the merge can be retried.",
                dest_branch,
                self.name,
                commit_before,
                extra={"repository": self.name, "branch": dest_branch},
            )


class InfrahubReadOnlyRepository(InfrahubRepositoryIntegrator):
    """Repository with only read-only access to the remote repo."""

    is_read_only: bool = True
    ref: str | None = Field(default=None, description="Ref to track on the external repository")

    @classmethod
    async def init(cls, commit: str | None = None, **kwargs: Any) -> InfrahubReadOnlyRepository:
        self = cls(**kwargs)
        await self.initialize_local(commit=commit)
        return self

    @classmethod
    async def new(cls, **kwargs: Any) -> InfrahubReadOnlyRepository:
        """Clone a read-only repository locally on the ref it tracks.

        Raises:
            ValueError: When the ref or the Infrahub branch is missing, either absent or None. The
                clone has to check something out, so neither can be defaulted.

        """
        if not kwargs.get("ref") or not kwargs.get("infrahub_branch_name"):
            raise ValueError("ref and infrahub_branch_name are mandatory to initialize a new Read-Only repository")

        self = cls(**kwargs)
        await self.create_locally(
            checkout_ref=await self.resolve_checkout_ref(), infrahub_branch_name=self.infrahub_branch_name
        )
        log.info("Created new repository locally: %s", self.name)
        return self

    async def resolve_checkout_ref(self) -> str:
        """Return the single ref this repository tracks, reading it from the graph when unset.

        Raises:
            RepositoryError: When the node carries no ref. The attribute is mandatory in the schema,
                so this is a corrupted node rather than a case to paper over with a default.

        """
        ref = self.ref
        if not ref:
            repository = await self.sdk.get(
                kind=CoreReadOnlyRepository,
                name__value=self.name,
                exclude=["tags", "credential"],
                raise_when_missing=True,
            )
            ref = repository.ref.value
            if not ref:
                raise RepositoryError(
                    identifier=self.name, message=f"Read-only repository {self.name} has no ref configured."
                )
            self.ref = ref

        return ref

    def _get_mapped_remote_branch(self, branch_name: str) -> str:
        return branch_name

    def _get_mapped_target_branch(self, branch_name: str) -> str:
        return branch_name

    def _resolve_worktree_identifier(self, branch_name: str) -> str:
        return branch_name

    def get_commit_value(self, branch_name: str, remote: bool = False) -> str:  # noqa: ARG002
        """Always get the latest commit for this repository's ref on the remote.

        Raises:
            ValueError: When the configured ref cannot be resolved on the remote.

        """
        git_repo = self.get_git_repo_main()
        self.fetch_from_origin(git_repo=git_repo)

        refs = (f"origin/{self.ref}", self.ref)
        commit = None
        for possible_ref in refs:
            try:
                commit = git_repo.commit(possible_ref)
                break
            except BadName:
                ...
        if not commit:
            log.error("No object found for refs %s on repository %s", refs, self.name)
            raise ValueError(f"Ref {self.ref} not found.")

        return str(commit)

    async def sync_from_remote(self, commit: str | None = None, activity: ActivityRun | None = None) -> bool:
        """Synchronize the repository from remote and update operational status.

        Args:
            commit: Specific commit to sync to. If None, fetches latest from remote.
            activity: The run that the build and apply steps of the import are reported to. Nothing is reported
                without it.

        Returns:
            True if synchronization was performed, False if local state was already current.

        """
        if not commit:
            commit = self.get_commit_value(branch_name=self.ref, remote=True)
        local_branches = self.get_branches_from_local()
        if self.ref in local_branches and commit == local_branches[self.ref].commit:
            await self._update_operational_status(status=RepositoryOperationalStatus.ONLINE)
            return False
        self.create_commit_worktree(commit=commit)
        await self.import_objects_from_files(
            infrahub_branch_name=self.infrahub_branch_name,
            commit=commit,
            activity_run_id=activity.run_id if activity else None,
        )
        await self.update_commit_value(branch_name=self.infrahub_branch_name, commit=commit)
        await self._update_operational_status(status=RepositoryOperationalStatus.ONLINE)
        return True

    async def update_latest_commit(
        self,
        tracked_targets: TrackedTargetReader | None = None,
        recorder: HistoryRewriteRecorder | None = None,
        target_changed: bool = False,
        activity: ActivityRun | None = None,
    ) -> bool:
        """Import the commit the tracked ref resolves to, and record it when the history of the ref was rewritten.

        The caller holds the repository lock, so a run queued behind this one reads the commit this one writes.
        The commit is imported whatever the classification finds, and the local clone is never reset.

        Args:
            tracked_targets: Reads the ref and the commit the graph records before the import. Without it nothing
                is classified.
            recorder: Records a rewrite once the new commit is written. Without it nothing is recorded.
            target_changed: Whether the ref or the commit of the repository changed on purpose.
            activity: The run that the build and apply steps of the import are reported to. Nothing is reported
                without it.

        Returns:
            True when the objects of the commit were imported, False when the local ref already pointed at the
            commit and only the commit was written.

        Raises:
            ValueError: When the ref cannot be resolved on the remote.
            RepositoryError: When the repository has no ref configured, or when the rewrite cannot be recorded.
                In the second case the new commit is already imported.

        """
        latest_commit = self.get_commit_value(branch_name=await self.resolve_checkout_ref(), remote=True)
        divergence = await self._classify_latest_commit(
            latest_commit=latest_commit, tracked_targets=tracked_targets, target_changed=target_changed
        )
        synced_from_remote = await self.sync_from_remote(commit=latest_commit, activity=activity)
        if not synced_from_remote:
            await self.update_commit_value(branch_name=self.infrahub_branch_name, commit=latest_commit)
        if recorder is not None and divergence is not None:
            await recorder.record(repository_id=str(self.id), divergence=divergence)
        return synced_from_remote

    async def _classify_latest_commit(
        self, latest_commit: str, tracked_targets: TrackedTargetReader | None, target_changed: bool
    ) -> RefDivergence | None:
        """Classify the commit the ref resolves to against the commit the graph records.

        Returns None when either cannot be read, or when the repository no longer tracks this ref.
        """
        if tracked_targets is None or self.ref is None:
            return None
        try:
            target = await tracked_targets.get_target(
                repository_id=str(self.id), infrahub_branch_name=self.infrahub_branch_name
            )
            if target.ref != self.ref:
                # A run submitted before a change of ref resolves the old ref, which the graph commit no longer follows.
                log.info(
                    "Not classifying ref %s of repository %s, which now tracks %s", self.ref, self.name, target.ref
                )
                return None
            return RemoteDivergenceDetector(gateway=self._get_ancestry_gateway()).classify(
                branch_name=self.ref,
                infrahub_branch_name=self.infrahub_branch_name,
                imported_commit=target.commit,
                remote_head=latest_commit,
                target_changed=target_changed,
            )
        except RepositoryError as exc:
            # The classification only names a rewritten history, so it must not keep the commit from being imported.
            log.warning(
                "Unable to classify ref %s of repository %s against the graph: %s", self.ref, self.name, exc.message
            )
            return None


@cached(
    TTLCache(maxsize=100, ttl=30),
    key=lambda *_, **kwargs: hashkey(
        kwargs.get("repository_id"),
        kwargs.get("name"),
        kwargs.get("repository_kind"),
        kwargs.get("commit"),
        kwargs.get("infrahub_branch_name"),
    ),
)
async def _get_initialized_repo(
    client: InfrahubClient,
    repository_id: str,
    name: str,
    repository_kind: str,
    infrahub_branch_name: str,
    commit: str | None = None,
) -> InfrahubReadOnlyRepository | InfrahubRepository:
    if repository_kind == InfrahubKind.REPOSITORY:
        return await InfrahubRepository.init(
            id=repository_id, name=name, commit=commit, client=client, infrahub_branch_name=infrahub_branch_name
        )

    if repository_kind == InfrahubKind.READONLYREPOSITORY:
        return await InfrahubReadOnlyRepository.init(
            id=repository_id, name=name, commit=commit, client=client, infrahub_branch_name=infrahub_branch_name
        )

    raise NotImplementedError(f"The repository kind {repository_kind} has not been implemented")


@task(
    name="Fetch repository commit",
    description="Retrieve a git repository at a given commit, if it does not already exist locally",
    cache_policy=NONE,
)
async def get_initialized_repo(
    client: InfrahubClient,
    repository_id: str,
    name: str,
    repository_kind: str,
    infrahub_branch_name: str,
    commit: str | None = None,
) -> InfrahubReadOnlyRepository | InfrahubRepository:
    return await _get_initialized_repo(
        client=client,
        repository_id=repository_id,
        name=name,
        repository_kind=repository_kind,
        infrahub_branch_name=infrahub_branch_name,
        commit=commit,
    )
