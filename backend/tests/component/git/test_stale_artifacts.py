from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk import Config, InfrahubClient
from infrahub_sdk.protocols import CoreArtifact

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.merge.write_block_waiter import MergeWriteBlockWaiter
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.git.models import RequestArtifactDefinitionGenerate
from infrahub.git.stale_artifacts import StaleArtifactCleaner
from infrahub.git.tasks import generate_request_artifact_definition
from infrahub.server import app
from infrahub.workers.dependencies import build_client
from infrahub.workflows.catalogue import REQUEST_ARTIFACT_DEFINITION_GENERATE
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema import load_schema
from tests.helpers.test_app import TestInfrahubAppWithoutLocalWorkflow
from tests.helpers.workflow_override import override_workflow

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence

    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices
    from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
    from tests.helpers.test_client import InfrahubTestClient

DEVICE_KIND = "TestNetworkDevice"
DEFINITION_NAME = "device-artifact"
MERGING_BRANCH = "other-branch"
LOG = logging.getLogger("test")

DEVICE_SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(
            name="NetworkDevice",
            namespace="Test",
            default_filter="name__value",
            display_label="name__value",
            inherit_from=["CoreArtifactTarget"],
            uniqueness_constraints=[["name__value"]],
            attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
        )
    ]
)


class MergeDuringSleep:
    """Return at once, and end the merge that blocks the writes during the first sleep.

    The merge adds the given devices to the target group, and leaves the write block in the given state.
    """

    def __init__(
        self,
        db: InfrahubDatabase,
        merge_write_blocker: MergeWriteBlocker,
        group_id: str,
        added_device_ids: Sequence[str] = (),
        failed: bool = False,
    ) -> None:
        self.db = db
        self.merge_write_blocker = merge_write_blocker
        self.group_id = group_id
        self.added_device_ids = added_device_ids
        self.failed = failed
        self.calls = 0

    async def __call__(self, delay: float) -> None:
        self.calls += 1
        if self.failed:
            await self.merge_write_blocker.set(branch=MERGING_BRANCH, state=MergeProtectionState.MERGE_FAILED)
            return
        group = await NodeManager.get_one(
            db=self.db, id=self.group_id, kind=InfrahubKind.STANDARDGROUP, raise_on_error=True
        )
        for device_id in self.added_device_ids:
            await group.members.add(db=self.db, data={"id": device_id})
        await group.save(db=self.db)
        await self.merge_write_blocker.delete()


class TestStaleArtifactCleaner(TestInfrahubAppWithoutLocalWorkflow):
    """Stale artifacts are deleted through the API, which rejects the deletions while a merge runs."""

    @pytest.fixture(scope="class", autouse=True)
    async def workflow_recorder(
        self, service: InfrahubServices, dependency_provider: Provider
    ) -> AsyncGenerator[WorkflowRecorder, None]:
        with override_workflow(WorkflowRecorder(), dependency_provider=dependency_provider) as recorder:
            yield recorder

    @pytest.fixture(scope="class", autouse=True)
    async def service(
        self, workflow_local: WorkflowLocalExecution, test_client: InfrahubTestClient
    ) -> InfrahubServices:
        return app.state.service

    @pytest.fixture(scope="class")
    async def client(
        self,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        service: InfrahubServices,
        dependency_provider: Provider,
    ) -> AsyncGenerator[InfrahubClient, None]:
        sdk_client = InfrahubClient(
            config=Config(
                api_token=api_admin_token,
                requester=test_client.async_request,
                sync_requester=test_client.sync_request,
                schema_converge_timeout=5,
            )
        )
        with override_dependency(build_client, lambda: sdk_client, dependency_provider=dependency_provider):
            yield sdk_client

    @pytest.fixture(autouse=True)
    def clear_recorder(self, workflow_recorder: WorkflowRecorder) -> None:
        workflow_recorder.reset()

    @pytest.fixture
    async def merge_write_blocker(self, service: InfrahubServices) -> AsyncGenerator[MergeWriteBlocker, None]:
        merge_write_blocker = MergeWriteBlocker(cache=service.cache)
        yield merge_write_blocker
        await merge_write_blocker.delete()

    @pytest.fixture
    def context(self, admin_account: CoreAccount, default_branch: Branch) -> InfrahubContext:
        return InfrahubContext(
            branch=BranchContext(name=default_branch.name),
            account=AccountSession(account_id=admin_account.id, auth_type=AuthType.API),
        )

    @pytest.fixture(scope="class")
    async def transform_id(self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient) -> str:
        await load_schema(db=db, schema=DEVICE_SCHEMA, update_db=True)

        repository = await Node.init(db=db, schema=InfrahubKind.REPOSITORY)
        await repository.new(
            db=db,
            name="stale-artifacts-repo",
            location="https://github.com/test/stale-artifacts.git",
            commit="1234567890abcdef1234567890abcdef12345678",
        )
        await repository.save(db=db)
        query = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERY)
        await query.new(
            db=db,
            name="GetDevice",
            query="query GetDevice($ids: [ID!]!) { TestNetworkDevice(ids: $ids) { edges { node { id } } } }",
            models=[DEVICE_KIND],
        )
        await query.save(db=db)
        transform = await Node.init(db=db, schema=InfrahubKind.TRANSFORMJINJA2)
        await transform.new(
            db=db, name="render-jinja", query=query, repository=repository, template_path="templates/d.j2"
        )
        await transform.save(db=db)
        return transform.id

    async def _create_group(self, db: InfrahubDatabase, *, name: str) -> Node:
        group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
        await group.new(db=db, name=name)
        await group.save(db=db)
        return group

    async def _create_definition(self, db: InfrahubDatabase, *, name: str, group: Node, transform_id: str) -> Node:
        definition = await Node.init(db=db, schema=InfrahubKind.ARTIFACTDEFINITION)
        await definition.new(
            db=db,
            name=name,
            targets=group,
            transformation=transform_id,
            content_type="text/plain",
            artifact_name=name,
            parameters={"value": {"ids": "id"}},
        )
        await definition.save(db=db)
        return definition

    async def _create_stale_artifacts(
        self, db: InfrahubDatabase, *, definition: Node, count: int, branch: Branch | None = None
    ) -> dict[str, str]:
        """Create devices outside the target group, and return the id of the artifact of each device id."""
        artifact_by_device: dict[str, str] = {}
        for index in range(count):
            device = await Node.init(db=db, schema=DEVICE_KIND, branch=branch)
            await device.new(db=db, name=f"{definition.name.value}-{index}")
            await device.save(db=db)
            artifact = await Node.init(db=db, schema=InfrahubKind.ARTIFACT, branch=branch)
            await artifact.new(
                db=db,
                name=definition.name.value,
                definition=definition,
                object=device,
                status="Ready",
                content_type="text/plain",
            )
            await artifact.save(db=db)
            artifact_by_device[device.id] = artifact.id
        return artifact_by_device

    async def _clean(
        self,
        client: InfrahubClient,
        *,
        artifact_ids: list[str],
        definition: Node,
        branch: str,
        context: InfrahubContext,
        workflow: WorkflowRecorder,
        sleep: MergeDuringSleep,
    ) -> None:
        artifacts = await client.filters(kind=CoreArtifact, ids=artifact_ids, include=["object"], branch=branch)
        assert len(artifacts) == len(artifact_ids)
        cleaner = StaleArtifactCleaner(
            merge_waiter=MergeWriteBlockWaiter(merge_write_blocker=sleep.merge_write_blocker, sleep=sleep, log=LOG),
            workflow=workflow,
            log=LOG,
        )
        await cleaner.clean(
            artifacts=artifacts,
            request=RequestArtifactDefinitionGenerate(
                artifact_definition_id=definition.id,
                artifact_definition_name=DEFINITION_NAME,
                branch=branch,
                members=["a-member-that-the-first-merge-changed"],
            ),
            context=context,
        )

    async def test_deletion_blocked_by_a_merge_is_requested_again_when_the_merge_ends(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        transform_id: str,
        context: InfrahubContext,
        merge_write_blocker: MergeWriteBlocker,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        """The new request keeps the artifact of the device that the merge put back in the target group."""
        group = await self._create_group(db, name="blocked")
        definition = await self._create_definition(db, name="blocked", group=group, transform_id=transform_id)
        artifact_by_device = await self._create_stale_artifacts(db, definition=definition, count=2)
        artifact_ids = list(artifact_by_device.values())
        returning_device_id = next(iter(artifact_by_device))
        await merge_write_blocker.set(branch=MERGING_BRANCH, state=MergeProtectionState.MERGING)

        await self._clean(
            client,
            artifact_ids=artifact_ids,
            definition=definition,
            branch=default_branch.name,
            context=context,
            workflow=workflow_recorder,
            sleep=MergeDuringSleep(
                db=db,
                merge_write_blocker=merge_write_blocker,
                group_id=group.id,
                added_device_ids=[returning_device_id],
            ),
        )

        assert set(await NodeManager.get_many(db=db, ids=artifact_ids)) == set(artifact_ids)
        (call,) = workflow_recorder.calls
        assert call["workflow"] == REQUEST_ARTIFACT_DEFINITION_GENERATE
        retry = call["parameters"]["model"]
        assert retry == RequestArtifactDefinitionGenerate(
            artifact_definition_id=definition.id,
            artifact_definition_name=DEFINITION_NAME,
            branch=default_branch.name,
            cleanup_only=True,
        )

        workflow_recorder.reset()
        await generate_request_artifact_definition(model=retry, context=context)

        assert set(await NodeManager.get_many(db=db, ids=artifact_ids)) == {artifact_by_device[returning_device_id]}
        assert workflow_recorder.calls == []

    async def test_deletion_is_not_requested_again_when_the_merge_fails(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        transform_id: str,
        context: InfrahubContext,
        merge_write_blocker: MergeWriteBlocker,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        group = await self._create_group(db, name="merge-failed")
        definition = await self._create_definition(db, name="merge-failed", group=group, transform_id=transform_id)
        artifact_by_device = await self._create_stale_artifacts(db, definition=definition, count=1)
        artifact_ids = list(artifact_by_device.values())
        await merge_write_blocker.set(branch=MERGING_BRANCH, state=MergeProtectionState.MERGING)
        sleep = MergeDuringSleep(db=db, merge_write_blocker=merge_write_blocker, group_id=group.id, failed=True)

        await self._clean(
            client,
            artifact_ids=artifact_ids,
            definition=definition,
            branch=default_branch.name,
            context=context,
            workflow=workflow_recorder,
            sleep=sleep,
        )

        assert sleep.calls == 1
        assert workflow_recorder.calls == []
        assert set(await NodeManager.get_many(db=db, ids=artifact_ids)) == set(artifact_ids)

    async def test_deletion_on_the_branch_being_merged_does_not_wait(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        transform_id: str,
        context: InfrahubContext,
        merge_write_blocker: MergeWriteBlocker,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        """A branch stays read-only after its own merge, so its artifacts can no longer be deleted."""
        group = await self._create_group(db, name="source-branch")
        definition = await self._create_definition(db, name="source-branch", group=group, transform_id=transform_id)
        branch = await create_branch(branch_name="being-merged", db=db)
        artifact_by_device = await self._create_stale_artifacts(db, definition=definition, count=1, branch=branch)
        await merge_write_blocker.set(branch=branch.name, state=MergeProtectionState.MERGING)
        sleep = MergeDuringSleep(db=db, merge_write_blocker=merge_write_blocker, group_id=group.id)

        await self._clean(
            client,
            artifact_ids=list(artifact_by_device.values()),
            definition=definition,
            branch=branch.name,
            context=context,
            workflow=workflow_recorder,
            sleep=sleep,
        )

        assert sleep.calls == 0
        assert workflow_recorder.calls == []

    async def test_deletion_that_fails_for_another_reason_does_not_stop_the_others(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch: Branch,
        transform_id: str,
        context: InfrahubContext,
        merge_write_blocker: MergeWriteBlocker,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        """An artifact that another run deleted in the meantime fails, and the next one is still deleted."""
        group = await self._create_group(db, name="already-deleted")
        definition = await self._create_definition(db, name="already-deleted", group=group, transform_id=transform_id)
        artifact_by_device = await self._create_stale_artifacts(db, definition=definition, count=2)
        artifact_ids = list(artifact_by_device.values())
        artifacts = await client.filters(
            kind=CoreArtifact, ids=artifact_ids, include=["object"], branch=default_branch.name
        )
        already_deleted = await NodeManager.get_one(db=db, id=artifacts[0].id, raise_on_error=True)
        await already_deleted.delete(db=db)
        sleep = MergeDuringSleep(db=db, merge_write_blocker=merge_write_blocker, group_id=group.id)
        cleaner = StaleArtifactCleaner(
            merge_waiter=MergeWriteBlockWaiter(merge_write_blocker=merge_write_blocker, sleep=sleep, log=LOG),
            workflow=workflow_recorder,
            log=LOG,
        )

        await cleaner.clean(
            artifacts=artifacts,
            request=RequestArtifactDefinitionGenerate(
                artifact_definition_id=definition.id,
                artifact_definition_name=DEFINITION_NAME,
                branch=default_branch.name,
            ),
            context=context,
        )

        assert await NodeManager.get_many(db=db, ids=artifact_ids) == {}
        assert sleep.calls == 0
        assert workflow_recorder.calls == []
