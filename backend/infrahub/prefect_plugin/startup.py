from __future__ import annotations

import logging
import os

import prefect
from prefect.context import refresh_global_settings_context
from prefect.plugins import HookContext
from prefect.settings import get_current_settings

from .hooks import setup_environment
from .state import STATE

PLUGIN_NAME = "infrahub"

log = logging.getLogger(__name__)


def ensure_plugin_ran() -> None:
    """Run Infrahub's plugin now when Prefect has its plugins enabled and did not run this one.

    Prefect runs its plugins in an event loop of its own during its first import, which it cannot start in
    a thread that already runs one, as when `uvicorn --factory` imports the application. It then logs the
    failure and keeps its own settings. An error of the plugin that Prefect only logged is raised here.
    """
    plugins = get_current_settings().plugins
    if STATE.environment is not None or not plugins.enabled or plugins.safe_mode:
        return
    if (plugins.allow and PLUGIN_NAME not in plugins.allow) or (plugins.deny and PLUGIN_NAME in plugins.deny):
        return
    result = setup_environment(
        ctx=HookContext(
            prefect_version=prefect.__version__,
            api_url=get_current_settings().api.url,
            logger_factory=logging.getLogger,
        )
    )
    os.environ.update(result.env)
    refresh_global_settings_context()
    log.info("Prefect did not run Infrahub's plugin when it was imported, so Infrahub applied its configuration now")
