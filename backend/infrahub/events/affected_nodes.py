from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from infrahub.core.changelog.enrichment import PLACEHOLDER_LABELS
from infrahub.core.constants import MutationAction

from .group_action import GroupMutatedEvent
from .models import EventNode
from .node_action import NodeCreatedEvent, NodeDeletedEvent, NodeUpdatedEvent

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.changelog.models import NodeChangelog

    from .models import InfrahubEvent


ACTION_PRECEDENCE: dict[MutationAction, int] = {
    MutationAction.UPDATED: 1,
    MutationAction.CREATED: 2,
    MutationAction.DELETED: 3,
}
"""Rank of each action a node can be listed with; when events disagree on a node, the highest rank is kept."""


@dataclass(frozen=True)
class AffectedNode:
    """A node that a mutation created, updated or deleted."""

    id: str
    kind: str
    action: MutationAction
    """CREATED, UPDATED or DELETED; never UNDEFINED."""

    display_label: str | None
    """None when the changelog holds the placeholder label, or when no changelog names the node."""

    hfid: tuple[str, ...] | None
    """None when the changelog holds no HFID, or when no changelog names the node."""


class AffectedNodesSource(Protocol):
    """Builds the list of affected nodes from the events of one mutation."""

    def build(
        self, events: Sequence[InfrahubEvent], known_changelogs: Sequence[NodeChangelog]
    ) -> list[AffectedNode]: ...


@dataclass(frozen=True)
class _Candidate:
    node: AffectedNode
    labelled_by_node_event: bool


class AffectedNodesBuilder:
    """Lists each node named by the events once, with the strongest action its events give it."""

    def build(self, events: Sequence[InfrahubEvent], known_changelogs: Sequence[NodeChangelog]) -> list[AffectedNode]:
        candidates: dict[str, _Candidate] = {}
        for event in events:
            for candidate in self._candidates_from_event(event=event):
                current = candidates.get(candidate.node.id)
                if current is None or self._is_stronger(candidate=candidate, current=current):
                    candidates[candidate.node.id] = candidate

        changelogs_by_id = {changelog.node_id: changelog for changelog in known_changelogs}
        affected_nodes: list[AffectedNode] = []
        for candidate in candidates.values():
            changelog = changelogs_by_id.get(candidate.node.id)
            if candidate.labelled_by_node_event or changelog is None:
                affected_nodes.append(candidate.node)
                continue
            affected_nodes.append(
                AffectedNode(
                    id=candidate.node.id,
                    kind=candidate.node.kind,
                    action=candidate.node.action,
                    display_label=_display_label(changelog=changelog),
                    hfid=_hfid(changelog=changelog),
                )
            )
        return affected_nodes

    @staticmethod
    def _candidates_from_event(event: InfrahubEvent) -> list[_Candidate]:
        match event:
            case NodeCreatedEvent() | NodeUpdatedEvent() | NodeDeletedEvent():
                return [
                    _Candidate(
                        node=AffectedNode(
                            id=event.node_id,
                            kind=event.kind,
                            action=event.action,
                            display_label=_display_label(changelog=event.changelog),
                            hfid=_hfid(changelog=event.changelog),
                        ),
                        labelled_by_node_event=True,
                    )
                ]
            case GroupMutatedEvent():
                named_nodes = [EventNode(id=event.node_id, kind=event.kind), *event.members]
                return [
                    _Candidate(
                        node=AffectedNode(
                            id=node.id, kind=node.kind, action=MutationAction.UPDATED, display_label=None, hfid=None
                        ),
                        labelled_by_node_event=False,
                    )
                    for node in named_nodes
                ]
            case _:
                return []

    @staticmethod
    def _is_stronger(candidate: _Candidate, current: _Candidate) -> bool:
        candidate_rank = ACTION_PRECEDENCE[candidate.node.action]
        current_rank = ACTION_PRECEDENCE[current.node.action]
        if candidate_rank != current_rank:
            return candidate_rank > current_rank
        return candidate.labelled_by_node_event and not current.labelled_by_node_event


def _display_label(changelog: NodeChangelog) -> str | None:
    if changelog.display_label == PLACEHOLDER_LABELS.display_label:
        return None
    return changelog.display_label


def _hfid(changelog: NodeChangelog) -> tuple[str, ...] | None:
    if changelog.hfid is None:
        return None
    return tuple(changelog.hfid)
