from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.config import Settings
from infrahub.prefect_plugin.variables import derive_prefect_variables
from infrahub.prefect_server.retention import PREFECT_EVENT_TYPES

pytestmark = pytest.mark.usefixtures("task_manager_environment")

EVENT_RETENTION_OVERRIDES = "PREFECT_SERVER_SERVICES_DB_VACUUM_EVENT_RETENTION_OVERRIDES"
REDIS_MESSAGING_URL = "PREFECT_REDIS_MESSAGING_URL"
DOCKET_URL = "PREFECT_SERVER_DOCKET_URL"

DISTRIBUTED_VARIABLES = {
    "PREFECT_SERVER_DATABASE_MIGRATE_ON_START": "false",
    "PREFECT_SERVER_REGISTER_BLOCKS_ON_START": "false",
    "PREFECT_SERVER_EVENTS_MESSAGING_BROKER": "prefect_redis.messaging",
    "PREFECT_SERVER_EVENTS_MESSAGING_CACHE": "prefect_redis.messaging",
    "PREFECT_SERVER_EVENTS_CAUSAL_ORDERING": "prefect_redis.ordering",
    "PREFECT_SERVER_CONCURRENCY_LEASE_STORAGE": "prefect_redis.lease_storage",
}


def _derived(settings: Settings, events_retention_set_in_prefect: bool = False) -> dict[str, str]:
    variables = derive_prefect_variables(
        settings=settings, events_retention_set_in_prefect=events_retention_set_in_prefect
    )
    assert len({variable.name for variable in variables}) == len(variables)
    return {variable.name: variable.value for variable in variables}


def test_default_configuration_derives_every_prefect_setting_that_infrahub_owns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("infrahub.task_manager.settings.is_enterprise", lambda: False)

    derived = _derived(settings=Settings())

    overrides = json.loads(derived.pop(EVENT_RETENTION_OVERRIDES))
    assert overrides == dict.fromkeys(PREFECT_EVENT_TYPES, "P2D")
    assert derived == {
        "PREFECT_API_URL": "http://localhost/api",
        "PREFECT_WORKER_QUERY_SECONDS": "2",
        "PREFECT_FLOWS_HEARTBEAT_FREQUENCY": "30",
        "PREFECT_SERVER_EVENTS_MAXIMUM_RELATED_RESOURCES": "500",
        "PREFECT_SERVER_API_MAX_PARAMETER_SIZE": "0",
        "PREFECT_SERVER_DATABASE_TIMEOUT": "60",
        "PREFECT_SERVER_DATABASE_SQLALCHEMY_POOL_SIZE": "15",
        "PREFECT_SERVER_DATABASE_SQLALCHEMY_MAX_OVERFLOW": "0",
        "PREFECT_REDIS_MESSAGING_PUBLISHER_BATCH_SIZE": "5",
        "PREFECT_SERVER_SERVICES_EVENT_PERSISTER_READ_BATCH_SIZE": "1",
        "PREFECT_SERVER_SERVICES_EVENT_PERSISTER_BATCH_SIZE": "20",
        "PREFECT_SERVER_SERVICES_TASK_RUN_RECORDER_READ_BATCH_SIZE": "1",
        "PREFECT_SERVER_SERVICES_TASK_RUN_RECORDER_BATCH_SIZE": "1",
        "PREFECT_SERVER_SERVICES_TRIGGERS_READ_BATCH_SIZE": "1",
        "PREFECT_SERVER_SERVICES_DB_VACUUM_ENABLED": "events,flow_runs",
        "PREFECT_SERVER_SERVICES_DB_VACUUM_RETENTION_PERIOD": "P30D",
        "PREFECT_SERVER_EVENTS_RETENTION_PERIOD": "P7D",
    }


@dataclass
class WorkflowTestCase:
    name: str
    workflow: dict[str, Any]
    expected_api_url: str
    expected_worker_query_seconds: str


WORKFLOW_TEST_CASES: list[WorkflowTestCase] = [
    WorkflowTestCase(
        name="address_and_port",
        workflow={"address": "task-manager", "port": 4200},
        expected_api_url="http://task-manager:4200/api",
        expected_worker_query_seconds="2",
    ),
    WorkflowTestCase(
        name="tls_without_port",
        workflow={"address": "tasks.example.com", "tls_enabled": True},
        expected_api_url="https://tasks.example.com/api",
        expected_worker_query_seconds="2",
    ),
    WorkflowTestCase(
        name="polling_interval",
        workflow={"address": "task-manager", "port": 4200, "worker_polling_interval": 7},
        expected_api_url="http://task-manager:4200/api",
        expected_worker_query_seconds="7",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in WORKFLOW_TEST_CASES])
def test_the_workflow_section_gives_the_api_url_and_the_polling_interval(test_case: WorkflowTestCase) -> None:
    derived = _derived(settings=Settings(workflow=test_case.workflow))

    assert derived["PREFECT_API_URL"] == test_case.expected_api_url
    assert derived["PREFECT_WORKER_QUERY_SECONDS"] == test_case.expected_worker_query_seconds


MEDIUM_BATCH_SIZES = {
    "PREFECT_REDIS_MESSAGING_PUBLISHER_BATCH_SIZE": "10",
    "PREFECT_SERVER_SERVICES_EVENT_PERSISTER_READ_BATCH_SIZE": "40",
    "PREFECT_SERVER_SERVICES_EVENT_PERSISTER_BATCH_SIZE": "40",
    "PREFECT_SERVER_SERVICES_TASK_RUN_RECORDER_READ_BATCH_SIZE": "10",
    "PREFECT_SERVER_SERVICES_TASK_RUN_RECORDER_BATCH_SIZE": "10",
    "PREFECT_SERVER_SERVICES_TRIGGERS_READ_BATCH_SIZE": "10",
}
LARGE_BATCH_SIZES = {
    "PREFECT_REDIS_MESSAGING_PUBLISHER_BATCH_SIZE": "20",
    "PREFECT_SERVER_SERVICES_EVENT_PERSISTER_READ_BATCH_SIZE": "80",
    "PREFECT_SERVER_SERVICES_EVENT_PERSISTER_BATCH_SIZE": "80",
    "PREFECT_SERVER_SERVICES_TASK_RUN_RECORDER_READ_BATCH_SIZE": "20",
    "PREFECT_SERVER_SERVICES_TASK_RUN_RECORDER_BATCH_SIZE": "20",
    "PREFECT_SERVER_SERVICES_TRIGGERS_READ_BATCH_SIZE": "20",
}


@dataclass
class BatchSizesTestCase:
    name: str
    size: str
    expected: dict[str, str]


BATCH_SIZES_TEST_CASES: list[BatchSizesTestCase] = [
    BatchSizesTestCase(name="medium", size="medium", expected=MEDIUM_BATCH_SIZES),
    BatchSizesTestCase(name="medium_data", size="medium-data", expected=MEDIUM_BATCH_SIZES),
    BatchSizesTestCase(name="large", size="large", expected=LARGE_BATCH_SIZES),
    BatchSizesTestCase(name="large_data", size="large-data", expected=LARGE_BATCH_SIZES),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in BATCH_SIZES_TEST_CASES])
def test_batch_sizes_follow_the_size_of_the_deployment(test_case: BatchSizesTestCase) -> None:
    derived = _derived(settings=Settings(main={"size": test_case.size}))

    assert {name: derived[name] for name in test_case.expected} == test_case.expected


@dataclass
class DistributedTestCase:
    name: str
    cache: dict[str, Any]
    expected_messaging_url: str
    expected_docket_url: str


DISTRIBUTED_TEST_CASES: list[DistributedTestCase] = [
    DistributedTestCase(
        name="address_only",
        cache={"address": "cache"},
        expected_messaging_url="redis://cache:6379/1",
        expected_docket_url="redis://cache:6379/2",
    ),
    DistributedTestCase(
        name="another_cache_database",
        cache={"address": "cache", "port": 6380, "database": 5},
        expected_messaging_url="redis://cache:6380/1",
        expected_docket_url="redis://cache:6380/2",
    ),
    DistributedTestCase(
        name="credentials",
        cache={"address": "cache", "username": "infrahub", "password": "p@ss/word"},
        expected_messaging_url="redis://infrahub:p%40ss%2Fword@cache:6379/1",
        expected_docket_url="redis://infrahub:p%40ss%2Fword@cache:6379/2",
    ),
    DistributedTestCase(
        name="tls_without_verification",
        cache={"address": "cache", "tls_enabled": True, "tls_insecure": True},
        expected_messaging_url="rediss://cache:6379/1?ssl_cert_reqs=none&ssl_check_hostname=False",
        expected_docket_url="rediss://cache:6379/2?ssl_cert_reqs=none&ssl_check_hostname=False",
    ),
    DistributedTestCase(
        name="url_with_a_database",
        cache={"url": "redis://:secret@redis.example.com:6379/0"},
        expected_messaging_url="redis://:secret@redis.example.com:6379/1",
        expected_docket_url="redis://:secret@redis.example.com:6379/2",
    ),
    DistributedTestCase(
        name="url_without_a_database",
        cache={"url": "redis://redis.example.com"},
        expected_messaging_url="redis://redis.example.com/1",
        expected_docket_url="redis://redis.example.com/2",
    ),
    DistributedTestCase(
        name="url_with_a_database_option",
        cache={"url": "redis://redis.example.com:6379?db=4&socket_timeout=5"},
        expected_messaging_url="redis://redis.example.com:6379/1?socket_timeout=5",
        expected_docket_url="redis://redis.example.com:6379/2?socket_timeout=5",
    ),
    DistributedTestCase(
        name="sentinel_url",
        cache={"url": "redis+sentinel://sentinel-a:26379,sentinel-b:26379/mymaster"},
        expected_messaging_url="redis+sentinel://sentinel-a:26379,sentinel-b:26379/mymaster/1",
        expected_docket_url="redis+sentinel://sentinel-a:26379,sentinel-b:26379/mymaster/2",
    ),
    DistributedTestCase(
        name="sentinel_url_with_a_database_and_daemon_credentials",
        cache={"url": "redis+sentinel://user:pass@sentinel-a:26379,[2001:db8::1]:26379/mymaster/0?sentinel_password=s"},
        expected_messaging_url=(
            "redis+sentinel://user:pass@sentinel-a:26379,[2001:db8::1]:26379/mymaster/1?sentinel_password=s"
        ),
        expected_docket_url=(
            "redis+sentinel://user:pass@sentinel-a:26379,[2001:db8::1]:26379/mymaster/2?sentinel_password=s"
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in DISTRIBUTED_TEST_CASES])
def test_a_distributed_task_manager_exchanges_events_through_the_redis_server_of_the_cache(
    test_case: DistributedTestCase,
) -> None:
    settings = Settings(cache=test_case.cache, task_manager={"distributed": True})

    derived = _derived(settings=settings)

    assert {name: derived[name] for name in (*DISTRIBUTED_VARIABLES, REDIS_MESSAGING_URL, DOCKET_URL)} == {
        **DISTRIBUTED_VARIABLES,
        REDIS_MESSAGING_URL: test_case.expected_messaging_url,
        DOCKET_URL: test_case.expected_docket_url,
    }


def test_a_task_manager_in_one_process_keeps_prefects_own_messaging_and_migration() -> None:
    derived = _derived(settings=Settings(cache={"address": "cache"}))

    assert not {*DISTRIBUTED_VARIABLES, REDIS_MESSAGING_URL, DOCKET_URL} & derived.keys()


@dataclass
class OverridesTestCase:
    name: str
    activity_log: str
    prefect_own_events: str
    events_retention_set_in_prefect: bool
    expected_overrides: dict[str, str]


OVERRIDES_TEST_CASES: list[OverridesTestCase] = [
    OverridesTestCase(
        name="own_events_shorter",
        activity_log="7d",
        prefect_own_events="3d",
        events_retention_set_in_prefect=False,
        expected_overrides=dict.fromkeys(PREFECT_EVENT_TYPES, "P3D"),
    ),
    OverridesTestCase(
        name="own_events_as_long_as_the_activity_log",
        activity_log="7d",
        prefect_own_events="7d",
        events_retention_set_in_prefect=False,
        expected_overrides={},
    ),
    OverridesTestCase(
        name="events_retention_set_in_prefect",
        activity_log="7d",
        prefect_own_events="7d",
        events_retention_set_in_prefect=True,
        expected_overrides=dict.fromkeys(PREFECT_EVENT_TYPES, "P7D"),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in OVERRIDES_TEST_CASES])
def test_overrides_are_written_only_when_they_can_shorten_the_event_retention(test_case: OverridesTestCase) -> None:
    """An event retention set in Prefect may be longer than prefect_own_events, so the overrides are kept for it."""
    retention = {"activity_log": test_case.activity_log, "prefect_own_events": test_case.prefect_own_events}
    settings = Settings(task_manager={"retention": retention})

    derived = _derived(settings=settings, events_retention_set_in_prefect=test_case.events_retention_set_in_prefect)

    assert json.loads(derived[EVENT_RETENTION_OVERRIDES]) == test_case.expected_overrides
