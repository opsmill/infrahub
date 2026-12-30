from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.config import Settings
from infrahub.prefect_plugin.environment import forget_written_variables, resolve_prefect_environment
from infrahub.prefect_plugin.sources import PrefectSources
from tests.helpers.task_manager_retention import (
    EVENT_RETENTION_OVERRIDES,
    EVENTS_RETENTION_PERIOD,
    LEGACY_EVENTS_RETENTION_PERIOD,
    VACUUM_ENABLED,
    VACUUM_RETENTION_PERIOD,
    WRITTEN_VARIABLES,
)

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub.prefect_plugin.environment import PrefectEnvironment

pytestmark = pytest.mark.usefixtures("task_manager_environment")

API_URL = "PREFECT_API_URL"
WORKER_QUERY_SECONDS = "PREFECT_WORKER_QUERY_SECONDS"
REDIS_MESSAGING_URL = "PREFECT_REDIS_MESSAGING_URL"
REDIS_MESSAGING_HOST = "PREFECT_REDIS_MESSAGING_HOST"
REDIS_MESSAGING_USERNAME = "PREFECT_REDIS_MESSAGING_USERNAME"
REDIS_MESSAGING_PASSWORD = "PREFECT_REDIS_MESSAGING_PASSWORD"
DOCKET_URL = "PREFECT_SERVER_DOCKET_URL"
EVENT_PERSISTER_BATCH_SIZE = "PREFECT_SERVER_SERVICES_EVENT_PERSISTER_BATCH_SIZE"

VARIABLES_OF_A_TASK_MANAGER_IN_ONE_PROCESS = {
    API_URL,
    WORKER_QUERY_SECONDS,
    "PREFECT_FLOWS_HEARTBEAT_FREQUENCY",
    "PREFECT_SERVER_EVENTS_MAXIMUM_RELATED_RESOURCES",
    "PREFECT_SERVER_API_MAX_PARAMETER_SIZE",
    "PREFECT_SERVER_DATABASE_TIMEOUT",
    "PREFECT_SERVER_DATABASE_SQLALCHEMY_POOL_SIZE",
    "PREFECT_SERVER_DATABASE_SQLALCHEMY_MAX_OVERFLOW",
    "PREFECT_REDIS_MESSAGING_PUBLISHER_BATCH_SIZE",
    "PREFECT_SERVER_SERVICES_EVENT_PERSISTER_READ_BATCH_SIZE",
    EVENT_PERSISTER_BATCH_SIZE,
    "PREFECT_SERVER_SERVICES_TASK_RUN_RECORDER_READ_BATCH_SIZE",
    "PREFECT_SERVER_SERVICES_TASK_RUN_RECORDER_BATCH_SIZE",
    "PREFECT_SERVER_SERVICES_TRIGGERS_READ_BATCH_SIZE",
    VACUUM_ENABLED,
    VACUUM_RETENTION_PERIOD,
    EVENTS_RETENTION_PERIOD,
    EVENT_RETENTION_OVERRIDES,
}

REDIS_VARIABLES_OF_A_DISTRIBUTED_TASK_MANAGER = {
    "PREFECT_SERVER_DATABASE_MIGRATE_ON_START",
    "PREFECT_SERVER_REGISTER_BLOCKS_ON_START",
    "PREFECT_SERVER_EVENTS_MESSAGING_BROKER",
    "PREFECT_SERVER_EVENTS_MESSAGING_CACHE",
    "PREFECT_SERVER_EVENTS_CAUSAL_ORDERING",
    "PREFECT_SERVER_CONCURRENCY_LEASE_STORAGE",
    REDIS_MESSAGING_URL,
    DOCKET_URL,
}

SETTINGS: dict[str, Any] = {"workflow": {"address": "task-manager", "port": 4200}, "cache": {"address": "cache"}}


def _resolve(task_manager: dict[str, Any] | None = None, main: dict[str, Any] | None = None) -> PrefectEnvironment:
    settings = Settings(**SETTINGS, task_manager=task_manager or {}, main=main or {})
    return resolve_prefect_environment(settings=settings, sources=PrefectSources.read(), environ=os.environ)


def test_infrahub_sets_every_derived_variable_when_no_prefect_source_sets_one() -> None:
    environment = _resolve()

    assert set(environment.written) == VARIABLES_OF_A_TASK_MANAGER_IN_ONE_PROCESS
    assert environment.replaced == ()
    assert environment.warnings() == []
    assert environment.to_write() == {
        **environment.written,
        WRITTEN_VARIABLES: ",".join(sorted(VARIABLES_OF_A_TASK_MANAGER_IN_ONE_PROCESS)),
    }


@dataclass
class ReplacedTestCase:
    name: str
    environ: dict[str, str]
    expected_warnings: list[str]
    expected_not_written: set[str]
    files: dict[str, str] = field(default_factory=dict)
    task_manager: dict[str, Any] = field(default_factory=dict)


REPLACES = "replaces the value that Infrahub derives from"


def _overridden(name: str, instead: str) -> str:
    return (
        f"{name} without {REDIS_MESSAGING_HOST}, and Infrahub uses {instead} for this connection, so it has no effect"
    )


REPLACED_TEST_CASES: list[ReplacedTestCase] = [
    ReplacedTestCase(
        name="task_history_retention",
        environ={VACUUM_RETENTION_PERIOD: "P2D"},
        expected_warnings=[f"{VACUUM_RETENTION_PERIOD} is set and {REPLACES} task_manager.retention.task_history"],
        expected_not_written={VACUUM_RETENTION_PERIOD},
    ),
    ReplacedTestCase(
        name="activity_log_retention_under_its_legacy_name",
        environ={LEGACY_EVENTS_RETENTION_PERIOD: "P14D"},
        expected_warnings=[
            f"{LEGACY_EVENTS_RETENTION_PERIOD} is set and {REPLACES} task_manager.retention.activity_log"
        ],
        expected_not_written={EVENTS_RETENTION_PERIOD},
    ),
    ReplacedTestCase(
        name="own_event_retention",
        environ={EVENT_RETENTION_OVERRIDES: '{"prefect.flow-run.heartbeat": "P1D"}'},
        expected_warnings=[
            f"{EVENT_RETENTION_OVERRIDES} is set and {REPLACES} task_manager.retention.prefect_own_events"
        ],
        expected_not_written={EVENT_RETENTION_OVERRIDES},
    ),
    ReplacedTestCase(
        name="worker_polling_interval",
        environ={WORKER_QUERY_SECONDS: "3"},
        expected_warnings=[f"{WORKER_QUERY_SECONDS} is set and {REPLACES} workflow.worker_polling_interval"],
        expected_not_written={WORKER_QUERY_SECONDS},
    ),
    ReplacedTestCase(
        name="api_url_of_another_task_manager",
        environ={API_URL: "http://prefect-server:4200/api"},
        expected_warnings=[f"{API_URL} is set and {REPLACES} workflow.address"],
        expected_not_written={API_URL},
    ),
    ReplacedTestCase(
        name="batch_size",
        environ={EVENT_PERSISTER_BATCH_SIZE: "200"},
        expected_warnings=[f"{EVENT_PERSISTER_BATCH_SIZE} is set and {REPLACES} main.size"],
        expected_not_written={EVENT_PERSISTER_BATCH_SIZE},
    ),
    ReplacedTestCase(
        name="prefect_settings_file",
        environ={},
        files={"prefect.toml": "[worker]\nquery_seconds = 9\n"},
        expected_warnings=[
            f"{WORKER_QUERY_SECONDS} is set in a Prefect settings file or profile and {REPLACES} "
            "workflow.worker_polling_interval"
        ],
        expected_not_written={WORKER_QUERY_SECONDS},
    ),
    ReplacedTestCase(
        name="same_value_as_infrahub_derives",
        environ={API_URL: "http://task-manager:4200/api", WORKER_QUERY_SECONDS: "2"},
        expected_warnings=[],
        expected_not_written={API_URL, WORKER_QUERY_SECONDS},
    ),
    ReplacedTestCase(
        name="values_that_infrahub_fixes",
        environ={
            "PREFECT_API_DATABASE_TIMEOUT": "90",
            VACUUM_ENABLED: "true",
            "PREFECT_FLOWS_HEARTBEAT_FREQUENCY": "60",
        },
        expected_warnings=[],
        expected_not_written={"PREFECT_SERVER_DATABASE_TIMEOUT", VACUUM_ENABLED, "PREFECT_FLOWS_HEARTBEAT_FREQUENCY"},
    ),
    ReplacedTestCase(
        name="redis_messaging_host_of_a_distributed_task_manager",
        environ={REDIS_MESSAGING_HOST: "other-redis", "PREFECT_REDIS_MESSAGING_DB": "3"},
        task_manager={"distributed": True},
        expected_warnings=[f"{REDIS_MESSAGING_HOST} is set and {REPLACES} cache"],
        expected_not_written={REDIS_MESSAGING_URL},
    ),
    ReplacedTestCase(
        name="redis_messaging_details_without_a_host",
        environ={
            "PREFECT_REDIS_MESSAGING_PORT": "6380",
            "PREFECT_REDIS_MESSAGING_DB": "3",
            "PREFECT_REDIS_MESSAGING_SSL": "true",
        },
        task_manager={"distributed": True},
        expected_warnings=[
            _overridden("PREFECT_REDIS_MESSAGING_DB is set", instead="database 1"),
            _overridden("PREFECT_REDIS_MESSAGING_PORT is set", instead="cache.port"),
            _overridden("PREFECT_REDIS_MESSAGING_SSL is set", instead="cache.tls_enabled"),
        ],
        expected_not_written=set(),
    ),
    ReplacedTestCase(
        name="redis_messaging_password_in_a_prefect_settings_file",
        environ={},
        files={"prefect.toml": '[redis.messaging]\npassword = "secret"\n'},
        task_manager={"distributed": True},
        expected_warnings=[
            _overridden(
                f"{REDIS_MESSAGING_PASSWORD} is set in a Prefect settings file or profile", instead="cache.password"
            )
        ],
        expected_not_written=set(),
    ),
    ReplacedTestCase(
        name="redis_messaging_url_of_the_operator",
        environ={REDIS_MESSAGING_URL: "redis://other-redis:6379/3", REDIS_MESSAGING_PASSWORD: "secret"},
        task_manager={"distributed": True},
        expected_warnings=[f"{REDIS_MESSAGING_URL} is set and {REPLACES} cache"],
        expected_not_written={REDIS_MESSAGING_URL},
    ),
    ReplacedTestCase(
        name="redis_messaging_password_of_a_task_manager_in_one_process",
        environ={REDIS_MESSAGING_PASSWORD: "secret"},
        expected_warnings=[],
        expected_not_written=set(),
    ),
    ReplacedTestCase(
        name="variables_that_prefect_does_not_read",
        environ={"PREFECT_AGENT_QUERY_INTERVAL": "3"},
        expected_warnings=[
            "PREFECT_AGENT_QUERY_INTERVAL is set, and no setting of the installed Prefect release reads it, so it "
            "has no effect"
        ],
        expected_not_written=set(),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REPLACED_TEST_CASES])
def test_a_setting_that_a_prefect_source_supplies_is_left_as_it_is(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, test_case: ReplacedTestCase
) -> None:
    """An operator's explicit Prefect setting keeps precedence, with a warning when it hides an Infrahub setting."""
    for file_name, content in test_case.files.items():
        (tmp_path / file_name).write_text(content, encoding="utf-8")
    for name, value in test_case.environ.items():
        monkeypatch.setenv(name, value)

    environment = _resolve(task_manager=test_case.task_manager)

    derived = set(VARIABLES_OF_A_TASK_MANAGER_IN_ONE_PROCESS)
    if test_case.task_manager.get("distributed"):
        derived |= REDIS_VARIABLES_OF_A_DISTRIBUTED_TASK_MANAGER
    assert environment.warnings() == test_case.expected_warnings
    assert set(environment.written) == derived - test_case.expected_not_written


def test_a_distributed_task_manager_also_gets_the_redis_variables() -> None:
    environment = _resolve(task_manager={"distributed": True})

    assert set(environment.written) == (
        VARIABLES_OF_A_TASK_MANAGER_IN_ONE_PROCESS | REDIS_VARIABLES_OF_A_DISTRIBUTED_TASK_MANAGER
    )


def test_a_redis_messaging_host_keeps_the_docket_url_that_infrahub_derives(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(REDIS_MESSAGING_HOST, "other-redis")

    environment = _resolve(task_manager={"distributed": True})

    assert REDIS_MESSAGING_URL not in environment.written
    assert environment.written[DOCKET_URL] == "redis://cache:6379/2"


def test_redis_credentials_without_a_host_keep_the_messaging_url_that_infrahub_derives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the URL, Prefect sends these credentials to its default server, localhost."""
    docket_url = "redis://infrahub:secret@cache:6379/2"
    monkeypatch.setenv(REDIS_MESSAGING_USERNAME, "infrahub")
    monkeypatch.setenv(REDIS_MESSAGING_PASSWORD, "secret")
    monkeypatch.setenv(DOCKET_URL, docket_url)
    settings = Settings(
        workflow=SETTINGS["workflow"],
        cache={"address": "cache", "username": "infrahub", "password": "secret"},
        task_manager={"distributed": True},
    )

    environment = resolve_prefect_environment(settings=settings, sources=PrefectSources.read(), environ=os.environ)

    assert environment.written[REDIS_MESSAGING_URL] == "redis://infrahub:secret@cache:6379/1"
    assert environment.warnings() == [
        _overridden(f"{REDIS_MESSAGING_USERNAME} is set", instead="cache.username"),
        _overridden(f"{REDIS_MESSAGING_PASSWORD} is set", instead="cache.password"),
    ]


def test_the_warning_names_the_cache_url_when_it_holds_the_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(REDIS_MESSAGING_PASSWORD, "secret")
    settings = Settings(
        workflow=SETTINGS["workflow"],
        cache={"url": "redis://infrahub:secret@cache:6379/0"},
        task_manager={"distributed": True},
    )

    environment = resolve_prefect_environment(settings=settings, sources=PrefectSources.read(), environ=os.environ)

    assert environment.written[REDIS_MESSAGING_URL] == "redis://infrahub:secret@cache:6379/1"
    assert environment.warnings() == [_overridden(f"{REDIS_MESSAGING_PASSWORD} is set", instead="cache.url")]


def test_variables_written_in_a_parent_process_are_forgotten() -> None:
    environ = {
        WRITTEN_VARIABLES: f"{API_URL},{WORKER_QUERY_SECONDS}",
        API_URL: "http://task-manager:4200/api",
        WORKER_QUERY_SECONDS: "2",
        "PREFECT_UI_STATIC_DIRECTORY": "/opt/infrahub/prefect-ui",
        "INFRAHUB_WORKFLOW_ADDRESS": "task-manager",
    }

    forget_written_variables(environ=environ)

    assert environ == {
        "PREFECT_UI_STATIC_DIRECTORY": "/opt/infrahub/prefect-ui",
        "INFRAHUB_WORKFLOW_ADDRESS": "task-manager",
    }


def test_an_environment_without_written_variables_is_left_unchanged() -> None:
    environ = {WORKER_QUERY_SECONDS: "3"}

    forget_written_variables(environ=environ)

    assert environ == {WORKER_QUERY_SECONDS: "3"}


def test_a_child_process_derives_again_the_variables_that_its_parent_wrote(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the record of the written variables, the parent's value would count as set by an operator."""
    monkeypatch.setenv(WRITTEN_VARIABLES, WORKER_QUERY_SECONDS)
    monkeypatch.setenv(WORKER_QUERY_SECONDS, "2")
    settings = Settings(workflow={"address": "task-manager", "port": 4200, "worker_polling_interval": 5})

    forget_written_variables(environ=os.environ)
    environment = resolve_prefect_environment(settings=settings, sources=PrefectSources.read(), environ=os.environ)

    assert environment.written[WORKER_QUERY_SECONDS] == "5"
    assert environment.warnings() == []


def test_two_processes_with_the_same_configuration_share_a_fingerprint() -> None:
    assert _resolve().fingerprint() == _resolve().fingerprint()


@dataclass
class FingerprintTestCase:
    name: str
    environ: dict[str, str]
    task_manager: dict[str, Any]
    differs: bool
    cache: dict[str, Any] = field(default_factory=lambda: {"address": "cache"})
    main: dict[str, Any] = field(default_factory=dict)


FINGERPRINT_TEST_CASES: list[FingerprintTestCase] = [
    FingerprintTestCase(
        name="another_retention", environ={}, task_manager={"retention": {"task_history": "45d"}}, differs=True
    ),
    FingerprintTestCase(name="another_size", environ={}, task_manager={}, main={"size": "large"}, differs=True),
    FingerprintTestCase(
        name="a_variable_set_in_prefect", environ={WORKER_QUERY_SECONDS: "3"}, task_manager={}, differs=True
    ),
    FingerprintTestCase(
        name="a_redis_password_that_prefect_ignores",
        environ={REDIS_MESSAGING_PASSWORD: "secret"},
        task_manager={"distributed": True},
        differs=False,
    ),
    FingerprintTestCase(
        name="another_cache_password",
        environ={},
        task_manager={"distributed": True},
        cache={"address": "cache", "password": "another"},
        differs=False,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in FINGERPRINT_TEST_CASES])
def test_the_fingerprint_follows_the_settings_and_leaves_out_connection_urls(
    monkeypatch: pytest.MonkeyPatch, test_case: FingerprintTestCase
) -> None:
    """A connection URL can hold a password, so the fingerprint that is written to the log does not depend on it."""
    reference_task_manager = {"distributed": True} if test_case.task_manager.get("distributed") else {}
    reference = _resolve(task_manager=reference_task_manager).fingerprint()
    for name, value in test_case.environ.items():
        monkeypatch.setenv(name, value)
    settings = Settings(
        workflow=SETTINGS["workflow"], cache=test_case.cache, task_manager=test_case.task_manager, main=test_case.main
    )

    environment = resolve_prefect_environment(settings=settings, sources=PrefectSources.read(), environ=os.environ)

    assert (environment.fingerprint() != reference) is test_case.differs


def test_the_summary_counts_the_settings_and_gives_the_fingerprint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(WORKER_QUERY_SECONDS, "3")

    environment = _resolve()

    assert environment.summary() == (
        "Infrahub's configuration sets 17 Prefect settings in this process, and Prefect's own sources replace 1 "
        f"(fingerprint {environment.fingerprint()}). The components of a deployment log the same fingerprint when "
        "their configurations agree."
    )
    assert len(environment.fingerprint()) == 12
