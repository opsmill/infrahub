from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from tests.adapters.event import MemoryInfrahubEvent

if TYPE_CHECKING:
    from infrahub.events.models import InfrahubEvent

REFRESH_SCHEMA_HASH = "refresh_schema_hash"


@dataclass
class RecordingSchemaHashRefresher:
    """Keeps the branches of each refresh of the schema hash, and writes each refresh in a journal it can share."""

    journal: list[str] = field(default_factory=list)
    refreshed: list[list[str] | None] = field(default_factory=list)

    async def refresh_schema_hash(self, branches: list[str] | None = None) -> None:
        self.journal.append(REFRESH_SCHEMA_HASH)
        self.refreshed.append(branches)


class JournalingEventService(MemoryInfrahubEvent):
    """Keeps each event it sends, and writes the name of each one in the journal."""

    def __init__(self, *, journal: list[str]) -> None:
        super().__init__()
        self.journal = journal

    async def send(self, event: InfrahubEvent) -> None:
        self.journal.append(event.event_name)
        await super().send(event=event)
