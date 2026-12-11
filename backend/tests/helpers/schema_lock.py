"""Lock registry whose global schema lock runs an action before it is acquired, to stage a race with its holder."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from infrahub.lock import InfrahubLockRegistry, InfrahubMultiLock
from infrahub.services import InfrahubServices

SchemaLockAction = Callable[[InfrahubServices], Awaitable[None]]


class ActingSchemaLock(InfrahubMultiLock):
    """Schema lock that runs an action before it acquires, as if it happened while the requester waited."""

    def __init__(
        self, lock_registry: InfrahubLockRegistry, locks: list[str], service: InfrahubServices, action: SchemaLockAction
    ) -> None:
        super().__init__(lock_registry=lock_registry, locks=locks)
        self.service = service
        self.action = action

    async def acquire(self) -> None:
        await self.action(self.service)
        await super().acquire()


class ActingLockRegistry(InfrahubLockRegistry):
    def __init__(self, service: InfrahubServices, local_only: bool, action: SchemaLockAction) -> None:
        super().__init__(local_only=local_only, service=service)
        self.action = action

    def global_schema_lock(self) -> InfrahubMultiLock:
        assert self.service is not None
        return ActingSchemaLock(
            lock_registry=self, locks=super().global_schema_lock().locks, service=self.service, action=self.action
        )
