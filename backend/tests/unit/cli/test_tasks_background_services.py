from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from prefect.settings import get_current_settings
from typer.testing import CliRunner

from infrahub.cli import app
from infrahub.cli.tasks import run_background_services
from infrahub.task_manager.client_settings import prefect_client_defaults
from tests.helpers.task_manager_retention import PREFECT_RETENTION_VARIABLES

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path


@pytest.fixture(autouse=True)
def restored_docket_log_level() -> Generator[None]:
    """Put back the level of the Docket logger, which the command sets for the whole process."""
    docket_logger = logging.getLogger("docket")
    level = docket_logger.level
    yield
    docket_logger.setLevel(level)


@dataclass(frozen=True)
class ServicesStart:
    vacuum_types: set[str]
    task_history: timedelta
    activity_log: timedelta
    own_events: set[timedelta]


class RecordingServicesStarter:
    """Record the Prefect settings in effect each time the services are started."""

    def __init__(self) -> None:
        self.starts: list[ServicesStart] = []

    def __call__(self) -> None:
        settings = get_current_settings()
        self.starts.append(
            ServicesStart(
                vacuum_types=settings.server.services.db_vacuum.enabled_vacuum_types,
                task_history=settings.server.services.db_vacuum.retention_period,
                activity_log=settings.server.events.retention_period,
                own_events=set(settings.server.services.db_vacuum.event_retention_overrides.values()),
            )
        )


def _config_file(directory: Path, name: str, retention: str) -> Path:
    path = directory / name
    path.write_text(f"[task_manager.retention]\n{retention}\n", encoding="utf-8")
    return path


@pytest.mark.usefixtures("task_manager_environment")
def test_the_services_start_once_with_the_retention_of_the_given_configuration_file(tmp_path: Path) -> None:
    """Prefect's settings hold the retention of the configuration file the command is given when the services start."""
    config_file = _config_file(
        directory=tmp_path,
        name="background-services.toml",
        retention='task_history = "45d"\nactivity_log = "P14D"\nprefect_own_events = "3d"',
    )
    starter = RecordingServicesStarter()

    run_background_services(config_file=config_file, start_services=starter)

    assert starter.starts == [
        ServicesStart(
            vacuum_types={"events", "flow_runs", "orphans"},
            task_history=timedelta(days=45),
            activity_log=timedelta(days=14),
            own_events={timedelta(days=3)},
        )
    ]


@pytest.mark.usefixtures("task_manager_environment")
def test_the_services_start_with_the_retention_inside_the_settings_context_of_a_command(tmp_path: Path) -> None:
    """Every infrahub command runs inside a Prefect settings context, which holds the settings read before the retention is written."""
    config_file = _config_file(
        directory=tmp_path,
        name="background-services.toml",
        retention='task_history = "45d"\nactivity_log = "P14D"\nprefect_own_events = "3d"',
    )
    starter = RecordingServicesStarter()

    with prefect_client_defaults():
        run_background_services(config_file=config_file, start_services=starter)

    assert starter.starts == [
        ServicesStart(
            vacuum_types={"events", "flow_runs", "orphans"},
            task_history=timedelta(days=45),
            activity_log=timedelta(days=14),
            own_events={timedelta(days=3)},
        )
    ]


@pytest.mark.usefixtures("task_manager_environment")
def test_an_invalid_retention_stops_the_command_before_the_services_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command exits with the given configuration file's validation error, without starting the services or changing Prefect's settings."""
    config_file = _config_file(directory=tmp_path, name="infrahub.toml", retention='task_history = "PT12H"')
    other_config_file = _config_file(directory=tmp_path, name="other.toml", retention='activity_log = "PT1H"')
    monkeypatch.setenv("INFRAHUB_CONFIG", str(other_config_file))
    starter = RecordingServicesStarter()

    with pytest.raises(SystemExit) as exit_info:
        run_background_services(config_file=config_file, start_services=starter)

    assert (exit_info.value.code, capsys.readouterr().out, starter.starts) == (
        1,
        "Configuration not valid, found 1 error(s)\n"
        "  task_manager/retention/task_history | Value error, Invalid task manager retention: task_history must be "
        "at least 1 day (value_error)\n",
        [],
    )
    assert {name: os.environ.get(name) for name in PREFECT_RETENTION_VARIABLES} == dict.fromkeys(
        PREFECT_RETENTION_VARIABLES
    )


@pytest.mark.usefixtures("task_manager_environment")
def test_a_configuration_file_given_on_the_command_line_must_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mistyped path stops the command, instead of starting the services with the default retention."""
    missing = tmp_path / "infrahub.tml"
    # An invalid retention stops a run that gets past the check before Prefect's services start.
    monkeypatch.setenv("INFRAHUB_TASK_MANAGER_RETENTION_TASK_HISTORY", "PT12H")

    result = CliRunner().invoke(app, ["tasks", "background-services", str(missing)])

    assert (result.exit_code, result.stdout) == (1, f"Configuration file not found: {missing}\n")
    assert {name: os.environ.get(name) for name in PREFECT_RETENTION_VARIABLES} == dict.fromkeys(
        PREFECT_RETENTION_VARIABLES
    )


@pytest.mark.usefixtures("task_manager_environment")
@pytest.mark.parametrize(("enterprise", "activity_days"), [(False, 7), (True, 30)], ids=["community", "enterprise"])
def test_a_single_override_keeps_the_other_defaults_without_a_configuration_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, enterprise: bool, activity_days: int
) -> None:
    monkeypatch.setattr("infrahub.prefect_server.retention_settings.is_enterprise", lambda: enterprise)
    monkeypatch.setenv("INFRAHUB_TASK_MANAGER_RETENTION_TASK_HISTORY", "45d")
    starter = RecordingServicesStarter()

    run_background_services(config_file=tmp_path / "absent.toml", start_services=starter)

    assert starter.starts == [
        ServicesStart(
            vacuum_types={"events", "flow_runs", "orphans"},
            task_history=timedelta(days=45),
            activity_log=timedelta(days=activity_days),
            own_events={timedelta(days=2)},
        )
    ]


@pytest.mark.usefixtures("task_manager_environment")
def test_the_services_log_only_the_warnings_and_errors_of_docket(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Docket, which runs Prefect's services, logs every run of every service at INFO."""

    def start_services() -> None:
        logging.getLogger("docket.worker").info("monitor_late_runs started")
        logging.getLogger("docket.dependencies").info("monitor_late_runs finished")
        logging.getLogger("docket.worker").warning("monitor_late_runs failed")

    with caplog.at_level(logging.INFO, logger="docket"):
        run_background_services(config_file=tmp_path / "absent.toml", start_services=start_services)

    assert [
        (record.name, record.levelname, record.getMessage())
        for record in caplog.records
        if record.name.startswith("docket")
    ] == [("docket.worker", "WARNING", "monitor_late_runs failed")]
