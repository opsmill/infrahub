from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from git import Actor
from git.repo import Repo

from infrahub.core.constants import CheckType, InfrahubKind, RepositoryInternalStatus
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.git import InfrahubRepository
from infrahub.message_bus.types import ProposedChangeBranchDiff, ProposedChangeRepository
from infrahub.proposed_change.branch_diff import set_diff_summary_cache
from infrahub.proposed_change.models import (
    RequestProposedChangePipeline,
    RequestProposedChangeRepositoryChecks,
    RequestProposedChangeRunGenerators,
    RequestProposedChangeUserChecks,
    UserCheckScope,
)
from infrahub.proposed_change.tasks import repository_checks, run_generators, run_proposed_change_pipeline
from infrahub.workflows.catalogue import (
    GIT_REPOSITORY_INTERNAL_CHECKS_TRIGGER,
    REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS,
    REQUEST_PROPOSED_CHANGE_USER_CHECKS,
)

from .conftest import FLOW_RUN_LOGGER, ArtifactRegenTestBase

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder

CLEAN_BRANCH = "retry-split-clean"
CONFLICT_BRANCH = "retry-split-conflict"
MANAGED_REPOSITORY = "retry-split-managed"
READ_ONLY_REPOSITORY = "retry-split-read-only"
CONFLICTING_FILE = "settings.txt"
INTERNAL = GIT_REPOSITORY_INTERNAL_CHECKS_TRIGGER.name
USER = REQUEST_PROPOSED_CHANGE_USER_CHECKS.name
MERGE_CONFLICT_MESSAGE = "User checks cannot run while a repository has merge conflicts"


@dataclass(frozen=True)
class RetryCase:
    name: str
    check_type: CheckType
    internal_per_repository: bool
    user_checks: bool


RETRY_CASES = [
    RetryCase(name="repository", check_type=CheckType.REPOSITORY, internal_per_repository=True, user_checks=False),
    RetryCase(name="user", check_type=CheckType.USER, internal_per_repository=False, user_checks=True),
]

CONFLICT_RETRY_CASES = [
    RetryCase(name="repository", check_type=CheckType.REPOSITORY, internal_per_repository=True, user_checks=False),
    RetryCase(name="all", check_type=CheckType.ALL, internal_per_repository=True, user_checks=False),
    RetryCase(name="artifact", check_type=CheckType.ARTIFACT, internal_per_repository=True, user_checks=False),
    RetryCase(name="data", check_type=CheckType.DATA, internal_per_repository=True, user_checks=False),
    RetryCase(name="generator", check_type=CheckType.GENERATOR, internal_per_repository=True, user_checks=False),
    RetryCase(name="schema", check_type=CheckType.SCHEMA, internal_per_repository=True, user_checks=False),
    RetryCase(name="test", check_type=CheckType.TEST, internal_per_repository=True, user_checks=False),
]


@dataclass(frozen=True)
class SubmittedChecks:
    internal_by_repository: dict[str, int]
    user_check_requests: list[RequestProposedChangeUserChecks]


@dataclass(frozen=True)
class RetrySplitDataset:
    proposed_change_id: str
    managed_repository_id: str
    read_only_repository_id: str


def _commit_file(repo: Repo, content: str, message: str) -> str:
    author = Actor("Test", "test@example.com")
    (Path(repo.working_dir) / CONFLICTING_FILE).write_text(content, encoding="utf-8")
    repo.index.add([CONFLICTING_FILE])
    return repo.index.commit(message, author=author, committer=author).hexsha


def _build_diverging_remote(path: Path) -> tuple[str, str]:
    """Create a remote whose default branch and conflict branch change the same line, and return both tips."""
    repo = Repo.init(path, initial_branch="main")
    _commit_file(repo=repo, content="base\n", message="base")
    repo.git.checkout("-b", CONFLICT_BRANCH)
    branch_tip = _commit_file(repo=repo, content="from branch\n", message="branch change")
    repo.git.checkout("main")
    main_tip = _commit_file(repo=repo, content="from main\n", message="main change")
    return main_tip, branch_tip


async def _set_commit(db: InfrahubDatabase, repository_id: str, branch: Branch, commit: str) -> None:
    repository = await NodeManager.get_one(db=db, id=repository_id, branch=branch, raise_on_error=True)
    repository.commit.value = commit
    await repository.save(db=db)


def _split_submissions(calls: list[dict[str, Any]]) -> SubmittedChecks:
    internal_by_repository: dict[str, int] = {}
    user_check_requests: list[RequestProposedChangeUserChecks] = []
    for call in calls:
        model = call["parameters"]["model"]
        if call["workflow"].name == INTERNAL:
            internal_by_repository[model.repository] = internal_by_repository.get(model.repository, 0) + 1
        else:
            assert call["workflow"].name == USER
            user_check_requests.append(model)
    return SubmittedChecks(internal_by_repository=internal_by_repository, user_check_requests=user_check_requests)


def _expected_user_check_request(request: RequestProposedChangeRepositoryChecks) -> RequestProposedChangeUserChecks:
    return RequestProposedChangeUserChecks(
        proposed_change=request.proposed_change,
        source_branch=request.source_branch,
        source_branch_sync_with_git=request.source_branch_sync_with_git,
        destination_branch=request.destination_branch,
        branch_diff=request.branch_diff,
        scope=request.user_check_scope,
    )


def _expected_internal(dataset: RetrySplitDataset, run: bool) -> dict[str, int]:
    if not run:
        return {}
    return {dataset.managed_repository_id: 1, dataset.read_only_repository_id: 1}


class TestRepositoryChecksRetrySplit(ArtifactRegenTestBase):
    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        client: InfrahubClient,
        git_repos_source_dir_module_scope: Path,
        git_repos_dir_module_scope: Path,
    ) -> RetrySplitDataset:
        remote_path = git_repos_source_dir_module_scope / MANAGED_REPOSITORY
        main_tip, branch_tip = _build_diverging_remote(path=remote_path)

        managed = await Node.init(db=db, schema=InfrahubKind.REPOSITORY)
        await managed.new(
            db=db,
            name=MANAGED_REPOSITORY,
            location=str(remote_path),
            commit=main_tip,
            internal_status=RepositoryInternalStatus.ACTIVE.value,
        )
        await managed.save(db=db)
        read_only = await Node.init(db=db, schema=InfrahubKind.READONLYREPOSITORY)
        await read_only.new(
            db=db,
            name=READ_ONLY_REPOSITORY,
            location=str(remote_path),
            ref="main",
            commit=main_tip,
            internal_status=RepositoryInternalStatus.ACTIVE.value,
        )
        await read_only.save(db=db)
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=db, name="retry-split", source_branch=CLEAN_BRANCH, destination_branch=default_branch.name
        )
        await proposed_change.save(db=db)

        clean_branch = await create_branch(branch_name=CLEAN_BRANCH, db=db)
        await _set_commit(db=db, repository_id=managed.id, branch=clean_branch, commit=main_tip)
        conflict_branch = await create_branch(branch_name=CONFLICT_BRANCH, db=db)
        await _set_commit(db=db, repository_id=managed.id, branch=conflict_branch, commit=branch_tip)

        local_clone = await InfrahubRepository.new(
            id=managed.id,
            name=MANAGED_REPOSITORY,
            location=str(remote_path),
            client=client,
            infrahub_branch_name=default_branch.name,
            update_commit_value=False,
        )
        await local_clone.create_branch_in_git(branch_name=CONFLICT_BRANCH, push_origin=False)

        return RetrySplitDataset(
            proposed_change_id=proposed_change.id,
            managed_repository_id=managed.id,
            read_only_repository_id=read_only.id,
        )

    async def _run_pipeline(
        self, *, dataset: RetrySplitDataset, source_branch: str, check_type: CheckType, context: InfrahubContext
    ) -> None:
        await run_proposed_change_pipeline(
            model=RequestProposedChangePipeline(
                proposed_change=dataset.proposed_change_id,
                source_branch=source_branch,
                source_branch_sync_with_git=True,
                destination_branch="main",
                check_type=check_type,
            ),
            context=context,
        )

    async def _run_repository_checks(
        self, *, workflow_recorder: WorkflowRecorder, context: InfrahubContext
    ) -> tuple[RequestProposedChangeRepositoryChecks, SubmittedChecks]:
        requests = workflow_recorder.get_submit_calls_for(REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS)
        assert len(requests) == 1
        request = requests[0]["parameters"]["model"]
        assert isinstance(request, RequestProposedChangeRepositoryChecks)
        workflow_recorder.reset()
        await repository_checks(model=request, context=context)
        assert len(workflow_recorder.submit_calls) > 0
        return request, _split_submissions(workflow_recorder.submit_calls)

    @pytest.mark.parametrize("case", RETRY_CASES, ids=lambda case: case.name)
    async def test_pipeline_retry_runs_only_its_own_checks(
        self,
        dataset: RetrySplitDataset,
        workflow_recorder: WorkflowRecorder,
        default_branch: Branch,
        admin_account: CoreAccount,
        case: RetryCase,
    ) -> None:
        context = self._make_context(admin_account, default_branch)
        await self._run_pipeline(
            dataset=dataset, source_branch=CLEAN_BRANCH, check_type=case.check_type, context=context
        )

        assert [call["workflow"].name for call in workflow_recorder.submit_calls] == [
            REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS.name
        ]
        request, submitted = await self._run_repository_checks(workflow_recorder=workflow_recorder, context=context)
        assert submitted.internal_by_repository == _expected_internal(dataset=dataset, run=case.internal_per_repository)
        assert submitted.user_check_requests == (
            [_expected_user_check_request(request=request)] if case.user_checks else []
        )

    async def test_a_scoped_user_run_carries_its_scope_to_the_user_checks_and_runs_no_repository_check(
        self,
        dataset: RetrySplitDataset,
        workflow_recorder: WorkflowRecorder,
        default_branch: Branch,
        admin_account: CoreAccount,
    ) -> None:
        context = self._make_context(admin_account, default_branch)
        await run_proposed_change_pipeline(
            model=RequestProposedChangePipeline(
                proposed_change=dataset.proposed_change_id,
                source_branch=CLEAN_BRANCH,
                source_branch_sync_with_git=True,
                destination_branch="main",
                check_type=CheckType.USER,
                retry_failed_only=True,
                validator_id="validator-1",
                check_ids=["result-1", "result-2"],
            ),
            context=context,
        )

        request, submitted = await self._run_repository_checks(workflow_recorder=workflow_recorder, context=context)
        scope = UserCheckScope(retry_failed_only=True, validator_id="validator-1", check_ids=["result-1", "result-2"])
        assert request.user_check_scope == scope
        assert submitted.internal_by_repository == {}
        assert submitted.user_check_requests == [_expected_user_check_request(request=request)]
        assert submitted.user_check_requests[0].scope == scope

    async def test_full_run_through_generators_runs_internal_and_user_checks(
        self,
        dataset: RetrySplitDataset,
        workflow_recorder: WorkflowRecorder,
        default_branch: Branch,
        admin_account: CoreAccount,
        memory_cache: MemoryCache,
    ) -> None:
        context = self._make_context(admin_account, default_branch)
        pipeline_id = uuid.uuid4()
        await set_diff_summary_cache(pipeline_id=pipeline_id, diff_summary=[], cache=memory_cache)
        repositories = [
            ProposedChangeRepository(
                repository_id=repository_id,
                repository_name=name,
                read_only=read_only,
                source_branch=CLEAN_BRANCH,
                destination_branch=default_branch.name,
                internal_status=RepositoryInternalStatus.ACTIVE.value,
            )
            for repository_id, name, read_only in (
                (dataset.managed_repository_id, MANAGED_REPOSITORY, False),
                (dataset.read_only_repository_id, READ_ONLY_REPOSITORY, True),
            )
        ]
        await run_generators(
            model=RequestProposedChangeRunGenerators(
                proposed_change=dataset.proposed_change_id,
                source_branch=CLEAN_BRANCH,
                source_branch_sync_with_git=True,
                destination_branch=default_branch.name,
                branch_diff=ProposedChangeBranchDiff(pipeline_id=pipeline_id, repositories=repositories),
                refresh_artifacts=False,
                do_repository_checks=True,
            ),
            context=context,
        )

        assert [call["workflow"].name for call in workflow_recorder.submit_calls] == [
            REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS.name
        ]
        request, submitted = await self._run_repository_checks(workflow_recorder=workflow_recorder, context=context)
        assert len(workflow_recorder.submit_calls) == 3
        assert workflow_recorder.submit_calls[-1]["workflow"].name == USER
        assert submitted.internal_by_repository == _expected_internal(dataset=dataset, run=True)
        assert submitted.user_check_requests == [_expected_user_check_request(request=request)]

    async def test_user_retry_with_merge_conflicts_starts_nothing(
        self,
        dataset: RetrySplitDataset,
        workflow_recorder: WorkflowRecorder,
        default_branch: Branch,
        admin_account: CoreAccount,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        context = self._make_context(admin_account, default_branch)
        with caplog.at_level(logging.INFO, logger=FLOW_RUN_LOGGER):
            await self._run_pipeline(
                dataset=dataset, source_branch=CONFLICT_BRANCH, check_type=CheckType.USER, context=context
            )

        assert workflow_recorder.submit_calls == []
        messages = [record.getMessage() for record in caplog.records]
        assert MERGE_CONFLICT_MESSAGE in messages

    @pytest.mark.parametrize("case", CONFLICT_RETRY_CASES, ids=lambda case: case.name)
    async def test_other_retries_with_merge_conflicts_run_internal_checks(
        self,
        dataset: RetrySplitDataset,
        workflow_recorder: WorkflowRecorder,
        default_branch: Branch,
        admin_account: CoreAccount,
        case: RetryCase,
    ) -> None:
        context = self._make_context(admin_account, default_branch)
        await self._run_pipeline(
            dataset=dataset, source_branch=CONFLICT_BRANCH, check_type=case.check_type, context=context
        )

        submitted = _split_submissions(workflow_recorder.submit_calls)
        assert submitted.internal_by_repository == _expected_internal(dataset=dataset, run=case.internal_per_repository)
        assert submitted.user_check_requests == []
