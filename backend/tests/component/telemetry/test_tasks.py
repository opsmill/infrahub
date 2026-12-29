"""Component tests for the telemetry gather flow and payload resilience."""

import hashlib
import json
from collections.abc import AsyncGenerator, Callable
from datetime import UTC, datetime
from functools import partial
from typing import Generator

import httpx
import pytest
from fast_depends import Provider
from prefect.client.orchestration import get_client

from infrahub import __version__, config
from infrahub.components import ComponentType
from infrahub.core import registry
from infrahub.core.constants import AccountStatus, InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from infrahub.events.account_action import AccountLoggedInEvent
from infrahub.license.models import LicenseStatus, LicenseValidity
from infrahub.license.service import LicenseService, LicenseStatusReader
from infrahub.telemetry.constants import TELEMETRY_KIND, TELEMETRY_VERSION, RemoteSendStatus
from infrahub.telemetry.models import (
    TelemetryAccountData,
    TelemetryActivity24hData,
    TelemetryData,
    TelemetryLicenseData,
    TelemetryTaskManagerDatabaseData,
)
from infrahub.telemetry.repository import TelemetrySnapshotRepository
from infrahub.telemetry.snapshot import TelemetrySnapshot
from infrahub.telemetry.task_manager import (
    count_webhook_runs,
    count_windowed_event,
    count_windowed_unique_resources,
)
from infrahub.telemetry.tasks import (
    AnonymousTelemetryGatherer,
    DefaultAccountGatherer,
    DefaultActiveBranchCounter,
    DefaultActivityGatherer,
    DefaultTaskManagerDatabaseGatherer,
    GathererInterface,
    build_anonymous_telemetry_gatherer,
    count_active_branches,
    gather_account_information,
    gather_feature_information,
    list_validator_kinds,
    send_telemetry_push,
)
from infrahub.workers.dependencies import (
    build_component,
    build_database,
    build_http_service,
    clear_singletons,
    get_component,
    get_database,
    get_license_service,
    set_component_type,
)
from tests.adapters.cache import MemoryCache
from tests.adapters.http import MemoryHTTP
from tests.adapters.license import FailingLicenseService, RecordingLicenseService
from tests.adapters.message_bus import BusSimulator
from tests.helpers.db_query_failer import TimingOutQueryInfrahubDatabase
from tests.helpers.dependency_override import override_dependency

from .conftest import create_generated_artifact, create_generator_instance

# A far-past day no test ever seeds into: proves genuine-empty -> 0 without shared server state.
_EMPTY_WINDOW_START = datetime(2000, 1, 1, tzinfo=UTC)
_EMPTY_WINDOW_END = datetime(2000, 1, 2, tzinfo=UTC)

_ACTIVITY_FIELDS = (
    "logins",
    "unique_logins",
    "checks_started",
    "checks_passed",
    "checks_failed",
    "artifacts_created",
    "artifacts_updated",
    "branches_created",
    "branches_merged",
    "branches_deleted",
    "webhooks_fired_success",
    "webhooks_fired_failure",
    "validators_started",
    "workflow_runs",
)

_ARTIFACT_AND_GENERATOR_TOTALS = (
    "artifact_target",
    "with_artifact",
    "with_generated_artifact",
    "generated_artifact",
    "with_generator_instance",
)

_DEFINITION_KINDS = ("CoreArtifactDefinition", "CoreCheckDefinition", "CoreGeneratorDefinition")

# The kind names are keys of the report that the data warehouse reads, so the list is pinned here.
_VALIDATOR_KINDS = [
    "CoreArtifactValidator",
    "CoreDataValidator",
    "CoreGeneratorValidator",
    "CoreRepositoryValidator",
    "CoreSchemaValidator",
    "CoreUserValidator",
]

# Names from the car and person schema and its data, which stand for names a customer defined.
_CUSTOMER_DEFINED_NAMES = (
    "TestCar",
    "TestElectricCar",
    "TestGazCar",
    "TestPerson",
    "John",
    "Jane",
    "nolt",
    "repo01",
    "query01",
    "transform01",
    "artifactdef01",
    "myartifact",
    "generatordef01",
)


async def _create_account(db: InfrahubDatabase, name: str, status: str) -> None:
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name=name, account_type="User", password=" accountPassword123", status=status)
    await account.save(db=db)


async def _create_account_group(db: InfrahubDatabase, name: str) -> None:
    group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
    await group.new(db=db, name=name)
    await group.save(db=db)


async def _store_snapshot(db: InfrahubDatabase, data: TelemetryData) -> TelemetrySnapshot:
    """Persist a telemetry payload and return the saved snapshot."""
    data_dict = data.model_dump(mode="json")
    checksum = hashlib.sha256(json.dumps(data_dict).encode()).hexdigest()
    snapshot = TelemetrySnapshot(
        kind=TELEMETRY_KIND,
        payload_format=TELEMETRY_VERSION,
        deployment_id=str(registry.id) if registry.id else "",
        infrahub_version=__version__,
        data=data_dict,
        checksum=checksum,
        remote_send_status=RemoteSendStatus.PENDING,
    )
    repository = TelemetrySnapshotRepository(db=db)
    await repository.save(snapshot)
    return snapshot


async def test_gather_account_information_counts(
    db: InfrahubDatabase, register_core_models_schema: SchemaBranch
) -> None:
    # Two active + one inactive account, and two account groups.
    await _create_account(db=db, name="active-one", status=AccountStatus.ACTIVE.value)
    await _create_account(db=db, name="active-two", status=AccountStatus.ACTIVE.value)
    await _create_account(db=db, name="inactive-one", status=AccountStatus.INACTIVE.value)
    await _create_account_group(db=db, name="group-one")
    await _create_account_group(db=db, name="group-two")

    data = await gather_account_information.fn(db=db)

    # Only the two active accounts are counted; the inactive one is excluded.
    assert data.active == 2
    assert data.groups == 2


async def test_active_branches_excludes_default_and_global(
    db: InfrahubDatabase, register_core_models_schema: SchemaBranch
) -> None:
    # The registry already holds the default (main) and global (-global-) branches. Add two
    # open branches; only those two must be counted as active.
    await create_branch(branch_name="feature-a", db=db)
    await create_branch(branch_name="feature-b", db=db)

    # The default and global branches are present and excluded by the active count.
    assert any(branch.is_default for branch in registry.branch.values())
    assert any(branch.is_global for branch in registry.branch.values())

    assert await count_active_branches(db=db) == 2


async def test_list_validator_kinds(db: InfrahubDatabase, register_core_models_schema: SchemaBranch) -> None:
    assert list_validator_kinds(db=db) == _VALIDATOR_KINDS


@pytest.fixture
async def telemetry_environment(
    db: InfrahubDatabase,
    register_core_models_schema: SchemaBranch,
    prefect_test_fixture: Generator[None],
) -> AsyncGenerator[InfrahubDatabase]:
    """Wire the in-memory cache and message-bus adapters and a heartbeating component.

    Overrides are restored and singletons cleared on teardown so nothing leaks between modules.
    """
    previous_cache = config.OVERRIDE.cache
    previous_message_bus = config.OVERRIDE.message_bus
    previous_registry_id = registry.id
    clear_singletons()
    config.OVERRIDE.cache = MemoryCache()
    config.OVERRIDE.message_bus = BusSimulator()
    registry.id = "test-deployment"
    set_component_type(ComponentType.API_SERVER)
    # Build the component once so it heartbeats into the in-memory cache before list_workers.
    await build_component()
    try:
        yield db
    finally:
        config.OVERRIDE.cache = previous_cache
        config.OVERRIDE.message_bus = previous_message_bus
        registry.id = previous_registry_id
        clear_singletons()


async def _build_gatherer(
    account_gatherer: GathererInterface[TelemetryAccountData] | None = None,
    activity_gatherer: GathererInterface[TelemetryActivity24hData] | None = None,
    active_branch_counter: GathererInterface[int] | None = None,
    task_manager_database_gatherer: GathererInterface[TelemetryTaskManagerDatabaseData] | None = None,
    license_service: LicenseService | None = None,
) -> AnonymousTelemetryGatherer:
    """Build the gatherer with real collaborators, overriding any one with an injected double."""
    database = await get_database()
    component = await get_component()
    return AnonymousTelemetryGatherer(
        database=database,
        component=component,
        account_gatherer=account_gatherer or DefaultAccountGatherer(db=database),
        activity_gatherer=activity_gatherer
        or DefaultActivityGatherer(read_validator_kinds=partial(list_validator_kinds, db=database)),
        active_branch_counter=active_branch_counter or DefaultActiveBranchCounter(db=database),
        task_manager_database_gatherer=task_manager_database_gatherer or DefaultTaskManagerDatabaseGatherer(),
        license_status_reader=LicenseStatusReader(service=license_service or get_license_service()),
    )


async def test_gather_full_payload_fields_present(telemetry_environment: InfrahubDatabase) -> None:
    """A healthy gather populates every field that a failed read would leave null, and reports 0 where there is nothing to count."""
    gatherer = await build_anonymous_telemetry_gatherer(await get_database())
    data = await gatherer.gather()

    assert isinstance(data, TelemetryData)

    assert data.accounts.active is not None
    assert data.accounts.groups is not None

    assert data.branches.active is not None

    assert data.prefect.database is not None

    assert "corenode" in data.database.node_count
    assert data.database.node_count["corenode"] is not None

    assert "user" in data.database.node_count
    assert data.database.node_count["user"] is not None

    # An empty window is 0, not null, so every field is populated.
    for field in _ACTIVITY_FIELDS:
        assert getattr(data.activity_24h, field) is not None, field

    assert data.activity_24h.validators_started is not None
    assert sorted(data.activity_24h.validators_started) == _VALIDATOR_KINDS

    # With the core schema and no node, each total is 0, not null.
    assert {key: data.database.node_count[key] for key in _ARTIFACT_AND_GENERATOR_TOTALS} == dict.fromkeys(
        _ARTIFACT_AND_GENERATOR_TOTALS, 0
    )
    assert {kind: data.features[kind] for kind in _DEFINITION_KINDS} == dict.fromkeys(_DEFINITION_KINDS, 0)


async def test_telemetry_run_leaves_the_worker_database_without_a_session(
    telemetry_environment: InfrahubDatabase, dependency_provider: Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A telemetry run opens a database session of its own, so the database object a worker shares keeps none."""
    monkeypatch.setattr(config.SETTINGS.main, "telemetry_optout", True)
    # A worker process holds one database object, and every flow run it starts gets that object.
    worker_database = await build_database(singleton=False)

    async def build_worker_database() -> InfrahubDatabase:
        return worker_database

    try:
        with override_dependency(build_database, build_worker_database, dependency_provider=dependency_provider):
            await send_telemetry_push()
        session_left_on_worker_database = worker_database._session is not None
    finally:
        await worker_database.close()

    assert not session_left_on_worker_database


async def _create_check_definition(db: InfrahubDatabase, name: str, repository: Node, branch_name: str) -> Node:
    definition = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION, branch=branch_name)
    await definition.new(
        db=db, name=name, file_path=f"{name}.py", class_name="Check", repository=repository, timeout=10
    )
    await definition.save(db=db)
    return definition


async def test_gather_feature_information_counts_definitions_on_the_default_branch(
    telemetry_environment: InfrahubDatabase,
) -> None:
    """The definition keys count the nodes that exist on the default branch, not every vertex with the label."""
    db = telemetry_environment
    default_branch = registry.get_branch_from_registry()
    repository = await Node.init(db=db, schema=InfrahubKind.REPOSITORY)
    await repository.new(db=db, name="repo01", location="git@github.com:user/repo01.git", commit="aaaaaaaaa")
    await repository.save(db=db)

    await _create_check_definition(db=db, name="kept", repository=repository, branch_name=default_branch.name)
    deleted = await _create_check_definition(
        db=db, name="deleted", repository=repository, branch_name=default_branch.name
    )
    current = await NodeManager.get_one(db=db, id=deleted.id, raise_on_error=True)
    await current.delete(db=db)
    other_branch = await create_branch(branch_name="definition-branch", db=db)
    await _create_check_definition(db=db, name="branch-only", repository=repository, branch_name=other_branch.name)

    data = await gather_feature_information.fn()

    assert data[InfrahubKind.CHECKDEFINITION] == 1
    assert data[InfrahubKind.ARTIFACTDEFINITION] == 0
    assert data[InfrahubKind.GENERATORDEFINITION] == 0
    assert data[InfrahubKind.REPOSITORY] == 1


async def test_gather_feature_information_definition_timeout_nulls_only_the_definitions(
    telemetry_environment: InfrahubDatabase, dependency_provider: Provider
) -> None:
    db = telemetry_environment
    repository = await Node.init(db=db, schema=InfrahubKind.REPOSITORY)
    await repository.new(db=db, name="repo01", location="git@github.com:user/repo01.git", commit="aaaaaaaaa")
    await repository.save(db=db)
    failing_db = TimingOutQueryInfrahubDatabase.from_db(db=db, failing_query_names={"count-nodes-by-kinds"})

    async def build_failing_database() -> InfrahubDatabase:
        return failing_db

    with override_dependency(build_database, build_failing_database, dependency_provider=dependency_provider):
        data = await gather_feature_information.fn()

    assert {kind: data[kind] for kind in _DEFINITION_KINDS} == dict.fromkeys(_DEFINITION_KINDS)
    assert data[InfrahubKind.REPOSITORY] == 1


async def test_gather_full_report_contains_no_customer_defined_name(
    telemetry_environment: InfrahubDatabase,
    car_person_data_generic: dict[str, Node],
    artifact_definition: Node,
    generator_definitions: list[Node],
) -> None:
    """A report on customer-defined kinds that have an artifact and a generator instance names none of them."""
    db = telemetry_environment
    car = car_person_data_generic["c3"]
    await create_generated_artifact(db=db, definition=artifact_definition, target=car, name="nolt-config")
    await create_generator_instance(db=db, definition=generator_definitions[0], target=car)

    gatherer = await build_anonymous_telemetry_gatherer(await get_database())
    data = await gatherer.gather()

    assert data.database.node_count["artifact_target"] == 4
    assert data.database.node_count["with_generated_artifact"] == 1
    assert data.database.node_count["with_generator_instance"] == 1
    assert data.features[InfrahubKind.ARTIFACTDEFINITION] == 1
    assert data.features[InfrahubKind.GENERATORDEFINITION] == 2
    report = data.model_dump_json()
    assert [name for name in _CUSTOMER_DEFINED_NAMES if name in report] == []


class EmptyWindowActivityGatherer:
    """Assemble activity_24h over a far-past window no test seeds, via the real counters.

    The sources succeed but legitimately count nothing, isolating the empty -> 0 case from the
    session-shared event store other modules populate around the live window.
    """

    async def gather(self) -> TelemetryActivity24hData:
        async with get_client(sync_client=False) as client:
            logins = await count_windowed_event.fn(
                client=client,
                event_name=AccountLoggedInEvent.event_name,
                window_start=_EMPTY_WINDOW_START,
                window_end=_EMPTY_WINDOW_END,
            )
            unique_logins = await count_windowed_unique_resources.fn(
                client=client,
                event_name=AccountLoggedInEvent.event_name,
                window_start=_EMPTY_WINDOW_START,
                window_end=_EMPTY_WINDOW_END,
            )
            webhook_success, webhook_failure = await count_webhook_runs.fn(
                client=client, window_start=_EMPTY_WINDOW_START, window_end=_EMPTY_WINDOW_END
            )
        return TelemetryActivity24hData(
            logins=logins,
            unique_logins=unique_logins,
            checks_started=0,
            checks_passed=0,
            checks_failed=0,
            artifacts_created=0,
            artifacts_updated=0,
            branches_created=0,
            branches_merged=0,
            branches_deleted=0,
            webhooks_fired_success=webhook_success,
            webhooks_fired_failure=webhook_failure,
        )


async def test_gather_genuine_empty_activity_is_zero(telemetry_environment: InfrahubDatabase) -> None:
    """An empty window yields 0 on the activity counts, never null (a succeeded-but-empty source)."""
    gatherer = await _build_gatherer(activity_gatherer=EmptyWindowActivityGatherer())
    data = await gatherer.gather()

    assert data.activity_24h.logins == 0
    assert data.activity_24h.unique_logins == 0
    assert data.activity_24h.webhooks_fired_success == 0
    assert data.activity_24h.webhooks_fired_failure == 0


class BoomAccountGatherer:
    async def gather(self) -> TelemetryAccountData:
        raise RuntimeError("accounts source unavailable")


class BoomActivityGatherer:
    async def gather(self) -> TelemetryActivity24hData:
        raise RuntimeError("activity source unavailable")


class BoomActiveBranchCounter:
    async def gather(self) -> int:
        raise RuntimeError("branch source unavailable")


class BoomTaskManagerDatabaseGatherer:
    async def gather(self) -> TelemetryTaskManagerDatabaseData:
        raise RuntimeError("task manager database source unavailable")


async def test_gather_one_source_fails_others_populated_and_stored(
    telemetry_environment: InfrahubDatabase,
) -> None:
    """One failing source nulls only its own fields; the rest is populated and still storable."""
    db = telemetry_environment

    gatherer = await _build_gatherer(account_gatherer=BoomAccountGatherer())
    data = await gatherer.gather()

    assert data.accounts.active is None
    assert data.accounts.groups is None

    assert data.branches.active is not None
    assert data.database.node_count["corenode"] is not None
    for field in _ACTIVITY_FIELDS:
        assert getattr(data.activity_24h, field) is not None, field

    # The payload still persists end to end despite the failed source.
    snapshot = await _store_snapshot(db=db, data=data)
    repository = TelemetrySnapshotRepository(db=db)
    stored = await repository.get_list(limit=1)
    assert stored
    assert str(stored[0].uuid) == str(snapshot.uuid)


async def test_gather_activity_source_fails_only_activity_null(
    telemetry_environment: InfrahubDatabase,
) -> None:
    """A failing activity source nulls the whole activity_24h object, leaving the rest intact."""
    gatherer = await _build_gatherer(activity_gatherer=BoomActivityGatherer())
    data = await gatherer.gather()

    for field in _ACTIVITY_FIELDS:
        assert getattr(data.activity_24h, field) is None, field

    # Accounts and the active-branch count are unaffected.
    assert data.accounts.active is not None
    assert data.branches.active is not None
    assert data.database.node_count["corenode"] is not None


async def test_gather_branch_source_fails_only_branch_active_null(
    telemetry_environment: InfrahubDatabase,
) -> None:
    """A failing active-branch counter nulls only branches.active; branches.total is intact."""
    gatherer = await _build_gatherer(active_branch_counter=BoomActiveBranchCounter())
    data = await gatherer.gather()

    assert data.branches.active is None
    # branches.total is computed directly from the registry and is never nullable.
    assert isinstance(data.branches.total, int)
    assert data.accounts.active is not None


async def test_gather_task_manager_database_source_fails_only_its_field_null(
    telemetry_environment: InfrahubDatabase,
) -> None:
    """A failing task manager database source nulls only prefect.database; the rest of the Prefect block is intact."""
    gatherer = await _build_gatherer(task_manager_database_gatherer=BoomTaskManagerDatabaseGatherer())
    data = await gatherer.gather()

    assert data.prefect.database is None
    assert data.prefect.events
    assert data.accounts.active is not None


async def test_gather_failing_license_service_reports_the_unknown_state(
    telemetry_environment: InfrahubDatabase,
) -> None:
    """A license service that raises gives the unknown state and leaves the rest of the payload intact."""
    gatherer = await _build_gatherer(license_service=FailingLicenseService())
    data = await gatherer.gather()

    assert data.license == TelemetryLicenseData(status="unknown", kind=None, starts_at=None, ends_at=None)
    assert data.accounts.active is not None
    assert data.branches.active is not None


TELEMETRY_ENDPOINT = "https://telemetry.example.com/snapshots"
EVALUATION_ENDED = LicenseStatus(
    status=LicenseValidity.INVALID,
    kind="evaluation",
    label="Evaluation ended",
    starts_at=datetime(2026, 6, 1, 9, 30, tzinfo=UTC),
    ends_at=datetime(2026, 7, 1, 9, 30, tzinfo=UTC),
)


@pytest.fixture
def telemetry_http(monkeypatch: pytest.MonkeyPatch, dependency_provider: Provider) -> Generator[MemoryHTTP]:
    """Send telemetry to an in-memory endpoint that accepts every snapshot and keeps what it received."""
    http = MemoryHTTP()
    http.add_post_response(
        url=TELEMETRY_ENDPOINT,
        response=httpx.Response(status_code=200, request=httpx.Request(method="POST", url=TELEMETRY_ENDPOINT)),
    )
    monkeypatch.setattr(config.SETTINGS.main, "telemetry_optout", False)
    monkeypatch.setattr(config.SETTINGS.main, "telemetry_endpoint", TELEMETRY_ENDPOINT)
    with override_dependency(build_http_service, lambda: http, dependency_provider=dependency_provider):
        yield http


async def _run_telemetry_flow(db: InfrahubDatabase) -> TelemetrySnapshot:
    """Run the daily telemetry flow and return the one snapshot it stored."""
    repository = TelemetrySnapshotRepository(db=db)
    stored_before = await repository.count()

    await send_telemetry_push()

    assert await repository.count() == stored_before + 1
    newest = await repository.get_list(limit=1)
    return newest[0]


async def test_community_snapshot_has_no_license_key(
    telemetry_environment: InfrahubDatabase, telemetry_http: MemoryHTTP
) -> None:
    stored = await _run_telemetry_flow(db=telemetry_environment)

    assert "license" not in stored.data
    assert len(telemetry_http.posts) == 1
    sent = telemetry_http.posts[0].json
    assert isinstance(sent, dict)
    assert "license" not in sent["data"]


async def test_replaced_service_snapshot_carries_the_license_block_as_text(
    telemetry_environment: InfrahubDatabase,
    telemetry_http: MemoryHTTP,
    use_license_service: Callable[[LicenseService], None],
) -> None:
    use_license_service(RecordingLicenseService(status=EVALUATION_ENDED))

    stored = await _run_telemetry_flow(db=telemetry_environment)

    expected_block = {
        "status": "invalid",
        "kind": "evaluation",
        "starts_at": "2026-06-01T09:30:00+00:00",
        "ends_at": "2026-07-01T09:30:00+00:00",
    }
    assert stored.data["license"] == expected_block
    assert len(telemetry_http.posts) == 1
    sent = telemetry_http.posts[0].json
    assert isinstance(sent, dict)
    assert sent["data"]["license"] == expected_block
