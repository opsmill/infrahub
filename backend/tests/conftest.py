import asyncio
import importlib
import logging
import os
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, AsyncGenerator, Generator, TypeVar

import pytest
import pytest_asyncio
import ujson
from fast_depends import Provider
from fast_depends import dependency_provider as provider
from infrahub_sdk import Config, InfrahubClient
from infrahub_sdk.branch import BranchData
from infrahub_sdk.uuidt import UUIDT
from neo4j import GraphDatabase
from neo4j.exceptions import ServiceUnavailable
from testcontainers.core.container import DockerContainer
from testcontainers.core.waiting_utils import wait_for_logs

from infrahub import config, lock
from infrahub.config import load_and_exit
from infrahub.constants.database import Neo4jRuntime
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import BranchSupportType, InfrahubKind, RelationshipCardinality, RelationshipDirection
from infrahub.core.initialization import (
    add_indexes,
    create_branch,
    create_default_branch,
    create_global_branch,
    create_ipam_namespace,
    create_no_owner_vertex,
    create_root_node,
)
from infrahub.core.node import Node
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.attribute_schema import AttributeSchema
from infrahub.core.schema.definitions.core import (
    core_account_token,
    core_generic_account,
    core_profile_schema_definition,
    core_refresh_token,
    internal_external_identity,
)
from infrahub.core.schema.definitions.core.propose_change import core_proposed_change
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.node_schema import NodeSchema
from infrahub.core.schema.relationship_schema import RelationshipSchema
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.utils import delete_all_nodes
from infrahub.database import InfrahubDatabase, load_signal_registry
from infrahub.database.load_signal import ReferenceQueryLoadTracker
from infrahub.git import InfrahubRepository
from infrahub.graphql.manager import registry as graphql_registry
from infrahub.lock import initialize_lock
from infrahub.menu.constants import DEFAULT_MENU
from infrahub.menu.models import MenuItemDefinition, MenuSection
from infrahub.message_bus import InfrahubMessage, InfrahubResponse
from infrahub.message_bus.types import MessageTTL
from infrahub.permissions import LocalPermissionBackend
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.services import InfrahubServices
from infrahub.services.adapters.message_bus import InfrahubMessageBus
from infrahub.workers.dependencies import build_change_check, build_database, get_database
from tests.adapters.lock import LockTimeline, RecordingLockRegistry, install_recording_lock_registry
from tests.adapters.log import FakeLogger
from tests.adapters.message_bus import BusRecorder, BusSimulator
from tests.helpers.constants import (
    INFRAHUB_USE_TEST_CONTAINERS,
    LOCK_WAIT_TIMEOUT_SECONDS,
    NEO4J_IMAGE,
    PORT_BOLT_NEO4J,
    PORT_CLIENT_RABBITMQ,
    PORT_HTTP_NEO4J,
    PORT_HTTP_RABBITMQ,
    PORT_MEMGRAPH,
    PORT_PREFECT,
    PORT_REDIS,
    REDIS_IMAGE,
)
from tests.helpers.dependency_override import override_dependency
from tests.helpers.diagnostics import install_redis_loop_diagnostics, register_known_loop
from tests.helpers.file_repo import FileRepo
from tests.helpers.git import clone_repository
from tests.helpers.grace_period import pinned_grace_period
from tests.helpers.planner_statistics import statistics_refreshed_after_core_schema_writes
from tests.helpers.prefect_services import prefect_api_target
from tests.helpers.schema_cache import install_processed_core_schema_branch, install_processed_internal_schema_branch
from tests.helpers.test_client import dummy_async_request
from tests.helpers.utils import get_exposed_port, start_neo4j_container, start_prefect_server_container

ResponseClass = TypeVar("ResponseClass")
DEFAULT_TESTING_LOG_LEVEL = "WARNING"

pytest.register_assert_rewrite("tests.db_snapshot")
pytest.register_assert_rewrite("tests.helpers.agnostic_edges")

graphql_registry.clear_cache()


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--neo4j", action="store_true", dest="neo4j", default=False, help="enable neo4j tests")


# Sets the test log level before pytest-codspeed >= 5.1 lowers the root logger level to the level its telemetry run exports.
@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    markexpr = getattr(config.option, "markexpr", "")

    if not markexpr:
        markexpr = "not neo4j"
    else:
        markexpr = f"not neo4j and ({markexpr})"

    if not config.option.neo4j:
        config.option.markexpr = markexpr

    log_level = config.option.log_level
    log_level = log_level if log_level is not None else DEFAULT_TESTING_LOG_LEVEL

    # We can't control logging through INFRAHUB_LOG_LEVEL and PREFECT_LOGGING_LEVEL here
    # because logging configuration has already been setup when `log.py` is imported,
    # thus we directly set level of corresponding loggers.
    logging.getLogger().setLevel(log_level)  # root logger
    logging.getLogger("prefect").setLevel(log_level)  # prefect logger


@pytest.fixture(scope="session", autouse=True)
def _install_redis_loop_diagnostics() -> None:
    # This fixture should be deleted once the flakiness is gone
    install_redis_loop_diagnostics()


@pytest_asyncio.fixture(scope="session", autouse=True, loop_scope="session")
async def _register_pytest_session_loop() -> None:
    # This fixture should be deleted once the flakiness is gone
    register_known_loop("pytest-session", asyncio.get_running_loop())


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    pytest_asyncio_tests = (item for item in items if pytest_asyncio.is_async_test(item))
    session_scope_marker = pytest.mark.asyncio(loop_scope="session")
    for async_test in pytest_asyncio_tests:
        async_test.add_marker(session_scope_marker, append=False)


@pytest.fixture
def dependency_provider() -> Provider:
    return provider


@pytest.fixture(scope="class")
def dependency_provider_scope_class() -> Provider:
    return provider


@pytest.fixture
def community_change_check(dependency_provider: Provider) -> Generator[ChangeCheckCommunity]:
    """Use the Community change check in a test that asserts its rules, also in a process that replaces it."""
    change_check = ChangeCheckCommunity()
    with override_dependency(build_change_check, lambda: change_check, dependency_provider=dependency_provider):
        yield change_check


@pytest.fixture
def import_every_remote_branch() -> Generator[None]:
    original = config.SETTINGS.git.import_sync_branch_names
    config.SETTINGS.git.import_sync_branch_names = []
    yield
    config.SETTINGS.git.import_sync_branch_names = original


@pytest.fixture(autouse=True)
def _dependency_overrides_are_restored() -> Generator[None]:
    """Fail the test that leaves a dependency override behind, and put the provider back."""
    overrides_before = dict(provider.overrides)
    workflow_before = config.OVERRIDE.workflow
    yield
    # Identity, not key presence: re-pointing an entry that a wider-scoped fixture owns leaves the
    # key in place and would otherwise pass unnoticed.
    changed = sorted(
        getattr(key, "__name__", repr(key))
        for key in provider.overrides.keys() | overrides_before.keys()
        if provider.overrides.get(key) is not overrides_before.get(key)
    )
    workflow_changed = config.OVERRIDE.workflow is not workflow_before
    if not changed and not workflow_changed:
        return
    provider.overrides.clear()
    provider.overrides.update(overrides_before)
    config.OVERRIDE.workflow = workflow_before
    pytest.fail(
        f"the test left dependency overrides behind (put back now): provider={changed}, "
        f"config.OVERRIDE.workflow changed={workflow_changed}"
    )


@pytest.fixture(scope="module")
async def db(
    neo4j: dict[int, int] | None, memgraph: dict[int, int] | None, reload_settings_before_each_module: None
) -> AsyncGenerator[InfrahubDatabase]:
    if INFRAHUB_USE_TEST_CONTAINERS:
        config.SETTINGS.database.address = "localhost"
        if neo4j is not None:
            config.SETTINGS.database.port = neo4j[PORT_BOLT_NEO4J]
        else:
            assert memgraph is not None
            config.SETTINGS.database.port = memgraph[PORT_MEMGRAPH]

    async def _db(singleton: bool = True) -> InfrahubDatabase:
        return await build_database(singleton=False)

    with override_dependency(build_database, _db, dependency_provider=provider):
        driver = await get_database()
        await add_indexes(db=driver)
        try:
            yield driver
        finally:
            await driver.close()


@pytest.fixture(scope="class")
async def db_class() -> InfrahubDatabase:
    return await build_database(singleton=False)


@pytest.fixture
async def empty_database(db: InfrahubDatabase) -> None:
    await do_empty_database(db=db)


@pytest.fixture(scope="class")
async def empty_database_scope_class(db: InfrahubDatabase) -> None:
    await do_empty_database(db=db)


async def do_empty_database(db: InfrahubDatabase) -> None:
    await delete_all_nodes(db=db)
    await create_root_node(db=db)
    await create_no_owner_vertex(db=db)


@pytest.fixture
async def reset_registry(db: InfrahubDatabase) -> None:
    await do_reset_registry(db=db)


@pytest.fixture(scope="class")
async def reset_registry_scope_class(db: InfrahubDatabase) -> None:
    await do_reset_registry(db=db)


async def do_reset_registry(db: InfrahubDatabase) -> None:
    registry.delete_all()


@pytest.fixture
async def default_branch(
    reset_registry: None, local_storage_dir: Path, empty_database: None, db: InfrahubDatabase
) -> Branch:
    return await do_default_branch(db=db)


@pytest.fixture(scope="class")
async def default_branch_scope_class(
    reset_registry_scope_class: None,
    local_storage_dir_scope_class: Path,
    empty_database_scope_class: None,
    db: InfrahubDatabase,
) -> Branch:
    return await do_default_branch(db=db)


async def do_default_branch(db: InfrahubDatabase) -> Branch:
    branch = await create_default_branch(db=db)
    await create_global_branch(db=db)
    registry.schema = SchemaManager()
    return branch


@pytest.fixture
def neo4j_runtime_parallel(db: InfrahubDatabase) -> Generator[None]:
    original_neo4j_runtime = db.default_neo4j_runtime
    db.default_neo4j_runtime = Neo4jRuntime.PARALLEL
    yield
    db.default_neo4j_runtime = original_neo4j_runtime


@pytest.fixture
async def default_ipnamespace(db: InfrahubDatabase, register_core_models_schema: SchemaBranch) -> Node | None:
    return await do_default_ipnamespace(db=db)


@pytest.fixture(scope="class")
async def default_ipnamespace_scope_class(
    db: InfrahubDatabase, register_core_models_schema_scope_class: SchemaBranch
) -> Node | None:
    return await do_default_ipnamespace(db=db)


async def do_default_ipnamespace(db: InfrahubDatabase) -> Node | None:
    if not registry._default_ipnamespace:
        ip_namespace = await create_ipam_namespace(db=db)
        registry.default_ipnamespace = ip_namespace.id
        return ip_namespace
    return None


@contextmanager
def _use_default_permission_backend() -> Generator[None, Any, Any]:
    previous_backends = registry.permission_backends
    registry.permission_backends = [LocalPermissionBackend()]
    try:
        yield
    finally:
        registry.permission_backends = previous_backends


@pytest.fixture
async def default_permission_backend() -> AsyncGenerator[None]:
    with _use_default_permission_backend():
        yield


@pytest.fixture(scope="class")
def default_permission_backend_scope_class() -> Generator[None, Any, Any]:
    with _use_default_permission_backend():
        yield


@pytest.fixture
def local_storage_dir(tmp_path: Path) -> Path:
    return do_local_storage_dir(tmp_path=tmp_path)


@pytest.fixture(scope="class")
def local_storage_dir_scope_class(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp_path = tmp_path_factory.mktemp("storage_class")
    return do_local_storage_dir(tmp_path=tmp_path)


def do_local_storage_dir(tmp_path: Path) -> Path:
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir()

    config.SETTINGS.storage.driver = config.StorageDriver.FileSystemStorage
    config.SETTINGS.storage.local.path_ = storage_dir

    return storage_dir


@pytest.fixture
async def register_internal_models_schema(default_branch: Branch) -> SchemaBranch:
    return await do_register_internal_models_schema(branch=default_branch)


@pytest.fixture(scope="class")
async def register_internal_models_schema_scope_class(default_branch_scope_class: Branch) -> SchemaBranch:
    return await do_register_internal_models_schema(branch=default_branch_scope_class)


async def do_register_internal_models_schema(branch: Branch) -> SchemaBranch:
    schema_branch = install_processed_internal_schema_branch(branch_name=branch.name)
    branch.update_schema_hash()
    return schema_branch


@pytest.fixture
async def register_core_models_schema(
    default_branch: Branch, register_internal_models_schema: SchemaBranch
) -> SchemaBranch:
    return await do_register_core_models_schema(branch=default_branch)


@pytest.fixture(scope="class")
async def register_core_models_schema_scope_class(
    default_branch_scope_class: Branch, register_internal_models_schema_scope_class: SchemaBranch
) -> SchemaBranch:
    return await do_register_core_models_schema(branch=default_branch_scope_class)


async def do_register_core_models_schema(branch: Branch) -> SchemaBranch:
    schema_branch = install_processed_core_schema_branch(branch_name=branch.name)
    branch.update_schema_hash()
    return schema_branch


def do_register_simplified_proposed_change_schema(branch: Branch) -> SchemaBranch:
    """Register a minimal CoreProposedChange schema with only the attributes needed for queries."""
    minimal_pc = NodeSchema(
        name=core_proposed_change.name,
        namespace=core_proposed_change.namespace,
        branch=core_proposed_change.branch,
        attributes=[
            attr for attr in core_proposed_change.attributes if attr.name in {"name", "source_branch", "state"}
        ],
    )
    schema = SchemaRoot(nodes=[minimal_pc])
    schema_branch = registry.schema.register_schema(schema=schema, branch=branch.name)
    branch.update_schema_hash()
    return schema_branch


@pytest.fixture
async def register_simplified_proposed_change_schema(default_branch: Branch) -> SchemaBranch:
    return do_register_simplified_proposed_change_schema(branch=default_branch)


@pytest.fixture(scope="session")
def neo4j_heap_size() -> str:
    """Heap size the test Neo4j container is started with, written the way Neo4j reports it back."""
    return "1.00GiB"


@pytest.fixture(scope="session")
def neo4j_pagecache_size() -> str:
    """Page cache size the test Neo4j container is started with, written the way Neo4j reports it back."""
    return "512.00MiB"


@pytest.fixture(scope="session")
def neo4j_query_planning_settings() -> dict[str, str]:
    """Settings that make Neo4j keep the plan of a query for the whole session.

    Tests empty and fill the graph many times a minute, so with its defaults Neo4j spends more time on planning
    the same queries again than on running them.
    """
    return {
        "NEO4J_dbms_cypher_min__replan__interval": "24h",
        "NEO4J_internal_cypher_expression__recompilation__limit": "0",
    }


@pytest.fixture(scope="session", autouse=True)
def refresh_statistics_after_core_schema_writes(neo4j_query_planning_settings: dict[str, str]) -> Generator[None]:
    """Keep a plan made for a nearly empty graph from reading the core schema for minutes later in the session."""
    if not neo4j_query_planning_settings:
        yield
        return
    with statistics_refreshed_after_core_schema_writes():
        yield


@pytest.fixture(scope="session")
def neo4j(
    load_settings_before_session: None,
    neo4j_heap_size: str,
    neo4j_pagecache_size: str,
    neo4j_query_planning_settings: dict[str, str],
) -> Generator[dict[int, int] | None]:
    if not INFRAHUB_USE_TEST_CONTAINERS or config.SETTINGS.database.db_type == "memgraph":
        yield None
        return

    # Bound neo4j memory: the image auto-sizes heap/pagecache from HOST memory, so with
    # several xdist workers the containers overcommit and get the host OOM-killed.
    container = start_neo4j_container(
        NEO4J_IMAGE,
        extra_env={
            "NEO4J_server_memory_heap_initial__size": neo4j_heap_size,
            "NEO4J_server_memory_heap_max__size": neo4j_heap_size,
            "NEO4J_server_memory_pagecache_size": neo4j_pagecache_size,
            **neo4j_query_planning_settings,
        },
    )

    try:
        yield {
            PORT_BOLT_NEO4J: get_exposed_port(container, PORT_BOLT_NEO4J),
            PORT_HTTP_NEO4J: get_exposed_port(container, PORT_HTTP_NEO4J),
        }
    finally:
        container.stop()


@pytest.fixture(scope="session")
def rabbitmq_container(load_settings_before_session: None) -> Generator[dict[int, int] | None]:
    # Started only for the tests that request the rabbitmq fixture: the default driver is redis.
    if not INFRAHUB_USE_TEST_CONTAINERS:
        yield None
        return

    container = (
        DockerContainer(image="rabbitmq:4.2.1-management")
        .with_env("RABBITMQ_DEFAULT_USER", "infrahub")
        .with_env("RABBITMQ_DEFAULT_PASS", "infrahub")
        .with_exposed_ports(PORT_CLIENT_RABBITMQ, PORT_HTTP_RABBITMQ)
    )

    container.start()
    wait_for_logs(container, "Server startup complete;")  # wait_container_is_ready does not seem to be enough

    try:
        yield {
            PORT_CLIENT_RABBITMQ: get_exposed_port(container, PORT_CLIENT_RABBITMQ),
            PORT_HTTP_RABBITMQ: get_exposed_port(container, PORT_HTTP_RABBITMQ),
        }
    finally:
        container.stop()


@pytest.fixture(scope="module")
def rabbitmq(
    rabbitmq_container: dict[int, int] | None, reload_settings_before_each_module: None
) -> dict[int, int] | None:
    # The broker settings default to the redis driver and to empty credentials, so a test that needs RabbitMQ
    # selects the driver and the credentials itself.
    config.SETTINGS.broker.driver = config.BrokerDriver.RabbitMQ
    if rabbitmq_container and INFRAHUB_USE_TEST_CONTAINERS:
        config.SETTINGS.broker.address = "localhost"
        config.SETTINGS.broker.port = rabbitmq_container[PORT_CLIENT_RABBITMQ]
        config.SETTINGS.broker.rabbitmq_http_port = rabbitmq_container[PORT_HTTP_RABBITMQ]
        config.SETTINGS.broker.username = "infrahub"
        config.SETTINGS.broker.password = "infrahub"
        return rabbitmq_container

    # A RabbitMQ that runs outside the tests, such as the one of the development stack, keeps the credentials
    # that the environment sets, and otherwise gets the user of the development stack.
    config.SETTINGS.broker.username = config.SETTINGS.broker.username or "infrahub"
    config.SETTINGS.broker.password = config.SETTINGS.broker.password or "infrahub"
    return None


# NOTE: This fixture needs to run before initialize_lock_fixture which is guaranteed to run after as it has a module scope.
@pytest.fixture(scope="session")
def redis_container(load_settings_before_session: None) -> Generator[dict[int, int] | None]:
    if not INFRAHUB_USE_TEST_CONTAINERS:
        yield None
        return

    container = DockerContainer(image=REDIS_IMAGE).with_exposed_ports(PORT_REDIS)

    container.start()
    wait_for_logs(container, "Ready to accept connections tcp")  # wait_container_is_ready does not seem to be enough

    try:
        yield {PORT_REDIS: get_exposed_port(container, PORT_REDIS)}
    finally:
        container.stop()


@pytest.fixture(scope="module")
def redis(redis_container: dict[int, int] | None, reload_settings_before_each_module: None) -> dict[int, int] | None:
    if redis_container and INFRAHUB_USE_TEST_CONTAINERS:
        config.SETTINGS.cache.address = "localhost"
        config.SETTINGS.cache.port = redis_container[PORT_REDIS]
        config.SETTINGS.cache.username = ""
        config.SETTINGS.cache.password = ""

        return redis_container

    return None


def wait_for_memgraph_ready(host: str, port: int, timeout: int = 15) -> bool:
    # Not retrieving host/port from config.SETTINGS here as they are set later in `db`fixture.
    URI = f"{config.SETTINGS.database.protocol}://{host}:{port}"

    start_time = time.time()

    with GraphDatabase.driver(URI) as client:
        while time.time() - start_time < timeout:
            try:
                client.verify_connectivity()
                return True
            except ServiceUnavailable:
                time.sleep(1)

    raise TimeoutError(f"memgraph took more than {timeout} seconds to start.")


@pytest.fixture(scope="session")
def memgraph(load_settings_before_session: None) -> Generator[dict[int, int] | None]:
    if not INFRAHUB_USE_TEST_CONTAINERS or config.SETTINGS.database.db_type != "memgraph":
        yield None
        return

    memgraph_image = os.getenv("MEMGRAPH_DOCKER_IMAGE", "memgraph/memgraph-mage:1.19-memgraph-2.19-no-ml")

    container = (
        DockerContainer(image=memgraph_image, init=True)
        .with_env("APP_CYPHER_QUERY_MAX_LEN", "10000")
        .with_exposed_ports(PORT_MEMGRAPH)
    )

    container.start()

    # Waiting for logs is not enough to make sure memgraph is available.
    # Here we need to use DockerContainer.get_exposed_port instead of our own get_exposed_port
    # in order to wait for the port to be exposed. This call is responsible for "Waiting for memgraph to be ready" logs.
    # Note we still need to call wait_for_memgraph_ready to be sure the container is fully started.
    wait_for_memgraph_ready(host="localhost", port=container.get_exposed_port(PORT_MEMGRAPH))

    try:
        yield {PORT_MEMGRAPH: get_exposed_port(container, PORT_MEMGRAPH)}
    finally:
        container.stop()


@pytest.fixture(scope="session")
def prefect_container(request: pytest.FixtureRequest, load_settings_before_session: None) -> dict[int, int] | None:
    return start_prefect_server_container(request)


@pytest.fixture(scope="class")
def prefect_container_class(
    request: pytest.FixtureRequest, load_settings_before_session: None
) -> dict[int, int] | None:
    return start_prefect_server_container(request)


@pytest.fixture(scope="module")
def prefect(prefect_container: dict[int, int] | None, reload_settings_before_each_module: None) -> Generator[str]:
    if prefect_container:
        server_port = prefect_container[PORT_PREFECT]
        server_api_url = f"http://localhost:{server_port}/api"
    else:
        server_api_url = f"http://localhost:{PORT_PREFECT}/api"

    with prefect_api_target(server_api_url):
        yield server_api_url


@pytest.fixture(scope="class")
def prefect_class(
    prefect_container_class: dict[int, int] | None, reload_settings_before_each_module: None
) -> Generator[str]:
    if prefect_container_class:
        server_port = prefect_container_class[PORT_PREFECT]
        server_api_url = f"http://localhost:{server_port}/api"
    else:
        server_api_url = f"http://localhost:{PORT_PREFECT}/api"

    with prefect_api_target(server_api_url):
        yield server_api_url


@pytest.fixture(scope="session", autouse=True)
def load_settings_before_session() -> None:
    load_and_exit()


@pytest.fixture(scope="module", autouse=True)
def reload_settings_before_each_module(tmpdir_factory: pytest.TempdirFactory) -> None:
    # Settings need to be reloaded between each test module, as some module might modify settings that might break tests within other modules.
    load_and_exit()

    # Other settings
    config.SETTINGS.storage.driver = config.StorageDriver.FileSystemStorage
    config.SETTINGS.workflow.driver = config.WorkflowDriver.LOCAL

    storage_dir = tmpdir_factory.mktemp("storage")
    config.SETTINGS.storage.local.path_ = Path(storage_dir)

    config.SETTINGS.miscellaneous.start_background_runner = False
    config.SETTINGS.security.secret_key = "4e26b3d9-b84f-42c9-a03f-fee3ada3b2fa"
    config.SETTINGS.main.internal_address = "http://mock"
    config.OVERRIDE.message_bus = BusRecorder()

    initialize_lock(local_only=True)


@pytest.fixture
async def data_schema(db: InfrahubDatabase, default_branch: Branch) -> None:
    do_data_schema(branch=default_branch)


@pytest.fixture(scope="class")
async def data_schema_scope_class(db: InfrahubDatabase, default_branch_scope_class: Branch) -> None:
    do_data_schema(branch=default_branch_scope_class)


def do_data_schema(branch: Branch) -> None:
    SCHEMA: dict[str, Any] = {
        "generics": [
            {
                "name": "Owner",
                "namespace": "Lineage",
            },
            {
                "name": "Source",
                "description": "Any Entities that stores or produces data.",
                "namespace": "Lineage",
            },
            core_profile_schema_definition,
            core_generic_account,
        ],
        "nodes": [core_account_token, core_refresh_token, internal_external_identity],
    }

    schema = SchemaRoot(**SCHEMA)
    registry.schema.register_schema(schema=schema, branch=branch.name)


@pytest.fixture
async def group_schema(db: InfrahubDatabase, default_branch: Branch, data_schema: None) -> None:
    do_group_schema(branch=default_branch)


@pytest.fixture(scope="class")
async def group_schema_scope_class(
    db: InfrahubDatabase, default_branch_scope_class: Branch, data_schema_scope_class: None
) -> None:
    do_group_schema(branch=default_branch_scope_class)


def do_group_schema(branch: Branch) -> None:
    SCHEMA: dict[str, Any] = {
        "generics": [
            {
                "name": "Group",
                "namespace": "Core",
                "description": "Generic Group Object.",
                "label": "Group",
                "default_filter": "name__value",
                "order_by": ["name__value"],
                "display_label": "label__value",
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "label", "kind": "Text", "optional": True},
                    {"name": "description", "kind": "Text", "optional": True},
                ],
            },
        ],
        "nodes": [
            {
                "name": "StandardGroup",
                "namespace": "Core",
                "default_filter": "name__value",
                "order_by": ["name__value"],
                "display_label": "name__value",
                "branch": BranchSupportType.AWARE.value,
                "inherit_from": [InfrahubKind.GENERICGROUP],
            },
        ],
    }

    schema = SchemaRoot(**SCHEMA)
    registry.schema.register_schema(schema=schema, branch=branch.name)


def do_car_person_schema_unregistered() -> SchemaRoot:
    schema: dict[str, Any] = {
        "nodes": [
            {
                "name": "Car",
                "namespace": "Test",
                "default_filter": "name__value",
                "display_label": "{{ name__value }} {{ color__value }}",
                "uniqueness_constraints": [["name__value"]],
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "nbr_seats", "kind": "Number", "optional": True},
                    {"name": "color", "kind": "Text", "default_value": "#444444", "max_length": 7, "optional": True},
                    {"name": "is_electric", "kind": "Boolean", "optional": True},
                    {
                        "name": "transmission",
                        "kind": "Text",
                        "optional": True,
                        "enum": ["manual", "automatic", "flintstone-feet"],
                    },
                ],
                "relationships": [
                    {
                        "name": "owner",
                        "label": "Commander of Car",
                        "peer": "TestPerson",
                        "optional": False,
                        "kind": "Parent",
                        "cardinality": "one",
                        "direction": "outbound",
                    },
                    {
                        "name": "driver",
                        "label": "Commander of Car",
                        "peer": "TestPerson",
                        "optional": True,
                        "cardinality": "one",
                        "identifier": "cars_driven__driver",
                    },
                ],
            },
            {
                "name": "Person",
                "namespace": "Test",
                "default_filter": "name__value",
                "display_label": "name__value",
                "branch": BranchSupportType.AWARE.value,
                "uniqueness_constraints": [["name__value"]],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "height", "kind": "Number", "optional": True},
                ],
                "relationships": [
                    {"name": "cars", "peer": "TestCar", "cardinality": "many", "direction": "inbound"},
                    {
                        "name": "cars_driven",
                        "peer": "TestCar",
                        "cardinality": "many",
                        "identifier": "cars_driven__driver",
                    },
                ],
            },
        ],
    }

    return SchemaRoot(**schema)


@pytest.fixture
async def car_person_schema_unregistered(
    db: InfrahubDatabase, node_group_schema: None, data_schema: None
) -> SchemaRoot:
    return do_car_person_schema_unregistered()


@pytest.fixture
async def person_schema_default_filter(db: InfrahubDatabase, node_group_schema: None, data_schema: None) -> SchemaRoot:
    """Person schema with no unicity constraint set except default filter."""
    schema: dict[str, Any] = {
        "nodes": [
            {
                "name": "PersonDF",
                "namespace": "Test",
                "default_filter": "name__value",
                "display_label": "name__value",
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "name", "kind": "Text"},
                    {"name": "height", "kind": "Number", "optional": True},
                ],
            },
        ],
    }

    return SchemaRoot(**schema)


@pytest.fixture
async def car_person_schema(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema_unregistered: SchemaRoot
) -> SchemaBranch:
    return registry.schema.register_schema(schema=car_person_schema_unregistered, branch=default_branch.name)


@pytest.fixture(scope="class")
async def car_person_schema_scope_class(
    db: InfrahubDatabase,
    default_branch_scope_class: Branch,
    node_group_schema_scope_class: None,
    data_schema_scope_class: None,
) -> SchemaBranch:
    return registry.schema.register_schema(
        schema=do_car_person_schema_unregistered(), branch=default_branch_scope_class.name
    )


@pytest.fixture
async def car_person_schema_branch_local_root(db: InfrahubDatabase, default_branch: Branch) -> SchemaRoot:
    return SchemaRoot(
        nodes=[
            NodeSchema(
                name="Car",
                namespace="Test",
                default_filter="name__value",
                display_label="{{ name__value }} {{ color__value }}",
                uniqueness_constraints=[["name__value"]],
                branch=BranchSupportType.LOCAL,
                attributes=[
                    AttributeSchema(name="name", kind="Text", unique=True),
                    AttributeSchema(name="color", kind="Text", default_value="#444444", optional=True),
                ],
                relationships=[
                    RelationshipSchema(
                        name="owner",
                        peer="TestPerson",
                        optional=False,
                        cardinality=RelationshipCardinality.ONE,
                        direction=RelationshipDirection.OUTBOUND,
                    ),
                ],
            ),
            NodeSchema(
                name="Person",
                namespace="Test",
                default_filter="name__value",
                display_label="name__value",
                branch=BranchSupportType.AWARE,
                uniqueness_constraints=[["name__value"]],
                attributes=[
                    AttributeSchema(name="name", kind="Text", unique=True),
                    AttributeSchema(name="height", kind="Number", optional=True),
                ],
                relationships=[
                    RelationshipSchema(
                        name="cars",
                        peer="TestCar",
                        cardinality=RelationshipCardinality.MANY,
                        direction=RelationshipDirection.INBOUND,
                    )
                ],
            ),
        ],
    )


@pytest.fixture
async def car_person_schema_branch_local(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema_branch_local_root: SchemaRoot
) -> SchemaBranch:
    return registry.schema.register_schema(schema=car_person_schema_branch_local_root, branch=default_branch.name)


@pytest.fixture
async def animal_person_schema_unregistered(db: InfrahubDatabase, node_group_schema: None, data_schema: None) -> dict:
    schema: dict[str, Any] = {
        "generics": [
            {
                "name": "Animal",
                "namespace": "Test",
                "human_friendly_id": ["owner__name__value", "name__value"],
                "uniqueness_constraints": [
                    ["owner", "name__value"],
                ],
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "name", "kind": "Text"},
                    {"name": "weight", "kind": "Number", "optional": True},
                ],
                "relationships": [
                    {
                        "name": "owner",
                        "peer": "TestPerson",
                        "optional": False,
                        "identifier": "person__animal",
                        "cardinality": "one",
                        "direction": "outbound",
                    },
                    {
                        "name": "best_friend",
                        "peer": "TestPerson",
                        "optional": True,
                        "identifier": "person__animal_friend",
                        "cardinality": "one",
                        "direction": "outbound",
                    },
                ],
            },
        ],
        "nodes": [
            {
                "name": "Dog",
                "namespace": "Test",
                "inherit_from": ["TestAnimal"],
                "display_label": "{{ name__value }} {{ breed__value }}",
                "attributes": [
                    {"name": "breed", "kind": "Text", "optional": False},
                    {"name": "color", "kind": "Color", "default_value": "#444444", "optional": True},
                ],
            },
            {
                "name": "Cat",
                "namespace": "Test",
                "inherit_from": ["TestAnimal"],
                "display_label": "{{ name__value }} {{ breed__value }} {{ color__value }}",
                "attributes": [
                    {"name": "breed", "kind": "Text", "optional": False},
                    {"name": "color", "kind": "Color", "default_value": "#444444", "optional": True},
                ],
            },
            {
                "name": "Person",
                "namespace": "Test",
                "display_label": "name__value",
                "default_filter": "name__value",
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "height", "kind": "Number", "optional": True},
                ],
                "relationships": [
                    {
                        "name": "animals",
                        "peer": "TestAnimal",
                        "identifier": "person__animal",
                        "cardinality": "many",
                        "direction": "inbound",
                    },
                    {
                        "name": "best_friends",
                        "peer": "TestAnimal",
                        "identifier": "person__animal_friend",
                        "cardinality": "many",
                        "direction": "inbound",
                    },
                ],
            },
        ],
    }

    return schema


@pytest.fixture
async def person_schema_unique_attr_non_hfid_unregistered(
    db: InfrahubDatabase, node_group_schema: None, data_schema: None
) -> SchemaRoot:
    schema: dict[str, Any] = {
        "nodes": [
            {
                "name": "Person",
                "namespace": "Test",
                "display_label": "name__value",
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "height", "kind": "Number", "optional": True},
                    {"name": "bag", "kind": "Text", "unique": True},
                ],
            },
            {
                "name": "Car",
                "namespace": "Test",
                "display_label": "name__value",
                "human_friendly_id": ["owner__name__value", "name__value"],
                "attributes": [
                    {"name": "name", "kind": "Text"},
                    {"name": "color", "kind": "Text", "optional": True},
                ],
                "relationships": [
                    {"name": "owner", "peer": "TestPerson", "cardinality": "one", "optional": False},
                    {
                        "name": "things",
                        "peer": "TestThing",
                        "cardinality": "many",
                        "optional": True,
                        "identifier": "carthings",
                    },
                ],
            },
            {
                "name": "Thing",
                "namespace": "Test",
                "display_label": "value__value",
                "attributes": [
                    {"name": "value", "kind": "Text"},
                ],
                "relationships": [
                    {
                        "name": "car",
                        "peer": "TestCar",
                        "cardinality": "one",
                        "optional": True,
                        "identifier": "carthings",
                    }
                ],
            },
        ],
    }

    return SchemaRoot(**schema)


@pytest.fixture
async def person_schema_unique_attr_non_hfid(
    db: InfrahubDatabase, default_branch: Branch, person_schema_unique_attr_non_hfid_unregistered: SchemaRoot
) -> SchemaBranch:
    return registry.schema.register_schema(
        schema=person_schema_unique_attr_non_hfid_unregistered, branch=default_branch.name
    )


@pytest.fixture
async def animal_person_schema(
    db: InfrahubDatabase, default_branch: Branch, animal_person_schema_unregistered: dict
) -> SchemaBranch:
    schema_root = SchemaRoot(**animal_person_schema_unregistered)
    return registry.schema.register_schema(schema=schema_root, branch=default_branch.name)


@pytest.fixture
async def dependent_generics_unregistered(
    db: InfrahubDatabase, node_group_schema: None, data_schema: None
) -> SchemaRoot:
    schema: dict[str, Any] = {
        "generics": [
            {
                "name": "Animal",
                "namespace": "Test",
                "human_friendly_id": ["owner__name__value", "name__value"],
                "uniqueness_constraints": [
                    ["owner", "name__value"],
                ],
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "name", "kind": "Text"},
                    {"name": "weight", "kind": "Number", "optional": True},
                ],
                "relationships": [
                    {
                        "name": "owner",
                        "peer": "TestPerson",
                        "optional": False,
                        "identifier": "person__animal",
                        "cardinality": "one",
                        "direction": "outbound",
                    },
                ],
            },
            {
                "name": "Person",
                "namespace": "Test",
                "human_friendly_id": ["name__value"],
                "uniqueness_constraints": [
                    ["name__value"],
                ],
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "name", "kind": "Text"},
                    {"name": "height", "kind": "Number", "optional": True},
                ],
                "relationships": [
                    {
                        "name": "animals",
                        "peer": "TestAnimal",
                        "identifier": "person__animal",
                        "cardinality": "many",
                        "direction": "inbound",
                    },
                ],
            },
        ],
        "nodes": [
            {
                "name": "Dog",
                "namespace": "Test",
                "inherit_from": ["TestAnimal"],
                "display_label": "{{ name__value }} {{ breed__value }}",
                "attributes": [
                    {"name": "breed", "kind": "Text", "optional": False},
                    {"name": "color", "kind": "Color", "default_value": "#444444", "optional": True},
                ],
            },
            {
                "name": "Cat",
                "namespace": "Test",
                "inherit_from": ["TestAnimal"],
                "display_label": "{{ name__value }} {{ breed__value }} {{ color__value }}",
                "attributes": [
                    {"name": "breed", "kind": "Text", "optional": False},
                    {"name": "color", "kind": "Color", "default_value": "#444444", "optional": True},
                ],
            },
            {
                "name": "Human",
                "namespace": "Test",
                "display_label": "name__value",
                "inherit_from": ["TestPerson"],
                "human_friendly_id": ["name__value"],
            },
            {
                "name": "Cylon",
                "namespace": "Test",
                "display_label": "name__value",
                "inherit_from": ["TestPerson"],
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {"name": "model_number", "kind": "Number", "optional": False},
                ],
            },
        ],
    }

    return SchemaRoot(**schema)


@pytest.fixture
async def dependent_generics_schema(
    db: InfrahubDatabase, default_branch: Branch, dependent_generics_unregistered: SchemaRoot
) -> SchemaBranch:
    return registry.schema.register_schema(schema=dependent_generics_unregistered, branch=default_branch.name)


@pytest.fixture
async def node_group_schema(db: InfrahubDatabase, default_branch: Branch, data_schema: None) -> None:
    do_node_group_schema(branch=default_branch)


@pytest.fixture(scope="class")
async def node_group_schema_scope_class(
    db: InfrahubDatabase, default_branch_scope_class: Branch, data_schema_scope_class: None
) -> None:
    do_node_group_schema(branch=default_branch_scope_class)


def do_node_group_schema(branch: Branch) -> None:
    SCHEMA: dict[str, Any] = {
        "generics": [
            {
                "name": "Node",
                "namespace": "Core",
                "description": "Base Node in Infrahub.",
                "label": "Node",
            },
            {
                "name": "Group",
                "namespace": "Core",
                "description": "Generic Group Object.",
                "label": "Group",
                "default_filter": "name__value",
                "order_by": ["name__value"],
                "display_label": "label__value",
                "uniqueness_constraints": [["name__value"]],
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "label", "kind": "Text", "optional": True},
                    {"name": "description", "kind": "Text", "optional": True},
                ],
                "relationships": [
                    {
                        "name": "members",
                        "peer": "CoreNode",
                        "optional": True,
                        "identifier": "group_member",
                        "cardinality": "many",
                    },
                    {
                        "name": "subscribers",
                        "peer": "CoreNode",
                        "optional": True,
                        "identifier": "group_subscriber",
                        "cardinality": "many",
                    },
                ],
            },
        ],
    }

    schema = SchemaRoot(**SCHEMA)
    registry.schema.register_schema(schema=schema, branch=branch.name)


@pytest.fixture
async def standard_group_schema(db: InfrahubDatabase, default_branch: Branch, data_schema: None) -> None:
    SCHEMA: dict[str, Any] = {
        "nodes": [
            {
                "name": "StandardGroup",
                "namespace": "Core",
                "inherit_from": [InfrahubKind.GENERICGROUP],
                "attributes": [
                    {"name": "name", "kind": "Text", "label": "Name", "unique": True},
                ],
            }
        ]
    }
    schema = SchemaRoot(**SCHEMA)
    registry.schema.register_schema(schema=schema, branch=default_branch.name)


@pytest.fixture(scope="module")
def tmp_path_module_scope() -> Generator[Path]:
    """Fixture similar to tmp_path but with scope=module."""
    with TemporaryDirectory() as tmpdir:
        directory = tmpdir
        if sys.platform == "darwin" and tmpdir.startswith("/var/"):
            # On Mac /var is symlinked to /private/var. TemporaryDirectory uses the /var prefix
            # however when using 'git worktree list --porcelain' the path is returned with
            # /prefix/var and InfrahubRepository fails to initialize the repository as the
            # relative path of the repository isn't handled correctly
            directory = f"/private{tmpdir}"
        yield Path(directory)


@pytest.fixture(scope="module")
def git_repos_dir_module_scope(tmp_path_module_scope: Path) -> Generator[Path]:
    repos_dir = tmp_path_module_scope / "repositories"
    repos_dir.mkdir()

    old_repos_dir = config.SETTINGS.git.repositories_directory
    config.SETTINGS.git.repositories_directory = str(repos_dir)

    yield repos_dir

    config.SETTINGS.git.repositories_directory = old_repos_dir


@pytest.fixture(scope="module")
def git_repos_source_dir_module_scope(tmp_path_module_scope: Path) -> Path:
    repos_dir = tmp_path_module_scope / "source"
    repos_dir.mkdir()
    return repos_dir


@pytest.fixture
def git_repos_dir(tmp_path: Path) -> Generator[Path]:
    repos_dir = tmp_path / "repositories"
    repos_dir.mkdir()
    original = config.SETTINGS.git.repositories_directory
    config.SETTINGS.git.repositories_directory = str(repos_dir)
    yield repos_dir
    config.SETTINGS.git.repositories_directory = original


@pytest.fixture
def branch01() -> BranchData:
    return BranchData(
        id="6c915158-d8ef-4169-9b00-59f94716b8c3",
        name="branch01",
        sync_with_git=False,
        is_default=False,
        branched_from="main",
        has_schema_changes=False,
    )


@pytest.fixture
def branch02() -> BranchData:
    return BranchData(
        id="7708dcea-f7b4-4f5a-b5e9-a0605d4c11ba",
        name="branch02",
        sync_with_git=False,
        is_default=False,
        branched_from="main",
        has_schema_changes=False,
    )


@pytest.fixture
def branch99() -> BranchData:
    return BranchData(
        id="2e933717-086c-47cf-8242-21421dd3c2bb",
        name="branch99",
        sync_with_git=False,
        is_default=False,
        branched_from="main",
        has_schema_changes=False,
    )


@pytest.fixture
def git_upstream_repo_01(git_sources_dir: Path) -> dict[str, str | Path]:
    """Git repository with 4 branches: main, branch01, branch02, and clean-branch.

    There is a conflict between branch01 and branch02.
    """
    name = "infrahub-test-fixture-01"
    file_repo = FileRepo(name=name, sources_directory=git_sources_dir)
    return {"name": name, "path": Path(file_repo.path)}


@pytest.fixture
async def git_repo_01(git_upstream_repo_01: dict[str, str | Path], git_repos_dir: Path) -> InfrahubRepository:
    """Git Repository with git_upstream_repo_01 as remote."""
    return await clone_repository(
        id=UUIDT.new(),
        name=git_upstream_repo_01["name"],
        location=str(git_upstream_repo_01["path"]),
        client=InfrahubClient(config=Config(requester=dummy_async_request)),
    )


class BusRPCMock(InfrahubMessageBus):
    def __init__(self) -> None:
        self.response: list[InfrahubResponse] = []
        self.messages: list[InfrahubMessage] = []

    async def publish(
        self, message: InfrahubMessage, routing_key: str, delay: MessageTTL | None = None, is_retry: bool = False
    ) -> None:
        self.messages.append(message)

    def add_mock_reply(self, response: InfrahubResponse) -> None:
        self.response.append(response)

    async def rpc(
        self,
        message: InfrahubMessage,
        response_class: type[ResponseClass],
        timeout: float | None = None,  # noqa: ASYNC109
    ) -> ResponseClass:
        self.messages.append(message)
        response = self.response.pop()
        data = ujson.loads(response.body)
        return response_class(**data)

    async def reply(self, message: InfrahubMessage, routing_key: str) -> None:
        raise ValueError("BusRPCMock.reply should not be called")


class TestHelper:
    """TestHelper profiles functions that can be used as a fixture throughout the test framework."""

    @staticmethod
    def schema_file(file_name: str) -> dict:
        """Return the contents of a schema file as a dictionary."""
        file_content = (TestHelper.get_fixtures_dir() / "schemas" / file_name).read_text(encoding="utf-8")

        return ujson.loads(file_content)

    @staticmethod
    def get_fixtures_dir() -> Path:
        """Get the directory which stores fixtures that are common to multiple unit/integration tests."""
        here = Path(__file__).parent.resolve()
        return here / "fixtures"

    @staticmethod
    def import_module_in_fixtures(module: str) -> Any:
        """Import a python module from the fixtures directory."""
        sys.path.append(str(TestHelper.get_fixtures_dir()))
        module_name = module.replace("/", ".")
        return importlib.import_module(module_name)

    @staticmethod
    def get_message_bus_recorder() -> BusRecorder:
        return BusRecorder()

    @staticmethod
    async def get_message_bus_simulator(db: InfrahubDatabase | None = None) -> BusSimulator:
        service = await InfrahubServices.new(database=db, message_bus=BusSimulator())
        message_bus = service.message_bus
        assert isinstance(message_bus, BusSimulator)
        return message_bus

    @staticmethod
    def get_message_bus_rpc() -> BusRPCMock:
        return BusRPCMock()


@pytest.fixture
def fake_log() -> FakeLogger:
    return FakeLogger()


@pytest.fixture
def no_grace_period() -> Generator[None]:
    """Let a merge, an apply or a rebase that started a moment ago read as stopped once no active worker holds its lock."""
    with pinned_grace_period(seconds=0):
        yield


@pytest.fixture
def recording_lock_timeline() -> Generator[LockTimeline]:
    """Swap the global lock registry for a recording one, restoring the original on teardown."""
    original = lock.registry
    timeline = install_recording_lock_registry()
    try:
        yield timeline
    finally:
        lock.registry = original


@pytest.fixture
def recording_lock_registry(recording_lock_timeline: LockTimeline) -> RecordingLockRegistry:
    """The recording lock registry the timeline belongs to, to hold a task at a lock with a gate."""
    assert isinstance(lock.registry, RecordingLockRegistry)
    assert lock.registry.timeline is recording_lock_timeline
    return lock.registry


@pytest.fixture
def exclusive_lock_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give an exclusive lock request the full test timeout to wait for shared holders, whatever the environment sets."""
    monkeypatch.setattr(config.SETTINGS.cache, "exclusive_lock_wait_secs", LOCK_WAIT_TIMEOUT_SECONDS)


@pytest.fixture
def short_exclusive_lock_wait(exclusive_lock_wait: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse an exclusive lock request after one second of waiting for shared holders."""
    monkeypatch.setattr(config.SETTINGS.cache, "exclusive_lock_wait_secs", 1)


@pytest.fixture
def stress_tracker(monkeypatch: pytest.MonkeyPatch) -> ReferenceQueryLoadTracker:
    # A clock that never advances keeps every sample inside the window.
    tracker = ReferenceQueryLoadTracker(observers=[], clock=lambda: 0.0)
    monkeypatch.setattr(load_signal_registry, "_reference_query_load_tracker", tracker)
    return tracker


@pytest.fixture
def helper() -> TestHelper:
    return TestHelper()


@pytest.fixture(scope="class")
def car_person_branch_agnostic_schema() -> dict[str, Any]:
    schema: dict[str, Any] = {
        "version": "1.0",
        "nodes": [
            {
                "name": "Car",
                "namespace": "Test",
                "uniqueness_constraints": [["agnostic_owner"]],
                "human_friendly_id": ["name__value"],
                "branch": BranchSupportType.AGNOSTIC.value,
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                ],
                "relationships": [
                    {
                        "name": "agnostic_owner",
                        "label": "Commander of Car",
                        "peer": "TestPerson",
                        "optional": False,
                        "cardinality": "one",
                        "direction": "outbound",
                        "branch": BranchSupportType.AGNOSTIC.value,
                        "identifier": "agnostic_owner",
                    },
                    {
                        "name": "aware_owner",
                        "label": "Commander of Car",
                        "peer": "TestPerson",
                        "optional": True,
                        "cardinality": "one",
                        "direction": "outbound",
                        "branch": BranchSupportType.AWARE.value,
                        "identifier": "aware_owner",
                    },
                ],
            },
            {
                "name": "Person",
                "namespace": "Test",
                "default_filter": "name__value",
                "display_label": "name__value",
                "branch": BranchSupportType.AWARE.value,
                "uniqueness_constraints": [["name__value"]],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                ],
                "relationships": [
                    {
                        "name": "cars",
                        "peer": "TestCar",
                        "cardinality": "many",
                        "direction": "inbound",
                        "branch": BranchSupportType.AGNOSTIC.value,
                    }
                ],
            },
            {
                "name": "Roofrack",
                "namespace": "Test",
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "size", "kind": "Text", "unique": True},
                ],
                "relationships": [
                    {
                        "name": "car",
                        "label": "Commander of Car",
                        "peer": "TestCar",
                        "optional": False,
                        "kind": "Parent",
                        "cardinality": "one",
                        "direction": "outbound",
                        "branch": BranchSupportType.AGNOSTIC.value,
                    },
                ],
            },
        ],
    }
    return schema


@pytest.fixture
async def car_person_schema_unique_owner(db: InfrahubDatabase, node_group_schema: None, data_schema: None) -> dict:
    schema: dict[str, Any] = {
        "version": "1.0",
        "nodes": [
            {
                "name": "Car",
                "namespace": "Test",
                "default_filter": "name__value",
                "display_label": "name__value",
                "uniqueness_constraints": [["name__value"], ["owner"]],
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "nbr_seats", "kind": "Number", "optional": True},
                ],
                "relationships": [
                    {
                        "name": "owner",
                        "label": "Commander of Car",
                        "peer": "TestPerson",
                        "optional": False,
                        "kind": "Parent",
                        "cardinality": "one",
                        "direction": "outbound",
                    },
                ],
            },
            {
                "name": "Person",
                "namespace": "Test",
                "default_filter": "name__value",
                "display_label": "name__value",
                "branch": BranchSupportType.AWARE.value,
                "uniqueness_constraints": [["name__value"]],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "height", "kind": "Number", "optional": True},
                ],
                "relationships": [{"name": "cars", "peer": "TestCar", "cardinality": "many", "direction": "inbound"}],
            },
        ],
    }

    return schema


@pytest.fixture(params=["main", "branch2"])
async def branch(request: pytest.FixtureRequest, db: InfrahubDatabase, default_branch: Branch) -> Branch:
    if request.param == "main":
        return default_branch

    return await create_branch(branch_name=str(request.param), db=db)


@pytest.fixture
async def schemas_conversion(db: InfrahubDatabase, node_group_schema: None, data_schema: None) -> dict:
    schema: dict[str, Any] = {
        "version": "1.0",
        "generics": [
            {
                "name": "PersonGeneric",
                "namespace": "Testconv",
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "height", "kind": "Number", "optional": True},
                    {"name": "favorite_color", "kind": "Text", "optional": True, "default_value": "blue"},
                ],
                "relationships": [
                    {
                        "name": "favorite_car",
                        "peer": "TestconvCar",
                        "cardinality": "one",
                        "identifier": "person__favorite_car",
                    },
                    {
                        "name": "fastest_cars",
                        "peer": "TestconvCar",
                        "cardinality": "many",
                        "identifier": "person__fastest_cars",
                    },
                    {
                        "name": "bags",
                        "peer": "TestconvBag",
                        "cardinality": "many",
                        "identifier": "person__bag",
                    },
                ],
            },
        ],
        "nodes": [
            {
                "name": "Person1",
                "namespace": "Testconv",
                "inherit_from": ["TestconvPersonGeneric"],
                "relationships": [],
            },
            {
                "name": "Person2",
                "namespace": "Testconv",
                "inherit_from": ["TestconvPersonGeneric"],
                "attributes": [
                    {"name": "age", "kind": "Number"},
                    {"name": "citizenship", "kind": "Text", "optional": True},
                ],
                "relationships": [
                    {
                        "name": "worst_car",
                        "peer": "TestconvCar",
                        "cardinality": "one",
                        "identifier": "person__worst_car",
                    },
                    {
                        "name": "slowest_cars",
                        "peer": "TestconvCar",
                        "cardinality": "many",
                        "optional": True,
                        "identifier": "person__slowest_cars",
                    },
                ],
            },
            {
                "name": "Car",
                "namespace": "Testconv",
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                ],
                "relationships": [
                    {
                        "name": "owner",
                        "peer": "TestconvPersonGeneric",
                        "cardinality": "one",
                        "identifier": "person__fastest_cars",
                        "optional": True,
                    },
                ],
            },
            {
                "name": "Bag",
                "namespace": "Testconv",
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                ],
                "relationships": [
                    {
                        "name": "owner",
                        "peer": "TestconvPersonGeneric",
                        "cardinality": "one",
                        "identifier": "person__bag",
                        "optional": False,
                    },
                ],
            },
        ],
    }

    return schema


@pytest.fixture
async def schema_conversion_mandatory_owner(db: InfrahubDatabase, node_group_schema: None, data_schema: None) -> dict:
    schema: dict[str, Any] = {
        "version": "1.0",
        "generics": [
            {
                "name": "PersonGeneric",
                "namespace": "Testmo",
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                ],
                "relationships": [
                    {
                        "name": "my_car",
                        "peer": "TestmoCar",
                        "cardinality": "one",
                        "identifier": "person__mandatory_owner",
                    },
                ],
            },
        ],
        "nodes": [
            {
                "name": "Person1",
                "namespace": "Testmo",
                "inherit_from": ["TestmoPersonGeneric"],
            },
            {
                "name": "Person2",
                "namespace": "Testmo",
                "inherit_from": ["TestmoPersonGeneric"],
            },
            {
                "name": "Car",
                "namespace": "Testmo",
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                ],
                "relationships": [
                    {
                        "name": "mandatory_owner",
                        "peer": "TestmoPersonGeneric",
                        "cardinality": "one",
                        "optional": False,
                        "identifier": "person__mandatory_owner",
                    }
                ],
            },
        ],
    }

    return schema


@pytest.fixture
async def schema_conversion_aware_agnostic(db: InfrahubDatabase, node_group_schema: None, data_schema: None) -> dict:
    schema: dict[str, Any] = {
        "version": "1.0",
        "generics": [
            {
                "name": "PersonGeneric",
                "namespace": "Testbs",
                "human_friendly_id": ["name_agnostic__value"],
                "attributes": [
                    {
                        "name": "name_agnostic",
                        "kind": "Text",
                        "unique": True,
                        "branch": BranchSupportType.AGNOSTIC.value,
                    },
                ],
            },
        ],
        "nodes": [
            {
                "name": "Person1",
                "namespace": "Testbs",
                "inherit_from": ["TestbsPersonGeneric"],
                "attributes": [
                    {
                        "name": "age_1_agnostic",
                        "kind": "Number",
                        "unique": True,
                        "branch": BranchSupportType.AGNOSTIC.value,
                    },
                    {
                        "name": "height_1_aware",
                        "kind": "Number",
                        "unique": True,
                        "branch": BranchSupportType.AWARE.value,
                    },
                ],
            },
            {
                "name": "Person2",
                "namespace": "Testbs",
                "inherit_from": ["TestbsPersonGeneric"],
                "attributes": [
                    {"name": "age_2_aware", "kind": "Number", "unique": True, "branch": BranchSupportType.AWARE.value},
                    {
                        "name": "height_2_agnostic",
                        "kind": "Number",
                        "unique": True,
                        "branch": BranchSupportType.AGNOSTIC.value,
                    },
                ],
            },
            {
                "name": "Car",
                "namespace": "Testbs",
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                ],
            },
        ],
    }

    return schema


@pytest.fixture
async def schema_conversion_agnostic_node_with_aware_attributes(
    db: InfrahubDatabase, node_group_schema: None, data_schema: None
) -> dict:
    schema: dict[str, Any] = {
        "version": "1.0",
        "generics": [
            {
                "name": "PersonGeneric",
                "namespace": "Testaa",
                "human_friendly_id": ["name_agnostic__value"],
                "branch": BranchSupportType.AGNOSTIC.value,
                "attributes": [
                    {
                        "name": "name_agnostic",
                        "kind": "Text",
                        "unique": True,
                        "branch": BranchSupportType.AGNOSTIC.value,
                    },
                    {
                        "name": "age_aware",
                        "kind": "Number",
                        "branch": BranchSupportType.AWARE.value,
                    },
                ],
                "relationships": [
                    {
                        "name": "favorite_car",
                        "peer": "TestaaCar",
                        "cardinality": "one",
                        "optional": True,
                        "identifier": "person__favorite_car",
                    },
                    {
                        "name": "other_cars",
                        "peer": "TestaaCar",
                        "cardinality": "many",
                        "optional": True,
                        "identifier": "person__other_cars",
                    },
                ],
            },
        ],
        "nodes": [
            {
                "name": "Person1",
                "namespace": "Testaa",
                "inherit_from": ["TestaaPersonGeneric"],
                "branch": BranchSupportType.AGNOSTIC.value,
            },
            {
                "name": "Person2",
                "namespace": "Testaa",
                "branch": BranchSupportType.AGNOSTIC.value,
                "inherit_from": ["TestaaPersonGeneric"],
                "attributes": [
                    {
                        "name": "height_aware",
                        "kind": "Number",
                        "branch": BranchSupportType.AWARE.value,
                    },
                ],
            },
            {
                "name": "Car",
                "namespace": "Testaa",
                "human_friendly_id": ["name__value"],
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                ],
                "relationships": [
                    {
                        "name": "favorite_person",
                        "peer": "TestaaPersonGeneric",
                        "cardinality": "one",
                        "optional": True,
                        "identifier": "person__favorite_car",
                    },
                    {
                        "name": "owner",
                        "peer": "TestaaPersonGeneric",
                        "cardinality": "one",
                        "optional": True,
                        "identifier": "person__other_cars",
                    },
                ],
            },
        ],
    }

    return schema


@pytest.fixture
async def schema_conversion_unidirectional_relationships(
    db: InfrahubDatabase, node_group_schema: None, data_schema: None
) -> dict:
    schema: dict[str, Any] = {
        "version": "1.0",
        "generics": [
            {
                "name": "PersonGeneric",
                "namespace": "Testud",
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {
                        "name": "name",
                        "kind": "Text",
                        "unique": True,
                    },
                ],
            },
        ],
        "nodes": [
            {
                "name": "Person1",
                "namespace": "Testud",
                "inherit_from": ["TestudPersonGeneric"],
            },
            {
                "name": "Person2",
                "namespace": "Testud",
                "inherit_from": ["TestudPersonGeneric"],
            },
            {
                "name": "Car",
                "namespace": "Testud",
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                ],
                "relationships": [
                    {
                        "name": "unidirectional_owner",
                        "peer": "TestudPersonGeneric",
                        "cardinality": "one",
                        "optional": False,
                    },
                ],
            },
        ],
    }

    return schema


@pytest.fixture(scope="class")
def git_global_config_env_setting() -> Generator[Any]:
    previous_git_config_global = os.getenv("GIT_CONFIG_GLOBAL")
    previous_git_global_config_file = config.SETTINGS.git.global_config_file

    with tempfile.NamedTemporaryFile(delete=False) as tmpfile:
        tmp_git_config = tmpfile.name

    os.environ["GIT_CONFIG_GLOBAL"] = tmp_git_config
    assert os.getenv("GIT_CONFIG_GLOBAL") is not None
    assert os.getenv("GIT_CONFIG_GLOBAL") == tmp_git_config
    config.SETTINGS.git.global_config_file = tmp_git_config

    yield tmp_git_config

    if previous_git_config_global:
        os.environ["GIT_CONFIG_GLOBAL"] = previous_git_config_global
        assert os.getenv("GIT_CONFIG_GLOBAL")
        assert os.getenv("GIT_CONFIG_GLOBAL") == previous_git_config_global
    else:
        os.environ.pop("GIT_CONFIG_GLOBAL", None)
        assert os.getenv("GIT_CONFIG_GLOBAL") is None

    config.SETTINGS.git.global_config_file = previous_git_global_config_file
    Path(tmp_git_config).unlink()


@pytest.fixture
def git_user_config() -> Generator[None]:
    initial_user_name = config.SETTINGS.git.user_name
    initial_user_email = config.SETTINGS.git.user_email
    config.SETTINGS.git.user_email = "test@email.com"
    config.SETTINGS.git.user_name = "Test User"
    yield
    config.SETTINGS.git.user_email = initial_user_email
    config.SETTINGS.git.user_name = initial_user_name


@pytest.fixture
def menu_fixture_01_data() -> list[MenuItemDefinition]:
    return [
        MenuItemDefinition(
            namespace="Userdefined",
            name="Test",
            label="Test",
            protected=False,
            icon="mdi:cube-outline",
            section=MenuSection.OBJECT,
            order_weight=12000,
        ),
        MenuItemDefinition(
            namespace="Builtin",
            name=DEFAULT_MENU,
            label=DEFAULT_MENU.title(),
            protected=True,
            icon="mdi:cube-outline",
            section=MenuSection.OBJECT,
            order_weight=10000,
            children=[
                MenuItemDefinition(
                    namespace="Builtin",
                    name="Tag",
                    label="Tags",
                    kind=InfrahubKind.TAG,
                    protected=True,
                    section=MenuSection.OBJECT,
                    order_weight=10000,
                )
            ],
        ),
        MenuItemDefinition(
            namespace="Builtin",
            name="IPAM",
            label="IPAM",
            protected=True,
            section=MenuSection.OBJECT,
            icon="mdi:ip-network",
            order_weight=9500,
            children=[
                MenuItemDefinition(
                    namespace="Builtin",
                    name="IPPrefix",
                    label="IP Prefixes",
                    kind=InfrahubKind.IPPREFIX,
                    path="/ipam",
                    protected=True,
                    section=MenuSection.INTERNAL,
                    order_weight=1000,
                ),
                MenuItemDefinition(
                    namespace="Builtin",
                    name="IPAddress",
                    label="IP Addresses",
                    kind=InfrahubKind.IPPREFIX,
                    path="/ipam/ip_addresses",
                    protected=True,
                    section=MenuSection.INTERNAL,
                    order_weight=2000,
                ),
            ],
        ),
        MenuItemDefinition(
            namespace="Builtin",
            name="ProposedChanges",
            label="Proposed Changes",
            path="/proposed-changes",
            protected=True,
            section=MenuSection.INTERNAL,
            order_weight=1000,
        ),
        MenuItemDefinition(
            namespace="Builtin",
            name="Deployment",
            label="Deployment",
            icon="mdi:rocket-launch",
            protected=True,
            section=MenuSection.INTERNAL,
            order_weight=3000,
            children=[
                MenuItemDefinition(
                    namespace="Builtin",
                    name="ArtifactMenu",
                    label="Artifact",
                    protected=True,
                    section=MenuSection.INTERNAL,
                    order_weight=1000,
                    children=[
                        MenuItemDefinition(
                            namespace="Builtin",
                            name="Artifact",
                            label="Artifact",
                            kind=InfrahubKind.ARTIFACT,
                            protected=True,
                            section=MenuSection.INTERNAL,
                            order_weight=1000,
                        ),
                    ],
                ),
            ],
        ),
    ]
