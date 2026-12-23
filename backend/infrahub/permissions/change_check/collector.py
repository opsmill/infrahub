from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from infrahub.core.changelog.models import RelationshipCardinalityManyChangelog
from infrahub.core.constants import DiffAction, PermissionAction
from infrahub.core.constants.schema import NodeProperty
from infrahub.core.ownership.fields import (
    ATTRIBUTE_OWNERS_PROPERTY,
    FIELD_OWNERS_SUFFIX,
    FIELD_SOURCES_SUFFIX,
    stored_holder_field_name,
)
from infrahub.core.ownership.models import (
    NODE_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
)
from infrahub.core.ownership.queries import parent_relationship

from .models import ChangeSet, ItemChange, LinkChange, LinkEnd, MoveChange, OwnerChange

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator

    from infrahub.core.changelog.models import AttributeChangelog, NodeChangelog, RelationshipCardinalityOneChangelog
    from infrahub.core.ownership.models import ResolvedOwnership
    from infrahub.core.query.relationship import RelationshipPeersData
    from infrahub.core.schema import MainSchemaTypes, RelationshipSchema
    from infrahub.core.schema.schema_branch import SchemaBranch

OWNER_PROPERTIES = frozenset({NodeProperty.OWNER.value, ATTRIBUTE_OWNERS_PROPERTY})
"""The properties that the changelog of an attribute records a change of its owners under."""


class ChangeSetCollector:
    """Build the change set of a mutation from what the user sent and from what the write changed."""

    def __init__(self, schema_branch: SchemaBranch) -> None:
        self.schema_branch = schema_branch

    def node_change(
        self,
        changelog: NodeChangelog,
        fields: Collection[str],
        action: PermissionAction,
        owner_holders: Iterable[HolderKey] = (),
        peer_kinds: Mapping[str, str] | None = None,
        previous_ownership: Mapping[HolderKey, ResolvedOwnership] | None = None,
    ) -> ChangeSet:
        """Return the change of a create or an update of one node.

        An attribute or a relationship is in the set only when the user sent it and the write changed it. So the set
        leaves out the values that the write derives, and the other nodes that the write creates.

        Args:
            changelog: What the write changed on the node.
            fields: The names of the input of the node that the user sent.
            action: The create action or the update action.
            owner_holders: The holders that the user sent owners or sources for. A change of the sources of a node,
                or of the sources that a profile or an object template gives, is an update of the node. A change of
                the sources of a relationship is an update of the relationship.
            peer_kinds: The kind of each peer that the caller read, by node ID. The changelog gives the peer kind of
                the relationship, which can be a generic, for a peer that the write did not read.
            previous_ownership: The owners that applied to each holder in `owner_holders` before the write.

        """
        node_id, kind = changelog.node_id, changelog.node_kind
        created = action == PermissionAction.CREATE
        owner_holders = list(owner_holders)
        schema = self.schema_branch.get(name=kind, duplicate=False)
        changes_sources = any(
            holder.holds == HolderList.SOURCES
            and holder.vertex in {HolderVertex.NODE, HolderVertex.TARGET_SET}
            and stored_holder_field_name(holder=holder, schema=schema, schema_branch=self.schema_branch)
            in changelog.attributes
            for holder in owner_holders
        )
        items = [ItemChange(node_id=node_id, kind=kind, action=action)] if created or changes_sources else []
        changed_fields = [
            name
            for name in (*changelog.attributes, *changelog.relationships)
            if name in fields and not _changes_owners_only(attribute=changelog.attributes.get(name))
        ]
        changed_fields += self._relationship_source_fields(
            changelog=changelog, schema=schema, owner_holders=owner_holders
        )
        items += [
            ItemChange(node_id=node_id, kind=kind, action=action, field=name) for name in dict.fromkeys(changed_fields)
        ]
        links, moves = self._links_and_moves(
            changelog=changelog, fields=fields, created=created, peer_kinds=peer_kinds or {}
        )
        return ChangeSet(
            items=tuple(items),
            links=tuple(links),
            owner_changes=tuple(
                OwnerChange(
                    node_id=node_id, kind=kind, field=field, previous_ownership=(previous_ownership or {}).get(holder)
                )
                for field, holder in self._owner_change_fields(changelog=changelog, owner_holders=owner_holders).items()
            ),
            moves=tuple(moves),
            created_node_ids=(node_id,) if created else (),
        )

    def nodes_change(
        self, changes: Iterable[tuple[NodeChangelog, PermissionAction]], fields: Collection[str]
    ) -> ChangeSet:
        """Return the change of several nodes that one mutation creates or updates from the same input fields.

        Args:
            changes: What the write changed on each node, with the create action or the update action.
            fields: The names of the input of each node that the user sent.

        """
        change_sets = [
            self.node_change(changelog=changelog, fields=fields, action=action) for changelog, action in changes
        ]
        return ChangeSet(
            items=tuple(item for change_set in change_sets for item in change_set.items),
            links=tuple(link for change_set in change_sets for link in change_set.links),
            moves=tuple(move for change_set in change_sets for move in change_set.moves),
            created_node_ids=tuple(node_id for change_set in change_sets for node_id in change_set.created_node_ids),
        )

    def delete(
        self,
        kinds_by_id: Mapping[str, str],
        requested_ids: Collection[str],
        profile_relationships: Iterable[RelationshipPeersData] = (),
    ) -> ChangeSet:
        """Return the change of a delete.

        A node that loses a deleted profile gives the same link as an update that removes the node from the profile:
        the profile is the source, and the node is the peer.

        Args:
            kinds_by_id: The kind of every node that the delete removes, by node ID.
            requested_ids: The nodes that the user named. The other nodes are the cascade of the delete.
            profile_relationships: The relationships between the deleted profiles and the nodes that use them, read
                before the delete, with the two ends in any order. A node that the delete also removes gives no link.

        """
        return ChangeSet(
            items=tuple(
                ItemChange(node_id=node_id, kind=kind, action=PermissionAction.DELETE)
                for node_id, kind in kinds_by_id.items()
            ),
            links=tuple(self._deleted_profile_links(kinds_by_id=kinds_by_id, relationships=profile_relationships)),
            cascade_node_ids=tuple(node_id for node_id in kinds_by_id if node_id not in requested_ids),
        )

    def _deleted_profile_links(
        self, kinds_by_id: Mapping[str, str], relationships: Iterable[RelationshipPeersData]
    ) -> list[LinkChange]:
        links: list[LinkChange] = []
        for relationship in relationships:
            for ends in (relationship, relationship.reversed()):
                profile_id, node_id = str(ends.source_id), str(ends.destination_id)
                if profile_id not in kinds_by_id or node_id in kinds_by_id:
                    continue
                profile_schema = self.schema_branch.get(name=ends.source_kind, duplicate=False)
                if not profile_schema.is_profile_schema:
                    continue
                profile_rel = next(iter(profile_schema.get_relationships_by_identifier(id=ends.identifier)), None)
                node_schema = self.schema_branch.get(name=ends.destination_kind, duplicate=False)
                node_rel = _mirror_relationship(schema=node_schema, relationship=profile_rel) if profile_rel else None
                links.append(
                    LinkChange(
                        identifier=ends.identifier,
                        source=LinkEnd(
                            node_id=profile_id, kind=ends.source_kind, field=profile_rel.name if profile_rel else None
                        ),
                        peer=LinkEnd(
                            node_id=node_id, kind=ends.destination_kind, field=node_rel.name if node_rel else None
                        ),
                    )
                )
        return links

    def _relationship_source_fields(
        self, changelog: NodeChangelog, schema: MainSchemaTypes, owner_holders: Iterable[HolderKey]
    ) -> list[str]:
        """Return each relationship whose sources the user sent and the write stored."""
        fields: list[str] = []
        for holder in owner_holders:
            if holder.holds != HolderList.SOURCES or holder.vertex != HolderVertex.FIELD_SET:
                continue
            name = stored_holder_field_name(holder=holder, schema=schema, schema_branch=self.schema_branch)
            if name is not None and name in changelog.attributes:
                fields.append(name.removesuffix(FIELD_SOURCES_SUFFIX))
        return fields

    def _owner_change_fields(
        self, changelog: NodeChangelog, owner_holders: Iterable[HolderKey]
    ) -> dict[str | None, HolderKey]:
        """Return the holder of each item whose owners the user sent and the write stored. None is the node."""
        schema = self.schema_branch.get(name=changelog.node_kind, duplicate=False)
        changed: dict[str | None, HolderKey] = {}
        for holder in owner_holders:
            if holder.holds == HolderList.SOURCES:
                continue
            if holder.vertex == HolderVertex.ATTRIBUTE:
                attribute = changelog.attributes.get(str(holder.attribute))
                if attribute and OWNER_PROPERTIES & attribute.properties.keys():
                    changed[holder.attribute] = holder
                continue
            name = stored_holder_field_name(holder=holder, schema=schema, schema_branch=self.schema_branch)
            if name is None or name not in changelog.attributes:
                continue
            item = name.removesuffix(FIELD_OWNERS_SUFFIX) if holder.vertex == HolderVertex.FIELD_SET else name
            changed[None if holder == NODE_HOLDER else item] = holder
        return changed

    def _links_and_moves(
        self, changelog: NodeChangelog, fields: Collection[str], created: bool, peer_kinds: Mapping[str, str]
    ) -> tuple[list[LinkChange], list[MoveChange]]:
        node_id, kind = changelog.node_id, changelog.node_kind
        schema = self.schema_branch.get(name=kind, duplicate=False)
        node_parent = parent_relationship(schema=schema)
        links: list[LinkChange] = []
        # The parent that each moved node gets is under True, and the parent that it leaves is under False.
        parents: dict[tuple[str, str], dict[bool, str]] = {}
        for name, relationship in changelog.relationships.items():
            if name not in fields:
                continue
            rel_schema = schema.get_relationship(name=name)
            identifier = rel_schema.get_identifier()
            for peer_id, changelog_kind, added in _changed_peers(relationship=relationship):
                peer_kind = peer_kinds.get(peer_id, changelog_kind)
                peer_schema = self.schema_branch.get(name=peer_kind, duplicate=False)
                peer_rel = _mirror_relationship(schema=peer_schema, relationship=rel_schema)
                links.append(
                    LinkChange(
                        identifier=identifier,
                        source=LinkEnd(node_id=node_id, kind=kind, field=name),
                        peer=LinkEnd(node_id=peer_id, kind=peer_kind, field=peer_rel.name if peer_rel else None),
                    )
                )
                # A new node has no old parent, so its parent is not a move.
                if node_parent is rel_schema and not created:
                    parents.setdefault((node_id, kind), {})[added] = peer_id
                if peer_rel is not None and parent_relationship(schema=peer_schema) is peer_rel:
                    parents.setdefault((peer_id, peer_kind), {})[added] = node_id
        moves = [
            MoveChange(
                node_id=moved_id, kind=moved_kind, old_parent_id=change.get(False), new_parent_id=change.get(True)
            )
            for (moved_id, moved_kind), change in parents.items()
        ]
        return links, moves


def sent_owner_holders(data: Mapping[str, Any], owner_holders: Iterable[HolderKey]) -> list[HolderKey]:
    """Return the holders that the input of a mutation gives owners or sources to.

    The deprecated `owner` of an attribute replaces the owners of the attribute, so it counts as an owner input.

    Args:
        data: The input of the mutation.
        owner_holders: The holders that the parse of the owners and the sources of the input gave.

    """
    deprecated = (
        HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute=name)
        for name, value in data.items()
        if isinstance(value, Mapping) and NodeProperty.OWNER.value in value
    )
    return list(dict.fromkeys([*owner_holders, *deprecated]))


def _mirror_relationship(schema: MainSchemaTypes, relationship: RelationshipSchema) -> RelationshipSchema | None:
    """Return the relationship that a kind declares for the other end of a relationship. None when it declares none."""
    return next(
        (
            rel
            for rel in schema.get_relationships_by_identifier(id=relationship.get_identifier())
            if rel.mirrors(relationship)
        ),
        None,
    )


def _changes_owners_only(attribute: AttributeChangelog | None) -> bool:
    """Tell if the changelog of an attribute holds a change of its owners and no other change."""
    return (
        attribute is not None
        and attribute.value_update_status == DiffAction.UNCHANGED
        and bool(attribute.properties)
        and attribute.properties.keys() <= OWNER_PROPERTIES
    )


def _changed_peers(
    relationship: RelationshipCardinalityOneChangelog | RelationshipCardinalityManyChangelog,
) -> Iterator[tuple[str, str, bool]]:
    """Yield the ID and the kind of each peer that the change adds or removes, with True for a peer that it adds."""
    if isinstance(relationship, RelationshipCardinalityManyChangelog):
        for peer in relationship.peers:
            if peer.peer_status in {DiffAction.ADDED, DiffAction.REMOVED}:
                yield peer.peer_id, peer.peer_kind, peer.peer_status == DiffAction.ADDED
        return
    if relationship.peer_id_previous == relationship.peer_id:
        return
    if relationship.peer_id_previous and relationship.peer_kind_previous:
        yield relationship.peer_id_previous, relationship.peer_kind_previous, False
    if relationship.peer_id and relationship.peer_kind:
        yield relationship.peer_id, relationship.peer_kind, True
