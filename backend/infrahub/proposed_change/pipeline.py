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
    WITH_PRE_MERGE = auto()
    WITHOUT_PRE_MERGE = auto()


def should_check_git_conflicts(request: RequestProposedChangePipeline) -> bool:
    """Check synchronized source branches unless retrying failed artifacts."""
    return request.source_branch_sync_with_git and not request.retry_failed_only


def pipeline_route(*, request: RequestProposedChangePipeline, has_git_conflicts: bool) -> PipelineRoute:
    """Choose whether to stop at a retry or Git conflict, or continue with the requested checks."""
    if request.retry_failed_only:
        return PipelineRoute.RETRY_ARTIFACTS
    if has_git_conflicts:
        return PipelineRoute.GIT_CONFLICTS
    if request.check_type is CheckType.SCHEMA:
        return PipelineRoute.PRE_MERGE_ONLY
    if request.check_type is CheckType.ALL:
        return PipelineRoute.WITH_PRE_MERGE
    return PipelineRoute.WITHOUT_PRE_MERGE
