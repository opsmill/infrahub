from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from infrahub.config import InfrahubSize
from infrahub.prefect_server.retention import (
    EVENT_RETENTION_OVERRIDES,
    EVENTS_RETENTION_PERIOD,
    PREFECT_EVENT_TYPES,
    VACUUM_ENABLED,
    VACUUM_RETENTION_PERIOD,
    build_prefect_retention_env,
)
from infrahub.redis_connection import build_cache_connection_string

if TYPE_CHECKING:
    from collections.abc import Mapping

    from infrahub.config import CacheSettings, Settings, WorkflowSettings
    from infrahub.task_manager.settings import TaskManagerRetentionSettings, TaskManagerSettings

API_URL = "PREFECT_API_URL"
WORKER_QUERY_SECONDS = "PREFECT_WORKER_QUERY_SECONDS"
FLOWS_HEARTBEAT_FREQUENCY = "PREFECT_FLOWS_HEARTBEAT_FREQUENCY"
EVENTS_MAXIMUM_RELATED_RESOURCES = "PREFECT_SERVER_EVENTS_MAXIMUM_RELATED_RESOURCES"
API_MAX_PARAMETER_SIZE = "PREFECT_SERVER_API_MAX_PARAMETER_SIZE"
DATABASE_TIMEOUT = "PREFECT_SERVER_DATABASE_TIMEOUT"
DATABASE_POOL_SIZE = "PREFECT_SERVER_DATABASE_SQLALCHEMY_POOL_SIZE"
DATABASE_MAX_OVERFLOW = "PREFECT_SERVER_DATABASE_SQLALCHEMY_MAX_OVERFLOW"
DATABASE_MIGRATE_ON_START = "PREFECT_SERVER_DATABASE_MIGRATE_ON_START"
REGISTER_BLOCKS_ON_START = "PREFECT_SERVER_REGISTER_BLOCKS_ON_START"
MESSAGING_BROKER = "PREFECT_SERVER_EVENTS_MESSAGING_BROKER"
MESSAGING_CACHE = "PREFECT_SERVER_EVENTS_MESSAGING_CACHE"
CAUSAL_ORDERING = "PREFECT_SERVER_EVENTS_CAUSAL_ORDERING"
CONCURRENCY_LEASE_STORAGE = "PREFECT_SERVER_CONCURRENCY_LEASE_STORAGE"
DOCKET_URL = "PREFECT_SERVER_DOCKET_URL"
REDIS_MESSAGING_URL = "PREFECT_REDIS_MESSAGING_URL"
REDIS_MESSAGING_PUBLISHER_BATCH_SIZE = "PREFECT_REDIS_MESSAGING_PUBLISHER_BATCH_SIZE"
EVENT_PERSISTER_READ_BATCH_SIZE = "PREFECT_SERVER_SERVICES_EVENT_PERSISTER_READ_BATCH_SIZE"
EVENT_PERSISTER_BATCH_SIZE = "PREFECT_SERVER_SERVICES_EVENT_PERSISTER_BATCH_SIZE"
TASK_RUN_RECORDER_READ_BATCH_SIZE = "PREFECT_SERVER_SERVICES_TASK_RUN_RECORDER_READ_BATCH_SIZE"
TASK_RUN_RECORDER_BATCH_SIZE = "PREFECT_SERVER_SERVICES_TASK_RUN_RECORDER_BATCH_SIZE"
TRIGGERS_READ_BATCH_SIZE = "PREFECT_SERVER_SERVICES_TRIGGERS_READ_BATCH_SIZE"

REDIS_MESSAGING_HOST = "PREFECT_REDIS_MESSAGING_HOST"
REDIS_MESSAGING_DB = "PREFECT_REDIS_MESSAGING_DB"
# Each of these settings with the cache setting that gives the same detail of the connection.
REDIS_MESSAGING_CACHE_SETTINGS = {
    "PREFECT_REDIS_MESSAGING_PORT": "cache.port",
    "PREFECT_REDIS_MESSAGING_USERNAME": "cache.username",
    "PREFECT_REDIS_MESSAGING_PASSWORD": "cache.password",
    "PREFECT_REDIS_MESSAGING_SSL": "cache.tls_enabled",
}

# Events that carry more related resources than the task manager accepts close its event stream, and an event of a large diff carries hundreds.
EVENTS_MAXIMUM_RELATED_RESOURCES_DEFAULT = 500
# Flow run parameters carry lists of node identifiers, which no fixed size bounds.
API_MAX_PARAMETER_SIZE_UNLIMITED = 0
FLOWS_HEARTBEAT_FREQUENCY_SECONDS = 30
DATABASE_TIMEOUT_SECONDS = 60
# A fixed pool keeps the connections of every task manager process within the limit of its PostgreSQL server.
DATABASE_POOL_SIZE_DEFAULT = 15
DATABASE_MAX_OVERFLOW_DEFAULT = 0

# The cache uses database 0 unless `cache.database` or the cache URL names another one.
MESSAGING_REDIS_DATABASE = 1
DOCKET_REDIS_DATABASE = 2

REDIS_MESSAGING_MODULE = "prefect_redis.messaging"
REDIS_ORDERING_MODULE = "prefect_redis.ordering"
REDIS_LEASE_STORAGE_MODULE = "prefect_redis.lease_storage"


@dataclass(frozen=True)
class BatchSizes:
    publisher: int
    event_persister_read: int
    event_persister: int
    task_run_recorder_read: int
    task_run_recorder: int
    triggers_read: int


_SMALL_BATCHES = BatchSizes(
    publisher=5,
    event_persister_read=1,
    event_persister=20,
    task_run_recorder_read=1,
    task_run_recorder=1,
    triggers_read=1,
)
_MEDIUM_BATCHES = BatchSizes(
    publisher=10,
    event_persister_read=40,
    event_persister=40,
    task_run_recorder_read=10,
    task_run_recorder=10,
    triggers_read=10,
)
_LARGE_BATCHES = BatchSizes(
    publisher=20,
    event_persister_read=80,
    event_persister=80,
    task_run_recorder_read=20,
    task_run_recorder=20,
    triggers_read=20,
)

# The data sizes hold more data than their base size and run as many tasks, so they take its batch sizes.
BATCH_SIZES: dict[InfrahubSize, BatchSizes] = {
    InfrahubSize.SMALL: _SMALL_BATCHES,
    InfrahubSize.MEDIUM: _MEDIUM_BATCHES,
    InfrahubSize.MEDIUM_DATA: _MEDIUM_BATCHES,
    InfrahubSize.LARGE: _LARGE_BATCHES,
    InfrahubSize.LARGE_DATA: _LARGE_BATCHES,
}


@dataclass(frozen=True)
class DerivedVariable:
    """A Prefect variable with the value that Infrahub's configuration gives it.

    Attributes:
        setting: The Infrahub setting the value comes from, or None for a value that Infrahub fixes.
        also_replaced_by: Other Prefect variables that replace this one when a Prefect source sets them.
        overrides: Other Prefect variables that Prefect ignores while this one is set, each with what Infrahub uses instead.

    """

    name: str
    value: str
    setting: str | None = None
    also_replaced_by: tuple[str, ...] = ()
    overrides: Mapping[str, str] = field(default_factory=dict)


def _workflow_variables(workflow: WorkflowSettings) -> list[DerivedVariable]:
    return [
        DerivedVariable(name=API_URL, value=workflow.api_endpoint, setting="workflow.address"),
        DerivedVariable(
            name=WORKER_QUERY_SECONDS,
            value=str(workflow.worker_polling_interval),
            setting="workflow.worker_polling_interval",
        ),
        DerivedVariable(name=FLOWS_HEARTBEAT_FREQUENCY, value=str(FLOWS_HEARTBEAT_FREQUENCY_SECONDS)),
    ]


def _server_variables() -> list[DerivedVariable]:
    return [
        DerivedVariable(name=EVENTS_MAXIMUM_RELATED_RESOURCES, value=str(EVENTS_MAXIMUM_RELATED_RESOURCES_DEFAULT)),
        DerivedVariable(name=API_MAX_PARAMETER_SIZE, value=str(API_MAX_PARAMETER_SIZE_UNLIMITED)),
        DerivedVariable(name=DATABASE_TIMEOUT, value=str(DATABASE_TIMEOUT_SECONDS)),
        DerivedVariable(name=DATABASE_POOL_SIZE, value=str(DATABASE_POOL_SIZE_DEFAULT)),
        DerivedVariable(name=DATABASE_MAX_OVERFLOW, value=str(DATABASE_MAX_OVERFLOW_DEFAULT)),
    ]


def _batch_size_variables(size: InfrahubSize) -> list[DerivedVariable]:
    sizes = BATCH_SIZES[size]
    setting = "main.size"
    return [
        DerivedVariable(name=REDIS_MESSAGING_PUBLISHER_BATCH_SIZE, value=str(sizes.publisher), setting=setting),
        DerivedVariable(name=EVENT_PERSISTER_READ_BATCH_SIZE, value=str(sizes.event_persister_read), setting=setting),
        DerivedVariable(name=EVENT_PERSISTER_BATCH_SIZE, value=str(sizes.event_persister), setting=setting),
        DerivedVariable(
            name=TASK_RUN_RECORDER_READ_BATCH_SIZE, value=str(sizes.task_run_recorder_read), setting=setting
        ),
        DerivedVariable(name=TASK_RUN_RECORDER_BATCH_SIZE, value=str(sizes.task_run_recorder), setting=setting),
        DerivedVariable(name=TRIGGERS_READ_BATCH_SIZE, value=str(sizes.triggers_read), setting=setting),
    ]


def _overridden_by_messaging_url(cache: CacheSettings) -> dict[str, str]:
    """Return the settings that Prefect would apply to its default server, localhost, if Infrahub did not set the URL."""
    return {REDIS_MESSAGING_DB: f"database {MESSAGING_REDIS_DATABASE}"} | {
        name: "cache.url" if cache.url is not None else setting
        for name, setting in REDIS_MESSAGING_CACHE_SETTINGS.items()
    }


def _distributed_variables(cache: CacheSettings) -> list[DerivedVariable]:
    setting = "task_manager.distributed"
    return [
        DerivedVariable(name=DATABASE_MIGRATE_ON_START, value="false", setting=setting),
        DerivedVariable(name=REGISTER_BLOCKS_ON_START, value="false", setting=setting),
        DerivedVariable(name=MESSAGING_BROKER, value=REDIS_MESSAGING_MODULE, setting=setting),
        DerivedVariable(name=MESSAGING_CACHE, value=REDIS_MESSAGING_MODULE, setting=setting),
        DerivedVariable(name=CAUSAL_ORDERING, value=REDIS_ORDERING_MODULE, setting=setting),
        DerivedVariable(name=CONCURRENCY_LEASE_STORAGE, value=REDIS_LEASE_STORAGE_MODULE, setting=setting),
        DerivedVariable(
            name=REDIS_MESSAGING_URL,
            value=build_cache_connection_string(cache=cache, database=MESSAGING_REDIS_DATABASE),
            setting="cache",
            also_replaced_by=(REDIS_MESSAGING_HOST,),
            overrides=_overridden_by_messaging_url(cache=cache),
        ),
        DerivedVariable(
            name=DOCKET_URL,
            value=build_cache_connection_string(cache=cache, database=DOCKET_REDIS_DATABASE),
            setting="cache",
        ),
    ]


def _retention_variables(
    retention: TaskManagerRetentionSettings, events_retention_set_in_prefect: bool
) -> list[DerivedVariable]:
    # Prefect deletes every event older than the general retention anyway, so overrides that are not shorter only add delete queries.
    write_overrides = events_retention_set_in_prefect or retention.prefect_own_events < retention.activity_log
    values = build_prefect_retention_env(settings=retention, event_types=PREFECT_EVENT_TYPES if write_overrides else ())
    return [
        DerivedVariable(name=VACUUM_ENABLED, value=values[VACUUM_ENABLED]),
        DerivedVariable(
            name=VACUUM_RETENTION_PERIOD,
            value=values[VACUUM_RETENTION_PERIOD],
            setting="task_manager.retention.task_history",
        ),
        DerivedVariable(
            name=EVENTS_RETENTION_PERIOD,
            value=values[EVENTS_RETENTION_PERIOD],
            setting="task_manager.retention.activity_log",
        ),
        DerivedVariable(
            name=EVENT_RETENTION_OVERRIDES,
            value=values[EVENT_RETENTION_OVERRIDES],
            setting="task_manager.retention.prefect_own_events",
        ),
    ]


def _task_manager_variables(
    task_manager: TaskManagerSettings, cache: CacheSettings, size: InfrahubSize, events_retention_set_in_prefect: bool
) -> list[DerivedVariable]:
    variables = [
        *_server_variables(),
        *_batch_size_variables(size=size),
        *_retention_variables(
            retention=task_manager.retention, events_retention_set_in_prefect=events_retention_set_in_prefect
        ),
    ]
    if task_manager.distributed:
        variables.extend(_distributed_variables(cache=cache))
    return variables


def derive_prefect_variables(settings: Settings, events_retention_set_in_prefect: bool) -> list[DerivedVariable]:
    """Return the Prefect variables that Infrahub's configuration determines, the same in every Infrahub process.

    Args:
        events_retention_set_in_prefect: Whether a Prefect source sets the event retention, which then replaces
            `task_manager.retention.activity_log` while the per-type retentions still apply.

    """
    return [
        *_workflow_variables(workflow=settings.workflow),
        *_task_manager_variables(
            task_manager=settings.task_manager,
            cache=settings.cache,
            size=settings.main.size,
            events_retention_set_in_prefect=events_retention_set_in_prefect,
        ),
    ]
