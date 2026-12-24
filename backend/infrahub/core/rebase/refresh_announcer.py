from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.message_bus.messages import RefreshRegistryBranches

from .protocols import BranchRefreshAnnouncer

if TYPE_CHECKING:
    from infrahub.services.adapters.message_bus import InfrahubMessageBus


class MessageBusBranchRefreshAnnouncer(BranchRefreshAnnouncer):
    """Tells the other workers to read the branches again, with a message on the message bus."""

    def __init__(self, *, message_bus: InfrahubMessageBus) -> None:
        self.message_bus = message_bus

    @override
    async def announce(self) -> None:
        await self.message_bus.send(RefreshRegistryBranches())


class SilentBranchRefreshAnnouncer(BranchRefreshAnnouncer):
    """Tells no worker, for a rebase that sends no event."""

    @override
    async def announce(self) -> None:
        return
