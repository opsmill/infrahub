from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.config import Settings
from infrahub.prefect_plugin.sources import PrefectSources, UnknownPrefectVariableError
from infrahub.prefect_plugin.variables import (
    REDIS_MESSAGING_CACHE_SETTINGS,
    REDIS_MESSAGING_DB,
    REDIS_MESSAGING_HOST,
    derive_prefect_variables,
)
from tests.helpers.task_manager_retention import (
    EVENT_RETENTION_OVERRIDES,
    EVENTS_RETENTION_PERIOD,
    LEGACY_EVENTS_RETENTION_PERIOD,
    VACUUM_ENABLED,
    VACUUM_RETENTION_PERIOD,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("task_manager_environment")

RETENTION_VARIABLES = (VACUUM_ENABLED, VACUUM_RETENTION_PERIOD, EVENTS_RETENTION_PERIOD, EVENT_RETENTION_OVERRIDES)


@dataclass
class SetBySourceTestCase:
    name: str
    files: dict[str, str]
    environ: dict[str, str]
    expected: set[str]


SET_BY_SOURCE_TEST_CASES: list[SetBySourceTestCase] = [
    SetBySourceTestCase(name="nothing_set", files={}, environ={}, expected=set()),
    SetBySourceTestCase(
        name="environment", files={}, environ={VACUUM_RETENTION_PERIOD: "P60D"}, expected={VACUUM_RETENTION_PERIOD}
    ),
    SetBySourceTestCase(
        name="legacy_environment_name",
        files={},
        environ={LEGACY_EVENTS_RETENTION_PERIOD: "P14D"},
        expected={EVENTS_RETENTION_PERIOD},
    ),
    SetBySourceTestCase(
        name="lower_case_environment_name",
        files={},
        environ={"prefect_server_events_retention_period": "P14D"},
        expected={EVENTS_RETENTION_PERIOD},
    ),
    SetBySourceTestCase(
        name="dotenv_file", files={".env": f"{VACUUM_ENABLED}=events\n"}, environ={}, expected={VACUUM_ENABLED}
    ),
    SetBySourceTestCase(
        name="prefect_toml",
        files={"prefect.toml": '[server.events]\nretention_period = "P90D"\n'},
        environ={},
        expected={EVENTS_RETENTION_PERIOD},
    ),
    SetBySourceTestCase(
        name="pyproject_toml",
        files={"pyproject.toml": "[tool.prefect.server.services.db_vacuum]\nretention_period = 864000\n"},
        environ={},
        expected={VACUUM_RETENTION_PERIOD},
    ),
    SetBySourceTestCase(
        name="profile",
        files={
            "profiles.toml": (
                'active = "infrahub"\n\n[profiles.infrahub]\n'
                f'{EVENT_RETENTION_OVERRIDES} = \'{{"prefect.flow-run.heartbeat": "P1D"}}\'\n'
            )
        },
        environ={},
        expected={EVENT_RETENTION_OVERRIDES},
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in SET_BY_SOURCE_TEST_CASES])
def test_a_setting_counts_as_set_whichever_prefect_source_supplies_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, test_case: SetBySourceTestCase
) -> None:
    for file_name, content in test_case.files.items():
        (tmp_path / file_name).write_text(content, encoding="utf-8")
    for name, value in test_case.environ.items():
        monkeypatch.setenv(name, value)

    sources = PrefectSources.read()

    assert {name for name in RETENTION_VARIABLES if sources.sets(variable=name)} == test_case.expected


@dataclass
class RedisSourceTestCase:
    name: str
    environ: dict[str, str]
    expected: set[str]


REDIS_SOURCE_TEST_CASES: list[RedisSourceTestCase] = [
    RedisSourceTestCase(name="nothing_set", environ={}, expected=set()),
    RedisSourceTestCase(
        name="messaging_host_and_database",
        environ={"PREFECT_REDIS_MESSAGING_HOST": "cache", "PREFECT_REDIS_MESSAGING_DB": "1"},
        expected={"PREFECT_REDIS_MESSAGING_HOST", "PREFECT_REDIS_MESSAGING_DB"},
    ),
    RedisSourceTestCase(
        name="messaging_url",
        environ={"PREFECT_REDIS_MESSAGING_URL": "redis://cache:6379/1"},
        expected={"PREFECT_REDIS_MESSAGING_URL"},
    ),
    RedisSourceTestCase(
        name="publisher_batch_size",
        environ={"PREFECT_REDIS_MESSAGING_PUBLISHER_BATCH_SIZE": "50"},
        expected={"PREFECT_REDIS_MESSAGING_PUBLISHER_BATCH_SIZE"},
    ),
]

REDIS_VARIABLES = (
    "PREFECT_REDIS_MESSAGING_URL",
    "PREFECT_REDIS_MESSAGING_PUBLISHER_BATCH_SIZE",
    REDIS_MESSAGING_HOST,
    REDIS_MESSAGING_DB,
    *REDIS_MESSAGING_CACHE_SETTINGS,
)


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REDIS_SOURCE_TEST_CASES])
def test_the_settings_of_prefects_redis_messaging_are_read_from_their_own_models(
    monkeypatch: pytest.MonkeyPatch, test_case: RedisSourceTestCase
) -> None:
    for name, value in test_case.environ.items():
        monkeypatch.setenv(name, value)

    sources = PrefectSources.read()

    assert {name for name in REDIS_VARIABLES if sources.sets(variable=name)} == test_case.expected


@dataclass
class NameInEnvironmentTestCase:
    name: str
    environ: dict[str, str]
    expected: str | None


NAME_IN_ENVIRONMENT_TEST_CASES: list[NameInEnvironmentTestCase] = [
    NameInEnvironmentTestCase(name="not_in_the_environment", environ={}, expected=None),
    NameInEnvironmentTestCase(
        name="current_name", environ={EVENTS_RETENTION_PERIOD: "P14D"}, expected=EVENTS_RETENTION_PERIOD
    ),
    NameInEnvironmentTestCase(
        name="legacy_name", environ={LEGACY_EVENTS_RETENTION_PERIOD: "P14D"}, expected=LEGACY_EVENTS_RETENTION_PERIOD
    ),
    NameInEnvironmentTestCase(
        name="lower_case_name",
        environ={"prefect_server_events_retention_period": "P14D"},
        expected="prefect_server_events_retention_period",
    ),
    NameInEnvironmentTestCase(
        name="current_name_before_the_legacy_name",
        environ={LEGACY_EVENTS_RETENTION_PERIOD: "P21D", EVENTS_RETENTION_PERIOD: "P14D"},
        expected=EVENTS_RETENTION_PERIOD,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in NAME_IN_ENVIRONMENT_TEST_CASES])
def test_the_name_found_in_the_environment_is_the_one_prefect_reads(test_case: NameInEnvironmentTestCase) -> None:
    sources = PrefectSources.read()

    assert sources.name_in(variable=EVENTS_RETENTION_PERIOD, environ=test_case.environ) == test_case.expected


def test_variables_that_no_prefect_setting_reads_are_named() -> None:
    environ = {
        "PREFECT_AGENT_QUERY_INTERVAL": "3",
        "PREFECT_WORKER_QUERY_SECONDSS": "3",
        "prefect_server_services_event_persister_batch_size_delete": "10000",
        "PREFECT_WORKER_QUERY_SECONDS": "3",
        "PREFECT_API_DATABASE_TIMEOUT": "60",
        "PREFECT_EVENTS_RETENTION_PERIOD": "P7D",
        "PREFECT_PLUGINS_ENABLED": "1",
        "PREFECT_PLUGINS_STRICT": "1",
        "PREFECT_UI_STATIC_DIRECTORY": "/opt/infrahub/prefect-ui",
        "PREFECT_HOME": "/var/lib/prefect",
        "PREFECT__SERVER_WEBSERVER_ONLY": "1",
        "PREFECT_LOGGING_LOGGERS_PREFECT_FLOW_RUNS_LEVEL": "DEBUG",
        "PREFECT_REDIS_MESSAGING_CONSUMER_MIN_IDLE_TIME": "5",
        "PREFECT_PROFILE": "infrahub",
        "INFRAHUB_WORKFLOW_ADDRESS": "task-manager",
    }

    assert PrefectSources.read().names_without_effect(environ=environ) == [
        "PREFECT_AGENT_QUERY_INTERVAL",
        "PREFECT_WORKER_QUERY_SECONDSS",
        "prefect_server_services_event_persister_batch_size_delete",
    ]


def test_the_variables_that_kubernetes_adds_for_a_service_are_not_named() -> None:
    """Kubernetes gives every pod these variables for a Service named `prefect-server`, and no operator wrote them."""
    environ = {
        "PREFECT_SERVER_SERVICE_HOST": "10.96.12.34",
        "PREFECT_SERVER_SERVICE_PORT": "4200",
        "PREFECT_SERVER_SERVICE_PORT_HTTP": "4200",
        "PREFECT_SERVER_PORT": "tcp://10.96.12.34:4200",
        "PREFECT_SERVER_PORT_4200_TCP": "tcp://10.96.12.34:4200",
        "PREFECT_SERVER_PORT_4200_TCP_PROTO": "tcp",
        "PREFECT_SERVER_PORT_4200_TCP_PORT": "4200",
        "PREFECT_SERVER_PORT_4200_TCP_ADDR": "10.96.12.34",
        "PREFECT_SERVER_PORTT": "4200",
        "PREFECT_OTHER_SERVICE_HOST": "10.96.56.78",
    }

    assert PrefectSources.read().names_without_effect(environ=environ) == [
        "PREFECT_OTHER_SERVICE_HOST",
        "PREFECT_SERVER_PORTT",
    ]


def test_a_variable_that_is_not_a_prefect_setting_is_refused() -> None:
    sources = PrefectSources.read()

    with pytest.raises(
        UnknownPrefectVariableError,
        match=(
            r"^PREFECT_WORKER_QUERY_SECONDSS is not a setting of the installed Prefect release, so Infrahub cannot "
            r"set it; the list of the Prefect variables that Infrahub sets has to be updated for this release$"
        ),
    ):
        sources.sets(variable="PREFECT_WORKER_QUERY_SECONDSS")


def test_an_unknown_field_of_prefects_redis_messaging_is_refused() -> None:
    sources = PrefectSources.read()

    with pytest.raises(
        UnknownPrefectVariableError, match=r"^PREFECT_REDIS_MESSAGING_HOSTNAME is not a setting of the installed"
    ):
        sources.check(variables=["PREFECT_REDIS_MESSAGING_URL", "PREFECT_REDIS_MESSAGING_HOSTNAME"])


@pytest.mark.parametrize("distributed", [False, True])
def test_every_variable_that_infrahub_derives_is_a_setting_of_the_installed_prefect(distributed: bool) -> None:
    """A Prefect upgrade that renames or removes one of these settings fails here instead of at the start of a deployment."""
    settings = Settings(cache={"address": "cache"}, task_manager={"distributed": distributed})
    derived = derive_prefect_variables(settings=settings, events_retention_set_in_prefect=False)

    PrefectSources.read().check(
        variables=[
            name for variable in derived for name in (variable.name, *variable.also_replaced_by, *variable.overrides)
        ]
    )
