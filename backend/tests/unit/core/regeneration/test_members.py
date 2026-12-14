from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.node import InfrahubNode
from infrahub_sdk.schema import NodeSchemaAPI, RelationshipSchemaAPI
from infrahub_sdk.schema.main import RelationshipCardinality, RelationshipKind

from infrahub.core.regeneration.members import (
    map_subscriber_ids_by_member,
    map_subscribers_by_member,
    member_run_reason,
)
from infrahub.core.regeneration.models import MemberRunReason, MemberSubscriber

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

DEFINITION_NAME = "artifact-def"

SUBSCRIBER_SCHEMA = NodeSchemaAPI(
    name="Subscriber",
    namespace="Test",
    relationships=[
        RelationshipSchemaAPI(
            name="object",
            peer="TestMember",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.ONE,
        )
    ],
)
MEMBER_SCHEMA = NodeSchemaAPI(name="Member", namespace="Test")
GROUP_SUBSCRIBER_SCHEMA = NodeSchemaAPI(
    name="Subscriber",
    namespace="Test",
    relationships=[
        RelationshipSchemaAPI(
            name="object",
            peer="TestMember",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.ONE,
        ),
        RelationshipSchemaAPI(
            name="subscriber_of_groups",
            peer="CoreGroup",
            kind=RelationshipKind.GROUP,
            cardinality=RelationshipCardinality.MANY,
        ),
    ],
)


def _member(client: InfrahubClient, *, member_id: str | None) -> InfrahubNode:
    return InfrahubNode(client=client, schema=MEMBER_SCHEMA, data={"__typename": "TestMember", "id": member_id})


def _subscriber(client: InfrahubClient, *, subscriber_id: str, object_data: object) -> InfrahubNode:
    return InfrahubNode(
        client=client,
        schema=SUBSCRIBER_SCHEMA,
        data={"id": subscriber_id, "__typename": "TestSubscriber", "object": object_data},
    )


def test_map_subscriber_ids_by_member_resolves_members_through_the_object_peer(
    client: InfrahubClient, log: logging.Logger
) -> None:
    """Each resolvable subscriber maps its member id (read from the object peer) to its own id."""
    subscribers = [
        _subscriber(client, subscriber_id="sub-1", object_data=_member(client, member_id="member-1")),
        _subscriber(client, subscriber_id="sub-2", object_data=_member(client, member_id="member-2")),
    ]

    result = map_subscriber_ids_by_member(existing_subscribers=subscribers, definition_name=DEFINITION_NAME, log=log)

    assert result == {"member-1": "sub-1", "member-2": "sub-2"}


def test_map_subscribers_by_member_records_whether_each_subscriber_belongs_to_a_group(
    client: InfrahubClient, log: logging.Logger
) -> None:
    subscribers = [
        InfrahubNode(
            client=client,
            schema=GROUP_SUBSCRIBER_SCHEMA,
            data={
                "id": subscriber_id,
                "__typename": "TestSubscriber",
                "object": _member(client, member_id=member_id),
                "subscriber_of_groups": {"edges": [{"node": {"id": group_id, "__typename": "CoreGraphQLQueryGroup"}}]}
                if group_id
                else {"edges": []},
            },
        )
        for subscriber_id, member_id, group_id in (("sub-1", "member-1", "group-1"), ("sub-2", "member-2", None))
    ]

    result = map_subscribers_by_member(existing_subscribers=subscribers, definition_name=DEFINITION_NAME, log=log)

    assert result == {
        "member-1": MemberSubscriber(subscriber_id="sub-1", subscribed=True),
        "member-2": MemberSubscriber(subscriber_id="sub-2", subscribed=False),
    }


@dataclass(frozen=True, kw_only=True)
class UnresolvablePeerCase:
    name: str
    object_data: dict[str, object] = field(default_factory=dict)


UNRESOLVABLE_PEER_CASES = [
    # relationship carries no identifier at all -> peer lookup raises ValueError
    UnresolvablePeerCase(name="no-identifier", object_data={"node": {"__typename": "TestMember"}}),
    # relationship references a peer absent from the client store -> raises NodeNotFoundError
    UnresolvablePeerCase(name="store-miss", object_data={"node": {"id": "gone", "__typename": "TestMember"}}),
]


@pytest.mark.parametrize("case", [pytest.param(c, id=c.name) for c in UNRESOLVABLE_PEER_CASES])
def test_map_subscriber_ids_by_member_skips_and_warns_when_object_peer_unresolvable(
    case: UnresolvablePeerCase,
    client: InfrahubClient,
    log: logging.Logger,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A subscriber whose object peer cannot be resolved is skipped with a warning, not fatal.

    The mapper must keep mapping the remaining subscribers rather than letting the
    unresolvable-peer exception escape and abort the caller.
    """
    subscribers = [
        _subscriber(client, subscriber_id="orphan", object_data=case.object_data),
        _subscriber(client, subscriber_id="sub-live", object_data=_member(client, member_id="member-live")),
    ]

    with caplog.at_level(logging.WARNING):
        result = map_subscriber_ids_by_member(
            existing_subscribers=subscribers, definition_name=DEFINITION_NAME, log=log
        )

    assert result == {"member-live": "sub-live"}
    assert caplog.messages == [
        "Skipping orphan subscriber orphan for definition artifact-def: object peer unresolvable"
    ]


def test_map_subscriber_ids_by_member_skips_subscriber_whose_peer_has_no_id(
    client: InfrahubClient, log: logging.Logger, caplog: pytest.LogCaptureFixture
) -> None:
    """A resolvable peer that carries no id is skipped silently rather than mapped under ``None``."""
    subscribers = [
        _subscriber(client, subscriber_id="sub-empty", object_data=_member(client, member_id=None)),
        _subscriber(client, subscriber_id="sub-live", object_data=_member(client, member_id="member-live")),
    ]

    with caplog.at_level(logging.WARNING):
        result = map_subscriber_ids_by_member(
            existing_subscribers=subscribers, definition_name=DEFINITION_NAME, log=log
        )

    assert result == {"member-live": "sub-live"}
    assert not caplog.text


@dataclass(frozen=True, kw_only=True)
class MemberRunReasonCase:
    name: str
    subscriber_id: str | None
    subscribed: bool = True
    every_member: bool = False
    impacted_ids: set[str] = field(default_factory=set)
    expected: MemberRunReason


MEMBER_RUN_REASON_CASES = [
    MemberRunReasonCase(
        name="no_subscriber_runs_without_a_previous_result",
        subscriber_id=None,
        expected=MemberRunReason.NO_CHECK_INSTANCE,
    ),
    MemberRunReasonCase(
        name="no_subscriber_wins_over_every_member_and_unsubscribed",
        subscriber_id=None,
        subscribed=False,
        every_member=True,
        expected=MemberRunReason.NO_CHECK_INSTANCE,
    ),
    MemberRunReasonCase(
        name="unsubscribed_subscriber_runs",
        subscriber_id="sub-1",
        subscribed=False,
        expected=MemberRunReason.NO_SUBSCRIPTION,
    ),
    MemberRunReasonCase(
        name="unsubscribed_wins_over_every_member",
        subscriber_id="sub-1",
        subscribed=False,
        every_member=True,
        impacted_ids={"sub-1"},
        expected=MemberRunReason.NO_SUBSCRIPTION,
    ),
    MemberRunReasonCase(
        name="every_member_runs_a_subscriber_that_is_not_impacted",
        subscriber_id="sub-1",
        every_member=True,
        expected=MemberRunReason.EVERY_MEMBER,
    ),
    MemberRunReasonCase(
        name="every_member_wins_over_impacted",
        subscriber_id="sub-1",
        every_member=True,
        impacted_ids={"sub-1"},
        expected=MemberRunReason.EVERY_MEMBER,
    ),
    MemberRunReasonCase(
        name="impacted_subscriber_runs",
        subscriber_id="sub-1",
        impacted_ids={"sub-1"},
        expected=MemberRunReason.IMPACTED,
    ),
    MemberRunReasonCase(
        name="subscriber_outside_the_impacted_ids_does_not_run",
        subscriber_id="sub-1",
        impacted_ids={"sub-other"},
        expected=MemberRunReason.NOT_IMPACTED,
    ),
    MemberRunReasonCase(
        name="subscriber_with_nothing_impacted_does_not_run",
        subscriber_id="sub-1",
        expected=MemberRunReason.NOT_IMPACTED,
    ),
    MemberRunReasonCase(
        name="new_generator_member_runs_when_not_every_member",
        subscriber_id=None,
        expected=MemberRunReason.NO_CHECK_INSTANCE,
    ),
    MemberRunReasonCase(
        name="generator_instance_with_changed_data_runs_when_not_every_member",
        subscriber_id="instance-1",
        impacted_ids={"instance-1"},
        expected=MemberRunReason.IMPACTED,
    ),
    MemberRunReasonCase(
        name="closure_change_runs_every_existing_generator_instance",
        subscriber_id="instance-1",
        every_member=True,
        expected=MemberRunReason.EVERY_MEMBER,
    ),
    MemberRunReasonCase(
        name="generator_instance_with_nothing_relevant_changed_is_skipped",
        subscriber_id="instance-1",
        impacted_ids={"instance-other"},
        expected=MemberRunReason.NOT_IMPACTED,
    ),
    MemberRunReasonCase(
        name="new_artifact_always_renders",
        subscriber_id=None,
        expected=MemberRunReason.NO_CHECK_INSTANCE,
    ),
    MemberRunReasonCase(
        name="regenerate_all_members_renders_an_existing_artifact",
        subscriber_id="a1",
        every_member=True,
        expected=MemberRunReason.EVERY_MEMBER,
    ),
    MemberRunReasonCase(
        name="existing_artifact_renders_when_impacted",
        subscriber_id="a1",
        impacted_ids={"a1"},
        expected=MemberRunReason.IMPACTED,
    ),
    MemberRunReasonCase(
        name="existing_artifact_skipped_when_not_impacted",
        subscriber_id="a1",
        impacted_ids={"a2"},
        expected=MemberRunReason.NOT_IMPACTED,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(c, id=c.name) for c in MEMBER_RUN_REASON_CASES])
def test_member_run_reason(case: MemberRunReasonCase) -> None:
    reason = member_run_reason(
        subscriber_id=case.subscriber_id,
        subscribed=case.subscribed,
        every_member=case.every_member,
        impacted_ids=case.impacted_ids,
    )

    assert reason is case.expected
