from __future__ import annotations

from typing import TYPE_CHECKING, Any

from graphene import Enum, List, NonNull, ObjectType, String

from infrahub.core.constants import MutationAction
from infrahub.graphql.mutations.report import RequestedNodeOutcome
from infrahub.utils import InfrahubStringEnum

if TYPE_CHECKING:
    from infrahub.events.affected_nodes import AffectedNode
    from infrahub.graphql.mutations.report import MutationReport


class NodeMutationActionValue(InfrahubStringEnum):
    """What a mutation did to a node, as the GraphQL payload reports it."""

    CREATED = "CREATED"
    UPDATED = "UPDATED"
    DELETED = "DELETED"
    UNCHANGED = "UNCHANGED"


InfrahubNodeMutationAction = Enum.from_enum(NodeMutationActionValue, name="InfrahubNodeMutationAction")


class InfrahubAffectedNode(ObjectType):
    """A node that a mutation created, updated or deleted."""

    id = NonNull(String)
    kind = NonNull(String)
    action = NonNull(InfrahubNodeMutationAction)
    display_label = String()
    hfid = List(NonNull(String))


MUTATION_ACTION_TO_PAYLOAD: dict[MutationAction, NodeMutationActionValue] = {
    MutationAction.CREATED: NodeMutationActionValue.CREATED,
    MutationAction.UPDATED: NodeMutationActionValue.UPDATED,
    MutationAction.DELETED: NodeMutationActionValue.DELETED,
}

OUTCOME_TO_PAYLOAD: dict[RequestedNodeOutcome, NodeMutationActionValue] = {
    RequestedNodeOutcome.CREATED: NodeMutationActionValue.CREATED,
    RequestedNodeOutcome.UPDATED: NodeMutationActionValue.UPDATED,
    RequestedNodeOutcome.UNCHANGED: NodeMutationActionValue.UNCHANGED,
}


def mutation_action_to_payload(action: MutationAction) -> NodeMutationActionValue:
    """Map the internal action of an affected node to the value of the GraphQL enum.

    Raises:
        KeyError: The action is UNDEFINED, which an affected node never holds.

    """
    return MUTATION_ACTION_TO_PAYLOAD[action]


def affected_node_to_payload(affected_node: AffectedNode) -> dict[str, Any]:
    """Map an affected node to the value of one entry of the `affected_nodes` payload field."""
    return {
        "id": affected_node.id,
        "kind": affected_node.kind,
        "action": mutation_action_to_payload(action=affected_node.action),
        "display_label": affected_node.display_label,
        "hfid": list(affected_node.hfid) if affected_node.hfid is not None else None,
    }


def report_to_payload(report: MutationReport) -> dict[str, Any]:
    """Map a mutation report to the values of the `action` and `affected_nodes` payload fields."""
    return {
        "action": OUTCOME_TO_PAYLOAD[report.action] if report.action is not None else None,
        "affected_nodes": [affected_node_to_payload(affected_node=node) for node in report.affected_nodes]
        if report.affected_nodes is not None
        else None,
    }
