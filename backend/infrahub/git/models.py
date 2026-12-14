from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from infrahub.context import InfrahubContext  # noqa: TC001
from infrahub.core.node import Node  # noqa: TC001
from infrahub.core.protocols import CoreReadOnlyRepository, CoreRepository  # noqa: TC001
from infrahub.git.writeback.models import PendingMerge  # noqa: TC001
from infrahub.message_bus.types import ProposedChangeBranchDiff  # noqa: TC001


class PushRejectionReason(StrEnum):
    """Why a ref update was refused, as the flags and the summary of the push result report it."""

    POLICY = "policy"
    NON_FAST_FORWARD = "non-fast-forward"
    REF_UPDATE_FAILED = "ref-update-failed"
    UNKNOWN = "unknown"


class GitRepoNode(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    location: str


@dataclass(frozen=True)
class MemberFilter:
    member_ids: frozenset[str]
    limit_ids: frozenset[str]

    def selects(self, *, member_id: str, artifact_id: str | None) -> bool:
        """Whether the member should have its artifact (re)generated.

        ``member_ids`` filters on the member node id, so a member with no artifact yet is still
        selected when its id is listed. ``limit_ids`` filters on the existing artifact id, so it can
        only ever narrow to members that already have an artifact -- a member whose ``artifact_id``
        is ``None`` is skipped by a non-empty ``limit_ids``. An empty filter imposes no restriction.
        """
        if self.member_ids and member_id not in self.member_ids:
            return False
        if self.limit_ids and artifact_id not in self.limit_ids:
            return False
        return True


class RequestArtifactDefinitionGenerate(BaseModel):
    """Sent to trigger the generation of artifacts for a given branch."""

    artifact_definition_id: str = Field(..., description="The unique ID of the Artifact Definition")
    artifact_definition_name: str = Field(..., description="The name of the Artifact Definition")
    branch: str = Field(..., description="The branch to target")
    limit: list[str] = Field(
        default_factory=list,
        description="List of targets to limit the scope of the generation, if populated only the included artifacts will be regenerated",
    )
    members: list[str] = Field(
        default_factory=list,
        description="Member node ids to generate artifacts for; when populated, only these members are processed.",
    )
    repository_id: str | None = Field(
        default=None,
        description="The ID of the repository that owns the transformation of the Artifact Definition",
    )

    @property
    def evaluates_every_member(self) -> bool:
        """Whether this request examines the definition's whole target group.

        A conclusion drawn from the absence of a member -- such as an existing artifact now being
        orphaned -- only holds for a pass that looked at all of them. Either filter narrows the
        pass, and a request narrowed by ``members`` leaves ``limit`` empty, so ``limit`` alone does
        not tell the two apart.
        """
        return not self.members and not self.limit

    def get_member_filter(self) -> MemberFilter:
        """Return the filter that selects the members to (re)generate under this request's filters."""
        # Built per call and not cached on the model, so a copy with other filters never reads stale sets.
        return MemberFilter(member_ids=frozenset(self.members), limit_ids=frozenset(self.limit))


class RequestArtifactGenerate(BaseModel):
    """Runs to generate an artifact."""

    artifact_name: str = Field(..., description="Name of the artifact")
    artifact_definition: str = Field(..., description="The ID of the artifact definition")
    artifact_definition_name: str = Field(..., description="The name of the artifact definition")
    commit: str = Field(..., description="The commit to target")
    content_type: str = Field(..., description="Content type of the artifact")
    transform_type: str = Field(..., description="The type of transform associated with this artifact")
    transform_location: str = Field(..., description="The transforms location within the repository")
    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the Repository")
    repository_kind: str = Field(..., description="The kind of the Repository")
    branch_name: str = Field(..., description="The branch where the check is run")
    convert_query_response: bool = Field(
        default=False,
        description="Indicate if the query response should be converted to InfrahubNode objects for Python transforms",
    )
    target_id: str = Field(..., description="The ID of the target object for this artifact")
    target_kind: str = Field(..., description="The kind of the target object for this artifact")
    target_name: str = Field(..., description="Name of the artifact target")
    artifact_id: str | None = Field(default=None, description="The id of the artifact if it previously existed")
    query: str = Field(..., description="The name of the query to use when collecting data")  # Deprecated
    query_id: str = Field(..., description="The id of the query to use when collecting data")
    timeout: int = Field(..., description="Timeout for requests used to generate this artifact")
    variables: dict = Field(..., description="Input variables when generating the artifact")
    context: InfrahubContext = Field(..., description="The context of the task")
    check_stored_file: bool = Field(
        default=False,
        description="Store the file again when the content is unchanged but the stored copy is missing or refused",
    )


class GitRepositoryAdd(BaseModel):
    """Clone and sync an external repository after creation."""

    location: str = Field(..., description="The external URL of the repository")
    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the repository")
    created_by: str | None = Field(default=None, description="The user ID of the user that created the repository")
    infrahub_branch_name: str = Field(..., description="Infrahub branch on which to sync the remote repository")
    infrahub_branch_id: str = Field(..., description="Id of the Infrahub branch on which to sync the remote repository")
    internal_status: str = Field(..., description="Administrative status of the repository")


class GitRepositoryAddReadOnly(BaseModel):
    """Clone and sync an external repository after creation."""

    location: str = Field(..., description="The external URL of the repository")
    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the repository")
    ref: str = Field(..., description="Ref to track on the external repository")
    created_by: str | None = Field(default=None, description="The user ID of the user that created the repository")
    infrahub_branch_name: str = Field(..., description="Infrahub branch on which to sync the remote repository")
    infrahub_branch_id: str = Field(..., description="Id of the Infrahub branch on which to sync the remote repository")
    internal_status: str = Field(..., description="Internal status of the repository")


class GitRepositoryPullReadOnly(BaseModel):
    """Update a read-only repository to the latest commit for its ref."""

    location: str = Field(..., description="The external URL of the repository")
    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the repository")
    ref: str | None = Field(None, description="Ref to track on the external repository")
    commit: str | None = Field(None, description="Specific commit to pull")
    infrahub_branch_name: str = Field(..., description="Infrahub branch on which to sync the remote repository")
    infrahub_branch_id: str = Field(..., description="Infrahub branch on which to sync the remote repository")
    target_changed: bool = Field(
        default=False, description="Whether the ref or the commit of the repository changed on purpose"
    )


class GitRepositoryMerge(BaseModel):
    """Merge one branch into another."""

    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the repository")
    internal_status: str = Field(..., description="Administrative status of the repository")
    source_branch: str = Field(..., description="The source branch")
    destination_branch: str = Field(..., description="The destination branch")
    destination_branch_id: str = Field(..., description="The ID of the destination branch")
    repository_kind: str = Field(..., description="The kind of the repository.")
    source_commit: str | None = Field(
        default=None,
        description=(
            "The commit the graph records for the source branch: for a read-write repository, None when it records "
            "no full commit id, and for a read-only repository, the value as stored"
        ),
    )
    source_ref: str | None = Field(
        default=None, description="The ref the graph records for the source branch of a read-only repository"
    )
    pending_merge: PendingMerge | None = Field(
        default=None, description="The queue entry of the merge, when its content waits for the push to the remote."
    )
    pending_merge_enqueued: bool = Field(
        default=False, description="The branch merge wrote the queue entry, so the merge flow does not write it again."
    )


class GitRepositoryDeliveryRetry(BaseModel):
    """Push every pending merge of a repository to its remote."""

    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the repository")
    manual: bool = Field(default=True, description="A user asked for the retry. False for an automatic retry.")


class GitRepositoryDeliveryAbandon(BaseModel):
    """Abandon every merge that waits for its push to the remote of a repository."""

    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the repository")
    queue_version: int = Field(..., description="The version of the queue that the user saw")


class GitRepositoryImportObjects(BaseModel):
    """Re run import job against an existing commit."""

    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the repository")
    repository_kind: str = Field(..., description="The type of repository")
    commit: str = Field(..., description="Specific commit to pull")
    infrahub_branch_name: str = Field(..., description="Infrahub branch on which to sync the remote repository")


class GitReadOnlyRepositoryImportCommit(BaseModel):
    """Read only repository import last commit."""

    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the repository")
    repository_kind: str = Field(..., description="The type of repository")
    infrahub_branch_name: str = Field(..., description="Infrahub branch on which to sync the remote repository")
    ref: str = Field(..., description="The ref of the repository")
    target_changed: bool = Field(
        default=False, description="Whether the ref or the commit of the repository changed on purpose"
    )


class TrackedRef(BaseModel):
    """A git ref a read-only repository follows on one Infrahub branch.

    It deliberately carries no commit: the commit a convergence pins the pool to is read when the
    repository lock is held, and one carried from here could already have been superseded by an
    import that ran in between.
    """

    model_config = ConfigDict(frozen=True)

    infrahub_branch_name: str = Field(..., description="Infrahub branch pinning this ref")
    infrahub_branch_id: str = Field(..., description="Id of the Infrahub branch pinning this ref")
    ref: str = Field(..., description="Branch or tag followed on the external repository")


class GitReadOnlyRepositoryCheckRefs(BaseModel):
    """Check a read-only repository's remote for movement of the refs it tracks."""

    model_config = ConfigDict(frozen=True)

    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the repository")
    location: str = Field(..., min_length=1, description="The external URL of the repository")
    refs: tuple[TrackedRef, ...] = Field(
        ...,
        min_length=1,
        description="Refs to check, one entry per Infrahub branch tracking one",
    )


class GitRepositoryWarmUp(BaseModel):
    """Create a repository's local copy on every worker, after a read found a worker without one."""

    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the repository")
    repository_kind: str = Field(..., description="The kind of the repository")
    infrahub_branch_name: str = Field(..., description="Infrahub branch the read was made for")


class GitDiffNamesOnly(BaseModel):
    """Request a list of modified files between two commits."""

    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the repository")
    repository_kind: str = Field(..., description="The kind of the repository")
    infrahub_branch_name: str = Field(..., description="Infrahub branch the diff is calculated for")
    first_commit: str = Field(..., description="The first commit")
    second_commit: str | None = Field(None, description="The second commit")


class GitDiffNamesOnlyResponse(BaseModel):
    files_added: list[str] = Field(..., description="Files added")
    files_changed: list[str] = Field(..., description="Files changed")
    files_removed: list[str] = Field(..., description="Files removed")


class UserCheckDefinitionData(BaseModel):
    """Triggers user defined checks to run based on a Check Definition."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    check_definition_id: str = Field(..., description="The unique ID of the check definition")
    commit: str = Field(..., description="The commit to target")
    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the Repository")
    repository_kind: str = Field(..., description="The kind of the repository")
    branch_name: str = Field(..., description="The branch where the check is run")
    file_path: str = Field(..., description="The path and filename of the check")
    class_name: str = Field(..., description="The name of the class containing the check")
    proposed_change: str = Field(..., description="The unique ID of the Proposed Change")
    branch_diff: ProposedChangeBranchDiff = Field(..., description="The calculated diff between the two branches")


class UserCheckData(BaseModel):
    """Runs a check as defined within a CoreCheckDefinition within a repository."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    validator_id: str | None = Field(
        default=None,
        description="The id of the validator associated with this check, when it runs in a proposed change",
    )
    validator_execution_id: str | None = Field(
        default=None, description="The id of current execution of the associated validator"
    )
    check_execution_id: str | None = Field(
        default=None, description="The unique ID for the current execution of this check"
    )
    check_definition_id: str = Field(..., description="The unique ID of the check definition")
    commit: str = Field(..., description="The commit to target")
    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the Repository")
    repository_kind: str = Field(..., description="The kind of the repository")
    branch_name: str = Field(..., description="The branch where the check is run")
    file_path: str = Field(..., description="The path and filename of the check")
    class_name: str = Field(..., description="The name of the class containing the check")
    proposed_change: str | None = Field(default=None, description="The unique ID of the Proposed Change")
    variables: dict = Field(default_factory=dict, description="Input variables when running the check")
    name: str = Field(..., description="The name of the check")
    branch_diff: ProposedChangeBranchDiff | None = Field(
        default=None, description="The calculated diff between the two branches"
    )
    timeout: int = Field(..., description="The timeout for the check")
    check_instance_id: str | None = Field(
        ..., description="The ID of the check instance that stores the outcome, none on a branch that is not rebased"
    )
    run_reason: str = Field(..., description="Why the check runs, recorded in the task log")


class TriggerRepositoryUserChecks(BaseModel):
    """Sent to trigger the user defined checks on a repository."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    proposed_change: str = Field(..., description="The unique ID of the Proposed Change")
    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the Repository")
    repository_kind: str = Field(..., description="The kind of the repository")
    source_branch: str = Field(..., description="The source branch")
    source_branch_sync_with_git: bool = Field(..., description="Indicates if the source branch should sync with git")
    target_branch: str = Field(..., description="The target branch")
    branch_diff: ProposedChangeBranchDiff = Field(..., description="The calculated diff between the two branches")


class TriggerRepositoryInternalChecks(BaseModel):
    """Sent to trigger the checks for a repository to be executed."""

    proposed_change: str = Field(..., description="The unique ID of the Proposed Change")
    repository: str = Field(..., description="The unique ID of the Repository")
    source_branch: str = Field(..., description="The source branch")
    target_branch: str = Field(..., description="The target branch")
    check_merge_conflicts: bool = Field(
        default=True, description="Indicates if the merge conflict check applies to this repository"
    )


class CheckRepositoryImportStatus(BaseModel):
    """Runs a check to validate that the objects of a repository were imported on the source branch."""

    validator_id: str | None = Field(
        default=None,
        description="The id of the validator associated with this check, when it runs in a proposed change",
    )
    validator_execution_id: str | None = Field(
        default=None, description="The id of current execution of the associated validator"
    )
    check_execution_id: str | None = Field(
        default=None, description="The unique ID for the current execution of this check"
    )
    proposed_change: str = Field(..., description="The unique ID of the Proposed Change")
    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the Repository")
    repository_internal_status: str = Field(
        ..., description="The internal status of the Repository on the source branch"
    )
    source_branch: str = Field(..., description="The source branch")


class CheckRepositoryMergeConflicts(BaseModel):
    """Runs a check to validate if there are merge conflicts for a proposed change between two branches."""

    validator_id: str | None = Field(
        default=None,
        description="The id of the validator associated with this check, when it runs in a proposed change",
    )
    validator_execution_id: str | None = Field(
        default=None, description="The id of current execution of the associated validator"
    )
    check_execution_id: str | None = Field(
        default=None, description="The unique ID for the current execution of this check"
    )
    proposed_change: str = Field(..., description="The unique ID of the Proposed Change")
    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the Repository")
    source_branch: str = Field(..., description="The source branch")
    target_branch: str = Field(..., description="The target branch")


class RepositoryBranchInfo(BaseModel):
    internal_status: str
    ref: str | None = Field(default=None, description="Ref tracked on that branch, set for read-only repositories only")
    sync_status: str | None = Field(default=None, description="Synchronization status of the repository on that branch")


class RepositoryData(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    repository_id: str = Field(..., description="Id of the repository")
    repository_name: str = Field(..., description="Name of the repository")
    repository: CoreRepository | CoreReadOnlyRepository | Node = Field(
        ..., description="InfrahubNode representing a Repository"
    )
    location: str | None = Field(..., description="External URL of the repository, absent when it has none")
    branches: dict[str, str | None] = Field(
        ...,
        description="Dictionary with the name of the branch as the key and the active commit id as the value, None when the branch has no commit",
    )

    branch_info: dict[str, RepositoryBranchInfo] = Field(default_factory=dict)

    def get_staging_branch(self) -> str | None:
        for branch, info in self.branch_info.items():
            if info.internal_status == "staging":
                return branch
        return None
