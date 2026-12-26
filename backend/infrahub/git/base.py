from __future__ import annotations

import contextlib
import math
import os
import re
import shutil
from abc import ABC, abstractmethod
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn
from uuid import UUID  # noqa: TC003

from git import BadName, Blob, Repo
from git.exc import GitCommandError, InvalidGitRepositoryError
from git.refs.remote import RemoteReference
from infrahub_sdk import InfrahubClient  # noqa: TC002
from prefect import Flow, Task
from pydantic import BaseModel, ConfigDict, Field

from infrahub import config
from infrahub.core.constants import InfrahubKind, RepositoryOperationalStatus, RepositorySyncStatus
from infrahub.core.registry import registry
from infrahub.exceptions import (
    BranchNotFoundError,
    CommitNotFoundError,
    FileOutOfRepositoryError,
    RepositoryBrokenLocalCopyError,
    RepositoryConnectionError,
    RepositoryCredentialsError,
    RepositoryError,
    RepositoryFileNotFoundError,
    RepositoryInvalidBranchError,
    RepositoryInvalidFileSystemError,
    RepositoryNotFoundError,
    RepositoryPermissionError,
    RepositoryTLSError,
)
from infrahub.git.bounded_command import run_git_with_deadline
from infrahub.git.branch_mapping import infrahub_branch_receives_imports
from infrahub.git.constants import (
    BRANCHES_DIRECTORY_NAME,
    COMMITS_DIRECTORY_NAME,
    READ_ONLY_FETCH_STOP_GRACE_SECONDS,
    READ_ONLY_FETCH_TIMEOUT_SECONDS,
    REMOTE_TRANSPORT_ENVIRONMENT,
    TEMPORARY_DIRECTORY_NAME,
    UPDATE_SYNC_STATUS_MUTATION,
)
from infrahub.git.directory import get_repositories_directory, initialize_repositories_directory
from infrahub.git.divergence.gateway import GitAncestryGateway
from infrahub.git.ref_resolution import resolve_commit
from infrahub.git.utils import branch_name_in_import_sync_branches
from infrahub.git.worktree import Worktree
from infrahub.log import get_logger
from infrahub.workers.dependencies import get_client

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sdk.branch import BranchData

log = get_logger("infrahub.git")

# stderr fragments git prints when the HTTPS remote's certificate cannot be verified. The wording
# depends on the TLS backend libcurl is built against and changes between curl releases, so match the
# stable part of each family rather than one full message per backend:
#   "SSL certificate"                 OpenSSL, every version: "SSL certificate problem: <reason>" and
#                                     "SSL certificate verification failed"; the verification path adds
#                                     "SSL certificate verify result: <reason> (20)" up to curl 8.14 and
#                                     "SSL certificate OpenSSL verify result: <reason> (20)" from curl 8.15.
#                                     GnuTLS also joins this family from curl 8.15:
#                                     "SSL certificate verification failed: <reason>. (CAfile: ...)".
#   "certificate verification failed" GnuTLS up to curl 8.9: "server certificate verification failed. CAfile: ...".
#   "server verification failed"      GnuTLS from curl 8.10 to 8.14, which is what the shipped image emits:
#                                     "server verification failed: <reason>. (CAfile: ...)"; also wolfSSL.
#   "certificate subject name"        A certificate that verifies but is issued for another host, which both
#                                     backends word differently: OpenSSL "SSL: no alternative certificate
#                                     subject name matches target host name '...'", GnuTLS "SSL: certificate
#                                     subject name (...) does not match target hostname '...'".
GIT_TLS_VERIFICATION_ERRORS = (
    "SSL certificate",
    "certificate verification failed",
    "server verification failed",
    "certificate subject name",
)

# Git's own line for an HTTP 404, "fatal: repository '<url>' not found"; the quoted URL in the pattern keeps
# any other "not found" text from matching.
GIT_HTTP_REPOSITORY_NOT_FOUND = re.compile(r"repository '[^']+' not found")

# GitPython's text when its watchdog stops a direct Git call; the quoted command can name worker paths.
GIT_CALL_TIME_LIMIT = re.compile(
    r'Timeout: the command "\S*git (?P<command>\S+)[^"]*" did not complete in (?P<seconds>\S+) secs'
)

# A fetch or a push runs from a clone that exists, so its failure must not carry the message of a first clone.
REMOTE_COMMAND_ACTIONS = {"fetch": "fetch from", "push": "push to"}


def _remote_command_failure(error: GitCommandError, name: str, hint: str) -> str | None:
    """Return a message that names the fetch or the push that `error` comes from, or None for any other command."""
    subcommand = error.command[1] if len(error.command) > 1 else ""
    action = REMOTE_COMMAND_ACTIONS.get(subcommand)
    if action is None:
        return None
    return f"Unable to {action} the remote of repository {name}, please check {hint}."


def _clone_carries_ref(repo: Repo, ref: str) -> bool:
    """Return whether a fresh clone can check `ref` out, as a remote branch, a tag or a commit it holds."""
    return resolve_commit(repo=repo, revisions=(f"refs/remotes/origin/{ref}", ref)) is not None


def operational_status_for_error(error: RepositoryError) -> RepositoryOperationalStatus:
    """Return the operational status that a repository records for a failed Git operation."""
    # Class patterns match with isinstance in order, so a subclass that needs its own status goes above its parent.
    match error:
        case RepositoryConnectionError():
            return RepositoryOperationalStatus.ERROR_CONNECTION
        case RepositoryCredentialsError() | RepositoryPermissionError():
            return RepositoryOperationalStatus.ERROR_CRED
        case _:
            return RepositoryOperationalStatus.ERROR


@contextlib.contextmanager
def stalled_transfer_limit(repo: Repo, timeout_seconds: float | None) -> Iterator[None]:
    """Make Git end an HTTP(S) transfer of the repo that sends no data for ``timeout_seconds``; ``None`` sets no limit."""
    if timeout_seconds is None:
        yield
        return
    # GitPython 3.1 does not stop a hung fetch or push at kill_after_timeout, so Git must end a stalled transfer.
    with repo.git.custom_environment(
        GIT_HTTP_LOW_SPEED_LIMIT="1", GIT_HTTP_LOW_SPEED_TIME=str(max(1, math.ceil(timeout_seconds)))
    ):
        yield


class RepoFileInformation(BaseModel):
    filename: str
    """Name of the file. Example: myfile.py"""

    filename_wo_ext: str
    """Name of the file, without the extension, Example: myfile """

    module_name: str
    """Name of the module for Python, in dot notation from the root of the repository, Example: commits.71da[..]4b7.checks.myfile """

    relative_path_dir: str
    """Relative path to the directory containing the file from the root of the worktree, Example: checks/"""

    relative_repo_path_dir: str
    """Relative path to the directory containing the file from the root of repository, Example: commits/71da[..]4b7/checks/"""

    absolute_path_dir: str
    """Absolute path to the directory containing the file, Example: /opt/infrahub/git/repo01/commits/71da[..]4b7/checks/"""

    relative_path_file: str
    """Relative path to the file from the root of the worktree Example: checks/myfile.py"""

    extension: str
    """Extension of the file Example: py """


class RepoChangedFiles(BaseModel):
    added: list[str] = Field(default_factory=list)
    copied: list[tuple[str, str]] = Field(default_factory=list)
    deleted: list[str] = Field(default_factory=list)
    renamed: list[tuple[str, str]] = Field(default_factory=list)
    modified: list[str] = Field(default_factory=list)
    type_changed: list[tuple[str, str]] = Field(default_factory=list)


def extract_repo_file_information(
    full_filename: Path, repo_directory: Path, worktree_directory: Path | None = None
) -> RepoFileInformation:
    """Extract all the relevant and required information from a filename.

    Args:
        full_filename (Path): Absolute path to the file to load Example:/opt/infrahub/git/repo01/commits/71da[..]4b7/myfile.py
        root_directory (Path): Absolute path to the root of the repository directory. Example:/opt/infrahub/git/repo01
        worktree_directory (Path, optional): Absolute path to the root of the worktree directory. Defaults to None.
        Example: /opt/infrahub/git/repo01/commits/71da[..]4b7/

    Returns:
        RepoFileInformation: Pydantic object to store all information about this file

    """
    abs_directory = full_filename.parent.resolve()
    filename = full_filename.name
    filename_wo_ext = full_filename.stem

    relative_repo_path_dir = abs_directory.relative_to(repo_directory)

    if worktree_directory and abs_directory.is_relative_to(worktree_directory):
        path_in_repo = abs_directory.relative_to(worktree_directory)
    else:
        path_in_repo = abs_directory

    file_path = path_in_repo / filename
    module_name = str(relative_repo_path_dir).replace("/", ".") + f".{filename_wo_ext}"

    return RepoFileInformation(
        filename=filename,
        filename_wo_ext=filename_wo_ext,
        module_name=module_name,
        absolute_path_dir=str(abs_directory),
        relative_path_dir=str(path_in_repo),
        relative_repo_path_dir=str(relative_repo_path_dir),
        extension=full_filename.suffix,
        relative_path_file=str(file_path),
    )


class BranchInGraph(BaseModel):
    id: str
    name: str
    sync_with_git: bool
    commit: str | None = None


class BranchInRemote(BaseModel):
    name: str
    commit: str


class BranchInLocal(BaseModel):
    name: str
    commit: str
    has_worktree: bool = False


class InfrahubRepositoryBase(BaseModel, ABC):
    """Local version of a Git repository organized to work with Infrahub.

    The idea is that all commits that are being tracked in the graph will be checkout out
    individually as worktree under the <repo_name>/commits subdirectory.

    Directory organization
    <repo_directory>/
        <repo_name>/main       Primary directory with the complete clone
        <repo_name>/branch     Directory for worktrees of all branches
        <repo_name>/commit     Directory for worktrees of individual commits
    """

    id: UUID = Field(..., description="Internal UUID of the repository")
    name: str = Field(..., description="Primary name of the repository")
    type: str | None = None
    location: str | None = Field(default=None, description="Location of the remote repository")
    has_origin: bool = Field(
        default=False, description="Flag to indicate if a remote repository (named origin) is present in the config."
    )

    client: InfrahubClient | None = Field(
        default=None,
        description="Infrahub Client, used to query the Repository and Branch information in the graph and to update the commit.",
    )

    cache_repo: Repo | None = Field(default=None, description="Internal cache of the GitPython Repo object")
    is_read_only: bool = Field(default=False, description="If true, changes will not be synced to remote")

    reinitialized: bool = Field(default=False, description="Re-clone is needed because the local directory was missing")
    infrahub_branch_name: str | None = Field(
        default=None, description="Infrahub branch on which to sync the remote repository"
    )
    model_config = ConfigDict(arbitrary_types_allowed=True, ignored_types=(Flow, Task))

    def get_client(self) -> InfrahubClient:
        if self.client is None:
            raise ValueError("Client is not set")
        return self.client

    @property
    def sdk(self) -> InfrahubClient:
        if not self.client:
            self.client = get_client()

        return self.client

    @abstractmethod
    async def resolve_checkout_ref(self) -> str:
        """Return the git ref the primary clone has to be checked out on, reading it from the graph if needed."""
        raise NotImplementedError()

    @abstractmethod
    def _get_mapped_remote_branch(self, branch_name: str) -> str:
        """Return the remote branch an Infrahub branch name corresponds to on this repository."""
        raise NotImplementedError()

    @abstractmethod
    def _get_mapped_target_branch(self, branch_name: str) -> str:
        """Return the Infrahub branch a remote branch name corresponds to for this repository."""
        raise NotImplementedError()

    @abstractmethod
    def _resolve_worktree_identifier(self, branch_name: str) -> str:
        """Return the identifier locating a branch's worktree on disk."""
        raise NotImplementedError()

    @property
    def legacy_directory_root(self) -> Path:
        """Return the legacy path to the root directory for this repository."""
        return get_repositories_directory() / self.name

    @property
    def directory_root(self) -> Path:
        """Return the path to the root directory for this repository."""
        return get_repositories_directory() / str(self.id)

    @property
    def directory_default(self) -> Path:
        """Return the path to the directory of the main branch."""
        return self.directory_root / "main"

    @property
    def directory_branches(self) -> Path:
        """Return the path to the directory where the worktrees of all the branches are stored."""
        return self.directory_root / BRANCHES_DIRECTORY_NAME

    @property
    def directory_commits(self) -> Path:
        """Return the path to the directory where the worktrees of all the commits are stored."""
        return self.directory_root / COMMITS_DIRECTORY_NAME

    @property
    def directory_temp(self) -> Path:
        """Return the path to the directory where the temp worktrees of all the commits pending validation are stored."""
        return self.directory_root / TEMPORARY_DIRECTORY_NAME

    async def _update_operational_status(self, status: RepositoryOperationalStatus) -> None:
        update_status = """
        mutation UpdateRepositoryStatus(
            $repo_id: String!,
            $status: String!,
        ) {
            CoreGenericRepositoryUpdate(
                data: {
                    id: $repo_id,
                    operational_status: { value: $status },
                }
            ) {
                ok
            }
        }
        """

        await self.sdk.execute_graphql(
            branch_name=self.infrahub_branch_name or registry.default_branch,
            query=update_status,
            variables={"repo_id": str(self.id), "status": status.value},
            tracker="mutation-repository-update-operational-status",
        )

    async def _update_sync_status(self, branch_name: str, status: RepositorySyncStatus) -> None:
        await self.sdk.execute_graphql(
            branch_name=branch_name,
            query=UPDATE_SYNC_STATUS_MUTATION,
            variables={"repo_id": str(self.id), "status": status.value},
            tracker="mutation-repository-update-admin-status",
        )

    def get_git_repo_main(self) -> Repo:
        """Return Git Repo object of the main repository.

        Returns:
            Repo: git object of the main repository

        Raises:
            git.exc.InvalidGitRepositoryError if the default directory is not a valid Git repository.

        """
        if not self.cache_repo:
            self.cache_repo = Repo(self.directory_default)

        return self.cache_repo

    def get_git_repo_worktree(self, identifier: str, timeout_seconds: float | None = None) -> Repo:
        """Return Git Repo object of the given worktree.

        Args:
            timeout_seconds: Passed to GitPython as ``kill_after_timeout``; ``None`` sets no limit.

        Returns:
            Repo: git object of the worktree

        Raises:
            RepositoryError: When no worktree matches the provided identifier.

        """
        if worktree := self.get_worktree(identifier=identifier, timeout_seconds=timeout_seconds):
            return Repo(worktree.directory)

        raise RepositoryError(identifier=self.name, message=f"Unable to find the worktree {identifier}.")

    def relocate_directory_root(self) -> None:
        """Move an old repository directory based on its name to a directory based on its ID.

        This method will also take care of removing the legacy directory if:
        1. The regular directory exists
        2. The regular directory does not exist but will be created after renaming the legacy one
        """
        legacy = self.legacy_directory_root
        current = self.directory_root

        if not legacy.exists():
            return

        if not legacy.is_dir():
            log.error("A file named after the repository should not exist", repository=self.name)
            return

        if current.is_dir():
            log.warning(
                f"Found legacy directory at {self.legacy_directory_root} but {self.directory_root} exists, deleting legacy directory",
                repository=self.name,
            )
            shutil.rmtree(self.legacy_directory_root)
        else:
            log.warning(
                f"Found legacy directory at {self.legacy_directory_root}, moving it to {self.directory_root}",
                repository=self.name,
            )
            legacy.rename(self.directory_root)

    def validate_local_directories(self) -> bool:
        """Check if the local directories structure to ensure that the repository has been properly initialized.

        Returns True if everything is correct
        Raises a RepositoryError exception if something is not correct

        Raises:
            RepositoryInvalidFileSystemError: When one of the expected repository directories does not exist.
            RepositoryBrokenLocalCopyError: When the on-disk data is not a valid Git repository, the initial
                commit is missing or the main commit worktree directory is missing.

        """
        directories_to_validate = [
            self.directory_root,
            self.directory_branches,
            self.directory_commits,
            self.directory_temp,
            self.directory_default,
        ]

        for directory in directories_to_validate:
            if not directory.is_dir():
                raise RepositoryInvalidFileSystemError(
                    identifier=self.name,
                    directory=directory,
                )

        # Validate that a worktree for the commit in main is present
        try:
            repo = self.get_git_repo_main()
            if "origin" in repo.remotes:
                self.has_origin = True

        except InvalidGitRepositoryError as exc:
            raise RepositoryBrokenLocalCopyError(
                identifier=self.name, message=f"The data on disk is not a valid Git repository for {self.name}."
            ) from exc

        # Validate that at least one worktree for the active commit in main has been created
        try:
            commit = str(repo.head.commit)
        except ValueError as exc:
            raise RepositoryBrokenLocalCopyError(
                identifier=self.name, message="The initial commit is missing for {self.name}"
            ) from exc

        if not (self.directory_commits / commit).is_dir():
            raise RepositoryBrokenLocalCopyError(
                identifier=self.name, message=f"The directory for the main commit is missing for {self.name}"
            )

        return True

    async def create_locally(
        self,
        checkout_ref: str,
        infrahub_branch_name: str | None,
        update_commit_value: bool = True,
        allow_missing_checkout_ref: bool = False,
    ) -> bool:
        """Ensure the required directory already exist in the filesystem or create them if needed.

        Args:
            allow_missing_checkout_ref: Leave the clone on the remote's default branch when the clone does not
                carry `checkout_ref`, rather than failing and leaving a copy no later read can open.

        Returns:
            True if the directory has been created,
            False if the directory was already present.

        Raises:
            RepositoryError: When the repository has no remote location configured, or when the
                cloned commit has to be recorded but no Infrahub branch was named to record it on.

        """
        initialize_repositories_directory()

        if not self.location:
            raise RepositoryError(
                identifier=self.name,
                message=f"Unable to initialize the repository {self.name} without a remote location.",
            )

        # Check if the root, commits and branches directories are already present, create them if needed
        if self.directory_root.is_dir():
            shutil.rmtree(self.directory_root)
            log.warning(f"Found an existing directory at {self.directory_root}, deleted it", repository=self.name)
        elif self.directory_root.is_file():
            self.directory_root.unlink()
            log.warning(f"Found an existing file at {self.directory_root}, deleted it", repository=self.name)

        # Initialize directory structure
        self.directory_root.mkdir(parents=True)
        self.directory_branches.mkdir(parents=True)
        self.directory_commits.mkdir(parents=True)
        self.directory_temp.mkdir(parents=True)

        try:
            repo = Repo.clone_from(self.location, self.directory_default)
            if allow_missing_checkout_ref and not _clone_carries_ref(repo=repo, ref=checkout_ref):
                log.warning(
                    f"The remote does not carry {checkout_ref}, leaving the clone on the remote's default branch",
                    repository=self.name,
                )
            else:
                repo.git.checkout(checkout_ref)
        except GitCommandError as exc:
            await self._raise_enriched_error(error=exc, branch_name=checkout_ref)

        self.has_origin = True

        # Create a worktree for the commit in the default branch
        # TODO Need to handle the potential exceptions coming from repo.git.worktree
        commit = str(repo.head.commit)
        self.create_commit_worktree(commit=commit)
        if update_commit_value:
            if infrahub_branch_name is None:
                raise RepositoryError(
                    identifier=self.name,
                    message=f"Unable to record the commit of repository {self.name} without an Infrahub branch.",
                )
            await self.update_commit_value(branch_name=infrahub_branch_name, commit=commit)

        return True

    def has_worktree(self, identifier: str, timeout_seconds: float | None = None) -> bool:
        """Return True if a worktree with a given identifier already exist."""
        worktrees = self.get_worktrees(timeout_seconds=timeout_seconds)

        for worktree in worktrees:
            if worktree.identifier == identifier:
                return True

        return False

    def get_worktree(self, identifier: str, timeout_seconds: float | None = None) -> Worktree:
        """Access a specific worktree by its identifier.

        Args:
            timeout_seconds: Passed to GitPython as ``kill_after_timeout``; ``None`` sets no limit.

        Raises:
            RepositoryError: When no worktree matches the provided identifier.

        """
        worktrees = self.get_worktrees(timeout_seconds=timeout_seconds)
        for worktree in worktrees:
            if worktree.identifier == identifier:
                return worktree

        raise RepositoryError(identifier=identifier, message=f"Unable to get worktree : {identifier}")

    def get_commit_worktree(self, commit: str) -> Worktree:
        """Access a specific commit worktree, and create it when it does not exist.

        Raises:
            RepositoryError: When another task adds the worktree of this commit at the same time.

        """
        worktrees = self.get_worktrees()

        for worktree in worktrees:
            if worktree.identifier == commit:
                return worktree

        # if not worktree exist for this commit already
        # We'll try to create one
        created = self.create_commit_worktree(commit=commit)
        if isinstance(created, Worktree):
            return created

        # Another process may still be checking out the files of the worktree it added after the listing above.
        raise RepositoryError(
            identifier=self.name,
            message=(
                f"Another task created the worktree of commit {commit} for repository {self.name} "
                "at the same time. Run the task again."
            ),
        )

    def get_worktrees(self, timeout_seconds: float | None = None) -> list[Worktree]:
        """Return the list of worktrees configured for this repository."""
        repo = self.get_git_repo_main()
        responses = repo.git.worktree("list", "--porcelain", kill_after_timeout=timeout_seconds).split("\n\n")

        return [Worktree.init(response) for response in responses]

    def get_location(self) -> str:
        if self.location:
            return self.location
        raise ValueError(f"location hasn't been provided for this repository ({self.name})")

    async def get_branches_from_graph(self) -> dict[str, BranchInGraph]:
        """Return a dict with all the branches present in the graph.

        Query the list of branches first then query the repository for each branch.
        """
        response = {}

        branches = await self.sdk.branch.all()

        # TODO Need to optimize this query, right now we are querying everything unnecessarily
        repositories = await self.sdk.get_list_repositories(branches=branches, kind=InfrahubKind.REPOSITORY)
        repository = repositories[self.name]

        for branch_name, branch in branches.items():
            response[branch_name] = BranchInGraph(
                id=branch.id,
                name=branch.name,
                sync_with_git=branch.sync_with_git,
                commit=repository.branches[branch_name] or None,
            )

        return response

    def get_branches_from_remote(self) -> dict[str, BranchInRemote]:
        """Return a dict with all the branches present on the remote."""
        git_repo = self.get_git_repo_main()

        branches = {}

        for remote_branch in git_repo.remotes.origin.refs:
            if not isinstance(remote_branch, RemoteReference):
                continue

            short_name = remote_branch.name.replace("origin/", "")

            if short_name == "HEAD":
                continue

            branches[short_name] = BranchInRemote(name=short_name, commit=str(remote_branch.commit))

        return branches

    def get_branches_from_local(self, include_worktree: bool = True) -> dict[str, BranchInLocal]:
        """Return a dict with all the branches present locally."""
        git_repo = self.get_git_repo_main()

        if include_worktree:
            worktrees = self.get_worktrees()

        branches = {}

        for local_branch in git_repo.refs:
            if local_branch.is_remote():
                continue

            has_worktree = False

            if include_worktree:
                for worktree in worktrees:
                    if worktree.branch and worktree.branch == local_branch.name:
                        has_worktree = True
                        break

            branches[local_branch.name] = BranchInLocal(
                name=local_branch.name, commit=str(local_branch.commit), has_worktree=has_worktree
            )

        return branches

    def origin_has_branch(self, branch_name: str) -> bool:
        """Return True if branch_name exists as a remote branch on origin."""
        return branch_name in self.get_branches_from_remote()

    async def delete_remote_branch(self, branch_name: str, timeout_seconds: float | None = None) -> None:
        """Delete branch_name from origin; a failure is typed as for a push and never writes the operational status.

        Args:
            timeout_seconds: Passed to GitPython as ``kill_after_timeout``, and ends an HTTP(S) transfer that
                sends no data for that long; ``None`` sets no limit.

        Raises:
            RepositoryConnectionError: When the remote is unreachable, or the deletion did not complete within
                ``timeout_seconds``.
            RepositoryCredentialsError: When authentication fails.
            RepositoryPermissionError: When the credentials authenticate but lack write access.
            RepositoryError: For any other failure of the deletion.

        """
        if not self.has_origin:
            return
        repo = self.get_git_repo_main()
        try:
            with stalled_transfer_limit(repo=repo, timeout_seconds=timeout_seconds):
                repo.git.push("origin", "--delete", branch_name, kill_after_timeout=timeout_seconds)
        except GitCommandError as exc:
            self._raise_enriched_error_static(
                error=exc, name=self.name, location=self.location, branch_name=branch_name, is_write_operation=True
            )

    async def delete_local_branch(self, branch_name: str) -> None:
        """Remove any worktrees and the local tracking ref for branch_name."""
        repo = self.get_git_repo_main()
        for worktree in self.get_worktrees():
            if worktree.branch == branch_name:
                repo.git.worktree("remove", "--force", str(worktree.directory))
        local_branches = self.get_branches_from_local(include_worktree=False)
        if branch_name in local_branches:
            repo.delete_head(branch_name, force=True)

    @abstractmethod
    def get_commit_value(self, branch_name: str, remote: bool = False) -> str:
        raise NotImplementedError()

    def get_commit_for_infrahub_branch(self, branch_name: str, remote: bool = False) -> str:
        """Return the commit tracked for an Infrahub branch name.

        `get_commit_value` takes a branch as the remote names it. A caller holding an Infrahub branch
        has to map it first, because the remote has no branch named after Infrahub's default branch
        when this repository's default branch differs.
        """
        return self.get_commit_value(branch_name=self._get_mapped_remote_branch(branch_name=branch_name), remote=remote)

    def has_conflicting_changes(self, target_branch: str, source_branch: str) -> bool:
        """Check if merging source_branch into target_branch would produce conflicts.

        Uses the modern ``git merge-tree --write-tree`` form (git 2.38+) which
        returns exit code 0 for a clean merge and exit code 1 for conflicts,
        avoiding false positives from naive string matching of conflict markers
        in file content.

        Raises:
            GitCommandError: When ``git merge-tree`` fails for a reason other than detecting conflicts.

        """
        repo = self.get_git_repo_main()

        if repo.remotes:
            repo.remotes.origin.fetch(source_branch)
            source_ref = f"origin/{source_branch}"
        else:
            source_ref = source_branch

        target_ref = target_branch

        try:
            repo.git.merge_tree("--write-tree", target_ref, source_ref)
            log.debug(
                f"Merging {source_branch} into {target_branch} has no conflicts",
                repository=self.name,
                source=source_branch,
                target=target_branch,
            )
            return False
        except GitCommandError as exc:
            if exc.status == 1:
                log.debug(
                    f"Merging {source_branch} into {target_branch} would produce conflicts",
                    repository=self.name,
                    source=source_branch,
                    target=target_branch,
                )
                return True
            log.error(
                f"Unexpected error running git merge-tree for {source_branch} into {target_branch}",
                repository=self.name,
                source=source_branch,
                target=target_branch,
                error=str(exc),
            )
            raise

    async def update_commit_value(self, branch_name: str, commit: str) -> bool:
        """Compare the value of the commit in the graph with the current commit on the filesystem.

        update it if they don't match.

        Returns:
            True if the commit has been updated
            False if they already had the same value

        """
        infrahub_branch = self._get_mapped_target_branch(branch_name=branch_name)
        log.debug(
            f"Updating commit value to {commit} for branch {branch_name}", repository=self.name, branch=infrahub_branch
        )
        await self.sdk.repository_update_commit(
            branch_name=infrahub_branch, repository_id=self.id, commit=commit, is_read_only=self.is_read_only
        )

        return True

    async def create_branch_in_graph(self, branch_name: str) -> BranchData:
        """Create a new branch in the graph.

        The branch originates from a git repository, so it must sync with git: merging it, running
        its repository checks and generating its artifacts are all gated on that flag. It is passed
        explicitly rather than left to the client default, which does not sync with git.

        NOTE We need to validate that we are not gonna end up with a race condition
        since a call to the GraphQL API will trigger a new RPC call to add a branch in this repo.
        """
        # TODO need to handle the exception properly
        branch = await self.sdk.branch.create(branch_name=branch_name, sync_with_git=True)

        log.debug(f"Branch {branch_name} created in the Graph", repository=self.name, branch=branch_name)
        return branch

    async def create_branch_in_git(self, branch_name: str, branch_id: str | None = None) -> bool:
        """Create new branch in the repository, assuming the branch has been created in the graph already."""
        return await self._create_local_branch(branch_name=branch_name, branch_id=branch_id)

    async def _create_local_branch(self, branch_name: str, branch_id: str | None = None) -> bool:
        """Create a branch and its worktree in this clone only, whatever the repository does on creation."""
        repo = self.get_git_repo_main()

        # Check if the branch already exists locally, if it does do nothing
        local_branches = self.get_branches_from_local(include_worktree=False)
        if branch_name in local_branches:
            return False

        remote_branch = None
        if self.has_origin:
            remote_branch = next(
                (br for br in repo.remotes.origin.refs if br.name == f"origin/{branch_name}"),
                None,
            )

        # When a matching remote branch exists, point the local branch directly at the
        # remote tip. Branching from HEAD and then pulling would fail whenever the remote
        # branch's history diverges from the default branch.
        if remote_branch is not None:
            repo.git.branch(branch_name, remote_branch.name)
        else:
            repo.git.branch(branch_name)

        self.create_branch_worktree(branch_name=branch_name, branch_id=branch_id or branch_name)

        if remote_branch is None:
            log.debug(
                f"Branch {branch_name} created in Git without tracking a remote branch.",
                repository=self.name,
                branch=branch_name,
            )
            return True

        br_repo = self.get_git_repo_worktree(identifier=branch_name)
        br_repo.head.reference.set_tracking_branch(remote_branch)
        self.create_commit_worktree(str(br_repo.head.reference.commit))
        log.debug(
            f"Branch {branch_name} created in Git, tracking remote branch {remote_branch.name}.",
            repository=self.name,
            branch=branch_name,
        )
        return True

    def create_commit_worktree(self, commit: str, timeout_seconds: float | None = None) -> bool | Worktree:
        """Create a new worktree for a given commit.

        Args:
            timeout_seconds: Passed to GitPython as ``kill_after_timeout``; ``None`` sets no limit.

        Raises:
            CommitNotFoundError: When the commit does not exist in the local clone.
            RepositoryError: When Git cannot list the worktrees or create this one, past its time limit
                included.

        """
        directory = self.directory_commits / commit
        worktree = Worktree(identifier=commit, directory=str(directory), commit=commit)

        repo = self.get_git_repo_main()
        try:
            if self.has_worktree(identifier=commit, timeout_seconds=timeout_seconds):
                return False
        except GitCommandError as exc:
            self._raise_enriched_error_static(error=exc, name=self.name, location=self.location)
        try:
            repo.git.worktree("add", directory, commit, kill_after_timeout=timeout_seconds)
        except GitCommandError as exc:
            if "invalid reference" in exc.stderr:
                raise CommitNotFoundError(identifier=self.name, commit=commit) from exc
            if GIT_CALL_TIME_LIMIT.search(exc.stderr):
                self._remove_interrupted_worktree(repo=repo, directory=directory, timeout_seconds=timeout_seconds)
            self._raise_enriched_error_static(error=exc, name=self.name, location=self.location)
        log.debug(f"Commit worktree created {commit}", repository=self.name)
        return worktree

    def _remove_interrupted_worktree(self, repo: Repo, directory: Path, timeout_seconds: float | None) -> None:
        # Git keeps an interrupted add locked as "initializing", and only a doubled force removes a locked worktree.
        try:
            repo.git.worktree("remove", "-f", "-f", str(directory), kill_after_timeout=timeout_seconds)
        except GitCommandError:
            log.exception(
                "Unable to remove the worktree that an interrupted add left",
                repository=self.name,
                directory=str(directory),
            )

    def create_branch_worktree(self, branch_name: str, branch_id: str) -> bool:
        """Create a new worktree for a given branch.

        Raises:
            RepositoryError: When the underlying ``git worktree add`` command fails.

        """
        # Check if the worktree already exist
        if self.has_worktree(identifier=branch_name):
            return False

        try:
            repo = self.get_git_repo_main()
            repo.git.worktree("add", self.directory_branches / branch_id, branch_name)
        except GitCommandError as exc:
            raise RepositoryError(identifier=self.name, message=exc.stderr) from exc

        log.debug(f"Branch worktree created {branch_name}", repository=self.name)
        return True

    async def calculate_diff_between_commits(
        self, first_commit: str, second_commit: str
    ) -> tuple[list[str], list[str], list[str]]:
        """Return the (changed, added, removed) files going from first_commit to second_commit.

        Direction follows `git diff first_commit second_commit`: first_commit is the old/base side
        and second_commit is the new/target side. A file present only in second_commit is "added";
        a file present only in first_commit is "removed".

        TODO need to refactor this function to return more information.

        Like :
          - What has changed inside the files
          - Are there some conflicts between the files.
        """
        git_repo = self.get_git_repo_main()

        commit_to_compare = git_repo.commit(second_commit)
        commit_in_branch = git_repo.commit(first_commit)

        changed_files: list[str] = []
        removed_files: list[str] = []
        added_files: list[str] = []

        for x in commit_in_branch.diff(commit_to_compare, create_patch=True):
            if x.a_blob and not x.b_blob and x.a_blob.path not in removed_files:
                removed_files.append(os.fspath(x.a_blob.path))
            elif x.a_blob and x.b_blob and x.a_blob.path not in changed_files:
                changed_files.append(os.fspath(x.a_blob.path))
            elif not x.a_blob and x.b_blob and x.b_blob.path not in added_files:
                added_files.append(os.fspath(x.b_blob.path))

        return changed_files, added_files, removed_files

    async def list_all_files(self, commit: str) -> list[str]:
        git_repo = self.get_git_repo_main()
        return [str(entry.path) for entry in git_repo.commit(commit).tree.traverse() if isinstance(entry, Blob)]

    async def fetch(self, timeout_seconds: float | None = None) -> bool:
        """Fetch the latest update from the remote repository and bring a copy locally.

        Args:
            timeout_seconds: Passed to GitPython as ``kill_after_timeout``, and ends an HTTP(S) transfer that
                sends no data for that long; ``None`` sets no limit.

        """
        if not self.has_origin:
            return False

        log.debug("Fetching the latest updates from remote origin.", repository=self.name)

        self.relocate_directory_root()

        try:
            self.fetch_from_origin(git_repo=self.get_git_repo_main(), timeout_seconds=timeout_seconds)
        except GitCommandError as exc:
            await self._raise_enriched_error(error=exc)

        await self._update_operational_status(status=RepositoryOperationalStatus.ONLINE)

        return True

    def fetch_from_origin(self, git_repo: Repo, timeout_seconds: float | None = None) -> None:
        """Fetch every branch and tag from origin into the main clone.

        Args:
            timeout_seconds: Passed to GitPython as ``kill_after_timeout``, and ends an HTTP(S) transfer that
                sends no data for that long; ``None`` sets no limit. A read-only fetch is always bounded, by this
                limit when given and by its own default otherwise.

        Raises:
            GitCommandError: When git cannot complete the fetch, or a read-only fetch runs out of time.

        """
        if not self.is_read_only:
            with stalled_transfer_limit(repo=git_repo, timeout_seconds=timeout_seconds):
                git_repo.remotes.origin.fetch(
                    prune=True, tags=True, prune_tags=True, kill_after_timeout=timeout_seconds
                )
            return

        # A stalled remote must not hold the repository lock, which has no expiry, and GitPython <=3.2.0
        # never stops `Remote.fetch(kill_after_timeout=...)` on a remote that sends nothing.
        # git refuses to move an existing tag unless forced; the tag's old commit stays readable through its own worktree.
        run_git_with_deadline(
            ["fetch", "--prune", "--tags", "--prune-tags", "--force", "origin"],
            working_directory=git_repo.working_dir,
            environment=REMOTE_TRANSPORT_ENVIRONMENT,
            timeout_seconds=READ_ONLY_FETCH_TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds,
            stop_grace_seconds=READ_ONLY_FETCH_STOP_GRACE_SECONDS,
        )

    async def get_filtered_remote_branches(self) -> dict[str, BranchInRemote]:
        """Return the remote branches a sync imports.

        A remote branch whose Infrahub branch exists is imported when that branch receives imports. A
        remote branch with no Infrahub branch is selected by the import filters, and every one is imported
        when no filter is configured; Infrahub's default branch is never filtered. The registry this reads
        can lag behind the database.
        """
        filters_configured = bool(config.SETTINGS.git.import_sync_branch_names)
        filtered_branches = {}
        unsynced_branch_names = []
        unmatched_branch_names = []

        for short_name, branch_data in self.get_branches_from_remote().items():
            infrahub_branch_name = self._get_mapped_target_branch(branch_name=short_name)
            branch = None
            with contextlib.suppress(BranchNotFoundError):
                branch = registry.get_branch_from_registry(branch=infrahub_branch_name)

            if branch is not None:
                if not infrahub_branch_receives_imports(
                    infrahub_branch_name=infrahub_branch_name,
                    branch_is_synced_with_git=branch.sync_with_git,
                    infrahub_default_branch=registry.default_branch,
                ):
                    unsynced_branch_names.append(short_name)
                    continue
            elif (
                infrahub_branch_name != registry.default_branch
                and filters_configured
                and not branch_name_in_import_sync_branches(branch_short_name=short_name)
            ):
                unmatched_branch_names.append(short_name)
                continue

            filtered_branches[short_name] = branch_data

        if unsynced_branch_names:
            log.debug(f"Skipped the branches {unsynced_branch_names}, which do not sync with Git")
        if unmatched_branch_names:
            log.debug(
                f"Skipped the branches {unmatched_branch_names}, which match no entry "
                f"in import_sync_branch_names {config.SETTINGS.git.import_sync_branch_names}"
            )
        return filtered_branches

    async def compare_local_remote(self) -> tuple[list[str], list[str]]:
        """Returns:

        List[str] New Branches in Remote
        List[str] Branches with different commit in Remote.

        """
        if not self.has_origin:
            return [], []

        # TODO move this section into a dedicated function to compare and bring in sync the remote repo with the local one.
        # It can be useful just after a clone etc ...
        local_branches = self.get_branches_from_local()
        remote_branches = await self.get_filtered_remote_branches()

        new_branches = set(remote_branches.keys()) - set(local_branches.keys())
        existing_branches = set(local_branches.keys()) - new_branches

        updated_branches = []

        for branch_name in existing_branches:
            if (
                branch_name in remote_branches
                and branch_name in local_branches
                and remote_branches[branch_name].commit != local_branches[branch_name].commit
            ):
                updated_branches.append(branch_name)

        return sorted(new_branches), sorted(updated_branches)

    def _report_import(self, branch_name: str, new_branch: bool) -> None:
        log.info(
            "New branch detected" if new_branch else "New commit detected", repository=self.name, branch=branch_name
        )

    def _report_skipped_imports(self, branch_names: list[str], reason: str) -> None:
        if branch_names:
            log.debug("Not importing branches", repository=self.name, branches=sorted(branch_names), reason=reason)

    def _get_branch_worktree(self, branch_name: str) -> Repo | None:
        """Return the existing worktree for a branch, or None when it has none yet."""
        identifier = self._resolve_worktree_identifier(branch_name)
        try:
            return self.get_git_repo_worktree(identifier=identifier)
        except RepositoryError:
            return None

    async def _create_branch_worktree(self, branch_name: str, branch_id: str) -> Repo:
        """Create the branch in this clone and return its freshly created worktree.

        It never pushes: a worker that only converges must not re-create a branch the remote deleted.
        """
        await self._create_local_branch(branch_name=branch_name, branch_id=branch_id)
        return self.get_git_repo_worktree(identifier=branch_name)

    def _get_ancestry_gateway(self) -> GitAncestryGateway:
        return GitAncestryGateway(repository_name=self.name, repo=self.get_git_repo_main())

    def _leads_to_remote_head(self, local_head: str, remote_head: str) -> bool:
        return local_head == remote_head or self._get_ancestry_gateway().is_ancestor(
            ancestor_commit=local_head, descendant_commit=remote_head
        )

    async def pull(
        self,
        branch_name: str,
        branch_id: str | None = None,
        create_if_missing: bool = False,
        update_commit_value: bool = True,
    ) -> bool | str:
        """Bring the worktree of a branch onto the remote head of that branch.

        A worktree that leads to the remote head is fast-forwarded. Any other worktree is hard-reset onto
        the remote head and loses the commits only it holds. The reset honours ``update_commit_value`` the
        same way the fast-forward does, writes no rewrite record and emits no event.

        Raises:
            ValueError: When no worktree exists for the branch and ``branch_id`` is not provided to create one.
            RepositoryError: When git cannot fetch the branch, compare the two heads or move the worktree.

        """
        if not self.has_origin:
            return False

        repo = self._get_branch_worktree(branch_name)
        if repo is not None:
            remote_branch = self._get_mapped_remote_branch(branch_name=branch_name)
            try:
                commit_before = str(repo.head.commit)
                # The leading plus lets the remote-tracking ref follow a remote that was rewritten.
                repo.remotes.origin.fetch(f"+refs/heads/{remote_branch}:refs/remotes/origin/{remote_branch}")
                remote_head = str(repo.commit(f"refs/remotes/origin/{remote_branch}"))
            except GitCommandError as exc:
                await self._raise_enriched_error(error=exc, branch_name=branch_name)

            if not self._leads_to_remote_head(local_head=commit_before, remote_head=remote_head):
                await self.reset_to_commit(
                    branch_name=branch_name, commit=remote_head, update_commit_value=update_commit_value
                )
                log.info(
                    f"Reset branch {branch_name} onto the remote head {remote_head}, "
                    f"its worktree at {commit_before} does not lead to it",
                    repository=self.name,
                    branch=branch_name,
                )
                return remote_head

            try:
                # The head was fetched above, so a second fetch could only land on a later one.
                repo.git.merge("--ff-only", remote_head)
            except GitCommandError as exc:
                await self._raise_enriched_error(error=exc, branch_name=branch_name)

            commit_after = str(repo.head.commit)
            if commit_after == commit_before:
                return True

            self.create_commit_worktree(commit=commit_after)
        elif create_if_missing and branch_id:
            # A new branch already starts at its remote tip, and a local-only one has nothing to pull.
            repo = await self._create_branch_worktree(branch_name, branch_id)
            commit_after = str(repo.head.commit)
        else:
            raise ValueError(f"Unable to identify the worktree for the branch : {branch_name}")

        if update_commit_value:
            infrahub_branch = self._get_mapped_target_branch(branch_name=branch_name)
            await self.update_commit_value(branch_name=infrahub_branch, commit=commit_after)
        return commit_after

    async def reset_to_commit(
        self,
        branch_name: str,
        commit: str,
        branch_id: str | None = None,
        create_if_missing: bool = False,
        update_commit_value: bool = True,
    ) -> None:
        """Hard-reset a branch worktree to a specific commit already present locally.

        The caller must have fetched the commit beforehand; this method does not
        contact the remote.

        Raises:
            ValueError: When no worktree exists for the branch and ``branch_id`` is not provided to create one.

        """
        repo = self._get_branch_worktree(branch_name)
        if repo is None:
            if not create_if_missing or not branch_id:
                raise ValueError(f"Unable to identify the worktree for the branch : {branch_name}")
            repo = await self._create_branch_worktree(branch_name, branch_id)

        # Hard reset, not merge: the worktree is a disposable mirror of the remote, so we
        # force it onto the requested commit and intentionally drop any local divergence.
        # Convergence on this exact SHA is the goal; a fast-forward could land elsewhere.
        try:
            repo.git.reset("--hard", commit)
        except GitCommandError as exc:
            await self._raise_enriched_error(error=exc, branch_name=branch_name)

        self.create_commit_worktree(commit=commit)

        if update_commit_value:
            infrahub_branch = self._get_mapped_target_branch(branch_name=branch_name)
            await self.update_commit_value(branch_name=infrahub_branch, commit=commit)

    async def get_conflicts(self, source_branch: str, dest_branch: str) -> list[str]:
        repo = self.get_git_repo_worktree(identifier=dest_branch)
        if not repo:
            raise ValueError(f"Unable to identify the worktree for the branch : {dest_branch}")

        commit = self.get_commit_value(branch_name=source_branch, remote=False)
        git_status = ""
        try:
            repo.git.merge(["--no-commit", "--no-ff", commit])
            repo.git.merge("--abort")
        except GitCommandError:
            git_status = repo.git.status("-s")
            if git_status:
                repo.git.merge("--abort")

        changed_files = git_status.splitlines()
        return [filename[3:] for filename in changed_files if filename.startswith("UU ")]

    async def find_files(
        self,
        extension: str | list[str],
        branch_name: str | None = None,
        commit: str | None = None,
        directory: Path | None = None,
    ) -> list[Path]:
        """Return the path of all files matching a specific extension in a given Branch or Commit.

        Raises:
            ValueError: When neither ``branch_name`` nor ``commit`` is provided.

        """
        if not branch_name and not commit:
            raise ValueError("Either branch_name or commit must be provided.")
        branch_wt = self.get_worktree(identifier=commit or branch_name)

        search_dir = Path(branch_wt.directory)
        if directory:
            search_dir /= directory

        files: list[Path] = []
        if isinstance(extension, str):
            files.extend(list(search_dir.glob(f"**/*.{extension}")))
            files.extend(list(search_dir.glob(f"**/.*.{extension}")))
        elif isinstance(extension, list):
            for ext in extension:
                files.extend(list(search_dir.glob(f"**/*.{ext}")))
                files.extend(list(search_dir.glob(f"**/.*.{ext}")))
        return files

    async def get_file(self, commit: str, location: str) -> str:
        commit_worktree = self.get_commit_worktree(commit=commit)
        path = self.validate_location(commit=commit, worktree_directory=commit_worktree.directory, file_path=location)

        return path.read_text(encoding="UTF-8")

    def validate_location(self, commit: str, worktree_directory: Path, file_path: str) -> Path:
        """Validate that a file is found inside a repository and return a corresponding `pathlib.Path` object for it.

        Raises:
            FileOutOfRepositoryError: When the resolved path falls outside of the worktree directory.
            RepositoryFileNotFoundError: When the resolved path does not exist on disk.

        """
        path = (worktree_directory / file_path).resolve()

        if not path.is_relative_to(worktree_directory):
            raise FileOutOfRepositoryError(repository_name=self.name, commit=commit, location=file_path)

        if not path.exists():
            raise RepositoryFileNotFoundError(repository_name=self.name, commit=commit, location=file_path)

        return path

    async def _raise_enriched_error(self, error: GitCommandError, branch_name: str | None = None) -> NoReturn:
        try:
            self._raise_enriched_error_static(
                error=error, name=self.name, location=self.location, branch_name=branch_name
            )
        except RepositoryError as exc:
            await self._update_operational_status(status=operational_status_for_error(error=exc))
            raise

    @staticmethod
    def _raise_enriched_error_static(
        error: GitCommandError,
        name: str,
        location: str,
        branch_name: str | None = None,
        is_write_operation: bool = False,
    ) -> NoReturn:
        """Translate a raw ``git`` CLI failure into a typed repository error.

        Classification matches on ``error.stderr`` text rather than a status code because
        these operations run through the ``git`` command line: ``git`` exits 128 for
        virtually every fatal error, so ``GitCommandError.status`` carries no useful
        signal, and when the failure originates in the HTTP transport the HTTP status is
        only present as text in stderr. The matched substrings are messages emitted by
        ``git`` itself and by its libcurl-backed HTTP remote helper:
          - connection: "Failed to connect to", "Could not resolve host",
            "Couldn't connect to server", "Operation timed out" (libcurl); and for a
            gateway/proxy in front of the server returning a 5xx,
            "The requested URL returned error: 5xx" (git http.c) plus
            "RPC failed; HTTP 5xx" (git remote-curl.c); and "does not appear to be a git".
          - time limit: "process killed because it timed out", the line GitPython adds to the error
            lines of a fetch or a push when Git ran past its ``kill_after_timeout``; "Operation too slow"
            (libcurl), when an HTTP(S) transfer sent no data for ``GIT_HTTP_LOW_SPEED_TIME``; and for a direct
            Git call stopped at its limit, "Timeout: the command ... did not complete"
            (``GIT_CALL_TIME_LIMIT``), whose message keeps the Git command and the limit but not the
            arguments, which can name worker paths. A write operation is a push to the remote, so past
            its limit it gets the connection error of a push.
          - not found: "Repository not found", which a host sends in a ``remote:`` line, and Git's own
            line for an HTTP 404, "repository '<url>' not found" (``GIT_HTTP_REPOSITORY_NOT_FOUND``).
            For a fetch or a push, GitPython keeps only the lines that start with ``error:`` or
            ``fatal:``, so there only Git's own line can match.
          - TLS: the fragments in ``GIT_TLS_VERIFICATION_ERRORS``, one per family of wordings
            libcurl emits for a certificate it will not accept ("SSL certificate" for OpenSSL and for
            GnuTLS from curl 8.15, "certificate verification failed" for GnuTLS up to curl 8.9,
            "server verification failed" for GnuTLS from curl 8.10 to 8.14 and for wolfSSL, and
            "certificate subject name" for a certificate issued for another host).
          - credentials: "Authentication failed for", "could not read Username".
          - permission (only when ``is_write_operation``): "Write access to repository not granted",
            "Permission to ... denied", "The requested URL returned error: 403", "not allowed to
            push"/"not allowed to upload code" (GitLab), "permission denied for writing" (Gitea) -
            authenticated but not authorized to push. Read operations can return 403 for reasons unrelated to write access
            (rate limiting, SSO/IP enforcement), so they must not be classified as a push denial.
        These are stable user-facing git/curl strings, but keyed on text - revisit them if
        git or libcurl change their wording.

        Raises:
            RepositoryNotFoundError: When the remote reports the repository as not found.
            RepositoryTLSError: When the certificate of the remote is not accepted.
            RepositoryConnectionError: When the remote is unreachable, a gateway/proxy in
                front of it returns a 5xx, or a fetch, a push or another write operation ran past its
                time limit.
            RepositoryCredentialsError: When authentication fails or credentials cannot be resolved.
            RepositoryPermissionError: When the credentials authenticate but lack write access.
            RepositoryInvalidBranchError: When the requested branch or pathspec does not exist.
            RepositoryError: For any other git failure, including the generic fallthrough.

        """
        if "Repository not found" in error.stderr or GIT_HTTP_REPOSITORY_NOT_FOUND.search(error.stderr):
            raise RepositoryNotFoundError(
                identifier=name,
                message=_remote_command_failure(error=error, name=name, hint="the address and the credential"),
            ) from error

        if any(
            err in error.stderr
            for err in (
                "does not appear to be a git",
                "Failed to connect to",
                "Could not resolve host",
                "Couldn't connect to server",
                "Operation timed out",
                "The requested URL returned error: 5",
                "RPC failed; HTTP 5",
            )
        ):
            raise RepositoryConnectionError(
                identifier=name,
                message=_remote_command_failure(error=error, name=name, hint="that the remote is reachable"),
            ) from error

        time_limit = GIT_CALL_TIME_LIMIT.search(error.stderr)
        if (
            "process killed because it timed out" in error.stderr
            or "Operation too slow" in error.stderr
            or (time_limit and is_write_operation)
        ):
            raise RepositoryConnectionError(
                identifier=name,
                message=(
                    f"The Git command for repository {name} did not complete within its time limit, "
                    "please check that the remote is reachable."
                ),
            ) from error

        if time_limit:
            raise RepositoryError(
                identifier=name,
                message=(
                    f"The command git {time_limit['command']} for repository {name} did not complete "
                    f"within {time_limit['seconds']} seconds."
                ),
            ) from error

        if "error: pathspec" in error.stderr:
            if branch_name is None:
                raise RepositoryError(
                    identifier=name,
                    message=f"The requested branch isn't a valid branch for the repository {name} at {location}.",
                ) from error
            raise RepositoryInvalidBranchError(identifier=name, branch_name=branch_name, location=location) from error

        if "reset" in (error.command or []) and "Could not parse object" in error.stderr:
            raise RepositoryError(
                identifier=name,
                message=(
                    f"Commit not found in the local clone of repository {name}; "
                    "it may have been force-pushed or pruned upstream."
                ),
            ) from error

        if any(err in error.stderr for err in GIT_TLS_VERIFICATION_ERRORS):
            raise RepositoryTLSError(identifier=name) from error

        if "authentication failed for" in error.stderr.lower():
            raise RepositoryCredentialsError(identifier=name) from error

        if "fatal: could not read Username for" in error.stderr and "terminal prompts disable" in error.stderr:
            raise RepositoryCredentialsError(
                identifier=name, message=f"Unable to correctly lookup credentials for repository {name} ({location})."
            ) from error

        target = f"the branch {branch_name} for repository {name}" if branch_name else f"repository {name}"
        if "because you have unmerged files" in error.stderr:
            raise RepositoryError(
                identifier=name,
                message=f"Unable to pull {target}, there are conflicts that must be resolved.",
            ) from error

        stderr = error.stderr.lower()
        write_denials = (
            "write access to repository not granted",
            "the requested url returned error: 403",
            "not allowed to push",
            "not allowed to upload code",
            "permission denied for writing",
        )
        permission_denied = any(text in stderr for text in write_denials) or (
            "permission to" in stderr and "denied" in stderr
        )
        if is_write_operation and permission_denied:
            raise RepositoryPermissionError(identifier=name) from error

        raise RepositoryError(identifier=name, message=error.stderr) from error

    def get_changed_files(self, first_commit: str, second_commit: str | None = None) -> RepoChangedFiles:
        """Return the changes between two commits in this repo.

        Raises:
            CommitNotFoundError: When one of the provided commits cannot be resolved in the repository.

        """
        changes = RepoChangedFiles()
        repo = self.get_git_repo_main()

        try:
            commit_a = repo.commit(first_commit)
            commit_b = repo.commit(second_commit) if second_commit else repo.head.commit
        except BadName as exc:
            raise CommitNotFoundError(identifier=str(self.id), commit=exc.args[0]) from exc

        for diff in commit_a.diff(commit_b):
            match diff.change_type:
                case "A":
                    changes.added.append(diff.b_path)
                case "C":
                    changes.copied.append((diff.a_path, diff.b_path))
                case "D":
                    changes.deleted.append(diff.a_path)
                case "R":
                    changes.renamed.append((diff.a_path, diff.b_path))
                case "M":
                    changes.modified.append(diff.b_path)
                case "T":
                    changes.type_changed.append((diff.a_path, diff.b_path))

        return changes
