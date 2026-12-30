from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk import Config, InfrahubClient

from infrahub import config, lock
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.checks.models import CheckDefinitionRunSource, RequestCheckDefinitionRun
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import InfrahubKind
from infrahub.core.diff.summary_cache import DiffSummaryCache
from infrahub.core.diff.summary_serializer import DiffSummarySerializer
from infrahub.core.merge.regeneration_barrier import NarrowedHoldCache, RegenerationBarrier
from infrahub.core.merge.regeneration_dispatcher import PostMergeRegenerationDispatcher
from infrahub.core.merge.selective_regen.generator_output import GeneratorCascadeOutput
from infrahub.core.merge.selective_regen.orchestrator import build_merge_selective_regeneration
from infrahub.core.node import Node
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.git.writeback.constants import NARROWED_HOLD_MAX_BYTES, NARROWED_HOLD_TTL_SECONDS
from infrahub.git.writeback.store import WritebackIntentStore
from infrahub.server import app
from infrahub.workers.dependencies import build_client
from infrahub.workflows.catalogue import REQUEST_CHECK_DEFINITION_RUN, TRIGGER_CHECK_DEFINITION_RUN
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema import load_schema
from tests.helpers.test_app import TestInfrahubAppWithoutLocalWorkflow
from tests.helpers.workflow_override import override_workflow

from .conftest import make_node_diff

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Generator

    from fast_depends import Provider
    from infrahub_sdk.diff import NodeDiff

    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices
    from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
    from tests.adapters.cache import MemoryCache
    from tests.adapters.message_bus import BusSimulator
    from tests.helpers.test_client import InfrahubTestClient

DIFF_CACHE_KEY = "merge-selective-checks-diff"
SELECTOR_LOGGER = "test.merge_selective_checks"

CHECK_SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(
            name="CheckedDevice",
            namespace="Test",
            default_filter="name__value",
            display_label="name__value",
            uniqueness_constraints=[["name__value"]],
            attributes=[
                AttributeSchema(name="name", kind="Text", unique=True),
                AttributeSchema(name="color", kind="Text", optional=True),
            ],
        )
    ]
)

DEVICE_QUERY = """
query GetCheckedDevice($name: String!) {
    TestCheckedDevice(name__value: $name) {
        edges { node { name { value } } }
    }
}
"""


class _NoGeneratorOutput:
    """The merge runs no generator, so no generator output is ever captured."""

    async def capture(self, *, since: Timestamp, generator_definition_names: list[str]) -> list[NodeDiff]:
        return []


class TestMergeSelectiveCheckSelection(TestInfrahubAppWithoutLocalWorkflow):
    """The post-merge dispatcher selects the check definitions and members a merge diff touches, against a live graph."""

    @pytest.fixture(scope="class", autouse=True)
    async def workflow_recorder(
        self,
        service: InfrahubServices,
        dependency_provider: Provider,
    ) -> AsyncGenerator[WorkflowRecorder]:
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
        bus_simulator: BusSimulator,
        service: InfrahubServices,
        dependency_provider: Provider,
    ) -> AsyncGenerator[InfrahubClient]:
        sdk_client = InfrahubClient(
            config=Config(
                api_token=api_admin_token,
                requester=test_client.async_request,
                sync_requester=test_client.sync_request,
                schema_converge_timeout=5,
            )
        )
        original_client = service._client
        service._client = sdk_client
        try:
            with override_dependency(build_client, lambda: sdk_client, dependency_provider=dependency_provider):
                yield sdk_client
        finally:
            service._client = original_client

    @pytest.fixture(autouse=True)
    def clear_recorder(self, workflow_recorder: WorkflowRecorder) -> None:
        workflow_recorder.reset()

    @pytest.fixture
    def selective_execution(self) -> Generator[None]:
        original = config.SETTINGS.main.selective_execution_after_merge
        config.SETTINGS.main.selective_execution_after_merge = True
        yield
        config.SETTINGS.main.selective_execution_after_merge = original

    @pytest.fixture
    def full_execution(self) -> Generator[None]:
        original = config.SETTINGS.main.selective_execution_after_merge
        config.SETTINGS.main.selective_execution_after_merge = False
        yield
        config.SETTINGS.main.selective_execution_after_merge = original

    @pytest.fixture(scope="class")
    async def dataset(self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient) -> dict[str, Any]:
        await load_schema(db=db, schema=CHECK_SCHEMA, update_db=True)

        devices: dict[str, Node] = {}
        for name in ("dev1", "dev2"):
            device = await Node.init(db=db, schema="TestCheckedDevice")
            await device.new(db=db, name=name, color="red")
            await device.save(db=db)
            devices[name] = device

        repository = await Node.init(db=db, schema=InfrahubKind.REPOSITORY)
        await repository.new(
            db=db, name="merge-selective-checks", location="https://github.com/test/merge-selective-checks.git"
        )
        await repository.save(db=db)

        query = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERY)
        await query.new(db=db, name="GetCheckedDevice", query=DEVICE_QUERY)
        await query.save(db=db)

        group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
        await group.new(db=db, name="checked-devices", members=list(devices.values()))
        await group.save(db=db)

        with_query = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
        await with_query.new(
            db=db,
            name="device-check",
            repository=repository,
            query=query,
            targets=group,
            file_path="checks/device.py",
            class_name="DeviceCheck",
            parameters={"name": "name__value"},
            fingerprint="device-check-fingerprint",
            dependencies=["checks/device.py"],
            dependencies_complete=True,
        )
        await with_query.save(db=db)

        without_query = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
        await without_query.new(
            db=db,
            name="check-without-query",
            repository=repository,
            targets=group,
            file_path="checks/no_query.py",
            class_name="NoQueryCheck",
            fingerprint="check-without-query-fingerprint",
            dependencies=["checks/no_query.py"],
            dependencies_complete=True,
        )
        await without_query.save(db=db)

        # Each member's check instance subscribes to the query group of its own member, as a check run leaves it.
        for name, device in devices.items():
            instance = await Node.init(db=db, schema=InfrahubKind.CHECKINSTANCE)
            await instance.new(db=db, name=f"device-check {name}", definition=with_query, object=device)
            await instance.save(db=db)
            query_group = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERYGROUP)
            await query_group.new(
                db=db, name=f"device-check-{name}", query=query, members=[device], subscribers=[instance]
            )
            await query_group.save(db=db)

        return {
            "device1_id": devices["dev1"].id,
            "repository_id": repository.id,
            "check_definition_id": with_query.id,
        }

    def _dispatcher(
        self,
        *,
        db: InfrahubDatabase,
        default_branch: Branch,
        memory_cache: MemoryCache,
        client: InfrahubClient,
        workflow_recorder: WorkflowRecorder,
    ) -> PostMergeRegenerationDispatcher:
        log = logging.getLogger(SELECTOR_LOGGER)
        return PostMergeRegenerationDispatcher(
            workflow=workflow_recorder,
            planner=build_merge_selective_regeneration(
                db=db, client=client, log=log, generator_output=GeneratorCascadeOutput(capturer=_NoGeneratorOutput())
            ),
            summary_cache=DiffSummaryCache(
                cache=memory_cache, serializer=DiffSummarySerializer(), key_namespace="branch_merge"
            ),
            barrier=RegenerationBarrier(
                state=WritebackIntentStore(
                    db=db,
                    lock_registry=lock.registry,
                    default_branch=default_branch,
                    clock=lambda: datetime.now(tz=UTC),
                ),
                narrowed=NarrowedHoldCache(
                    cache=memory_cache, ttl_seconds=NARROWED_HOLD_TTL_SECONDS, max_bytes=NARROWED_HOLD_MAX_BYTES
                ),
                default_branch_name=default_branch.name,
                sleep=asyncio.sleep,
            ),
            log=log,
        )

    async def _dispatch_member_change(
        self,
        *,
        db: InfrahubDatabase,
        dataset: dict[str, Any],
        default_branch: Branch,
        admin_account: CoreAccount,
        memory_cache: MemoryCache,
        client: InfrahubClient,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        await DiffSummaryCache(
            cache=memory_cache, serializer=DiffSummarySerializer(), key_namespace="branch_merge"
        ).set(
            diff_id=DIFF_CACHE_KEY,
            diff_summary=[make_node_diff(dataset["device1_id"], "TestCheckedDevice", default_branch.name, ["name"])],
        )
        dispatcher = self._dispatcher(
            db=db,
            default_branch=default_branch,
            memory_cache=memory_cache,
            client=client,
            workflow_recorder=workflow_recorder,
        )
        await dispatcher.dispatch(
            context=InfrahubContext(
                branch=BranchContext(name=default_branch.name),
                account=AccountSession(account_id=admin_account.id, auth_type=AuthType.API),
            ),
            target_branch=default_branch.name,
            merge_diff_cache_key=DIFF_CACHE_KEY,
            releasing=None,
        )

    async def test_a_change_to_one_member_runs_the_check_definition_for_that_member_only(
        self,
        db: InfrahubDatabase,
        dataset: dict[str, Any],
        default_branch: Branch,
        admin_account: CoreAccount,
        memory_cache: MemoryCache,
        client: InfrahubClient,
        workflow_recorder: WorkflowRecorder,
        selective_execution: None,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        with caplog.at_level(logging.INFO, logger=SELECTOR_LOGGER):
            await self._dispatch_member_change(
                db=db,
                dataset=dataset,
                default_branch=default_branch,
                admin_account=admin_account,
                memory_cache=memory_cache,
                client=client,
                workflow_recorder=workflow_recorder,
            )

        assert [
            call["parameters"] for call in workflow_recorder.get_submit_calls_for(REQUEST_CHECK_DEFINITION_RUN)
        ] == [
            {
                "model": RequestCheckDefinitionRun(
                    branch=default_branch.name,
                    check_definition_id=dataset["check_definition_id"],
                    repository_id=dataset["repository_id"],
                    target_members=[dataset["device1_id"]],
                    source=CheckDefinitionRunSource.MERGE,
                )
            }
        ]
        assert workflow_recorder.get_submit_calls_for(TRIGGER_CHECK_DEFINITION_RUN) == []
        skipped = [
            record.getMessage()
            for record in caplog.records
            if record.name == SELECTOR_LOGGER and "has no query" in record.getMessage()
        ]
        assert skipped == ["Skipped the check definition check-without-query because it has no query"]

    async def test_a_merge_with_selective_execution_disabled_runs_every_check_definition(
        self,
        db: InfrahubDatabase,
        dataset: dict[str, Any],
        default_branch: Branch,
        admin_account: CoreAccount,
        memory_cache: MemoryCache,
        client: InfrahubClient,
        workflow_recorder: WorkflowRecorder,
        full_execution: None,
    ) -> None:
        await self._dispatch_member_change(
            db=db,
            dataset=dataset,
            default_branch=default_branch,
            admin_account=admin_account,
            memory_cache=memory_cache,
            client=client,
            workflow_recorder=workflow_recorder,
        )

        assert [
            call["parameters"] for call in workflow_recorder.get_submit_calls_for(TRIGGER_CHECK_DEFINITION_RUN)
        ] == [{"branch": default_branch.name, "source": CheckDefinitionRunSource.MERGE}]
        assert workflow_recorder.get_submit_calls_for(REQUEST_CHECK_DEFINITION_RUN) == []
