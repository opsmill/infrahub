from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from prefect.plugins import SetupResult, register_hook
from pydantic import ValidationError

from infrahub import config
from infrahub.prefect_server.retention import remove_blank_vacuum_switch

from .environment import PLUGIN_NOT_RUN_WARNING, forget_written_variables, resolve_prefect_environment
from .sources import PrefectSources
from .state import STATE

if TYPE_CHECKING:
    from prefect.plugins import HookContext


PREFECT_PLUGINS_LOGGER = "prefect.plugins"


def prefect_environment_warnings() -> list[str]:
    """Return the warnings that an Infrahub component logs at its start about the Prefect settings of its process."""
    if STATE.environment is None:
        return [PLUGIN_NOT_RUN_WARNING]
    return STATE.environment.warnings()


def prefect_environment_summary() -> str | None:
    """Return the line that an Infrahub component logs at its start, or None when Prefect did not run the plugin."""
    if STATE.environment is None:
        return None
    return STATE.environment.summary()


def _load_configuration() -> config.Settings:
    config_file = Path(os.environ.get("INFRAHUB_CONFIG", "infrahub.toml")).resolve()
    try:
        return config.load(config_file_name=config_file)
    except ValidationError as error:
        config.print_configuration_errors(error=error)
        # Without its strict mode Prefect goes on after a plugin error, and an invalid configuration must stop the process.
        sys.exit(1)


@register_hook
def setup_environment(*, ctx: HookContext) -> SetupResult:  # noqa: ARG001 - Prefect passes every hook its context
    """Set the Prefect settings of this process from Infrahub's configuration, exiting when the configuration is invalid."""
    settings = _load_configuration()
    forget_written_variables(environ=os.environ)
    remove_blank_vacuum_switch(environ=os.environ)
    environment = resolve_prefect_environment(settings=settings, sources=PrefectSources.read(), environ=os.environ)
    STATE.environment = environment
    # Prefect logs each applied plugin at INFO, which would corrupt the standard output that the git credential helper prints.
    logging.getLogger(PREFECT_PLUGINS_LOGGER).setLevel(logging.WARNING)
    return SetupResult(
        env=environment.to_write(),
        note=f"Infrahub's configuration sets {len(environment.written)} Prefect settings",
        required=True,
    )
