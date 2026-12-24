import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, AsyncGenerator, Generator

import pytest
from fast_depends import Provider
from fast_depends import dependency_provider as provider
from infrahub_sdk import Config, InfrahubClient
from infrahub_sdk.uuidt import UUIDT
from prefect.client.orchestration import PrefectClient

if TYPE_CHECKING:
    from prefect.events.schemas.events import Event

from infrahub import config
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.initialization import (
    create_account,
    create_default_account_groups,
    create_default_branch,
    create_global_branch,
    create_no_owner_vertex,
    create_root_node,
    initialization,
)
from infrahub.core.protocols import CoreAccount
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.utils import delete_all_nodes
from infrahub.database import InfrahubDatabase
from infrahub.server import app, lifespan
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from infrahub.workers.dependencies import (
    build_cache,
    build_client,
    build_database,
    build_message_bus,
    clear_singletons,
)
from tests.adapters.cache import MemoryCache
from tests.adapters.message_bus import BusSimulator
from tests.adapters.workflow import HoldingWorkflowExecution
from tests.helpers.constants import PREFECT_EVENT_WAIT_SECONDS
from tests.helpers.dependency_override import override_dependency
from tests.helpers.diagnostics import dump_event_loop_closed_diagnostic
from tests.helpers.events import query_events_by_name
from tests.helpers.lock_registry import lock_registry_restored
from tests.helpers.schema_cache import install_processed_core_schema_branch, install_processed_internal_schema_branch
from tests.helpers.task_manager import setup_task_manager_once
from tests.helpers.workflow_override import override_workflow

from .test_client import InfrahubTestClient


class TestInfrahub:
    default_services: InfrahubServices

    @pytest.fixture(scope="class")
    def local_storage_dir(self, tmpdir_factory: pytest.TempdirFactory) -> Path:
        storage_dir = Path(tmpdir_factory.getbasetemp().strpath) / "storage"
        storage_dir.mkdir(parents=True, exist_ok=True)

        config.SETTINGS.storage.driver = config.StorageDriver.FileSystemStorage
        config.SETTINGS.storage.local.path_ = storage_dir

        return storage_dir

    @pytest.fixture(scope="class")
    async def default_branch(self, local_storage_dir: Path, db: InfrahubDatabase) -> Branch:
        registry.delete_all()
        await delete_all_nodes(db=db)
        await create_root_node(db=db)
        await create_no_owner_vertex(db=db)
        branch = await create_default_branch(db=db)
        await create_global_branch(db=db)
        registry.schema = SchemaManager()
        return branch


class TestInfrahubAppBase(TestInfrahub):
    @pytest.fixture(scope="class")
    def api_admin_token(self) -> str:
        return str(UUIDT())

    @pytest.fixture(scope="class")
    def api_bot_token(self) -> str:
        return str(UUIDT())

    @pytest.fixture(scope="class")
    def api_unprivileged_token(self) -> str:
        return str(UUIDT())

    @pytest.fixture(scope="class")
    def dependency_provider(self) -> Provider:
        return provider

    @pytest.fixture(scope="class")
    async def bus_simulator(self, db: InfrahubDatabase, dependency_provider: Provider) -> AsyncGenerator[BusSimulator]:
        # Creating another service object to get service correctly initialized is a hack.
        # We should either reuse `service` fixture (leading to circular fixture dependencies issue atm),
        # or ideally properly patch production code responsible for Bus instantiation instead
        original = config.OVERRIDE.message_bus
        bus = BusSimulator()
        _ = await InfrahubServices.new(database=db, workflow=WorkflowLocalExecution(), message_bus=bus)
        config.OVERRIDE.message_bus = bus
        try:
            with override_dependency(build_message_bus, lambda: bus, dependency_provider=dependency_provider):
                yield bus
        finally:
            config.OVERRIDE.message_bus = original

    @pytest.fixture(scope="class")
    async def memory_cache(self, db: InfrahubDatabase, dependency_provider: Provider) -> AsyncGenerator[MemoryCache]:
        original = config.OVERRIDE.cache
        cache = MemoryCache()
        config.OVERRIDE.cache = cache
        try:
            with override_dependency(build_cache, lambda: cache, dependency_provider=dependency_provider):
                yield cache
        finally:
            config.OVERRIDE.cache = original

    @pytest.fixture(scope="class")
    async def register_internal_schema(self, db: InfrahubDatabase, default_branch: Branch) -> SchemaBranch:
        schema_branch = install_processed_internal_schema_branch(branch_name=default_branch.name)
        default_branch.update_schema_hash()
        await default_branch.save(db=db)
        return schema_branch

    @pytest.fixture(scope="class")
    async def register_core_schema(
        self, db: InfrahubDatabase, default_branch: Branch, register_internal_schema: SchemaBranch
    ) -> SchemaBranch:
        schema_branch = install_processed_core_schema_branch(branch_name=default_branch.name)
        default_branch.update_schema_hash()
        await default_branch.save(db=db)
        return schema_branch

    @pytest.fixture(scope="class")
    async def test_client(
        self,
        request: pytest.FixtureRequest,
        dependency_provider: Provider,
        db: InfrahubDatabase,
        db_class: InfrahubDatabase,
        initialize_registry: None,
        redis: dict[int, int] | None,
    ) -> AsyncGenerator[InfrahubTestClient]:
        # NOTE 1: lifespan call emits an ERROR because it calls registry-webhook-config-refresh flow within a local worker
        # while services.service.client is not set. There might be a design issue here: a client is needed while
        # the app is being initialized.
        # NOTE 2: FastAPI does not have an asynchronous TestClient, thus we rely on httpx.AsyncClient which does not trigger
        # lifespan events (see https://fastapi.tiangolo.com/advanced/async-tests/#in-detail).
        async def _db(singleton: bool = True) -> InfrahubDatabase:
            return db_class

        # Each class gets its own db_class with its own driver, and lifespan shutdown
        # closes that driver. Cached singletons (notably the InfrahubComponent) hold
        # references to the driver; drop them before and after, so neither this class
        # nor a later test reuses a closed driver.
        clear_singletons()

        with (
            lock_registry_restored(),
            override_dependency(build_database, _db, dependency_provider=dependency_provider),
        ):
            try:
                async with lifespan(app):
                    yield InfrahubTestClient(app=app, base_url="http://testserver")
            except RuntimeError as exc:
                # If the fixture teardown hits the "Event loop is closed"
                # race dump the pool state so CI logs have something to correlate with.
                if "Event loop is closed" in str(exc):
                    dump_event_loop_closed_diagnostic(getattr(request.node, "nodeid", "<unknown>"), exc)
                raise
            finally:
                clear_singletons()

    @pytest.fixture(scope="class")
    async def client(
        self,
        test_client: InfrahubTestClient,
        api_admin_token: str,
        bus_simulator: BusSimulator,
        service: InfrahubServices,
        dependency_provider: Provider,
    ) -> AsyncGenerator[InfrahubClient]:
        config = Config(
            api_token=api_admin_token,
            requester=test_client.async_request,
            sync_requester=test_client.sync_request,
            schema_converge_timeout=5,
        )

        sdk_client = InfrahubClient(config=config)

        # Some tests rely on infrahub worker which runs locally during testing. Thus, code supposed to run
        # on worker rely on server's `services.service`, which is not initialized with a client,
        # instead of the worker one. Thus, we temporarily set `services.service.client`
        # here to mock worker's `services.service`.
        assert isinstance(service.workflow, WorkflowLocalExecution), (
            "These tests are currently meant to run with a local worker"
        )

        service._client = sdk_client
        with override_dependency(build_client, lambda: sdk_client, dependency_provider=dependency_provider):
            yield sdk_client

    @pytest.fixture(scope="class")
    async def bot_client(
        self,
        test_client: InfrahubTestClient,
        api_bot_token: str,
        bus_simulator: BusSimulator,
        service: InfrahubServices,
        dependency_provider: Provider,
    ) -> InfrahubClient:
        """Similar to `client` fixture but using bot account credentials.

        The reason for having this fixture is to be able to differentiate actions performed by
        admin user vs another user in tests.
        """
        config = Config(
            api_token=api_bot_token,
            requester=test_client.async_request,
            sync_requester=test_client.sync_request,
            schema_converge_timeout=5,
        )

        return InfrahubClient(config=config)

    @pytest.fixture(scope="class")
    async def unprivileged_client(
        self,
        test_client: InfrahubTestClient,
        api_unprivileged_token: str,
        bus_simulator: BusSimulator,
        service: InfrahubServices,
        dependency_provider: Provider,
    ) -> InfrahubClient:
        config = Config(
            api_token=api_unprivileged_token,
            requester=test_client.async_request,
            sync_requester=test_client.sync_request,
            schema_converge_timeout=5,
        )

        return InfrahubClient(config=config)

    @pytest.fixture(scope="class")
    async def admin_account(
        self,
        db: InfrahubDatabase,
        register_core_schema: SchemaBranch,
        bus_simulator: BusSimulator,
        api_admin_token: str,
    ) -> CoreAccount:
        return await create_account(
            db=db, name="admin", password=config.SETTINGS.initial.admin_password, token_value=api_admin_token
        )

    @pytest.fixture(scope="class")
    async def bot_account(
        self,
        db: InfrahubDatabase,
        register_core_schema: SchemaBranch,
        bus_simulator: BusSimulator,
        api_bot_token: str,
    ) -> CoreAccount:
        return await create_account(
            db=db, name="infrahub-bot", password=config.SETTINGS.initial.admin_password, token_value=api_bot_token
        )

    @pytest.fixture(scope="class")
    async def initialize_registry(
        self,
        db: InfrahubDatabase,
        register_core_schema: SchemaBranch,
        bus_simulator: BusSimulator,
        admin_account: CoreAccount,
        bot_account: CoreAccount,
        api_unprivileged_token: str,
    ) -> None:
        unprivileged_account = await create_account(
            db=db, name="unprivileged", password="testing_unprivileged_password", token_value=api_unprivileged_token
        )

        await create_default_account_groups(
            db=db, admin_accounts=[admin_account, bot_account], accounts=[unprivileged_account]
        )

        # GraphQL schema entries are keyed by schema content hash and evicted when a branch's schema
        # changes, so the core schema is reused across test classes instead of cleared and rebuilt.
        await initialization(db=db)

    async def assert_event(self, prefect_client: PrefectClient, event_name: str, resource_id: str) -> None:
        events: list[Event] = []
        for _ in range(PREFECT_EVENT_WAIT_SECONDS):
            events = await query_events_by_name(client=prefect_client, event_name=event_name, resource_id=resource_id)
            if len(events) == 1:
                return
            if len(events) > 1:
                # Events are append-only, an over-count can never converge back to 1.
                break
            await asyncio.sleep(1)

        pytest.fail(
            f"expected exactly 1 prefect event '{event_name}' for resource '{resource_id}', found {len(events)}"
        )


class TestInfrahubApp(TestInfrahubAppBase):
    @pytest.fixture(scope="class", autouse=True)
    async def workflow_local(
        self, prefect: Generator[str], dependency_provider: Provider
    ) -> AsyncGenerator[WorkflowLocalExecution]:
        workflow = WorkflowLocalExecution()
        await setup_task_manager_once()
        with override_workflow(workflow, dependency_provider=dependency_provider):
            yield workflow

    @pytest.fixture(scope="class", autouse=True)
    async def service(
        self, workflow_local: WorkflowLocalExecution, test_client: InfrahubTestClient
    ) -> InfrahubServices:
        return app.state.service


class TestInfrahubAppHoldingWorkflows(TestInfrahubApp):
    """Runs submitted workflows in process, except those a test holds to run them in an order of its own."""

    @pytest.fixture(scope="class", autouse=True)
    async def workflow_local(
        self, prefect: Generator[str], dependency_provider: Provider
    ) -> AsyncGenerator[HoldingWorkflowExecution]:
        workflow = HoldingWorkflowExecution()
        await setup_task_manager_once()
        with override_workflow(workflow, dependency_provider=dependency_provider):
            yield workflow


class TestInfrahubAppWithoutLocalWorkflow(TestInfrahubAppBase):
    @pytest.fixture(scope="class")
    async def workflow_local(
        self, prefect: Generator[str], dependency_provider: Provider
    ) -> AsyncGenerator[WorkflowLocalExecution]:
        workflow = WorkflowLocalExecution()
        await setup_task_manager_once()
        with override_workflow(workflow, dependency_provider=dependency_provider):
            yield workflow

    @pytest.fixture(scope="class")
    async def service(self, test_client: InfrahubTestClient) -> InfrahubServices:
        return app.state.service
