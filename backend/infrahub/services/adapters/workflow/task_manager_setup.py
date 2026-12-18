from __future__ import annotations

from infrahub import lock
from infrahub.workflows.initialization import (
    setup_task_manager,  # noqa: TID251 - worker startup owns the setup
    setup_task_manager_identifiers,
)


class PrefectTaskManagerSetup:
    """Create the work pools, deployments and automations that the task manager needs."""

    async def setup(self) -> None:
        """Create the work pools, queues, deployments and built-in automations, one server at a time."""
        async with lock.registry.get(name=lock.GLOBAL_WORKER_TASKMGR_INIT_LOCK):
            await setup_task_manager()

    async def setup_identifiers(self) -> None:
        """Create the display label and HFID automations."""
        await setup_task_manager_identifiers()
