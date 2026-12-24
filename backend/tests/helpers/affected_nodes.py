from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import MutationAction
from infrahub.events.group_action import GroupMutatedEvent
from infrahub.events.node_action import NodeMutatedEvent
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.services import InfrahubServices
from tests.adapters.event import MemoryInfrahubEvent
from tests.helpers.graphql import graphql

if TYPE_CHECKING:
    from collections.abc import Sequence

    from graphql import GraphQLError

    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.events import InfrahubEvent

ACTION_RANK: dict[str, int] = {
    MutationAction.UPDATED.value: 1,
    MutationAction.CREATED.value: 2,
    MutationAction.DELETED.value: 3,
}


@dataclass(frozen=True)
class CapturedMutation:
    """The response of one mutation and the events it sent."""

    data: dict[str, Any] | None
    errors: list[GraphQLError] | None
    events: list[InfrahubEvent]


async def run_mutation_and_capture(
    db: InfrahubDatabase,
    branch: Branch,
    account_session: AccountSession,
    source: str,
    variables: dict[str, Any],
) -> CapturedMutation:
    """Run one mutation with its own event service, then its background tasks, so only its own events are captured."""
    memory_event = MemoryInfrahubEvent()
    service = await InfrahubServices.new(event=memory_event)
    gql_params = await prepare_graphql_params(db=db, branch=branch, service=service, account_session=account_session)
    result = await graphql(
        schema=gql_params.schema,
        source=source,
        context_value=gql_params.context,
        root_value=None,
        variable_values=variables,
    )
    assert gql_params.context.background
    await gql_params.context.background()
    return CapturedMutation(data=result.data, errors=result.errors, events=memory_event.events)


async def run_successful_mutation(
    db: InfrahubDatabase,
    branch: Branch,
    account_session: AccountSession,
    source: str,
    variables: dict[str, Any],
) -> tuple[dict[str, Any], list[InfrahubEvent]]:
    """Run one mutation that must succeed, and return its data and the events it sent."""
    captured = await run_mutation_and_capture(
        db=db, branch=branch, account_session=account_session, source=source, variables=variables
    )
    assert captured.errors is None
    assert captured.data
    return captured.data, captured.events


def expected_entries_from_events(events: Sequence[InfrahubEvent]) -> set[tuple[str, str]]:
    """Reduce the events to one `(node_id, action)` pair per node, keeping DELETED over CREATED over UPDATED."""
    actions: dict[str, str] = {}

    def keep_strongest(node_id: str, action: str) -> None:
        current = actions.get(node_id)
        if current is None or ACTION_RANK[action] > ACTION_RANK[current]:
            actions[node_id] = action

    for event in events:
        if isinstance(event, NodeMutatedEvent):
            keep_strongest(node_id=event.node_id, action=event.action.value)
        elif isinstance(event, GroupMutatedEvent):
            keep_strongest(node_id=event.node_id, action=MutationAction.UPDATED.value)
            for member in event.members:
                keep_strongest(node_id=member.id, action=MutationAction.UPDATED.value)

    return {(node_id, action.upper()) for node_id, action in actions.items()}


def response_entries(affected_nodes: Sequence[dict[str, Any]]) -> set[tuple[str, str]]:
    """Reduce the `affected_nodes` of a response to its `(id, action)` pairs, after checking each node is listed once."""
    entries = {(node["id"], node["action"]) for node in affected_nodes}
    assert len(entries) == len(affected_nodes)
    return entries
