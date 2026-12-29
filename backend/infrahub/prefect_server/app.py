from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import sqlalchemy as sa
from fastapi import APIRouter, FastAPI
from prefect.server.api.server import create_app
from prefect.server.database import provide_database_interface
from prefect.server.database.configurations import AsyncPostgresConfiguration
from prefect.settings import get_current_settings

from . import database_version, events, task_history
from .bootstrap import init_prefect
from .database import read_stored_event_types
from .retention import (
    PREFECT_CLEANUP_LOGGER,
    background_services_notice,
    event_types_with_retention_override,
    prefect_retention_in_effect,
    turned_off_cleanup_warnings,
    unlisted_prefect_event_types_warning,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from prefect.server.database import PrefectDBInterface

log = logging.getLogger(__name__)

# The task manager serves no request until the check ends, so a locked events table delays its start by at most this long.
_STORED_EVENT_TYPES_TIME_LIMIT = "5s"

router = APIRouter(prefix="/infrahub")

router.include_router(events.router)
router.include_router(database_version.router)
router.include_router(task_history.router)


async def _init_prefect() -> None:
    # Import there in case we are running Prefect within a testsuite using the original Prefect container
    from infrahub import lock  # noqa: PLC0415
    from infrahub.lock import initialize_lock  # noqa: PLC0415

    initialize_lock()

    async with lock.registry.get(name=lock.GLOBAL_TASKMGR_INIT_LOCK):
        await init_prefect()


def log_task_manager_settings() -> None:
    """Log each Infrahub setting that Prefect does not apply in this process, and the retention that Prefect applies."""
    # The stock Prefect container mounts only the routes, so the Infrahub package is loaded only by Infrahub's own task manager.
    import infrahub.log  # noqa: F401, PLC0415
    from infrahub.prefect_plugin.hooks import (  # noqa: PLC0415
        prefect_environment_summary,
        prefect_environment_warnings,
    )

    for warning in prefect_environment_warnings():
        log.warning(warning)
    if summary := prefect_environment_summary():
        log.info(summary)
    prefect_settings = get_current_settings()
    for warning in turned_off_cleanup_warnings(vacuum=prefect_settings.server.services.db_vacuum):
        log.warning(warning)
    for name, value in prefect_retention_in_effect(settings=prefect_settings).items():
        log.info(f"Task manager retention: {name}={value}")
    cleanup_log = logging.getLogger(PREFECT_CLEANUP_LOGGER)
    cleanup_log.setLevel(min(cleanup_log.getEffectiveLevel(), logging.INFO))


async def warn_about_unlisted_prefect_event_types(db: PrefectDBInterface) -> None:
    """Log the stored Prefect event types that have no per-type retention, which the event retention keeps."""
    settings = get_current_settings()
    overridden = event_types_with_retention_override(settings=settings)
    # Without a per-type retention shorter than the event retention, Prefect keeps every event type for the same time.
    if not overridden:
        return
    try:
        async with db.session_context() as session:
            if isinstance(db.database_config, AsyncPostgresConfiguration):
                # Local to the read's transaction, so the pooled connection goes back to Prefect with its own limit.
                await session.execute(
                    sa.select(sa.func.set_config("statement_timeout", _STORED_EVENT_TYPES_TIME_LIMIT, sa.true()))
                )
            stored = await read_stored_event_types(session=session)
    # A best-effort check: no error from the database or its driver may keep the task manager from starting.
    except Exception:
        log.warning(
            "Task manager retention: could not read the stored event types, so the check for Prefect event types "
            "without a per-type retention was skipped",
            exc_info=True,
        )
        return
    if warning := unlisted_prefect_event_types_warning(
        stored_event_types=stored, overridden=overridden, event_retention=settings.server.events.retention_period
    ):
        log.warning(warning)


@asynccontextmanager
async def _check_stored_event_types(_app: FastAPI) -> AsyncGenerator[None]:
    await warn_about_unlisted_prefect_event_types(db=provide_database_interface())
    yield


def create_prefect_app_with_infrahub_routes(webserver_only: bool = False) -> FastAPI:
    """Build Prefect's server app with Infrahub's routes, leaving Prefect's settings as the environment sets them.

    Args:
        webserver_only: Serve the API without running Prefect's background services in this process.

    """
    app = create_app(webserver_only=webserver_only)
    api_app: FastAPI = app.__dict__["api_app"]
    api_app.include_router(router=router)

    return app


def create_infrahub_prefect() -> FastAPI:
    """Build the task manager app, whose Prefect settings Infrahub's Prefect plugin derives from Infrahub's configuration."""
    # The stock Prefect container mounts only the routes, so the Infrahub package is loaded only by Infrahub's own task manager.
    from infrahub import config  # noqa: PLC0415
    from infrahub.prefect_plugin.startup import ensure_plugin_ran  # noqa: PLC0415

    ensure_plugin_ran()
    config.SETTINGS.initialize_and_exit()
    log_task_manager_settings()
    distributed = config.SETTINGS.task_manager.distributed
    # A correct setup with the services in their own process also logs this, so it is not a warning.
    if notice := background_services_notice(distributed=distributed, environ=os.environ):
        log.info(notice)

    prefect_settings = get_current_settings()
    if not prefect_settings.server.database.migrate_on_start and not prefect_settings.server.register_blocks_on_start:
        # Several API processes start at the same time, so one of them migrates the database while the others wait.
        asyncio.run(_init_prefect())

    app = create_prefect_app_with_infrahub_routes(webserver_only=distributed)
    # FastAPI enters an included router's lifespan after the app's own, so the read runs once Prefect's startup has migrated the database.
    app.include_router(APIRouter(lifespan=_check_stored_event_types))
    return app
