from dataclasses import dataclass

import pytest

from infrahub.core.constants import CheckType
from infrahub.proposed_change.models import RequestProposedChangePipeline
from infrahub.proposed_change.pipeline import PipelineRoute, pipeline_route


@dataclass(frozen=True)
class PipelineCase:
    name: str
    check_type: CheckType
    expected_route: PipelineRoute
    sync_with_git: bool = False
    retry: bool = False
    conflicts: bool = False
    expect_git_check: bool = False


CASES = [
    PipelineCase(name="all", check_type=CheckType.ALL, expected_route=PipelineRoute.WITH_PRE_MERGE),
    PipelineCase(name="schema", check_type=CheckType.SCHEMA, expected_route=PipelineRoute.PRE_MERGE_ONLY),
    PipelineCase(name="artifact", check_type=CheckType.ARTIFACT, expected_route=PipelineRoute.WITHOUT_PRE_MERGE),
    PipelineCase(name="data", check_type=CheckType.DATA, expected_route=PipelineRoute.WITHOUT_PRE_MERGE),
    PipelineCase(name="generator", check_type=CheckType.GENERATOR, expected_route=PipelineRoute.WITHOUT_PRE_MERGE),
    PipelineCase(name="repository", check_type=CheckType.REPOSITORY, expected_route=PipelineRoute.WITHOUT_PRE_MERGE),
    PipelineCase(name="test", check_type=CheckType.TEST, expected_route=PipelineRoute.WITHOUT_PRE_MERGE),
    PipelineCase(name="user", check_type=CheckType.USER, expected_route=PipelineRoute.WITHOUT_PRE_MERGE),
    PipelineCase(
        name="artifact_retry_skips_git",
        check_type=CheckType.ARTIFACT,
        expected_route=PipelineRoute.RETRY_ARTIFACTS,
        retry=True,
        sync_with_git=True,
    ),
    PipelineCase(
        name="git_conflicts_stop_all_checks",
        check_type=CheckType.ALL,
        expected_route=PipelineRoute.GIT_CONFLICTS,
        sync_with_git=True,
        conflicts=True,
        expect_git_check=True,
    ),
    PipelineCase(
        name="git_conflicts_stop_schema_checks",
        check_type=CheckType.SCHEMA,
        expected_route=PipelineRoute.GIT_CONFLICTS,
        sync_with_git=True,
        conflicts=True,
        expect_git_check=True,
    ),
    PipelineCase(
        name="synchronized_branch_without_conflicts",
        check_type=CheckType.SCHEMA,
        expected_route=PipelineRoute.PRE_MERGE_ONLY,
        sync_with_git=True,
        expect_git_check=True,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CASES])
async def test_pipeline_route(case: PipelineCase) -> None:
    request = RequestProposedChangePipeline(
        proposed_change="change",
        source_branch="feature",
        destination_branch="main",
        source_branch_sync_with_git=case.sync_with_git,
        check_type=case.check_type,
        retry_failed_only=case.retry,
    )
    git_checks = 0

    async def check_git_conflicts() -> bool:
        nonlocal git_checks
        git_checks += 1
        return case.conflicts

    assert await pipeline_route(request=request, check_git_conflicts=check_git_conflicts) is case.expected_route
    assert git_checks == int(case.expect_git_check)
