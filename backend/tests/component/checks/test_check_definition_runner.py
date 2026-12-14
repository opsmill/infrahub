"""The member runs that a run of one check definition starts, and the data it reads before starting them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.checks.models import CheckDefinitionRunSource, RequestCheckDefinitionRun
from infrahub.checks.tasks import request_check_definition_run
from infrahub.context import BranchContext, InfrahubContext
from infrahub.workflows.catalogue import GIT_REPOSITORY_USER_CHECK_RUN

from ._base import CheckInstanceStoreTestBase

if TYPE_CHECKING:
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
