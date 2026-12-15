from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from infrahub.auth.auth_groups.emitter import AutoCreateEventEmitter
from infrahub.services.adapters.event import InfrahubEventService

if TYPE_CHECKING:
    from infrahub.core.protocols import CoreAccountGroup
    from infrahub.events import InfrahubEvent


class MemoryInfrahubEvent(InfrahubEventService):
    def __init__(self) -> None:
        self.events: list[InfrahubEvent] = []

    async def send(self, event: InfrahubEvent) -> None:
        self.events.append(event)


class FailingInfrahubEvent(MemoryInfrahubEvent):
    """Raises on the events of a given type, which are not recorded, and records the rest."""

    def __init__(self, failing_kind: type[InfrahubEvent]) -> None:
        super().__init__()
        self.failing_kind = failing_kind

    async def send(self, event: InfrahubEvent) -> None:
        if isinstance(event, self.failing_kind):
            raise RuntimeError(f"{type(event).__name__} rejected")
        await super().send(event=event)


class HeldInfrahubEvent(MemoryInfrahubEvent):
    """Holds each event until a test sets `release`, then records it as its parent does.

    `waiting` is set once an event waits.
    """

    def __init__(self) -> None:
        super().__init__()
        self.waiting = asyncio.Event()
        self.release = asyncio.Event()

    async def send(self, event: InfrahubEvent) -> None:
        self.waiting.set()
        await self.release.wait()
        await super().send(event=event)


class RecordingAutoCreateEventEmitter(AutoCreateEventEmitter):
    """Records the auto-group audit events emitted during one assignment."""

    def __init__(self) -> None:
        self.created_groups: list[str] = []
        self.rejected_claims: list[str] = []
        self.cap_values: list[int] = []

    async def created(self, *, group: CoreAccountGroup, source_pattern: str) -> None:
        self.created_groups.append(group.name.value)

    async def claim_rejected(self, *, claim: str) -> None:
        self.rejected_claims.append(claim)

    async def cap_breached(self, *, cap_value: int, dropped_claims: list[str]) -> None:
        self.cap_values.append(cap_value)


class ForwardingInfrahubEvent(MemoryInfrahubEvent):
    """Records each event, then sends it through the event service that it stands in for."""

    def __init__(self, delegate: InfrahubEventService) -> None:
        super().__init__()
        self.delegate = delegate

    async def send(self, event: InfrahubEvent) -> None:
        await super().send(event=event)
        await self.delegate.send(event=event)
