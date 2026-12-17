from __future__ import annotations

import uuid
from typing import TYPE_CHECKING
from unittest.mock import ANY, call, patch

import pytest
from prefect import flow

from infrahub import config
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import InfrahubKind, RepositoryInternalStatus
from infrahub.core.node import Node
from infrahub.git import InfrahubRepository
from infrahub.git.divergence.suppression import RetargetMarkers
from infrahub.git.sync import RepositoryFileImporter, RepositorySyncer
from infrahub.lock import InfrahubLockRegistry
from infrahub.message_bus.types import ProposedChangeBranchDiff
from infrahub.proposed_change.branch_diff import set_diff_summary_cache
from infrahub.proposed_change.models import (
    RequestProposedChangePipeline,
    RequestProposedChangeRefreshArtifacts,
    RequestProposedChangeRepositoryChecks,
    RequestProposedChangeRunGenerators,
)
from infrahub.proposed_change.tasks import run_generators, run_proposed_change_pipeline
from infrahub.services import InfrahubServices
from infrahub.services.adapters.cache import InfrahubCache
from infrahub.services.adapters.cache.redis import RedisCache
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from infrahub.workflows.catalogue import (
    REQUEST_PROPOSED_CHANGE_DATA_INTEGRITY,
    REQUEST_PROPOSED_CHANGE_REFRESH_ARTIFACTS,
    REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS,
    REQUEST_PROPOSED_CHANGE_RUN_GENERATORS,
    REQUEST_PROPOSED_CHANGE_SCHEMA_INTEGRITY,
    REQUEST_PROPOSED_CHANGE_USER_TESTS,
)
from tests.adapters.cache import MemoryCache
from tests.adapters.delivery_state import build_idle_delivery_state
from tests.adapters.log import FakeLogger
from tests.adapters.message_bus import BusRecorder
from tests.adapters.repository_record_store import build_in_memory_recorder
from tests.helpers.file_repo import FileRepo
from tests.helpers.graphql import graphql_mutation, graphql_query
from tests.helpers.repository_activity import activity_run
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from tests.helpers.test_client import InfrahubTestClient

BRANCH_CREATE = """
    mutation($branch: String!) {
        BranchCreate(data: {
                name: $branch
            }) {
            ok
            object {
                id
                name
            }
        }
    }
"""

PROPOSED_CHANGE_CREATE = """
mutation ProposedChange(
  $name: String!,
  $source_branch: String!,
  $destination_branch: String!,
	) {
  CoreProposedChangeCreate(
    data: {
      name: {value: $name},
      source_branch: {value: $source_branch},
      destination_branch: {value: $destination_branch}
    }
  ) {
    object {
      id
    }
  }
}
"""

PROPOSED_CHANGE_QUERY = """
    query ($ids: [ID]!){
        CoreProposedChange(ids: $ids) {
            edges {
                node_metadata {
                    created_by {
                        id
                    }
                }
            }
        }
    }
"""


@flow(name="sync-repository-for-test")
async def sync_repository(repo: InfrahubRepository) -> None:
    """Run a repository sync inside a flow run so the import has a Prefect run context, as in production."""
    syncer = RepositorySyncer(
        lock_registry=InfrahubLockRegistry(local_only=True),
        importer=RepositoryFileImporter(),
        recorder=build_in_memory_recorder(),
        retarget_markers=RetargetMarkers(cache=MemoryCache()),
        state=build_idle_delivery_state(repository_id=str(repo.id)),
    )
    async with activity_run() as run:
        outcome = await syncer.sync(repo, activity=run)
    assert outcome.failed == ()
    assert outcome.report.imported_branches == ("change1",)


class TestProposedChange(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def user_account(self, db: InfrahubDatabase) -> Node:
        account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
        await account.new(db=db, name="user", password="password")
        await account.save(db=db)
        return account

    @pytest.fixture(scope="class")
    async def context(self, user_account: Node) -> InfrahubContext:
        """Placeholder context for now, would be good to implement some auth and permissions here."""
        return InfrahubContext(
            account=AccountSession(authenticated=False, account_id=user_account.get_id(), auth_type=AuthType.NONE),
            branch=BranchContext(name="main", id="placeholder"),
        )

    @pytest.fixture(scope="class")
    async def prepare_proposed_change(
        self,
        db: InfrahubDatabase,
        tmp_path_module_scope: Path,
        git_repos_dir_module_scope: Path,
        init_db_base: None,
        client: InfrahubClient,
        redis: None,
        user_account: Node,
        context: InfrahubContext,
    ) -> str:
        source_dir = tmp_path_module_scope / "sources"
        source_dir.mkdir()
        file_repo = FileRepo(name="conflict-01", sources_directory=source_dir)

        obj = await Node.init(schema=InfrahubKind.REPOSITORY, db=db)
        await obj.new(
            db=db,
            name=file_repo.name,
            description="test repository",
            location=file_repo.path,
            commit=file_repo.repo.commit("main").hexsha,
            internal_status=RepositoryInternalStatus.ACTIVE.value,
        )
        await obj.save(db=db)

        bus = BusRecorder()

        service = await InfrahubServices.new(
            message_bus=bus, client=client, workflow=WorkflowLocalExecution(), database=db, cache=RedisCache()
        )

        repo = await InfrahubRepository.new(
            id=obj.id, name=file_repo.name, location=file_repo.path, client=client, infrahub_branch_name="main"
        )
        await sync_repository(repo)

        result = await graphql_mutation(
            query=PROPOSED_CHANGE_CREATE,
            variables={"name": "first", "source_branch": "change1", "destination_branch": "main"},
            db=db,
            service=service,
            account_session=context.account,
        )
        assert not result.errors
        assert result.data
        proposed_change_id = result.data["CoreProposedChangeCreate"]["object"]["id"]

        result = await graphql_query(
            query=PROPOSED_CHANGE_QUERY,
            variables={"ids": [proposed_change_id]},
            db=db,
            service=service,
            account_session=context.account,
        )
        assert not result.errors
        assert result.data
        assert (
            result.data["CoreProposedChange"]["edges"][0]["node_metadata"]["created_by"]["id"] == user_account.get_id()
        )

        return proposed_change_id

    async def test_run_pipeline_validate_requested_jobs(
        self,
        prepare_proposed_change: str,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        client: InfrahubClient,
        context: InfrahubContext,
    ) -> None:
        model = RequestProposedChangePipeline(
            source_branch="change1",
            source_branch_sync_with_git=True,
            destination_branch="main",
            proposed_change=prepare_proposed_change,
        )
        with patch(
            "infrahub.services.adapters.workflow.local.WorkflowLocalExecution.submit_workflow"
        ) as mock_submit_workflow:
            await run_proposed_change_pipeline(model=model, context=context)

            expected_calls_before_data_changes = [
                call(
                    workflow=REQUEST_PROPOSED_CHANGE_RUN_GENERATORS,
                    parameters=ANY,
                    context=ANY,
                ),
                call(
                    workflow=REQUEST_PROPOSED_CHANGE_USER_TESTS,
                    parameters=ANY,
                    context=ANY,
                ),
            ]
            mock_submit_workflow.assert_has_calls(expected_calls_before_data_changes)
            mock_submit_workflow.reset_mock()

            # Add an object to the source_branch to modify the data
            obj = await Node.init(db=db, schema=InfrahubKind.TAG, branch="change1")
            await obj.new(db=db, name="ci-pipeline-01", description="for use within tests")
            await obj.save(db=db)

            await run_proposed_change_pipeline(model=model, context=context)

            expected_calls_after_data_changes = [
                call(
                    workflow=REQUEST_PROPOSED_CHANGE_RUN_GENERATORS,
                    parameters=ANY,
                    context=ANY,
                ),
                call(
                    workflow=REQUEST_PROPOSED_CHANGE_DATA_INTEGRITY,
                    parameters=ANY,
                    context=ANY,
                ),
                call(
                    workflow=REQUEST_PROPOSED_CHANGE_SCHEMA_INTEGRITY,
                    parameters=ANY,
                    context=ANY,
                ),
                call(
                    workflow=REQUEST_PROPOSED_CHANGE_USER_TESTS,
                    parameters=ANY,
                    context=ANY,
                ),
            ]
            mock_submit_workflow.assert_has_calls(expected_calls_after_data_changes)

    async def test_run_generators_validate_requested_jobs(
        self,
        prepare_proposed_change: str,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        client: InfrahubClient,
        context: InfrahubContext,
    ) -> None:
        pipeline_id = uuid.uuid4()
        model = RequestProposedChangeRunGenerators(
            source_branch="change1",
            source_branch_sync_with_git=True,
            destination_branch="main",
            proposed_change=prepare_proposed_change,
            branch_diff=ProposedChangeBranchDiff(pipeline_id=pipeline_id, repositories=[]),
            refresh_artifacts=True,
            do_repository_checks=True,
        )
        bus = BusRecorder()
        service = await InfrahubServices.new(
            client=client,
            cache=await InfrahubCache.new_from_driver(driver=config.SETTINGS.cache.driver),
            message_bus=bus,
            log=FakeLogger(),
            workflow=WorkflowLocalExecution(),
        )
        await set_diff_summary_cache(pipeline_id=pipeline_id, diff_summary=[], cache=service.cache)
        with patch(
            "infrahub.services.adapters.workflow.local.WorkflowLocalExecution.submit_workflow"
        ) as mock_submit_workflow:
            await run_generators(model=model, context=context)

            expected_calls = [
                call(
                    workflow=REQUEST_PROPOSED_CHANGE_REFRESH_ARTIFACTS,
                    parameters={
                        "model": RequestProposedChangeRefreshArtifacts(
                            proposed_change=model.proposed_change,
                            source_branch=model.source_branch,
                            source_branch_sync_with_git=model.source_branch_sync_with_git,
                            destination_branch=model.destination_branch,
                            branch_diff=model.branch_diff,
                        )
                    },
                    context=ANY,
                ),
                call(
                    workflow=REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS,
                    context=ANY,
                    parameters={
                        "model": RequestProposedChangeRepositoryChecks(
                            proposed_change=model.proposed_change,
                            source_branch=model.source_branch,
                            source_branch_sync_with_git=model.source_branch_sync_with_git,
                            destination_branch=model.destination_branch,
                            branch_diff=model.branch_diff,
                            run_internal_checks=True,
                            run_user_checks=True,
                        )
                    },
                ),
            ]
            mock_submit_workflow.assert_has_calls(expected_calls)
