from __future__ import annotations

from enum import Enum, auto
from typing import TYPE_CHECKING

from infrahub.core.constants import CheckType

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.proposed_change.models import RequestProposedChangePipeline


class PipelineRoute(Enum):
    RETRY_ARTIFACTS = auto()
    GIT_CONFLICTS = auto()
    PRE_MERGE_ONLY = auto()
    WITH_PRE_MERGE = auto()
    WITHOUT_PRE_MERGE = auto()


async def pipeline_route(
    *, request: RequestProposedChangePipeline, check_git_conflicts: Callable[[], Awaitable[bool]]
) -> PipelineRoute:
    """Choose whether to stop at a retry or Git conflict, or continue with the requested checks."""
    if request.retry_failed_only:
        return PipelineRoute.RETRY_ARTIFACTS
    if request.source_branch_sync_with_git and await check_git_conflicts():
        return PipelineRoute.GIT_CONFLICTS
    if request.check_type is CheckType.SCHEMA:
        return PipelineRoute.PRE_MERGE_ONLY
    if request.check_type is CheckType.ALL:
        return PipelineRoute.WITH_PRE_MERGE
    return PipelineRoute.WITHOUT_PRE_MERGE
