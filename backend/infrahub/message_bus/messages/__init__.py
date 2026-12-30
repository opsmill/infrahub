from infrahub.message_bus import InfrahubMessage, InfrahubResponse

from .git_commit_log_get import GitCommitLogGet, GitCommitLogGetResponse
from .git_file_get import GitFileGet, GitFileGetResponse
from .git_repository_connectivity import GitRepositoryConnectivity
from .refresh_git_clone import RefreshGitClone
from .refresh_git_fetch import RefreshGitFetch
from .refresh_git_repository_branch_deleted import RefreshGitRepositoryBranchDeleted
from .refresh_registry_branches import RefreshRegistryBranches
from .refresh_registry_rebasedbranch import RefreshRegistryRebasedBranch
from .refresh_registry_staged_schema import RefreshRegistryStagedSchema
from .refresh_settings_response_delay import RefreshSettingsResponseDelay
from .refresh_settings_trace_sample_ratio import RefreshSettingsTraceSampleRatio
from .send_echo_request import SendEchoRequest, SendEchoRequestResponse

MESSAGE_MAP: dict[str, type[InfrahubMessage]] = {
    "git.commit_log.get": GitCommitLogGet,
    "git.file.get": GitFileGet,
    "git.repository.connectivity": GitRepositoryConnectivity,
    "refresh.git.clone": RefreshGitClone,
    "refresh.git.fetch": RefreshGitFetch,
    "refresh.git.branch_deleted": RefreshGitRepositoryBranchDeleted,
    "refresh.registry.branches": RefreshRegistryBranches,
    "refresh.registry.rebased_branch": RefreshRegistryRebasedBranch,
    "refresh.registry.staged_schema": RefreshRegistryStagedSchema,
    "refresh.settings.response_delay": RefreshSettingsResponseDelay,
    "refresh.settings.trace_sample_ratio": RefreshSettingsTraceSampleRatio,
    "send.echo.request": SendEchoRequest,
}

RESPONSE_MAP: dict[str, type[InfrahubResponse]] = {
    "git.commit_log.get": GitCommitLogGetResponse,
    "git.file.get": GitFileGetResponse,
    "send.echo.request": SendEchoRequestResponse,
}

PRIORITY_MAP = {
    "send.echo.request": 5,  # Currently only for testing purposes, will be removed once all message bus have been migrated to prefect
    "git.commit_log.get": 4,
    "git.file.get": 4,
}


def message_priority(routing_key: str) -> int:
    return PRIORITY_MAP.get(routing_key, 3)


ROUTING_KEY_MAP: dict[type[InfrahubMessage], str] = {
    message: routing_key for routing_key, message in MESSAGE_MAP.items()
}
