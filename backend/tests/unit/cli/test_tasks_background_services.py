from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from prefect.settings import get_current_settings

from infrahub.cli.tasks import run_background_services
from infrahub.task_manager.client_settings import prefect_client_defaults
from tests.helpers.task_manager_retention import run_prefect_plugin

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

APP_LOGGER = "infrahub.prefect_server.app"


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
    csrf_support_enabled: bool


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
                csrf_support_enabled=settings.client.csrf_support_enabled,
            )
        )


def _write_configuration(monkeypatch: pytest.MonkeyPatch, directory: Path) -> None:
    config_file = directory / "infrahub.toml"
    config_file.write_text(
        '[task_manager.retention]\ntask_history = "45d"\nactivity_log = "P14D"\nprefect_own_events = "3d"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("INFRAHUB_CONFIG", str(config_file))


@pytest.mark.usefixtures("task_manager_environment")
def test_the_services_start_once_with_the_retention_of_the_configuration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The services start inside the settings context that every command enters after Prefect has run the plugin."""
    _write_configuration(monkeypatch=monkeypatch, directory=tmp_path)
    run_prefect_plugin(monkeypatch=monkeypatch)
    starter = RecordingServicesStarter()

    with prefect_client_defaults():
        run_background_services(start_services=starter)

    assert starter.starts == [
        ServicesStart(
            vacuum_types={"events", "flow_runs", "orphans"},
            task_history=timedelta(days=45),
            activity_log=timedelta(days=14),
            own_events={timedelta(days=3)},
            csrf_support_enabled=False,
        )
    ]


@pytest.mark.usefixtures("task_manager_environment")
def test_the_services_log_only_the_warnings_and_errors_of_docket(monkeypatch: pytest.MonkeyPatch) -> None:
    """Docket logs each run of each service at INFO, which would fill the log of the background services."""
    logging.getLogger("docket").setLevel(logging.INFO)
    run_prefect_plugin(monkeypatch=monkeypatch)
    levels_at_start: list[int] = []

    run_background_services(start_services=lambda: levels_at_start.append(logging.getLogger("docket").level))

    assert levels_at_start == [logging.WARNING]


@pytest.mark.usefixtures("task_manager_environment")
def test_the_services_warn_at_their_start_when_prefect_did_not_run_the_plugin(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Without the plugin, the services keep Prefect's own retention, so the operator has to be told."""
    starter = RecordingServicesStarter()

    with caplog.at_level(logging.WARNING, logger=APP_LOGGER):
        run_background_services(start_services=starter)

    warnings = [record.getMessage() for record in caplog.records if record.name == APP_LOGGER]
    assert warnings == [
        "Infrahub's Prefect plugin did not run in this process, so the workflow, task_manager and cache settings of "
        "Infrahub's configuration are not applied to Prefect. Set PREFECT_PLUGINS_ENABLED=1 in the environment of "
        "every Infrahub component, as the Infrahub container image does.",
        "PREFECT_SERVER_SERVICES_DB_VACUUM_ENABLED does not turn on flow_runs, so old task runs are not deleted and "
        "task_manager.retention.task_history is not applied",
    ]
    assert len(starter.starts) == 1
