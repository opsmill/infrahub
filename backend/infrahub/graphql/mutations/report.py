from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.utils import InfrahubStringEnum

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.changelog.models import NodeChangelog
    from infrahub.events import InfrahubEvent
    from infrahub.events.affected_nodes import AffectedNode, AffectedNodesSource

ACTION_FIELD = "action"
AFFECTED_NODES_FIELD = "affected_nodes"


@dataclass(frozen=True)
class SelectedReportFields:
    """The report fields that a mutation request selects in its payload."""

    action: bool
    affected_nodes: bool


def selected_report_fields(fields: Mapping[str, Any]) -> SelectedReportFields:
    """Read the report fields from the payload fields that a mutation request selects."""
    return SelectedReportFields(action=ACTION_FIELD in fields, affected_nodes=AFFECTED_NODES_FIELD in fields)


class RequestedNodeOutcome(InfrahubStringEnum):
    """What a mutation did to the node that the request names."""

    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"


@dataclass(frozen=True)
class MutationReport:
    """The values of the report fields of a mutation payload; None for a field the request does not select."""

    action: RequestedNodeOutcome | None
    affected_nodes: tuple[AffectedNode, ...] | None


class MutationReporter:
    """Assembles the report fields that a mutation request selects."""

    def __init__(self, affected_nodes_source: AffectedNodesSource) -> None:
        self._affected_nodes_source = affected_nodes_source

    def report(
        self,
        selected: SelectedReportFields,
        outcome: RequestedNodeOutcome | None,
        events: Sequence[InfrahubEvent] | None,
        known_changelogs: Sequence[NodeChangelog],
    ) -> MutationReport:
        """Build the report; the affected nodes are only built when selected, because building them costs time.

        A selected `affected_nodes` is empty when `events` is None, because the GraphQL field is non-null.
        """
        action = outcome if selected.action else None
        affected_nodes = None
        if selected.affected_nodes:
            affected_nodes = (
                tuple(self._affected_nodes_source.build(events=events, known_changelogs=known_changelogs))
                if events is not None
                else ()
            )
        return MutationReport(action=action, affected_nodes=affected_nodes)
