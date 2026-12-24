from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import CheckType, InfrahubKind, RepositoryInternalStatus
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.protocols import CoreRepository
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus
from infrahub.core.schema_change.factory import build_before_merge_result_repository
from infrahub.exceptions import ResourceNotFoundError, WorkflowOrchestrationError
from infrahub.git.repository import InfrahubRepository
from infrahub.proposed_change.branch_diff import get_diff_summary_cache
from infrahub.proposed_change.models import RequestProposedChangePipeline
from infrahub.proposed_change.tasks import run_proposed_change_pipeline
from infrahub.workflows.catalogue import (
    GIT_REPOSITORY_INTERNAL_CHECKS_TRIGGER,
    REQUEST_PROPOSED_CHANGE_RUN_GENERATORS,
    REQUEST_PROPOSED_CHANGE_USER_TESTS,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE,
)
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.git import LocalRemote
from tests.helpers.test_app import TestInfrahubApp
from tests.helpers.workflow_override import override_workflow
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from pathlib import Path

    from fast_depends import Provider
    from infrahub_sdk import InfrahubClient

    from infrahub.context import EventContext
    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from infrahub.workflows.constants import WorkflowPriority
    from infrahub.workflows.models import WorkflowDefinition, WorkflowInfo


class CalculationSubmissionFailure(WorkflowRecorder):
    async def submit_workflow(
        self,
        workflow: WorkflowDefinition,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> WorkflowInfo:
        if workflow is SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE:
            raise ConnectionError("The task manager did not answer.")
        return await super().submit_workflow(
            workflow=workflow, context=context, parameters=parameters, tags=tags, priority=priority
        )


@pytest.mark.usefixtures("client", "memory_cache")
class TestProposedChangePipeline(TestInfrahubApp):
    @pytest.fixture(scope="class")
    def context(self, default_branch: Branch, bot_account: CoreAccount) -> InfrahubContext:
        return InfrahubContext.init(
            branch=default_branch, account=AccountSession(account_id=bot_account.id, auth_type=AuthType.API)
        )

    async def _pipeline(
        self,
        *,
        db: InfrahubDatabase,
        branch: Branch,
        default_branch: Branch,
        check_type: CheckType,
    ) -> RequestProposedChangePipeline:
        proposed_change = await create_and_save(
            db=db,
            schema=InfrahubKind.PROPOSEDCHANGE,
            name=f"pc-{branch.name}",
            source_branch=branch.name,
            destination_branch=default_branch.name,
        )
        return RequestProposedChangePipeline(
            proposed_change=proposed_change.id,
            source_branch=branch.name,
            source_branch_sync_with_git=branch.sync_with_git,
            destination_branch=default_branch.name,
            check_type=check_type,
        )

    @pytest.mark.parametrize("check_type", [CheckType.ALL, CheckType.SCHEMA])
    async def test_empty_branch_requests_one_calculation_for_the_account_that_ran_the_checks(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        context: InfrahubContext,
        dependency_provider: Provider,
        check_type: CheckType,
    ) -> None:
        branch = await create_branch(db=db, branch_name=f"empty-{check_type.value}")
        model = await self._pipeline(db=db, branch=branch, default_branch=default_branch, check_type=check_type)

        with override_workflow(WorkflowRecorder(), dependency_provider=dependency_provider) as recorder:
            await run_proposed_change_pipeline(model=model, context=context)

        workflows = [call["workflow"] for call in recorder.submit_calls]
        expected = [SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE]
        if check_type is CheckType.ALL:
            assert await get_diff_summary_cache(pipeline_id=model.pipeline_id) == []
            expected.extend([REQUEST_PROPOSED_CHANGE_RUN_GENERATORS, REQUEST_PROPOSED_CHANGE_USER_TESTS])
        else:
            with pytest.raises(ResourceNotFoundError, match=f"Diff summary for pipeline {model.pipeline_id}"):
                await get_diff_summary_cache(pipeline_id=model.pipeline_id)
        assert sorted(item.name for item in workflows) == sorted(item.name for item in expected)
        record = await build_before_merge_result_repository(db=db).get(branch=branch.name)
        assert record is not None
        assert record.calculated_by == context.account.account_id
        assert record.status is SchemaChangeImpactStatus.WAITING
        (request,) = recorder.get_submit_calls_for(SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE)
        assert request["parameters"] == {"branch_name": branch.name, "impact_id": record.uuid}
        assert request["tags"] == [f"infrahub.app/branch/{branch.name}", f"infrahub.app/node/{model.proposed_change}"]

    async def test_merge_failed_branch_still_requests_user_tests(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        context: InfrahubContext,
        dependency_provider: Provider,
    ) -> None:
        branch = await create_branch(db=db, branch_name="merge-failed")
        branch.status = BranchStatus.MERGE_FAILED
        await branch.save(db=db)
        model = await self._pipeline(db=db, branch=branch, default_branch=default_branch, check_type=CheckType.ALL)

        with override_workflow(WorkflowRecorder(), dependency_provider=dependency_provider) as recorder:
            await run_proposed_change_pipeline(model=model, context=context)

        assert [call["workflow"] for call in recorder.submit_calls] == [
            REQUEST_PROPOSED_CHANGE_RUN_GENERATORS,
            REQUEST_PROPOSED_CHANGE_USER_TESTS,
        ]
        assert await build_before_merge_result_repository(db=db).get(branch=branch.name) is None

    async def test_calculation_that_cannot_be_submitted_still_requests_user_tests(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        context: InfrahubContext,
        dependency_provider: Provider,
    ) -> None:
        branch = await create_branch(db=db, branch_name="calculation-not-submitted")
        model = await self._pipeline(db=db, branch=branch, default_branch=default_branch, check_type=CheckType.ALL)

        with (
            override_workflow(CalculationSubmissionFailure(), dependency_provider=dependency_provider) as recorder,
            pytest.raises(WorkflowOrchestrationError),
        ):
            await run_proposed_change_pipeline(model=model, context=context)

        assert [call["workflow"] for call in recorder.submit_calls] == [
            REQUEST_PROPOSED_CHANGE_RUN_GENERATORS,
            REQUEST_PROPOSED_CHANGE_USER_TESTS,
        ]

    @pytest.mark.usefixtures("git_repos_dir")
    async def test_git_merge_conflict_stops_checks_only_for_a_synchronized_source_branch(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        context: InfrahubContext,
        client: InfrahubClient,
        dependency_provider: Provider,
        tmp_path: Path,
    ) -> None:
        name = "git-conflict"
        remote = LocalRemote.create(directory=tmp_path / "remote", trunk=default_branch.name, branches=[name])
        trunk_commit = remote.commit(branch_name=default_branch.name, files={"data.txt": "default\n"})
        source_commit = remote.commit(branch_name=name, files={"data.txt": "source\n"})
        repository = await create_and_save(
            db=db,
            schema=InfrahubKind.REPOSITORY,
            name="conflicting-repo",
            location=str(remote.directory),
            default_branch=default_branch.name,
            commit=trunk_commit,
            internal_status=RepositoryInternalStatus.ACTIVE.value,
        )
        branch = await create_branch(db=db, branch_name=name, sync_with_git=True)
        on_branch = await NodeManager.get_one(
            db=db, id=repository.id, kind=CoreRepository, branch=branch, raise_on_error=True
        )
        on_branch.commit.value = source_commit
        await on_branch.save(db=db)
        clone = await InfrahubRepository.new(
            id=repository.id,
            name=repository.name.value,
            client=client,
            infrahub_branch_name=default_branch.name,
            update_commit_value=False,
        )
        await clone.create_branch_in_git(branch_name=name, push_origin=False)
        model = await self._pipeline(db=db, branch=branch, default_branch=default_branch, check_type=CheckType.ALL)

        with override_workflow(WorkflowRecorder(), dependency_provider=dependency_provider) as recorder:
            await run_proposed_change_pipeline(model=model, context=context)

        (request,) = recorder.submit_calls
        assert request["workflow"] == GIT_REPOSITORY_INTERNAL_CHECKS_TRIGGER
        assert request["parameters"]["model"].repository == repository.id
        assert request["parameters"]["model"].check_merge_conflicts is True

        unsynchronized = model.model_copy(update={"source_branch_sync_with_git": False, "check_type": CheckType.SCHEMA})
        with override_workflow(WorkflowRecorder(), dependency_provider=dependency_provider) as recorder:
            await run_proposed_change_pipeline(model=unsynchronized, context=context)

        (request,) = recorder.submit_calls
        assert request["workflow"] == SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE
        assert request["parameters"]["branch_name"] == branch.name
