from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

from infrahub.core.changelog.models import NodeChangelog
from infrahub.core.constants import InfrahubKind, MutationAction
from infrahub.events.affected_nodes import AffectedNode, AffectedNodesBuilder
from infrahub.events.group_action import GroupMemberAddedEvent, GroupMemberRemovedEvent
from infrahub.events.models import EventBranchContext, EventContext, EventMeta, EventNode
from infrahub.events.node_action import NodeCreatedEvent, NodeDeletedEvent, NodeUpdatedEvent
from infrahub.events.proposed_change_action import ProposedChangeThreadCreatedEvent

if TYPE_CHECKING:
    from infrahub.events import InfrahubEvent

PERSON_ID = "18a9c1e2-0000-4000-8000-000000000001"
SECOND_PERSON_ID = "18a9c1e2-0000-4000-8000-000000000002"
GROUP_ID = "18a9c1e2-0000-4000-8000-000000000003"
ANCESTOR_GROUP_ID = "18a9c1e2-0000-4000-8000-000000000004"
PERSON_KIND = "TestPerson"
GROUP_KIND = InfrahubKind.STANDARDGROUP


def _meta() -> EventMeta:
    return EventMeta(context=EventContext(branch=EventBranchContext(name="main"), account_id="account"))


def _changelog(node_id: str, kind: str, display_label: str, hfid: list[str] | None) -> NodeChangelog:
    return NodeChangelog(node_id=node_id, node_kind=kind, display_label=display_label, hfid=hfid)


def created(node_id: str, kind: str, display_label: str, hfid: list[str] | None = None) -> NodeCreatedEvent:
    return NodeCreatedEvent(
        meta=_meta(),
        kind=kind,
        node_id=node_id,
        changelog=_changelog(node_id=node_id, kind=kind, display_label=display_label, hfid=hfid),
    )


def updated(node_id: str, kind: str, display_label: str, hfid: list[str] | None = None) -> NodeUpdatedEvent:
    return NodeUpdatedEvent(
        meta=_meta(),
        kind=kind,
        node_id=node_id,
        changelog=_changelog(node_id=node_id, kind=kind, display_label=display_label, hfid=hfid),
    )


def deleted(node_id: str, kind: str, display_label: str, hfid: list[str] | None = None) -> NodeDeletedEvent:
    return NodeDeletedEvent(
        meta=_meta(),
        kind=kind,
        node_id=node_id,
        changelog=_changelog(node_id=node_id, kind=kind, display_label=display_label, hfid=hfid),
    )


def member_added(
    group_id: str, members: list[EventNode], ancestors: list[EventNode] | None = None
) -> GroupMemberAddedEvent:
    return GroupMemberAddedEvent(
        meta=_meta(), kind=GROUP_KIND, node_id=group_id, members=members, ancestors=ancestors or []
    )


def member_removed(group_id: str, members: list[EventNode]) -> GroupMemberRemovedEvent:
    return GroupMemberRemovedEvent(meta=_meta(), kind=GROUP_KIND, node_id=group_id, members=members)


def thread_created() -> ProposedChangeThreadCreatedEvent:
    return ProposedChangeThreadCreatedEvent(
        meta=_meta(),
        proposed_change_id="18a9c1e2-0000-4000-8000-000000000005",
        proposed_change_name="pc",
        proposed_change_state="open",
        thread_id="18a9c1e2-0000-4000-8000-000000000006",
        thread_kind=InfrahubKind.OBJECTTHREAD,
    )


PERSON = EventNode(id=PERSON_ID, kind=PERSON_KIND)
SECOND_PERSON = EventNode(id=SECOND_PERSON_ID, kind=PERSON_KIND)
ANCESTOR_GROUP = EventNode(id=ANCESTOR_GROUP_ID, kind=GROUP_KIND)


@dataclass
class BuildTestCase:
    name: str
    events: list[InfrahubEvent]
    expected: list[AffectedNode]
    known_changelogs: list[NodeChangelog] = field(default_factory=list)


BUILD_TEST_CASES: list[BuildTestCase] = [
    BuildTestCase(
        name="node_created_event_gives_a_created_entry_with_its_labels",
        events=[created(node_id=PERSON_ID, kind=PERSON_KIND, display_label="John", hfid=["John"])],
        expected=[
            AffectedNode(
                id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.CREATED, display_label="John", hfid=("John",)
            )
        ],
    ),
    BuildTestCase(
        name="node_updated_event_gives_an_updated_entry_with_its_labels",
        events=[updated(node_id=PERSON_ID, kind=PERSON_KIND, display_label="John", hfid=["John"])],
        expected=[
            AffectedNode(
                id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.UPDATED, display_label="John", hfid=("John",)
            )
        ],
    ),
    BuildTestCase(
        name="node_deleted_event_gives_a_deleted_entry_with_its_labels",
        events=[deleted(node_id=PERSON_ID, kind=PERSON_KIND, display_label="John", hfid=["John"])],
        expected=[
            AffectedNode(
                id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.DELETED, display_label="John", hfid=("John",)
            )
        ],
    ),
    BuildTestCase(
        name="group_member_added_event_gives_an_updated_entry_for_the_group_and_each_member",
        events=[member_added(group_id=GROUP_ID, members=[PERSON, SECOND_PERSON])],
        expected=[
            AffectedNode(id=GROUP_ID, kind=GROUP_KIND, action=MutationAction.UPDATED, display_label=None, hfid=None),
            AffectedNode(id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.UPDATED, display_label=None, hfid=None),
            AffectedNode(
                id=SECOND_PERSON_ID, kind=PERSON_KIND, action=MutationAction.UPDATED, display_label=None, hfid=None
            ),
        ],
    ),
    BuildTestCase(
        name="group_member_removed_event_gives_an_updated_entry_for_the_group_and_each_member",
        events=[member_removed(group_id=GROUP_ID, members=[PERSON])],
        expected=[
            AffectedNode(id=GROUP_ID, kind=GROUP_KIND, action=MutationAction.UPDATED, display_label=None, hfid=None),
            AffectedNode(id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.UPDATED, display_label=None, hfid=None),
        ],
    ),
    BuildTestCase(
        name="group_ancestors_are_not_listed",
        events=[member_added(group_id=GROUP_ID, members=[PERSON], ancestors=[ANCESTOR_GROUP])],
        expected=[
            AffectedNode(id=GROUP_ID, kind=GROUP_KIND, action=MutationAction.UPDATED, display_label=None, hfid=None),
            AffectedNode(id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.UPDATED, display_label=None, hfid=None),
        ],
    ),
    BuildTestCase(
        name="created_is_kept_over_an_earlier_update_with_the_labels_of_the_created_event",
        events=[
            updated(node_id=PERSON_ID, kind=PERSON_KIND, display_label="Old", hfid=["Old"]),
            created(node_id=PERSON_ID, kind=PERSON_KIND, display_label="New", hfid=["New"]),
        ],
        expected=[
            AffectedNode(
                id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.CREATED, display_label="New", hfid=("New",)
            )
        ],
    ),
    BuildTestCase(
        name="deleted_is_kept_over_a_later_group_member_removal",
        events=[
            deleted(node_id=GROUP_ID, kind=GROUP_KIND, display_label="staff", hfid=["staff"]),
            member_removed(group_id=GROUP_ID, members=[PERSON]),
        ],
        expected=[
            AffectedNode(
                id=GROUP_ID, kind=GROUP_KIND, action=MutationAction.DELETED, display_label="staff", hfid=("staff",)
            ),
            AffectedNode(id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.UPDATED, display_label=None, hfid=None),
        ],
    ),
    BuildTestCase(
        name="node_named_by_a_node_event_and_a_group_event_keeps_one_entry_with_the_node_event_labels",
        events=[
            member_added(group_id=GROUP_ID, members=[PERSON]),
            updated(node_id=GROUP_ID, kind=GROUP_KIND, display_label="staff", hfid=["staff"]),
        ],
        expected=[
            AffectedNode(
                id=GROUP_ID, kind=GROUP_KIND, action=MutationAction.UPDATED, display_label="staff", hfid=("staff",)
            ),
            AffectedNode(id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.UPDATED, display_label=None, hfid=None),
        ],
    ),
    BuildTestCase(
        name="placeholder_display_label_gives_null",
        events=[updated(node_id=PERSON_ID, kind=PERSON_KIND, display_label="n/a", hfid=["John"])],
        expected=[
            AffectedNode(
                id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.UPDATED, display_label=None, hfid=("John",)
            )
        ],
    ),
    BuildTestCase(
        name="changelog_without_hfid_gives_null_hfid",
        events=[updated(node_id=PERSON_ID, kind=PERSON_KIND, display_label="John", hfid=None)],
        expected=[
            AffectedNode(id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.UPDATED, display_label="John", hfid=None)
        ],
    ),
    BuildTestCase(
        name="known_changelog_supplies_labels_for_a_node_named_only_by_a_group_event",
        events=[member_added(group_id=GROUP_ID, members=[PERSON])],
        known_changelogs=[_changelog(node_id=PERSON_ID, kind=PERSON_KIND, display_label="John", hfid=["John"])],
        expected=[
            AffectedNode(id=GROUP_ID, kind=GROUP_KIND, action=MutationAction.UPDATED, display_label=None, hfid=None),
            AffectedNode(
                id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.UPDATED, display_label="John", hfid=("John",)
            ),
        ],
    ),
    BuildTestCase(
        name="node_event_with_an_undefined_action_is_ignored",
        events=[
            NodeUpdatedEvent(
                meta=_meta(),
                kind=PERSON_KIND,
                node_id=PERSON_ID,
                action=MutationAction.UNDEFINED,
                changelog=_changelog(node_id=PERSON_ID, kind=PERSON_KIND, display_label="John", hfid=["John"]),
            ),
            updated(node_id=SECOND_PERSON_ID, kind=PERSON_KIND, display_label="Jane", hfid=["Jane"]),
        ],
        expected=[
            AffectedNode(
                id=SECOND_PERSON_ID,
                kind=PERSON_KIND,
                action=MutationAction.UPDATED,
                display_label="Jane",
                hfid=("Jane",),
            )
        ],
    ),
    BuildTestCase(
        name="proposed_change_thread_event_is_ignored",
        events=[thread_created()],
        expected=[],
    ),
    BuildTestCase(
        name="entries_keep_the_order_of_first_appearance",
        events=[
            updated(node_id=SECOND_PERSON_ID, kind=PERSON_KIND, display_label="Jane", hfid=["Jane"]),
            created(node_id=PERSON_ID, kind=PERSON_KIND, display_label="John", hfid=["John"]),
            updated(node_id=SECOND_PERSON_ID, kind=PERSON_KIND, display_label="Jane", hfid=["Jane"]),
        ],
        expected=[
            AffectedNode(
                id=SECOND_PERSON_ID,
                kind=PERSON_KIND,
                action=MutationAction.UPDATED,
                display_label="Jane",
                hfid=("Jane",),
            ),
            AffectedNode(
                id=PERSON_ID, kind=PERSON_KIND, action=MutationAction.CREATED, display_label="John", hfid=("John",)
            ),
        ],
    ),
    BuildTestCase(
        name="no_events_gives_an_empty_list",
        events=[],
        expected=[],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in BUILD_TEST_CASES])
def test_build(test_case: BuildTestCase) -> None:
    builder = AffectedNodesBuilder()

    affected_nodes = builder.build(events=test_case.events, known_changelogs=test_case.known_changelogs)

    assert affected_nodes == test_case.expected
