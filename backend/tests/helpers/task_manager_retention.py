"""Prefect variable names written as literals, so a misspelled name in the code under test fails the tests.

The context manager isolates a test from the settings that Infrahub's Prefect plugin changes.
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

import prefect
import prefect.context
from prefect.plugins import HookContext

from infrahub import config
from infrahub.prefect_plugin.hooks import PREFECT_PLUGINS_LOGGER, STATE, setup_environment
from infrahub.prefect_server.retention import PREFECT_CLEANUP_LOGGER

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    import pytest

VACUUM_ENABLED = "PREFECT_SERVER_SERVICES_DB_VACUUM_ENABLED"
VACUUM_RETENTION_PERIOD = "PREFECT_SERVER_SERVICES_DB_VACUUM_RETENTION_PERIOD"
EVENTS_RETENTION_PERIOD = "PREFECT_SERVER_EVENTS_RETENTION_PERIOD"
LEGACY_EVENTS_RETENTION_PERIOD = "PREFECT_EVENTS_RETENTION_PERIOD"
EVENT_RETENTION_OVERRIDES = "PREFECT_SERVER_SERVICES_DB_VACUUM_EVENT_RETENTION_OVERRIDES"
WEBSERVER_ONLY = "PREFECT__SERVER_WEBSERVER_ONLY"
WRITTEN_VARIABLES = "INFRAHUB_PREFECT_PLUGIN_VARIABLES"

# The sections of Infrahub's configuration that the plugin reads.
PLUGIN_CONFIGURATION_PREFIXES = ("INFRAHUB_TASK_MANAGER_", "INFRAHUB_WORKFLOW_", "INFRAHUB_CACHE_", "INFRAHUB_TLS_")

PREFECT_RETENTION_VARIABLES = (
    VACUUM_ENABLED,
    VACUUM_RETENTION_PERIOD,
    EVENTS_RETENTION_PERIOD,
    LEGACY_EVENTS_RETENTION_PERIOD,
    EVENT_RETENTION_OVERRIDES,
)

# Prefect skips the profile while any of these is set.
PREFECT_TEST_MODE_VARIABLES = (
    "PREFECT_TEST_MODE",
    "PREFECT_UNIT_TEST_MODE",
    "PREFECT_TESTING_UNIT_TEST_MODE",
    "PREFECT_TESTING_TEST_MODE",
)


@contextmanager
def unloaded_task_manager_retention(monkeypatch: pytest.MonkeyPatch, directory: Path) -> Generator[None]:
    """Start with no configuration loaded and no Prefect setting from any source, then restore the process state.

    Args:
        monkeypatch: The test's monkeypatch, which puts back every value it changes.
        directory: An empty directory the test runs in, where neither Infrahub nor Prefect finds a settings file.

    """
    monkeypatch.setattr(config.SETTINGS, "settings", None)
    monkeypatch.setattr(STATE, "environment", None)
    monkeypatch.setattr(prefect.context, "GLOBAL_SETTINGS_CONTEXT", prefect.context.GLOBAL_SETTINGS_CONTEXT)
    # A component test harness can leave a session-wide context active. A fresh process only sees global settings.
    monkeypatch.setattr(prefect.context.SettingsContext, "__var__", ContextVar("settings"))
    monkeypatch.chdir(directory)
    for name in list(os.environ):
        if name.startswith(("PREFECT_", *PLUGIN_CONFIGURATION_PREFIXES)) or name == WRITTEN_VARIABLES:
            monkeypatch.delenv(name)
    monkeypatch.setenv("INFRAHUB_CONFIG", str(directory / "absent.toml"))
    monkeypatch.setenv("PREFECT_PROFILES_PATH", str(directory / "profiles.toml"))
    # Prefect also caches the vacuum settings that the component harness disabled at import time.
    prefect.context.refresh_global_settings_context()
    cleanup_log = logging.getLogger(PREFECT_CLEANUP_LOGGER)
    cleanup_log_level = cleanup_log.level
    plugins_log = logging.getLogger(PREFECT_PLUGINS_LOGGER)
    plugins_log_level = plugins_log.level

    try:
        yield
    finally:
        # The task manager and the plugin each change the level of a Prefect logger for the whole process.
        cleanup_log.setLevel(cleanup_log_level)
        plugins_log.setLevel(plugins_log_level)


def run_prefect_plugin(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run Infrahub's plugin and apply its result the way Prefect does when it is imported with plugins enabled."""
    result = setup_environment(
        ctx=HookContext(prefect_version=prefect.__version__, api_url=None, logger_factory=logging.getLogger)
    )
    for name, value in result.env.items():
        monkeypatch.setenv(name, value)
    prefect.context.refresh_global_settings_context()
