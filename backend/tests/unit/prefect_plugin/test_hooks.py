from __future__ import annotations

import importlib.metadata
import json
import logging
import os
import subprocess  # noqa: S404
import sys
import textwrap
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from prefect.settings import get_current_settings

from infrahub.prefect_plugin.hooks import PREFECT_PLUGINS_LOGGER, STATE, prefect_environment_warnings
from tests.helpers.task_manager_retention import (
    PLUGIN_CONFIGURATION_PREFIXES,
    VACUUM_ENABLED,
    WRITTEN_VARIABLES,
    run_prefect_plugin,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("task_manager_environment")

CONFIGURATION = """
[workflow]
address = "task-manager"
port = 4200
worker_polling_interval = 4

[task_manager]
batch_sizes = "medium"

[task_manager.retention]
task_history = "12d"
activity_log = "45d"
prefect_own_events = "4d"
"""


def _write_configuration(monkeypatch: pytest.MonkeyPatch, directory: Path) -> None:
    config_file = directory / "infrahub.toml"
    config_file.write_text(CONFIGURATION, encoding="utf-8")
    monkeypatch.setenv("INFRAHUB_CONFIG", str(config_file))


def test_the_plugin_is_registered_with_prefect() -> None:
    plugins = {entry.name: entry.value for entry in importlib.metadata.entry_points(group="prefect.plugins")}

    assert plugins["infrahub"] == "infrahub.prefect_plugin.hooks"


def test_prefect_applies_the_settings_of_the_configuration_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _write_configuration(monkeypatch=monkeypatch, directory=tmp_path)

    run_prefect_plugin(monkeypatch=monkeypatch)

    settings = get_current_settings()
    assert str(settings.api.url) == "http://task-manager:4200/api"
    assert settings.worker.query_seconds == 4
    assert settings.flows.heartbeat_frequency == 30
    assert settings.server.events.maximum_related_resources == 500
    assert settings.server.api.max_parameter_size == 0
    assert settings.server.database.timeout == 60
    assert settings.server.database.sqlalchemy.pool_size == 15
    assert settings.server.database.sqlalchemy.max_overflow == 0
    assert settings.server.services.event_persister.batch_size == 40
    assert settings.server.services.db_vacuum.enabled_vacuum_types == {"events", "flow_runs", "orphans"}
    assert settings.server.services.db_vacuum.retention_period == timedelta(days=12)
    assert settings.server.events.retention_period == timedelta(days=45)
    assert set(settings.server.services.db_vacuum.event_retention_overrides.values()) == {timedelta(days=4)}
    assert prefect_environment_warnings() == []


def test_the_plugin_records_the_variables_it_wrote(monkeypatch: pytest.MonkeyPatch) -> None:
    run_prefect_plugin(monkeypatch=monkeypatch)

    assert STATE.environment is not None
    assert os.environ[WRITTEN_VARIABLES].split(",") == sorted(STATE.environment.written)
    assert {name: os.environ[name] for name in STATE.environment.written} == STATE.environment.written


def test_an_invalid_configuration_stops_the_process(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("INFRAHUB_TASK_MANAGER_RETENTION_TASK_HISTORY", "PT12H")

    with pytest.raises(SystemExit) as exit_info:
        run_prefect_plugin(monkeypatch=monkeypatch)

    assert exit_info.value.code == 1
    assert capsys.readouterr().out == (
        "Configuration not valid, found 1 error(s)\n"
        "  task_history | Value error, Invalid task manager retention: task_history must be "
        "at least 1 day (value_error)\n"
    )
    assert [name for name in os.environ if name.startswith("PREFECT_SERVER_")] == []
    assert STATE.environment is None


def test_an_empty_vacuum_switch_keeps_task_run_deletion(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty switch, as a compose file passes for an unset host variable, is replaced with the derived value."""
    monkeypatch.setenv(VACUUM_ENABLED, "")

    run_prefect_plugin(monkeypatch=monkeypatch)

    assert os.environ[VACUUM_ENABLED] == "events,flow_runs"
    assert get_current_settings().server.services.db_vacuum.enabled_vacuum_types == {"events", "flow_runs", "orphans"}
    assert prefect_environment_warnings() == []


def test_an_empty_vacuum_switch_gives_way_to_a_prefect_settings_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Prefect reads an empty switch as false, which would replace the file value and turn off task run deletion."""
    (tmp_path / "prefect.toml").write_text('[server.services.db_vacuum]\nenabled = "flow_runs"\n', encoding="utf-8")
    monkeypatch.setenv(VACUUM_ENABLED, "")

    run_prefect_plugin(monkeypatch=monkeypatch)

    assert VACUUM_ENABLED not in os.environ
    assert get_current_settings().server.services.db_vacuum.enabled_vacuum_types == {"flow_runs", "orphans"}


def test_a_component_warns_when_prefect_did_not_run_the_plugin() -> None:
    assert prefect_environment_warnings() == [
        "Infrahub's Prefect plugin did not run in this process, so the workflow, task_manager and cache settings of "
        "Infrahub's configuration are not applied to Prefect. Set PREFECT_PLUGINS_ENABLED=1 in the environment of "
        "every Infrahub component, as the Infrahub container image does."
    ]


def test_a_component_warns_about_each_setting_that_prefect_replaces(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PREFECT_WORKER_QUERY_SECONDS", "3")
    monkeypatch.setenv("PREFECT_AGENT_QUERY_INTERVAL", "3")

    run_prefect_plugin(monkeypatch=monkeypatch)

    assert prefect_environment_warnings() == [
        "PREFECT_WORKER_QUERY_SECONDS is set and replaces the value that Infrahub derives from "
        "workflow.worker_polling_interval",
        "PREFECT_AGENT_QUERY_INTERVAL is set, and no setting of the installed Prefect release reads it, so it has "
        "no effect",
    ]
    assert get_current_settings().worker.query_seconds == 3


def test_prefect_does_not_log_the_applied_plugin_on_standard_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """A command that prints its result on standard output, such as the git credential helper, must print nothing else."""
    run_prefect_plugin(monkeypatch=monkeypatch)

    assert logging.getLogger(PREFECT_PLUGINS_LOGGER).level == logging.WARNING


REPORT_SCRIPT = """
import json, os
from prefect.settings import get_current_settings
from infrahub.prefect_plugin.hooks import STATE
settings = get_current_settings()
print(json.dumps({
    "ran": STATE.environment is not None,
    "api_url": str(settings.api.url) if settings.api.url else None,
    "worker_query_seconds": settings.worker.query_seconds,
    "task_history_days": settings.server.services.db_vacuum.retention_period.days,
    "vacuum": sorted(settings.server.services.db_vacuum.enabled_vacuum_types),
}))
"""


def _process_environment(directory: Path, extra: dict[str, str]) -> dict[str, str]:
    inherited = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("PREFECT_", *PLUGIN_CONFIGURATION_PREFIXES)) and name != WRITTEN_VARIABLES
    }
    return {
        **inherited,
        "INFRAHUB_CONFIG": str(directory / "infrahub.toml"),
        "PREFECT_PROFILES_PATH": str(directory / "profiles.toml"),
        "PREFECT_HOME": str(directory / "prefect-home"),
        **extra,
    }


def _run(script: str, directory: Path, extra: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", script],
        cwd=directory,
        env=_process_environment(directory=directory, extra=extra),
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


@dataclass
class ImportOrderTestCase:
    name: str
    first_import: str


IMPORT_ORDER_TEST_CASES: list[ImportOrderTestCase] = [
    ImportOrderTestCase(name="prefect_first", first_import="import prefect"),
    ImportOrderTestCase(name="infrahub_configuration_first", first_import="import infrahub.config"),
    ImportOrderTestCase(name="task_manager_app_first", first_import="import infrahub.prefect_server.app"),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in IMPORT_ORDER_TEST_CASES])
def test_prefect_runs_the_plugin_whichever_package_a_process_imports_first(
    tmp_path: Path, test_case: ImportOrderTestCase
) -> None:
    """Prefect runs its plugins during its first import, which can happen while Infrahub's own modules are loading."""
    (tmp_path / "infrahub.toml").write_text(CONFIGURATION, encoding="utf-8")

    result = _run(
        script=f"{test_case.first_import}\n{REPORT_SCRIPT}",
        directory=tmp_path,
        extra={"PREFECT_PLUGINS_ENABLED": "1", "PREFECT_PLUGINS_STRICT": "1"},
    )

    assert result.returncode == 0, result.stderr
    assert [json.loads(line) for line in result.stdout.splitlines()] == [
        {
            "ran": True,
            "api_url": "http://task-manager:4200/api",
            "worker_query_seconds": 4.0,
            "task_history_days": 12,
            "vacuum": ["events", "flow_runs", "orphans"],
        }
    ]


def test_prefect_keeps_its_own_settings_in_a_process_without_plugins(tmp_path: Path) -> None:
    (tmp_path / "infrahub.toml").write_text(CONFIGURATION, encoding="utf-8")

    result = _run(script=f"import infrahub.config\n{REPORT_SCRIPT}", directory=tmp_path, extra={})

    assert result.returncode == 0, result.stderr
    assert [json.loads(line) for line in result.stdout.splitlines()] == [
        {"ran": False, "api_url": None, "worker_query_seconds": 10.0, "task_history_days": 90, "vacuum": ["events"]}
    ]


def test_a_process_with_an_invalid_configuration_stops_when_prefect_is_imported(tmp_path: Path) -> None:
    result = _run(
        script="import prefect\nprint('started')",
        directory=tmp_path,
        extra={"PREFECT_PLUGINS_ENABLED": "1", "INFRAHUB_TASK_MANAGER_RETENTION_TASK_HISTORY": "900d"},
    )

    assert result.returncode == 1
    assert result.stdout == (
        "Configuration not valid, found 1 error(s)\n"
        "  task_history | Value error, Invalid task manager retention: task_history must be "
        "at most 365 days (value_error)\n"
    )


EVENT_LOOP_SCRIPT = (
    "import asyncio\n\n\nasync def main():\n"
    "    from infrahub.prefect_server.app import create_infrahub_prefect\n\n"
    "    create_infrahub_prefect()\n" + textwrap.indent(REPORT_SCRIPT, "    ") + "\n\nasyncio.run(main())\n"
)


@dataclass
class EventLoopTestCase:
    name: str
    extra: dict[str, str]
    expected_ran: bool
    expected_api_url: str | None


EVENT_LOOP_TEST_CASES: list[EventLoopTestCase] = [
    EventLoopTestCase(
        name="plugins_enabled",
        extra={"PREFECT_PLUGINS_ENABLED": "1", "PREFECT_PLUGINS_STRICT": "1"},
        expected_ran=True,
        expected_api_url="http://task-manager:4200/api",
    ),
    EventLoopTestCase(name="plugins_not_enabled", extra={}, expected_ran=False, expected_api_url=None),
    EventLoopTestCase(
        name="infrahub_plugin_denied",
        extra={"PREFECT_PLUGINS_ENABLED": "1", "PREFECT_PLUGINS_DENY": "infrahub"},
        expected_ran=False,
        expected_api_url=None,
    ),
    EventLoopTestCase(
        name="another_plugin_allowed",
        extra={"PREFECT_PLUGINS_ENABLED": "1", "PREFECT_PLUGINS_ALLOW": "another"},
        expected_ran=False,
        expected_api_url=None,
    ),
    EventLoopTestCase(
        name="safe_mode",
        extra={"PREFECT_PLUGINS_ENABLED": "1", "PREFECT_PLUGINS_SAFE_MODE": "1"},
        expected_ran=False,
        expected_api_url=None,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in EVENT_LOOP_TEST_CASES])
def test_the_task_manager_runs_the_plugin_when_it_is_imported_inside_an_event_loop(
    tmp_path: Path, test_case: EventLoopTestCase
) -> None:
    """Prefect runs no plugin when it is first imported in a thread that runs an event loop, as under `uvicorn --factory`."""
    (tmp_path / "infrahub.toml").write_text(CONFIGURATION, encoding="utf-8")

    result = _run(script=EVENT_LOOP_SCRIPT, directory=tmp_path, extra=test_case.extra)

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout.splitlines()[-1])
    assert (report["ran"], report["api_url"]) == (test_case.expected_ran, test_case.expected_api_url)
