"""The member runs that a run of one check definition starts, and the data it reads before starting them."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.checks.members import CheckMemberLoader, GroupMember, TargetGroupNotFoundError
from infrahub.checks.models import CheckDefinitionRunSource, RequestCheckDefinitionRun
from infrahub.checks.runner import CheckDefinitionRunError, CheckDefinitionRunner
from infrahub.checks.tasks import request_check_definition_run
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import InfrahubKind
from infrahub.workflows.catalogue import GIT_REPOSITORY_USER_CHECK_RUN
from tests.adapters.workflow import ExecutionRecordingWorkflow

from ._base import LOG, CheckInstanceStoreTestBase, build_store, read_instances

if TYPE_CHECKING:
    from collections.abc import Collection

    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from tests.adapters.workflow import WorkflowRecorder


@dataclass(frozen=True)
class CommitCase:
    name: str
    requested_commit: str | None
    expected_commit: str


COMMIT_CASES = [
    CommitCase(name="commit_of_the_request", requested_commit="commit02", expected_commit="commit02"),
    CommitCase(name="commit_of_the_repository", requested_commit=None, expected_commit="commit01"),
]


class GroupDeletingMemberLoader(CheckMemberLoader):
    """Deletes the target group just before loading its members, as a deletion between the two reads of a run does."""

    async def load_group_members(self, *, group_ids: Collection[str]) -> dict[str, list[GroupMember]]:
        for group_id in group_ids:
            await self.client.delete(kind=InfrahubKind.STANDARDGROUP, id=group_id, branch=self.branch)
        return await super().load_group_members(group_ids=group_ids)


class TestCheckDefinitionRunner(CheckInstanceStoreTestBase):
    @pytest.fixture
    def context(self, default_branch: Branch, admin_account: CoreAccount) -> InfrahubContext:
        return InfrahubContext(
            branch=BranchContext(name=default_branch.name),
            account=AccountSession(account_id=admin_account.id, auth_type=AuthType.API),
        )

    @pytest.mark.parametrize("case", COMMIT_CASES, ids=[case.name for case in COMMIT_CASES])
    async def test_member_runs_use_the_commit_of_the_request_over_the_repository_commit(
        self,
        case: CommitCase,
        db: InfrahubDatabase,
        default_branch: Branch,
        dataset: dict[str, Any],
        workflow_recorder: WorkflowRecorder,
        context: InfrahubContext,
    ) -> None:
        definition = await self.create_definition(db=db, dataset=dataset, name=f"commit-{case.name}", members=["red"])
        workflow_recorder.reset()

        await request_check_definition_run(
            model=RequestCheckDefinitionRun(
                branch=default_branch.name,
                check_definition_id=definition.definition_id,
                repository_id=dataset["repository"].id,
                source=CheckDefinitionRunSource.IMPORT,
                commit=case.requested_commit,
            ),
            context=context,
        )

        runs = [
            call["parameters"]["model"]
            for call in workflow_recorder.get_execute_calls_for(GIT_REPOSITORY_USER_CHECK_RUN)
        ]
        assert [(run.name, run.commit) for run in runs] == [("red", case.expected_commit)]

    async def test_a_target_group_deleted_during_the_run_raises_and_deletes_no_check_instance(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        client: InfrahubClient,
        dataset: dict[str, Any],
        workflow_recorder: WorkflowRecorder,
        context: InfrahubContext,
    ) -> None:
        definition = await self.create_definition(
            db=db, dataset=dataset, name="group-deleted", members=["red", "green"]
        )
        store = build_store(client=client, branch=default_branch)
        await store.write(definition=definition, members=self.members(dataset, "red", "green"), current_member_ids=None)
        before = await read_instances(db=db, branch=default_branch, definition_id=definition.definition_id)
        runner = CheckDefinitionRunner(
            client=client,
            workflow=workflow_recorder,
            context=context,
            instance_store=store,
            member_loader=GroupDeletingMemberLoader(client=client, branch=default_branch.name),
            log=LOG,
        )
        workflow_recorder.reset()

        with pytest.raises(
            TargetGroupNotFoundError, match=rf"^The target group \S+ does not exist on branch {default_branch.name}$"
        ):
            await runner.run(
                model=RequestCheckDefinitionRun(
                    branch=default_branch.name,
                    check_definition_id=definition.definition_id,
                    repository_id=dataset["repository"].id,
                    source=CheckDefinitionRunSource.USER,
                )
            )

        assert len(before) == 2
        assert await read_instances(db=db, branch=default_branch, definition_id=definition.definition_id) == before
        assert workflow_recorder.get_execute_calls_for(GIT_REPOSITORY_USER_CHECK_RUN) == []

    async def test_a_member_that_cannot_run_is_logged_with_its_traceback_and_chained(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        client: InfrahubClient,
        dataset: dict[str, Any],
        context: InfrahubContext,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        definition = await self.create_definition(db=db, dataset=dataset, name="member-fails", members=["red"])
        workflow = ExecutionRecordingWorkflow()
        member_error = RuntimeError("the worker stopped")
        workflow.failures.append(member_error)
        runner = CheckDefinitionRunner(
            client=client,
            workflow=workflow,
            context=context,
            instance_store=build_store(client=client, branch=default_branch),
            member_loader=CheckMemberLoader(client=client, branch=default_branch.name),
            log=LOG,
        )

        with (
            caplog.at_level(logging.ERROR, logger=LOG.name),
            pytest.raises(CheckDefinitionRunError, match=r"^1 of 1 checks could not run$") as raised,
        ):
            await runner.run(
                model=RequestCheckDefinitionRun(
                    branch=default_branch.name,
                    check_definition_id=definition.definition_id,
                    repository_id=dataset["repository"].id,
                    source=CheckDefinitionRunSource.USER,
                )
            )

        assert raised.value.__cause__ is member_error
        errors = [record for record in caplog.records if record.levelno == logging.ERROR]
        assert [(record.getMessage(), record.exc_info[1] if record.exc_info else None) for record in errors] == [
            ("The check of red could not run: the worker stopped", member_error)
        ]
