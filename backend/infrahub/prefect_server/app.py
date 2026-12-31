from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, FastAPI
from prefect.server.api.server import create_app
from prefect.server.orchestration.dependencies import ORCHESTRATION_DEPENDENCIES

from . import database_version, events
from .bootstrap import init_prefect
from .flow_policy import provide_infrahub_flow_policy

router = APIRouter(prefix="/infrahub")

router.include_router(events.router)
router.include_router(database_version.router)


async def _init_prefect() -> None:
    # Import there in case we are running Prefect within a testsuite using the original Prefect container
    from infrahub import lock  # noqa: PLC0415
    from infrahub.lock import initialize_lock  # noqa: PLC0415

    initialize_lock()

    async with lock.registry.get(name=lock.GLOBAL_TASKMGR_INIT_LOCK):
        await init_prefect()


def create_infrahub_prefect() -> FastAPI:
    if (
        os.getenv("PREFECT_API_BLOCKS_REGISTER_ON_START") == "false"
        and os.getenv("PREFECT_API_DATABASE_MIGRATE_ON_START") == "false"
    ):
        # We are probably running distributed mode
        from infrahub import config  # noqa: PLC0415

        config.SETTINGS.initialize_and_exit()
        asyncio.run(_init_prefect())

    ORCHESTRATION_DEPENDENCIES["flow_policy_provider"] = provide_infrahub_flow_policy

    app = create_app()
    api_app: FastAPI = app.__dict__["api_app"]
    api_app.include_router(router=router)

    return app
