import hashlib
import json
import platform
import time
from functools import partial
from typing import Any, Protocol

from prefect import flow, task
from prefect.cache_policies import NONE
from prefect.client.orchestration import get_client as get_prefect_client
from prefect.logging import get_run_logger

from infrahub import __version__, config
from infrahub.core import registry, utils
from infrahub.core.branch import Branch
from infrahub.core.constants import AccountStatus, InfrahubKind
from infrahub.core.manager import NodeManager
from infrahub.database import InfrahubDatabase
from infrahub.license.reporting import license_block
from infrahub.license.service import LicenseStatusReader
from infrahub.services.component import COMPONENT_API_SERVER, COMPONENT_GIT_AGENT, InfrahubComponent, WorkerInfo
from infrahub.workers.dependencies import get_component, get_database, get_http, get_license_service

from .constants import (
    TELEMETRY_KIND,
    TELEMETRY_VERSION,
    RemoteSendStatus,
)
from .database import DEFINITION_KINDS, count_definitions, gather_database_information
from .models import (
    TelemetryAccountData,
    TelemetryActivity24hData,
    TelemetryBranchData,
    TelemetryComponentData,
    TelemetryContainerData,
    TelemetryData,
    TelemetryLicenseData,
    TelemetrySchemaData,
    TelemetryTaskManagerDatabaseData,
    TelemetryWorkerData,
)
from .repository import TelemetrySnapshotRepository
from .resources import WorkerResourceReading
from .snapshot import TelemetrySnapshot
from .task_manager import (
    ValidatorKindReader,
    gather_activity_24h,
    gather_prefect_information,
    gather_task_manager_database,
)
from .utils import determine_infrahub_type, safe_metric


@task(name="telemetry-schema-information", task_run_name="Gather Schema Information", cache_policy=NONE)
async def gather_schema_information(branch: Branch) -> TelemetrySchemaData:
    main_schema = registry.schema.get_schema_branch(name=branch.name)
    return TelemetrySchemaData(
        node_count=len(main_schema.node_names),
        generic_count=len(main_schema.generic_names),
        last_update=branch.schema_changed_at or "",
    )


@task(name="telemetry-feature-information", task_run_name="Gather Feature Information", cache_policy=NONE)
async def gather_feature_information() -> dict[str, int | None]:
    database = await get_database()
    async with database.start_session(read_only=True) as db:
        data: dict[str, int | None] = {}
        features_to_count = [
            InfrahubKind.ARTIFACT,
            InfrahubKind.RESOURCEPOOL,
            InfrahubKind.REPOSITORY,
            InfrahubKind.GENERICGROUP,
            InfrahubKind.PROFILE,
            InfrahubKind.PROPOSEDCHANGE,
            InfrahubKind.OBJECTTEMPLATE,
            InfrahubKind.TRANSFORM,
            InfrahubKind.WEBHOOK,
        ]
        for kind in features_to_count:
            data[kind] = await utils.count_nodes(db=db, label=kind)

        definition_counts = await safe_metric(count_definitions(db=db), metric="features definition counts")
        for kind in DEFINITION_KINDS:
            data[kind] = definition_counts[kind] if definition_counts is not None else None

        return data


@task(name="telemetry-account-information", task_run_name="Gather Account Information", cache_policy=NONE)
async def gather_account_information(db: InfrahubDatabase) -> TelemetryAccountData:
    """Gather active-account and account-group counts on the default branch."""
    default_branch = registry.get_branch_from_registry()

    active = await safe_metric(
        NodeManager.count(
            db=db,
            schema=InfrahubKind.ACCOUNT,
            filters={"status__value": AccountStatus.ACTIVE.value},
            branch=default_branch,
        ),
        metric="accounts.active",
    )
    groups = await safe_metric(
        NodeManager.count(
            db=db,
            schema=InfrahubKind.ACCOUNTGROUP,
            branch=default_branch,
        ),
        metric="accounts.groups",
    )

    return TelemetryAccountData(active=active, groups=groups)


async def count_active_branches(db: InfrahubDatabase) -> int:
    """Count open non-system branches (excludes the default, global, and terminal branches)."""
    return await Branch.get_list_count(db=db, exclude_global=True, exclude_default=True, exclude_terminal=True)


class GathererInterface[T](Protocol):
    async def gather(self) -> T: ...


class DefaultAccountGatherer:
    def __init__(self, db: InfrahubDatabase) -> None:
        self.db = db

    async def gather(self) -> TelemetryAccountData:
        return await gather_account_information(db=self.db)


def list_validator_kinds(db: InfrahubDatabase) -> list[str]:
    """Return the kinds that inherit from the validator generic in the schema of the default branch."""
    default_branch = registry.get_branch_from_registry()
    schema_branch = db.schema.get_schema_branch(name=default_branch.name)
    return sorted(schema_branch.get_generic(name=InfrahubKind.VALIDATOR, duplicate=False).used_by)


class DefaultActivityGatherer:
    def __init__(self, read_validator_kinds: ValidatorKindReader) -> None:
        self.read_validator_kinds = read_validator_kinds

    async def gather(self) -> TelemetryActivity24hData:
        async with get_prefect_client(sync_client=False) as prefect_client:
            return await gather_activity_24h(client=prefect_client, read_validator_kinds=self.read_validator_kinds)


class DefaultTaskManagerDatabaseGatherer:
    async def gather(self) -> TelemetryTaskManagerDatabaseData:
        async with get_prefect_client(sync_client=False) as prefect_client:
            return await gather_task_manager_database(client=prefect_client)


class DefaultActiveBranchCounter:
    def __init__(self, db: InfrahubDatabase) -> None:
        self.db = db

    async def gather(self) -> int:
        return await count_active_branches(db=self.db)


def _component_data(workers: list[WorkerInfo], readings: list[WorkerResourceReading]) -> TelemetryComponentData:
    """Count one component's processes and report the CPU and memory of one of its containers.

    Every copy of a component is assumed to run with the same settings, so one
    container stands for all of them. If a process could read only some of its
    figures, the most complete reading is used.
    """
    total = len(workers)
    active = len([worker for worker in workers if worker.active])
    if not readings:
        return TelemetryComponentData(total=total, active=active)
    chosen = max(readings, key=_reported_field_count)
    return TelemetryComponentData(
        total=total,
        active=active,
        processes_per_container=chosen.processes_per_container,
        per_container=TelemetryContainerData(
            processor_available=chosen.processor_available,
            processor_assigned=chosen.processor_assigned,
            memory_total=chosen.memory_total,
            memory_available=chosen.memory_available,
        ),
    )


def _reported_field_count(reading: WorkerResourceReading) -> int:
    return sum(value is not None for value in reading.model_dump(exclude={"processes_per_container"}).values())


class AnonymousTelemetryGatherer:
    """Assemble the full telemetry payload from its injected metric sources."""

    def __init__(
        self,
        *,
        database: InfrahubDatabase,
        component: InfrahubComponent,
        account_gatherer: GathererInterface[TelemetryAccountData],
        activity_gatherer: GathererInterface[TelemetryActivity24hData],
        active_branch_counter: GathererInterface[int],
        task_manager_database_gatherer: GathererInterface[TelemetryTaskManagerDatabaseData],
        license_status_reader: LicenseStatusReader,
    ) -> None:
        self.database = database
        self.component = component
        self.account_gatherer = account_gatherer
        self.activity_gatherer = activity_gatherer
        self.active_branch_counter = active_branch_counter
        self.task_manager_database_gatherer = task_manager_database_gatherer
        self.license_status_reader = license_status_reader

    async def _gather_license(self) -> TelemetryLicenseData | None:
        return license_block(status=await self.license_status_reader.read(db=self.database))

    async def gather(self) -> TelemetryData:
        start_time = time.time()

        default_branch = registry.get_branch_from_registry()
        workers = await self.component.list_workers(branch=default_branch.name, schema_hash=False)
        # The server and task_workers blocks break the workers count down by component.
        task_workers = [worker for worker in workers if worker.component == COMPONENT_GIT_AGENT]
        api_workers = [worker for worker in workers if worker.component == COMPONENT_API_SERVER]

        active_worker_ids = {worker.id for worker in workers if worker.active}
        readings_by_component = (
            await safe_metric(
                self.component.read_worker_resources(worker_ids=active_worker_ids),
                metric="server and task_workers CPU and memory",
            )
            or {}
        )

        accounts = await safe_metric(self.account_gatherer.gather(), metric="accounts")
        activity_24h = await safe_metric(self.activity_gatherer.gather(), metric="activity_24h")
        task_manager_database = await safe_metric(
            self.task_manager_database_gatherer.gather(), metric="prefect.database"
        )
        license_data = await safe_metric(self._gather_license(), metric="license")

        data = TelemetryData(
            deployment_id=registry.id,
            execution_time=None,
            infrahub_version=__version__,
            infrahub_type=determine_infrahub_type(),
            python_version=platform.python_version(),
            platform=platform.machine(),
            workers=TelemetryWorkerData(
                total=len(workers),
                active=len([worker for worker in workers if worker.active]),
            ),
            server=_component_data(api_workers, readings_by_component.get(COMPONENT_API_SERVER, [])),
            task_workers=_component_data(task_workers, readings_by_component.get(COMPONENT_GIT_AGENT, [])),
            branches=TelemetryBranchData(
                total=len(registry.branch),
                active=await safe_metric(self.active_branch_counter.gather(), metric="branches.active"),
            ),
            accounts=accounts if accounts is not None else TelemetryAccountData(),
            activity_24h=activity_24h if activity_24h is not None else TelemetryActivity24hData(),
            features=await gather_feature_information(),
            schema_info=await gather_schema_information(branch=default_branch),
            database=await gather_database_information(db=self.database),
            prefect=await gather_prefect_information(),
            license=license_data,
        )

        data.prefect.database = task_manager_database
        data.execution_time = time.time() - start_time

        return data


async def build_anonymous_telemetry_gatherer(database: InfrahubDatabase) -> AnonymousTelemetryGatherer:
    """Wire the telemetry gatherer with its real collaborators."""
    component = await get_component()
    return AnonymousTelemetryGatherer(
        database=database,
        component=component,
        account_gatherer=DefaultAccountGatherer(db=database),
        activity_gatherer=DefaultActivityGatherer(read_validator_kinds=partial(list_validator_kinds, db=database)),
        active_branch_counter=DefaultActiveBranchCounter(db=database),
        task_manager_database_gatherer=DefaultTaskManagerDatabaseGatherer(),
        license_status_reader=LicenseStatusReader(service=get_license_service()),
    )


@task(name="telemetry-post-data", task_run_name="Upload data", retries=5, cache_policy=NONE)
async def post_telemetry_data(url: str, payload: dict[str, Any]) -> None:
    """Send the telemetry data to the specified URL, using HTTP POST."""
    response = await get_http().post(url=url, json=payload)
    response.raise_for_status()


@flow(name="anonymous_telemetry_send", flow_run_name="Send anonymous telemetry")
async def send_telemetry_push() -> None:
    # The worker's shared database object keeps a single session that concurrent runs must not share.
    async with (await get_database()).start_session(read_only=True) as database:
        await _send_telemetry_push(database)


async def _send_telemetry_push(database: InfrahubDatabase) -> None:
    log = get_run_logger()

    log.info("Gathering anonymous telemetry data...")
    gatherer = await build_anonymous_telemetry_gatherer(database)
    data = await gatherer.gather()
    data_dict = data.model_dump(mode="json")
    checksum = hashlib.sha256(json.dumps(data_dict).encode()).hexdigest()
    log.info(f"Anonymous usage telemetry gathered in {data.execution_time} seconds.")

    snapshot = TelemetrySnapshot(
        kind=TELEMETRY_KIND,
        payload_format=TELEMETRY_VERSION,
        deployment_id=str(registry.id) if registry.id else "",
        infrahub_version=__version__,
        data=data_dict,
        checksum=checksum,
        remote_send_status=RemoteSendStatus.PENDING,
    )

    repository = TelemetrySnapshotRepository(db=database)

    # Always store locally. If this fails, we have nothing to update later — bail out.
    try:
        await repository.save(snapshot)
        log.info(f"Telemetry snapshot stored locally (uuid={snapshot.uuid}).")
    except Exception as exc:  # noqa: BLE001
        log.warning(f"Failed to store telemetry snapshot locally: {exc}")
        return

    if config.SETTINGS.main.telemetry_optout:
        log.info("User opted out of remote telemetry. Marking snapshot as skipped.")
        snapshot.remote_send_status = RemoteSendStatus.SKIPPED
        await repository.save(snapshot)
        return

    log.info(f"Pushing anonymous telemetry data to {config.SETTINGS.main.telemetry_endpoint}...")
    payload = {
        "kind": TELEMETRY_KIND,
        "payload_format": TELEMETRY_VERSION,
        "data": data_dict,
        "checksum": checksum,
    }

    try:
        await post_telemetry_data(url=config.SETTINGS.main.telemetry_endpoint, payload=payload)
        snapshot.remote_send_status = RemoteSendStatus.SENT
        log.info("Telemetry data sent to remote endpoint successfully.")
    # Best-effort telemetry: any send failure is recorded as FAILED on the snapshot, never propagated
    except Exception as exc:  # noqa: BLE001
        snapshot.remote_send_status = RemoteSendStatus.FAILED
        log.warning(f"Failed to send telemetry data to remote endpoint: {exc}")

    try:
        await repository.save(snapshot)
    # Best-effort telemetry: failing to persist the send status only warrants a warning
    except Exception as exc:  # noqa: BLE001
        log.warning(f"Failed to update snapshot remote send status: {exc}")
