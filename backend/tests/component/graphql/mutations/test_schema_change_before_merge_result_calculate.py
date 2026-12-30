from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from graphql import parse

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.initialization import create_branch
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema_change.factory import build_before_merge_result_repository
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.api.dependencies import build_graphql_query_permission_checker
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.middleware import branch_status_middleware
from infrahub.services import InfrahubServices
from infrahub.workflows.catalogue import SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE
from tests.adapters.cache import MemoryCache
from tests.adapters.workflow import WorkflowRecorder
from tests.component.core.schema_change.failing_node_helpers import create_viewer
from tests.component.core.schema_change.helpers import pinned_apply_grace_period
from tests.helpers.graphql import graphql, graphql_mutation

if TYPE_CHECKING:
    from graphql import ExecutionResult

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

CALCULATE = """
mutation Calculate {
  SchemaChangeBeforeMergeResultCalculate { ok started task { id } }
}
"""
FIELD = "SchemaChangeBeforeMergeResultCalculate"


class TestBeforeMergeResultCalculate:
    @pytest.fixture(scope="class")
    async def requester(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        default_permission_backend_scope_class: None,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> AccountSession:
        return await create_viewer(db=db, name="requester", viewable=[])

    @pytest.fixture
    def workflow(self) -> WorkflowRecorder:
        return WorkflowRecorder()

    @pytest.fixture
    async def service(self, db: InfrahubDatabase, workflow: WorkflowRecorder) -> InfrahubServices:
        return await InfrahubServices.new(database=db, cache=MemoryCache(), workflow=workflow)

    async def _calculate(
        self,
        *,
        db: InfrahubDatabase,
        service: InfrahubServices,
        requester: AccountSession,
        request_branch: Branch,
    ) -> ExecutionResult:
        params = await prepare_graphql_params(db=db, branch=request_branch, account_session=requester, service=service)
        document = parse(CALCULATE)
        analyzed = InfrahubGraphQLQueryAnalyzer(
            query=CALCULATE,
            schema=params.schema,
            schema_branch=registry.schema.get_schema_branch(name=request_branch.name),
            branch=request_branch,
            document=document,
        )
        await build_graphql_query_permission_checker().check(
            db=db, account_session=requester, analyzed_query=analyzed, query_parameters=params, branch=request_branch
        )
        return await graphql(
            schema=params.schema,
            source=CALCULATE,
            context_value=params.context,
            middleware=branch_status_middleware(document),
        )

    async def test_anonymous_session_is_refused(
        self,
        db: InfrahubDatabase,
        service: InfrahubServices,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> None:
        result = await graphql_mutation(
            query=CALCULATE,
            db=db,
            branch=default_branch_scope_class,
            service=service,
            account_session=AccountSession(authenticated=False, account_id="anonymous", auth_type=AuthType.NONE),
        )
        assert result.errors
        assert [error.message for error in result.errors] == ["Authentication is required to perform this operation"]

    async def test_default_branch_is_refused(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        requester: AccountSession,
        service: InfrahubServices,
    ) -> None:
        result = await self._calculate(
            db=db,
            service=service,
            requester=requester,
            request_branch=default_branch_scope_class,
        )
        assert result.errors
        assert [error.message for error in result.errors] == ["The default branch has no before-merge result."]

    async def test_an_account_without_permissions_can_request_a_calculation_and_reuses_the_running_task(
        self,
        db: InfrahubDatabase,
        requester: AccountSession,
        service: InfrahubServices,
        workflow: WorkflowRecorder,
    ) -> None:
        branch = await create_branch(db=db, branch_name="devices")
        branch.status = BranchStatus.NEED_REBASE
        await branch.save(db=db)
        with pinned_apply_grace_period():
            first = await self._calculate(
                db=db,
                service=service,
                requester=requester,
                request_branch=branch,
            )
            assert first.errors is None
            record = await build_before_merge_result_repository(db=db).get(branch=branch.name)
            assert record is not None
            assert record.calculated_by == requester.account_id
            assert record.task_id
            assert first.data == {FIELD: {"ok": True, "started": True, "task": {"id": record.task_id}}}
            (submission,) = workflow.submit_calls
            assert submission["workflow"] == SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE
            assert submission["parameters"] == {"branch_name": branch.name, "impact_id": record.uuid}
            assert submission["tags"] == [f"infrahub.app/branch/{branch.name}"]
            second = await self._calculate(
                db=db,
                service=service,
                requester=requester,
                request_branch=branch,
            )
        assert second.errors is None
        assert second.data == {FIELD: {"ok": True, "started": False, "task": {"id": record.task_id}}}
        assert workflow.submit_calls == [submission]

    async def test_request_during_a_merge_is_accepted_without_starting_a_calculation(
        self, db: InfrahubDatabase, requester: AccountSession, service: InfrahubServices, workflow: WorkflowRecorder
    ) -> None:
        branch = await create_branch(db=db, branch_name="merging")
        branch.status = BranchStatus.MERGING
        await branch.save(db=db)
        await MergeWriteBlocker(cache=service.cache).set(branch=branch.name, state=MergeProtectionState.MERGING)
        result = await self._calculate(
            db=db,
            service=service,
            requester=requester,
            request_branch=branch,
        )
        assert result.errors is None
        assert result.data == {FIELD: {"ok": True, "started": False, "task": None}}
        assert workflow.submit_calls == []
