from __future__ import annotations

from enum import Enum, auto
from typing import TYPE_CHECKING

from infrahub.core.constants import CheckType

if TYPE_CHECKING:
    from infrahub.proposed_change.models import RequestProposedChangePipeline


class PipelineRoute(Enum):
    RETRY_ARTIFACTS = auto()
    GIT_CONFLICTS = auto()
    PRE_MERGE_ONLY = auto()
    REQUESTED_CHECKS = auto()


def is_artifact_retry(request: RequestProposedChangePipeline) -> bool:
    """A retry of failed artifacts reads the stored checks only, so it needs neither the diff nor the Git state."""
    return request.retry_failed_only and request.check_type is CheckType.ARTIFACT


def should_check_git_conflicts(request: RequestProposedChangePipeline) -> bool:
    """Check synchronized source branches unless retrying failed artifacts."""
    return request.source_branch_sync_with_git and not is_artifact_retry(request)


def pipeline_route(*, request: RequestProposedChangePipeline, has_git_conflicts: bool) -> PipelineRoute:
    """Choose whether to stop at a retry or Git conflict, request only the pre-merge checks, or run the requested checks."""
    if is_artifact_retry(request):
        return PipelineRoute.RETRY_ARTIFACTS
    if has_git_conflicts:
        return PipelineRoute.GIT_CONFLICTS
    if request.check_type is CheckType.SCHEMA:
        return PipelineRoute.PRE_MERGE_ONLY
    return PipelineRoute.REQUESTED_CHECKS
