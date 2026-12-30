from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.changelog.models import NodeChangelog
    from infrahub.events import InfrahubEvent
    from infrahub.events.affected_nodes import AffectedNode


@dataclass(frozen=True)
class AffectedNodesBuildCall:
    events: list[InfrahubEvent]
    known_changelogs: list[NodeChangelog]


@dataclass
class RecordingAffectedNodesSource:
    """Returns a fixed list and keeps the arguments of each call, in order."""

    affected_nodes: list[AffectedNode]
    calls: list[AffectedNodesBuildCall] = field(default_factory=list)

    def build(self, events: Sequence[InfrahubEvent], known_changelogs: Sequence[NodeChangelog]) -> list[AffectedNode]:
        self.calls.append(AffectedNodesBuildCall(events=list(events), known_changelogs=list(known_changelogs)))
        return self.affected_nodes
