from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable
    from contextlib import AbstractAsyncContextManager


class TaskManagerSetup(Protocol):
    async def setup(self) -> None: ...

    async def setup_identifiers(self) -> None: ...


class FingerprintSeeder(Protocol):
    async def seed(self) -> None: ...


class TaskManagerInitializer:
    """Set up the task manager when a server starts, and record the template fingerprints on the first start.

    On the first start the identifier automations and the fingerprints are written under the family locks, so a display
    label or HFID setup flow cannot write its automations between them.
    """

    def __init__(
        self,
        locks: Callable[[], AbstractAsyncContextManager[None]],
        task_manager: TaskManagerSetup,
        seeder: FingerprintSeeder,
    ) -> None:
        self._locks = locks
        self._task_manager = task_manager
        self._seeder = seeder

    async def initialize(self, is_initial_setup: bool, is_primary_server: bool) -> None:
        """Run the setup steps that this start of the server needs."""
        if is_initial_setup:
            await self._task_manager.setup()
            async with self._locks():
                await self._task_manager.setup_identifiers()
                await self._seeder.seed()
        elif is_primary_server:
            await self._task_manager.setup()
