from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from prefect.settings import get_current_settings

from infrahub import config
from infrahub.prefect_plugin.hooks import STATE
from infrahub.prefect_server.app import create_infrahub_prefect, log_task_manager_settings
from infrahub.prefect_server.retention import PREFECT_CLEANUP_LOGGER
from tests.helpers.task_manager_retention import (
    EVENT_RETENTION_OVERRIDES,
    EVENTS_RETENTION_PERIOD,
    LEGACY_EVENTS_RETENTION_PERIOD,
    VACUUM_ENABLED,
    VACUUM_RETENTION_PERIOD,
    WEBSERVER_ONLY,
    run_prefect_plugin,
    unloaded_task_manager_retention,
)

if TYPE_CHECKING:
    from pathlib import Path

APP_LOGGER = "infrahub.prefect_server.app"
REPLACES = "replaces the value that Infrahub derives from"
PLUGIN_NOT_RUN_WARNING = (
    "Infrahub's Prefect plugin did not run in this process, so the workflow, task_manager and cache settings of "
    "Infrahub's configuration are not applied to Prefect. Set PREFECT_PLUGINS_ENABLED=1 in the environment of "
    "every Infrahub component, as the Infrahub container image does."
)
BACKGROUND_SERVICES_NOTICE = (
    "Task manager: this process serves the API and does not run Prefect's background services, which delete "
    "old task runs and events. Start them in their own process with `infrahub tasks background-services`."
)


def _app_messages(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == APP_LOGGER and record.levelno == level]


def _retention_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        message
        for message in _app_messages(caplog=caplog, level=logging.INFO)
        if message.startswith("Task manager retention:")
    ]


@pytest.mark.usefixtures("task_manager_environment")
def test_startup_logs_the_retention_prefect_applies(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The startup log shows the value Prefect applies for each retention, derived by Infrahub or set in Prefect."""
    monkeypatch.setenv("INFRAHUB_TASK_MANAGER_RETENTION_TASK_HISTORY", "45d")
    monkeypatch.setenv("INFRAHUB_TASK_MANAGER_RETENTION_ACTIVITY_LOG", "P14D")
    monkeypatch.setenv(EVENT_RETENTION_OVERRIDES, '{"prefect.flow-run.heartbeat": "P1D"}')
    run_prefect_plugin(monkeypatch=monkeypatch)

    with caplog.at_level(logging.INFO, logger=APP_LOGGER):
        log_task_manager_settings()

    assert _app_messages(caplog=caplog, level=logging.WARNING) == [
        f"{EVENT_RETENTION_OVERRIDES} is set and {REPLACES} task_manager.retention.prefect_own_events"
    ]
    assert _retention_lines(caplog=caplog) == [
        f"Task manager retention: {VACUUM_ENABLED}=events,flow_runs",
        f"Task manager retention: {VACUUM_RETENTION_PERIOD}=P45D",
        f"Task manager retention: {EVENTS_RETENTION_PERIOD}=P14D",
        f"Task manager retention: {EVENT_RETENTION_OVERRIDES}=P1D for 1 event types",
    ]


@pytest.mark.usefixtures("task_manager_environment")
def test_startup_logs_the_fingerprint_of_the_settings_that_infrahub_set(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Operators compare this line between the components of a deployment to find one configured differently."""
    run_prefect_plugin(monkeypatch=monkeypatch)

    with caplog.at_level(logging.INFO, logger=APP_LOGGER):
        log_task_manager_settings()

    fingerprints = [message for message in _app_messages(caplog=caplog, level=logging.INFO) if "fingerprint" in message]
    assert STATE.environment is not None
    assert fingerprints == [STATE.environment.summary()]


@pytest.mark.usefixtures("task_manager_environment")
def test_startup_warns_when_prefect_did_not_run_the_plugin(caplog: pytest.LogCaptureFixture) -> None:
    """Without the plugin, Prefect keeps its own settings, which delete no task runs."""
    with caplog.at_level(logging.INFO, logger=APP_LOGGER):
        log_task_manager_settings()

    assert _app_messages(caplog=caplog, level=logging.WARNING) == [
        PLUGIN_NOT_RUN_WARNING,
        f"{VACUUM_ENABLED} does not turn on flow_runs, so old task runs are not deleted and "
        "task_manager.retention.task_history is not applied",
    ]
    assert _app_messages(caplog=caplog, level=logging.INFO) == [
        f"Task manager retention: {VACUUM_ENABLED}=events",
        f"Task manager retention: {VACUUM_RETENTION_PERIOD}=P90D",
        f"Task manager retention: {EVENTS_RETENTION_PERIOD}=P7D",
        f"Task manager retention: {EVENT_RETENTION_OVERRIDES}=P7D for 1 event types",
    ]


@pytest.mark.usefixtures("task_manager_environment")
def test_vacuum_switch_set_in_prefect_that_turns_off_a_cleanup_is_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(VACUUM_ENABLED, "flow_runs")
    run_prefect_plugin(monkeypatch=monkeypatch)

    with caplog.at_level(logging.WARNING, logger=APP_LOGGER):
        log_task_manager_settings()

    assert _app_messages(caplog=caplog, level=logging.WARNING) == [
        f"{VACUUM_ENABLED} does not turn on events, so old events are not deleted and "
        "task_manager.retention.activity_log and task_manager.retention.prefect_own_events are not applied"
    ]
    assert os.environ[VACUUM_ENABLED] == "flow_runs"


@pytest.mark.usefixtures("task_manager_environment")
def test_vacuum_switch_set_in_prefect_with_flow_runs_keeps_the_task_history_retention(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A vacuum switch only turns cleanups on or off, so task_history still sets how long task runs are kept."""
    monkeypatch.setenv(VACUUM_ENABLED, "true")
    run_prefect_plugin(monkeypatch=monkeypatch)

    with caplog.at_level(logging.WARNING, logger=APP_LOGGER):
        log_task_manager_settings()

    assert _app_messages(caplog=caplog, level=logging.WARNING) == []
    vacuum = get_current_settings().server.services.db_vacuum
    assert vacuum.enabled_vacuum_types == {"events", "flow_runs", "orphans"}
    assert vacuum.retention_period == timedelta(days=30)


@pytest.mark.usefixtures("task_manager_environment")
def test_equal_event_retentions_write_no_per_type_override(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """With equal own-event and activity log retentions, Prefect's general event cleanup alone applies both."""
    monkeypatch.setenv("INFRAHUB_TASK_MANAGER_RETENTION_ACTIVITY_LOG", "7d")
    monkeypatch.setenv("INFRAHUB_TASK_MANAGER_RETENTION_PREFECT_OWN_EVENTS", "7d")
    run_prefect_plugin(monkeypatch=monkeypatch)

    with caplog.at_level(logging.INFO, logger=APP_LOGGER):
        log_task_manager_settings()

    assert _retention_lines(caplog=caplog) == [
        f"Task manager retention: {VACUUM_ENABLED}=events,flow_runs",
        f"Task manager retention: {VACUUM_RETENTION_PERIOD}=P30D",
        f"Task manager retention: {EVENTS_RETENTION_PERIOD}=P7D",
        f"Task manager retention: {EVENT_RETENTION_OVERRIDES}={{}}",
    ]
    assert get_current_settings().server.services.db_vacuum.event_retention_overrides == {}


@pytest.mark.usefixtures("task_manager_environment")
def test_legacy_variable_set_in_prefect_is_named_in_the_warning_and_its_value_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A retention set under Prefect's legacy variable name is the one Prefect applies, and the warning names it."""
    monkeypatch.setenv(LEGACY_EVENTS_RETENTION_PERIOD, "P3D")
    run_prefect_plugin(monkeypatch=monkeypatch)

    with caplog.at_level(logging.INFO, logger=APP_LOGGER):
        log_task_manager_settings()

    assert _app_messages(caplog=caplog, level=logging.WARNING) == [
        f"{LEGACY_EVENTS_RETENTION_PERIOD} is set and {REPLACES} task_manager.retention.activity_log"
    ]
    assert EVENTS_RETENTION_PERIOD not in os.environ
    assert get_current_settings().server.events.retention_period == timedelta(days=3)
    events_retention_log_lines = [
        message for message in _app_messages(caplog=caplog, level=logging.INFO) if EVENTS_RETENTION_PERIOD in message
    ]
    assert events_retention_log_lines == [f"Task manager retention: {EVENTS_RETENTION_PERIOD}=P3D"]


@dataclass
class PrefectSettingsFileTestCase:
    name: str
    file_name: str
    content: str


PREFECT_SETTINGS_FILE_TEST_CASES: list[PrefectSettingsFileTestCase] = [
    PrefectSettingsFileTestCase(
        name="prefect_toml", file_name="prefect.toml", content='[server.events]\nretention_period = "P90D"\n'
    ),
    PrefectSettingsFileTestCase(name="dotenv", file_name=".env", content=f"{EVENTS_RETENTION_PERIOD}=P90D\n"),
    PrefectSettingsFileTestCase(
        name="active_profile",
        file_name="profiles.toml",
        content=f'active = "infrahub"\n\n[profiles.infrahub]\n{EVENTS_RETENTION_PERIOD} = "P90D"\n',
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PREFECT_SETTINGS_FILE_TEST_CASES])
@pytest.mark.usefixtures("task_manager_environment")
def test_retention_set_in_a_prefect_settings_file_is_kept_and_logged(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    test_case: PrefectSettingsFileTestCase,
) -> None:
    """An environment variable would replace a value Prefect reads from its own files, so none is written for it."""
    (tmp_path / test_case.file_name).write_text(test_case.content, encoding="utf-8")
    run_prefect_plugin(monkeypatch=monkeypatch)

    with caplog.at_level(logging.INFO, logger=APP_LOGGER):
        log_task_manager_settings()

    assert _app_messages(caplog=caplog, level=logging.WARNING) == [
        f"{EVENTS_RETENTION_PERIOD} is set in a Prefect settings file or profile and {REPLACES} "
        "task_manager.retention.activity_log"
    ]
    assert EVENTS_RETENTION_PERIOD not in os.environ
    assert get_current_settings().server.events.retention_period == timedelta(days=90)
    events_retention_log_lines = [
        message for message in _app_messages(caplog=caplog, level=logging.INFO) if EVENTS_RETENTION_PERIOD in message
    ]
    assert events_retention_log_lines == [f"Task manager retention: {EVENTS_RETENTION_PERIOD}=P90D"]


@pytest.mark.usefixtures("task_manager_environment")
def test_startup_shows_each_pass_of_the_hourly_cleanup(caplog: pytest.LogCaptureFixture) -> None:
    """Prefect logs a cleanup pass that deletes runs at INFO, which its default server log level hides."""
    cleanup_log = logging.getLogger(PREFECT_CLEANUP_LOGGER)
    cleanup_log.setLevel(logging.WARNING)

    create_infrahub_prefect()
    cleanup_log.info("Database vacuum: deleted 3 old flow runs, 30 logs and 0 artifacts.")

    assert "Database vacuum: deleted 3 old flow runs, 30 logs and 0 artifacts." in caplog.messages


def test_the_test_context_puts_back_the_level_of_the_cleanup_logger(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The task manager lowers the level of Prefect's cleanup logger for the whole process, so the tests' context restores it."""
    cleanup_log = logging.getLogger(PREFECT_CLEANUP_LOGGER)
    level_before = cleanup_log.level

    with unloaded_task_manager_retention(monkeypatch=monkeypatch, directory=tmp_path):
        cleanup_log.setLevel(logging.WARNING)
        log_task_manager_settings()
        level_inside = cleanup_log.level

    assert (level_inside, cleanup_log.level) == (logging.INFO, level_before)


@pytest.mark.usefixtures("task_manager_environment")
def test_the_task_manager_loads_the_configuration_of_infrahub(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config_file = tmp_path / "infrahub.toml"
    config_file.write_text('[task_manager.retention]\ntask_history = "45d"\n', encoding="utf-8")
    monkeypatch.setenv("INFRAHUB_CONFIG", str(config_file))

    create_infrahub_prefect()

    assert config.SETTINGS.task_manager.retention.task_history == timedelta(days=45)


@pytest.mark.usefixtures("task_manager_environment")
def test_an_invalid_configuration_stops_the_task_manager(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("INFRAHUB_TASK_MANAGER_RETENTION_TASK_HISTORY", "PT12H")

    with pytest.raises(SystemExit) as exit_info:
        create_infrahub_prefect()

    assert exit_info.value.code == 1
    assert capsys.readouterr().out == (
        "Configuration not valid, found 1 error(s)\n"
        "  task_history | Value error, Invalid task manager retention: task_history must be at least 1 day "
        "(value_error)\n"
    )


@dataclass
class BackgroundServicesTestCase:
    name: str
    environ: dict[str, str]
    expected_notices: list[str]


BACKGROUND_SERVICES_TEST_CASES: list[BackgroundServicesTestCase] = [
    BackgroundServicesTestCase(name="services_in_the_api_process", environ={}, expected_notices=[]),
    BackgroundServicesTestCase(
        name="api_process_without_services",
        environ={WEBSERVER_ONLY: "1"},
        expected_notices=[BACKGROUND_SERVICES_NOTICE],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in BACKGROUND_SERVICES_TEST_CASES])
@pytest.mark.usefixtures("task_manager_environment")
def test_the_task_manager_tells_when_its_background_services_run_elsewhere(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, test_case: BackgroundServicesTestCase
) -> None:
    for name, value in test_case.environ.items():
        monkeypatch.setenv(name, value)

    with caplog.at_level(logging.INFO, logger=APP_LOGGER):
        create_infrahub_prefect()

    notices = [
        message for message in _app_messages(caplog=caplog, level=logging.INFO) if message.startswith("Task manager:")
    ]
    assert notices == test_case.expected_notices
