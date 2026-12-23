from __future__ import annotations

from dataclasses import dataclass, field
from uuid import NAMESPACE_OID, UUID, uuid5

import pytest

from infrahub.core.changelog.models import (
    AttributeChangelog,
    NodeChangelog,
    RelationshipCardinalityManyChangelog,
    RelationshipCardinalityOneChangelog,
    RelationshipPeerChangelog,
)
from infrahub.core.constants import (
    PROFILE_NODE_RELATIONSHIP_IDENTIFIER,
    DiffAction,
    PermissionAction,
    RelationshipCardinality,
    RelationshipKind,
)
from infrahub.core.ownership.models import (
    NODE_HOLDER,
    NODE_SOURCES_HOLDER,
    NODE_TARGET_HOLDER,
    NODE_TARGET_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
    OwnerOrigin,
    OwnerState,
    ResolvedOwnership,
)
from infrahub.core.query.relationship import RelationshipPeersData
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.permissions.change_check.collector import ChangeSetCollector, sent_owner_holders
from infrahub.permissions.change_check.models import ChangeSet, ItemChange, LinkChange, LinkEnd, MoveChange, OwnerChange
from tests.helpers.ownership import live_owners

SITE, DEVICE, TAG = "TestSite", "TestDevice", "TestTag"
DEVICE_PROFILE = "ProfileTestDevice"
NAME_ATTRIBUTE = AttributeSchema(name="name", kind="Text", unique=True)
DESCRIPTION_ATTRIBUTE = AttributeSchema(name="description", kind="Text", optional=True)

# A device has a Parent relationship to its site, a relationship that a tag also declares, and one that a tag does not.
SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(
            name="Site",
            namespace="Test",
            attributes=[NAME_ATTRIBUTE],
            relationships=[
                RelationshipSchema(
                    name="devices",
                    peer=DEVICE,
                    kind=RelationshipKind.COMPONENT,
                    cardinality=RelationshipCardinality.MANY,
                    identifier="site__devices",
                )
            ],
        ),
        NodeSchema(
            name="Device",
            namespace="Test",
            attributes=[NAME_ATTRIBUTE, DESCRIPTION_ATTRIBUTE],
            relationships=[
                RelationshipSchema(
                    name="site",
                    peer=SITE,
                    kind=RelationshipKind.PARENT,
                    optional=False,
                    cardinality=RelationshipCardinality.ONE,
                    identifier="site__devices",
                ),
                RelationshipSchema(
                    name="tags", peer=TAG, cardinality=RelationshipCardinality.MANY, identifier="device__tags"
                ),
                RelationshipSchema(
                    name="primary_tag",
                    peer=TAG,
                    cardinality=RelationshipCardinality.ONE,
                    identifier="device__primary_tag",
                ),
            ],
        ),
        NodeSchema(
            name="Tag",
            namespace="Test",
            attributes=[NAME_ATTRIBUTE],
            relationships=[
                RelationshipSchema(
                    name="devices", peer=DEVICE, cardinality=RelationshipCardinality.MANY, identifier="device__tags"
                )
            ],
        ),
    ]
)


@pytest.fixture(scope="module")
def collector() -> ChangeSetCollector:
    schema_branch = SchemaBranch(cache={}, name="main")
    schema_branch.load_schema(schema=SCHEMA)
    schema_branch.process()
    return ChangeSetCollector(schema_branch=schema_branch)


def _text(name: str, value: str | None, value_previous: str | None) -> AttributeChangelog:
    return AttributeChangelog(name=name, kind="Text", value=value, value_previous=value_previous)


def _device_changelog(
    attributes: list[AttributeChangelog] | None = None,
    relationships: list[RelationshipCardinalityOneChangelog | RelationshipCardinalityManyChangelog] | None = None,
) -> NodeChangelog:
    return NodeChangelog(
        node_id="device-1",
        node_kind=DEVICE,
        display_label="device-1",
        attributes={attribute.name: attribute for attribute in attributes or []},
        relationships={relationship.name: relationship for relationship in relationships or []},
    )


def _peer(peer_id: str, kind: str, status: DiffAction) -> RelationshipPeerChangelog:
    return RelationshipPeerChangelog(peer_id=peer_id, peer_kind=kind, peer_status=status)


def test_update_holds_only_the_fields_that_the_user_sent_and_that_changed(collector: ChangeSetCollector) -> None:
    """A field that the write derives is in the changelog only, and a field sent with the same value is in the input only."""
    changelog = _device_changelog(
        attributes=[_text("name", "device-b", "device-a"), _text("description", "derived", None)]
    )

    change_set = collector.node_change(changelog=changelog, fields={"name", "tags"}, action=PermissionAction.UPDATE)

    assert change_set == ChangeSet(
        items=(ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.UPDATE, field="name"),)
    )


def test_update_without_a_change_gives_an_empty_set(collector: ChangeSetCollector) -> None:
    change_set = collector.node_change(changelog=_device_changelog(), fields={"name"}, action=PermissionAction.UPDATE)

    assert change_set == ChangeSet()
    assert change_set.is_empty


def test_relationship_change_gives_both_ends_of_each_link(collector: ChangeSetCollector) -> None:
    changelog = _device_changelog(
        relationships=[
            RelationshipCardinalityManyChangelog(
                name="tags",
                peers=[_peer("tag-new", TAG, DiffAction.ADDED), _peer("tag-old", TAG, DiffAction.REMOVED)],
            )
        ]
    )

    change_set = collector.node_change(changelog=changelog, fields={"tags"}, action=PermissionAction.UPDATE)

    source = LinkEnd(node_id="device-1", kind=DEVICE, field="tags")
    assert change_set == ChangeSet(
        items=(ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.UPDATE, field="tags"),),
        links=(
            LinkChange(
                identifier="device__tags", source=source, peer=LinkEnd(node_id="tag-new", kind=TAG, field="devices")
            ),
            LinkChange(
                identifier="device__tags", source=source, peer=LinkEnd(node_id="tag-old", kind=TAG, field="devices")
            ),
        ),
    )


def test_link_end_has_no_field_when_the_peer_kind_declares_no_relationship(collector: ChangeSetCollector) -> None:
    changelog = _device_changelog(
        relationships=[RelationshipCardinalityOneChangelog(name="primary_tag", peer_id="tag-1", peer_kind=TAG)]
    )

    change_set = collector.node_change(changelog=changelog, fields={"primary_tag"}, action=PermissionAction.UPDATE)

    assert change_set.links == (
        LinkChange(
            identifier="device__primary_tag",
            source=LinkEnd(node_id="device-1", kind=DEVICE, field="primary_tag"),
            peer=LinkEnd(node_id="tag-1", kind=TAG, field=None),
        ),
    )


def test_link_end_has_the_kind_that_the_caller_read_for_the_peer(collector: ChangeSetCollector) -> None:
    """The changelog names a peer that the write did not read by the peer kind of the relationship."""
    changelog = _device_changelog(
        relationships=[RelationshipCardinalityOneChangelog(name="primary_tag", peer_id="tag-1", peer_kind="CoreNode")]
    )

    change_set = collector.node_change(
        changelog=changelog, fields={"primary_tag"}, action=PermissionAction.UPDATE, peer_kinds={"tag-1": TAG}
    )

    assert [link.peer for link in change_set.links] == [LinkEnd(node_id="tag-1", kind=TAG, field=None)]


def test_change_of_parent_gives_the_old_and_the_new_parent(collector: ChangeSetCollector) -> None:
    changelog = _device_changelog(
        relationships=[
            RelationshipCardinalityOneChangelog(
                name="site", peer_id="site-new", peer_kind=SITE, peer_id_previous="site-old", peer_kind_previous=SITE
            )
        ]
    )

    change_set = collector.node_change(changelog=changelog, fields={"site"}, action=PermissionAction.UPDATE)

    source = LinkEnd(node_id="device-1", kind=DEVICE, field="site")
    assert change_set == ChangeSet(
        items=(ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.UPDATE, field="site"),),
        links=(
            LinkChange(
                identifier="site__devices", source=source, peer=LinkEnd(node_id="site-old", kind=SITE, field="devices")
            ),
            LinkChange(
                identifier="site__devices", source=source, peer=LinkEnd(node_id="site-new", kind=SITE, field="devices")
            ),
        ),
        moves=(MoveChange(node_id="device-1", kind=DEVICE, old_parent_id="site-old", new_parent_id="site-new"),),
    )


def test_change_from_the_parent_side_gives_the_move_of_each_child(collector: ChangeSetCollector) -> None:
    changelog = NodeChangelog(
        node_id="site-1",
        node_kind=SITE,
        display_label="site-1",
        relationships={
            "devices": RelationshipCardinalityManyChangelog(
                name="devices",
                peers=[_peer("device-in", DEVICE, DiffAction.ADDED), _peer("device-out", DEVICE, DiffAction.REMOVED)],
            )
        },
    )

    change_set = collector.node_change(changelog=changelog, fields={"devices"}, action=PermissionAction.UPDATE)

    assert change_set.moves == (
        MoveChange(node_id="device-in", kind=DEVICE, old_parent_id=None, new_parent_id="site-1"),
        MoveChange(node_id="device-out", kind=DEVICE, old_parent_id="site-1", new_parent_id=None),
    )
    assert [(link.source.field, link.peer.node_id, link.peer.field) for link in change_set.links] == [
        ("devices", "device-in", "site"),
        ("devices", "device-out", "site"),
    ]


def test_relationship_with_changed_properties_only_gives_no_link(collector: ChangeSetCollector) -> None:
    relationship = RelationshipCardinalityOneChangelog(
        name="site", peer_id="site-1", peer_kind=SITE, peer_id_previous="site-1", peer_kind_previous=SITE
    )
    relationship.add_property(name="is_protected", value_current=True, value_previous=False)

    change_set = collector.node_change(
        changelog=_device_changelog(relationships=[relationship]), fields={"site"}, action=PermissionAction.UPDATE
    )

    assert change_set == ChangeSet(
        items=(ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.UPDATE, field="site"),)
    )


def test_create_gives_the_new_node_and_the_fields_that_the_user_sent(collector: ChangeSetCollector) -> None:
    """The changelog of a create holds every attribute of the node, and the new node has no old parent to move from."""
    changelog = _device_changelog(
        attributes=[_text("name", "device-1", None), _text("description", "default", None)],
        relationships=[RelationshipCardinalityOneChangelog(name="site", peer_id="site-1", peer_kind=SITE)],
    )

    change_set = collector.node_change(changelog=changelog, fields={"name", "site"}, action=PermissionAction.CREATE)

    assert change_set == ChangeSet(
        items=(
            ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.CREATE),
            ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.CREATE, field="name"),
            ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.CREATE, field="site"),
        ),
        links=(
            LinkChange(
                identifier="site__devices",
                source=LinkEnd(node_id="device-1", kind=DEVICE, field="site"),
                peer=LinkEnd(node_id="site-1", kind=SITE, field="devices"),
            ),
        ),
        created_node_ids=("device-1",),
    )


def test_owner_change_is_in_the_set_only_when_the_user_sent_owners(collector: ChangeSetCollector) -> None:
    """A node also gets an owner list in its changelog when it copies the owners of its object template."""
    changelog = _device_changelog(
        attributes=[
            AttributeChangelog(name="node_metadata__owners", kind="List", value='["group-1"]', value_previous=None),
            AttributeChangelog(
                name="node_metadata__target_owners", kind="List", value='["group-2"]', value_previous=None
            ),
        ]
    )

    sent = collector.node_change(
        changelog=changelog,
        fields={"node_metadata"},
        action=PermissionAction.UPDATE,
        owner_holders=[NODE_HOLDER, NODE_TARGET_HOLDER],
    )
    not_sent = collector.node_change(changelog=changelog, fields={"name"}, action=PermissionAction.UPDATE)

    assert sent == ChangeSet(
        owner_changes=(
            OwnerChange(node_id="device-1", kind=DEVICE),
            OwnerChange(node_id="device-1", kind=DEVICE, field="node_metadata__target_owners"),
        )
    )
    assert not_sent == ChangeSet()


def test_source_change_is_an_update_of_the_node_and_not_an_owner_change(collector: ChangeSetCollector) -> None:
    changelog = _device_changelog(
        attributes=[
            AttributeChangelog(name="node_metadata__sources", kind="List", value='["sync-1"]', value_previous=None)
        ]
    )
    node_item = ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.UPDATE)

    updated = collector.node_change(
        changelog=changelog,
        fields={"node_metadata"},
        action=PermissionAction.UPDATE,
        owner_holders=[NODE_SOURCES_HOLDER],
    )
    same_sources = collector.node_change(
        changelog=_device_changelog(),
        fields={"node_metadata"},
        action=PermissionAction.UPDATE,
        owner_holders=[NODE_SOURCES_HOLDER],
    )
    created = collector.node_change(
        changelog=changelog,
        fields={"node_metadata"},
        action=PermissionAction.CREATE,
        owner_holders=[NODE_SOURCES_HOLDER],
    )

    assert updated == ChangeSet(items=(node_item,))
    assert same_sources == ChangeSet()
    assert created == ChangeSet(
        items=(ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.CREATE),),
        created_node_ids=("device-1",),
    )


@pytest.mark.parametrize(
    ("holder", "name"),
    [
        pytest.param(NODE_TARGET_SOURCES_HOLDER, "node_metadata__target_sources", id="node"),
        pytest.param(
            HolderKey(vertex=HolderVertex.TARGET_SET, holds=HolderList.SOURCES, attribute="description"),
            "description__target_sources",
            id="attribute",
        ),
    ],
)
def test_change_of_given_sources_is_an_update_of_the_profile(
    collector: ChangeSetCollector, holder: HolderKey, name: str
) -> None:
    changelog = NodeChangelog(
        node_id="profile-1",
        node_kind=f"Profile{DEVICE}",
        display_label="profile-1",
        attributes={name: AttributeChangelog(name=name, kind="List", value='["sync-1"]', value_previous=None)},
    )

    updated = collector.node_change(
        changelog=changelog, fields={"node_metadata"}, action=PermissionAction.UPDATE, owner_holders=[holder]
    )
    not_sent = collector.node_change(changelog=changelog, fields={"node_metadata"}, action=PermissionAction.UPDATE)

    assert updated == ChangeSet(
        items=(ItemChange(node_id="profile-1", kind=f"Profile{DEVICE}", action=PermissionAction.UPDATE),)
    )
    assert not_sent == ChangeSet()


def test_owner_change_of_a_field_names_the_field(collector: ChangeSetCollector) -> None:
    """The owners of `primary_tag` are in the changelog, and not in the input, when an object template gives them."""
    description = _text("description", "same", "same")
    description.add_property(name="owners", value_current='["group-1","group-4"]', value_previous=None)
    name = _text("name", "device-b", "device-a")
    name.add_property(name="owner", value_current="group-2", value_previous=None)
    changelog = _device_changelog(
        attributes=[
            description,
            name,
            AttributeChangelog(name="tags__owners", kind="List", value="[]", value_previous=None),
            AttributeChangelog(name="primary_tag__owners", kind="List", value='["group-3"]', value_previous=None),
        ]
    )

    change_set = collector.node_change(
        changelog=changelog,
        fields={"node_metadata", "name", "description"},
        action=PermissionAction.UPDATE,
        owner_holders=[
            HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="description"),
            HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name"),
            HolderKey(vertex=HolderVertex.FIELD_SET, identifier="device__tags", direction="bidirectional"),
            HolderKey(vertex=HolderVertex.FIELD_SET, identifier="unknown", direction="bidirectional"),
        ],
    )

    assert change_set == ChangeSet(
        items=(ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.UPDATE, field="name"),),
        owner_changes=(
            OwnerChange(node_id="device-1", kind=DEVICE, field="description"),
            OwnerChange(node_id="device-1", kind=DEVICE, field="name"),
            OwnerChange(node_id="device-1", kind=DEVICE, field="tags"),
        ),
    )


def test_owner_change_that_a_profile_gives_names_the_field_of_its_nodes(collector: ChangeSetCollector) -> None:
    """A profile gives owners to its nodes, to an attribute and to a relationship of its nodes."""
    name_holder = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name")
    tags_holder = HolderKey(vertex=HolderVertex.FIELD_SET, identifier="device__tags", direction="bidirectional")
    changelog = NodeChangelog(
        node_id="profile-1",
        node_kind=DEVICE_PROFILE,
        display_label="profile-1",
        attributes={
            name: AttributeChangelog(name=name, kind="List", value='["group-1"]', value_previous=None)
            for name in ("node_metadata__target_owners", "name__target_owners", "tags__target_owners")
        },
    )

    change_set = collector.node_change(
        changelog=changelog,
        fields={"node_metadata"},
        action=PermissionAction.UPDATE,
        owner_holders=[NODE_TARGET_HOLDER, name_holder.given(), tags_holder.given()],
    )

    assert change_set == ChangeSet(
        owner_changes=(
            OwnerChange(node_id="profile-1", kind=DEVICE_PROFILE, field="node_metadata__target_owners"),
            OwnerChange(node_id="profile-1", kind=DEVICE_PROFILE, field="name__target_owners"),
            OwnerChange(node_id="profile-1", kind=DEVICE_PROFILE, field="tags__target_owners"),
        )
    )


def test_owner_change_of_an_attribute_alone_is_no_update_of_the_attribute(collector: ChangeSetCollector) -> None:
    """The changelog records a change between one owner and none under `owner`, and other changes under `owners`."""
    name = _text("name", "device-a", "device-a")
    name.add_property(name="owner", value_current="group-1", value_previous=None)
    description = _text("description", "same", "same")
    description.add_property(name="owners", value_current='["group-1","group-2"]', value_previous='["group-1"]')

    change_set = collector.node_change(
        changelog=_device_changelog(attributes=[name, description]),
        fields={"name", "description"},
        action=PermissionAction.UPDATE,
        owner_holders=[
            HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name"),
            HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="description"),
        ],
    )

    assert change_set == ChangeSet(
        owner_changes=(
            OwnerChange(node_id="device-1", kind=DEVICE, field="name"),
            OwnerChange(node_id="device-1", kind=DEVICE, field="description"),
        )
    )


def test_owner_change_gives_the_owners_that_applied_before_the_write(collector: ChangeSetCollector) -> None:
    """The node took its owners from a profile, and its tags took the owners of the node."""
    tags_holder = HolderKey(vertex=HolderVertex.FIELD_SET, identifier="device__tags", direction="bidirectional")
    from_profile = ResolvedOwnership(
        state=OwnerState.INHERIT,
        owners=live_owners("group-2"),
        origin=OwnerOrigin.PROFILE,
        origin_node_id="profile-1",
    )
    from_node = ResolvedOwnership(
        state=OwnerState.INHERIT,
        owners=live_owners("group-2"),
        origin=OwnerOrigin.OBJECT,
        origin_node_id="device-1",
    )
    changelog = _device_changelog(
        attributes=[
            AttributeChangelog(name="node_metadata__owners", kind="List", value='["group-1"]', value_previous=None),
            AttributeChangelog(name="tags__owners", kind="List", value='["group-1"]', value_previous=None),
        ]
    )

    change_set = collector.node_change(
        changelog=changelog,
        fields={"node_metadata"},
        action=PermissionAction.UPDATE,
        owner_holders=[NODE_HOLDER, tags_holder],
        previous_ownership={NODE_HOLDER: from_profile, tags_holder: from_node},
    )

    assert change_set.owner_changes == (
        OwnerChange(node_id="device-1", kind=DEVICE, previous_ownership=from_profile),
        OwnerChange(node_id="device-1", kind=DEVICE, field="tags", previous_ownership=from_node),
    )


def test_template_copy_of_the_owners_of_an_attribute_is_no_owner_change(collector: ChangeSetCollector) -> None:
    """The create records the owner that the object template gives to `name`, and the user sent `name` without owners."""
    name = _text("name", "device-1", None)
    name.add_property(name="owner", value_current="group-1", value_previous=None)

    change_set = collector.node_change(
        changelog=_device_changelog(attributes=[name]), fields={"name"}, action=PermissionAction.CREATE
    )

    assert change_set == ChangeSet(
        items=(
            ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.CREATE),
            ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.CREATE, field="name"),
        ),
        created_node_ids=("device-1",),
    )


def test_sent_owner_holders_adds_each_attribute_with_the_deprecated_owner() -> None:
    data = {
        "id": "device-1",
        "name": {"value": "device-b", "owner": "group-1"},
        "description": {"value": "same", "owners": [{"id": "group-2"}]},
        "site": {"id": "site-1"},
        "node_metadata": {"owners": [{"id": "group-3"}]},
    }
    description_holder = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="description")

    holders = sent_owner_holders(data=data, owner_holders=[NODE_HOLDER, description_holder])

    assert holders == [NODE_HOLDER, description_holder, HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name")]


def test_owner_input_with_the_stored_owners_gives_no_owner_change(collector: ChangeSetCollector) -> None:
    change_set = collector.node_change(
        changelog=_device_changelog(),
        fields={"node_metadata"},
        action=PermissionAction.UPDATE,
        owner_holders=[NODE_HOLDER],
    )

    assert change_set == ChangeSet()


def test_delete_gives_every_node_and_names_the_nodes_of_the_cascade(collector: ChangeSetCollector) -> None:
    change_set = collector.delete(
        kinds_by_id={"site-1": SITE, "device-1": DEVICE, "device-2": DEVICE}, requested_ids={"site-1"}
    )

    assert change_set == ChangeSet(
        items=(
            ItemChange(node_id="site-1", kind=SITE, action=PermissionAction.DELETE),
            ItemChange(node_id="device-1", kind=DEVICE, action=PermissionAction.DELETE),
            ItemChange(node_id="device-2", kind=DEVICE, action=PermissionAction.DELETE),
        ),
        cascade_node_ids=("device-1", "device-2"),
    )


def _uuid(name: str) -> UUID:
    return uuid5(NAMESPACE_OID, name)


def _profile_relationship(profile: str, node: str, profile_first: bool = True) -> RelationshipPeersData:
    """Return the relationship of a device profile to a device, as the read before a delete gives it."""
    ends = [(_uuid(profile), DEVICE_PROFILE), (_uuid(node), DEVICE)]
    (source_id, source_kind), (destination_id, destination_kind) = ends if profile_first else reversed(ends)
    return RelationshipPeersData(
        id=_uuid(f"{profile}--{node}"),
        identifier=PROFILE_NODE_RELATIONSHIP_IDENTIFIER,
        source_id=source_id,
        source_kind=source_kind,
        destination_id=destination_id,
        destination_kind=destination_kind,
    )


def _lost_profile(profile: str, node: str) -> LinkChange:
    return LinkChange(
        identifier=PROFILE_NODE_RELATIONSHIP_IDENTIFIER,
        source=LinkEnd(node_id=str(_uuid(profile)), kind=DEVICE_PROFILE, field="related_nodes"),
        peer=LinkEnd(node_id=str(_uuid(node)), kind=DEVICE, field="profiles"),
    )


@dataclass
class DeletedProfileCase:
    name: str
    deleted_kinds: dict[str, str]
    """The kind of each node that the delete removes, by the name that gives its ID."""

    profile_relationships: list[RelationshipPeersData]
    links: tuple[LinkChange, ...] = field(default=())
    """The links that the change set of the delete must hold."""


DELETED_PROFILE_CASES = [
    DeletedProfileCase(
        name="each_node_that_uses_the_profile_loses_it",
        deleted_kinds={"profile-1": DEVICE_PROFILE},
        profile_relationships=[
            _profile_relationship("profile-1", "device-1"),
            _profile_relationship("profile-1", "device-2", profile_first=False),
        ],
        links=(_lost_profile("profile-1", "device-1"), _lost_profile("profile-1", "device-2")),
    ),
    DeletedProfileCase(
        name="node_of_the_same_delete_is_not_named",
        deleted_kinds={"profile-1": DEVICE_PROFILE, "device-1": DEVICE},
        profile_relationships=[
            _profile_relationship("profile-1", "device-1"),
            _profile_relationship("profile-1", "device-2"),
        ],
        links=(_lost_profile("profile-1", "device-2"),),
    ),
    DeletedProfileCase(
        name="several_profiles_each_name_their_nodes",
        deleted_kinds={"profile-1": DEVICE_PROFILE, "profile-2": DEVICE_PROFILE},
        profile_relationships=[
            _profile_relationship("profile-1", "device-1"),
            _profile_relationship("profile-2", "device-1"),
            _profile_relationship("profile-2", "device-2"),
        ],
        links=(
            _lost_profile("profile-1", "device-1"),
            _lost_profile("profile-2", "device-1"),
            _lost_profile("profile-2", "device-2"),
        ),
    ),
    DeletedProfileCase(
        name="profile_without_a_node_gives_no_link",
        deleted_kinds={"profile-1": DEVICE_PROFILE},
        profile_relationships=[],
    ),
    DeletedProfileCase(
        name="deleted_node_that_uses_a_kept_profile_gives_no_link",
        deleted_kinds={"device-1": DEVICE},
        profile_relationships=[_profile_relationship("profile-1", "device-1")],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in DELETED_PROFILE_CASES])
def test_delete_of_a_profile_gives_a_link_for_each_node_that_loses_it(
    collector: ChangeSetCollector, case: DeletedProfileCase
) -> None:
    kinds_by_id = {str(_uuid(name)): kind for name, kind in case.deleted_kinds.items()}

    change_set = collector.delete(
        kinds_by_id=kinds_by_id, requested_ids=set(kinds_by_id), profile_relationships=case.profile_relationships
    )

    assert change_set == ChangeSet(
        items=tuple(
            ItemChange(node_id=node_id, kind=kind, action=PermissionAction.DELETE)
            for node_id, kind in kinds_by_id.items()
        ),
        links=case.links,
    )
