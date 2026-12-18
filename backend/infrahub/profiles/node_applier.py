from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from infrahub_sdk.utils import is_valid_uuid

from infrahub.core import registry
from infrahub.core.constants import InfrahubKind
from infrahub.core.ownership.fields import stored_holder_field_name
from infrahub.core.ownership.input import PROFILE_SOURCE_RULE, SOURCES_PATH, check_field_owner_kinds
from infrahub.core.ownership.models import (
    NODE_SOURCES_HOLDER,
    NODE_TARGET_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
    StoredNodeOwnership,
    StoredOwnerState,
)
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.ownership.writer import holder_write_branch, owner_list_change, store_owner_states
from infrahub.core.relationship.model import Relationship
from infrahub.exceptions import ValidationError

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from infrahub.core.attribute import BaseAttribute
    from infrahub.core.branch import Branch
    from infrahub.core.changelog.models import NodeChangelog
    from infrahub.core.node import Node
    from infrahub.core.relationship import RelationshipManager
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase

    from .data_reader import ProfileDataReader
    from .queries.get_profile_data import ProfileData


@dataclass(frozen=True)
class ProfileFieldValues:
    """The values and the peers that a node's profiles give some of its fields."""

    attribute_values: dict[str, Any]
    """Attribute name mapped to the value the profiles give it."""

    relationship_peers: dict[str, list[str]]
    """Relationship name mapped to the ids of the peers the profiles give it."""


@dataclass
class _SourcesPlan:
    """The source lists that the profiles of one node give, before the comparison with the stored lists."""

    lists: dict[HolderKey, tuple[str, ...]] = field(default_factory=dict)
    """The list of each attribute and relationship: the given sources, then the profile that wins the field."""

    cleared: set[HolderKey] = field(default_factory=set)
    """The holders whose list Infrahub clears when it holds a profile."""

    node_list: tuple[str, ...] | None = None
    """The list that the node gets when it has no source or when its list holds a profile."""

    fills_node: bool = False
    """Give the list to a node without source, which only a create, a refresh or a change of its profiles does."""

    clears_node: bool = False
    """Clear the list of the node when it holds a profile, because no profile of the node gives sources to it."""

    profile_ids: set[str] = field(default_factory=set)
    """The profiles that the node has or had, so that a stored list that holds one of them belongs to the profiles."""

    def is_empty(self) -> bool:
        return not self.lists and not self.cleared and self.node_list is None and not self.clears_node


class NodeProfilesApplier:
    """Applies profile values to nodes and templates.

    Profile values take precedence over both default values and template-sourced values.
    When a template has profiles assigned:
    1. Profile values are applied to the template itself
    2. Nodes created from that template inherit the profile values (not the template's own values)
    3. Profile priority determines which profile wins when multiple profiles set the same attribute
    """

    def __init__(self, db: InfrahubDatabase, branch: Branch, profile_data_reader: ProfileDataReader) -> None:
        self.db = db
        self.branch = branch
        self.profile_data_reader = profile_data_reader
        self._source_states: dict[str, dict[HolderKey, StoredOwnerState]] = {}
        self._given_lists: dict[str, dict[HolderKey, tuple[str, ...]]] = {}
        self._stored: dict[str, StoredNodeOwnership | None] = {}

    async def _get_profile_ids(self, node: Node) -> list[str]:
        try:
            profiles_rel = node.get_relationship("profiles")
        except ValueError:
            return []
        profile_ids: list[str] = []
        for profile_rel in await profiles_rel.get_relationships(db=self.db):
            # A node not saved yet can name a profile by its human-friendly id.
            if not profile_rel.peer_id or not is_valid_uuid(profile_rel.peer_id):
                await profile_rel.resolve(db=self.db)
            if profile_rel.peer_id:
                profile_ids.append(profile_rel.peer_id)
        return profile_ids

    async def _get_attr_names_for_profiles(self, node: Node) -> list[str]:
        node_schema = node.get_schema()

        # get the names of attributes that could be affected by profile changes
        attr_names_for_profiles: list[str] = []
        for attr_schema in node_schema.attributes:
            attr_name = attr_schema.name
            node_attr: BaseAttribute = getattr(node, attr_name)
            if self._takes_profile_value(node_attr=node_attr):
                attr_names_for_profiles.append(attr_name)
        return attr_names_for_profiles

    @staticmethod
    def _takes_profile_value(node_attr: BaseAttribute) -> bool:
        return bool(node_attr.is_from_profile or node_attr.is_default)

    async def _get_rel_names_for_profiles(self, node: Node) -> list[str]:
        node_schema = node.get_schema()

        rel_names_for_profiles: list[str] = []
        for rel_schema in node_schema.relationships:
            if not rel_schema.support_profiles:
                continue

            rel_name = rel_schema.name
            node_rel = node.get_relationship(rel_name)

            current_rels = await node_rel.get_relationships(db=self.db)
            if node_rel.is_from_profile or len(current_rels) == 0:
                rel_names_for_profiles.append(rel_name)

        return rel_names_for_profiles

    def _apply_profile_to_attribute(
        self, node_attr: BaseAttribute, profile_value: Any, profile_id: str, sets_source: bool = True
    ) -> bool:
        is_changed = False
        if node_attr.value != profile_value:
            node_attr.value = profile_value
            is_changed = True
        if node_attr.is_default is not False:
            node_attr.is_default = False
            is_changed = True
        if node_attr.is_from_profile is not True:
            node_attr.is_from_profile = True
            is_changed = True
        # A list of several sources is written after the save, because the single source would replace it.
        if sets_source and node_attr.source_id != profile_id:
            node_attr.set_source(value=profile_id)
            is_changed = True
        return is_changed

    def _remove_profile_from_attribute(self, node_attr: BaseAttribute) -> None:
        node_attr.clear_source()
        node_attr.value = node_attr.schema.default_value
        node_attr.is_default = True
        node_attr.is_from_profile = False

    async def _apply_profile_to_relationship(
        self, node: Node, node_rel: RelationshipManager, peer_ids: list[str], profile_id: str
    ) -> bool:
        """Apply profile relationship peers to a node relationship.

        Profile relationships are only applied if the node has no user-set peers for this relationship.
        User-set peers (not from profile) take precedence over profile values.
        """
        is_changed = False

        current_rels = await node_rel.get_relationships(db=self.db)

        user_set_peer_ids: set[str] = set()
        profile_set_rels: list[Relationship] = []
        for rel in current_rels:
            if rel.peer_id:
                if rel.is_from_profile:
                    profile_set_rels.append(rel)
                else:
                    user_set_peer_ids.add(rel.peer_id)

        # If user has set any peers, they override profile values entirely
        if user_set_peer_ids:
            for rel in profile_set_rels:
                if rel.peer_id and rel.peer_id not in user_set_peer_ids:
                    await node_rel.remove_locally(peer_id=rel.peer_id, db=self.db)
                    is_changed = True
                elif rel.peer_id and rel.peer_id in user_set_peer_ids:
                    rel.clear_source()
                    is_changed = True

            if is_changed:
                node_rel.is_from_profile = False
            return is_changed

        return await self._replace_profile_peers(
            node=node, node_rel=node_rel, profile_set_rels=profile_set_rels, peer_ids=peer_ids, profile_id=profile_id
        )

    async def _replace_profile_peers(
        self,
        node: Node,
        node_rel: RelationshipManager,
        profile_set_rels: list[Relationship],
        peer_ids: list[str],
        profile_id: str,
    ) -> bool:
        """Replace, in memory, the peers a profile set on the relationship with the profile's peers."""
        profile_peer_ids = set(peer_ids)
        profile_set_peer_ids = {rel.peer_id for rel in profile_set_rels if rel.peer_id}
        relationships_to_replace: dict[str, list[Relationship]] = {"insert": [], "remove": []}

        # Remove relationships that are from profile but not in the new profile value
        for rel in profile_set_rels:
            if rel.peer_id and rel.peer_id not in profile_peer_ids:
                relationships_to_replace["remove"].append(rel)

        # Add relationships that are in profile but not present
        for peer_id in profile_peer_ids:
            if peer_id not in profile_set_peer_ids:
                new_rel = Relationship(
                    schema=node_rel.schema,
                    branch=self.branch,
                    source_kind=InfrahubKind.PROFILE,
                    node=node,
                )
                await new_rel.new(db=self.db, data=peer_id)
                new_rel.set_source(value=profile_id)
                relationships_to_replace["insert"].append(new_rel)

        is_changed = await node_rel.update_relationships(
            db=self.db,
            relationships_to_remove=relationships_to_replace["remove"],
            relationships_to_insert=relationships_to_replace["insert"],
        )

        if profile_peer_ids:
            node_rel.is_from_profile = True

        return is_changed

    async def _remove_profile_from_relationship(self, relationship_manager: RelationshipManager) -> None:
        relationship_manager.is_from_profile = False
        # A peer the writer named in the same request is no longer from a profile, so it stays.
        await relationship_manager.update_relationships(
            db=self.db,
            relationships_to_remove=[
                rel for rel in await relationship_manager.get_relationships(db=self.db) if rel.is_from_profile
            ],
            relationships_to_insert=[],
        )

    async def get_field_values(self, node: Node, attr_names: list[str], rel_names: list[str]) -> ProfileFieldValues:
        """Return the values and the peers the node's profiles give the named fields, leaving the node unchanged.

        A named attribute left at its default or set by a profile takes the value of the profile of highest priority
        that sets it, and a named relationship that profiles support and that holds no peer the writer set takes the
        peers of the profile of highest priority that sets it; a field no profile sets is left out. The profiles are
        read at most once, and not at all when no named field can take a profile value.
        """
        candidate_attr_names = [
            attr_name for attr_name in attr_names if self._takes_profile_value(node_attr=node.get_attribute(attr_name))
        ]
        candidate_rels = [
            node_rel
            for node_rel in (node.get_relationship(name=rel_name) for rel_name in rel_names)
            if await self._takes_profile_peers(node_rel=node_rel)
        ]
        if not candidate_attr_names and not candidate_rels:
            return ProfileFieldValues(attribute_values={}, relationship_peers={})
        sorted_profile_data = await self.profile_data_reader.read(
            schema=node.get_schema(),
            profile_ids=await self._get_profile_ids(node=node),
            attr_names=candidate_attr_names,
            rel_names=[node_rel.name for node_rel in candidate_rels],
        )
        attribute_values: dict[str, Any] = {}
        for attr_name in candidate_attr_names:
            profile_value = next(
                (
                    profile_data.attribute_values[attr_name]
                    for profile_data in sorted_profile_data
                    if profile_data.attribute_values.get(attr_name) is not None
                ),
                None,
            )
            if profile_value is not None:
                attribute_values[attr_name] = profile_value
        relationship_peers: dict[str, list[str]] = {}
        for node_rel in candidate_rels:
            profile_peers = next(
                (
                    profile_data.peers_of(relationship=node_rel.schema)
                    for profile_data in sorted_profile_data
                    if profile_data.peers_of(relationship=node_rel.schema)
                ),
                None,
            )
            if profile_peers is not None:
                relationship_peers[node_rel.name] = profile_peers
        return ProfileFieldValues(attribute_values=attribute_values, relationship_peers=relationship_peers)

    async def _takes_profile_peers(self, node_rel: RelationshipManager) -> bool:
        """Whether profiles support the relationship and every peer it holds, if any, was set by a profile."""
        if not node_rel.schema.support_profiles:
            return False
        return all(rel.is_from_profile for rel in await node_rel.get_relationships(db=self.db))

    async def apply_profiles(
        self,
        node: Node,
        check_sources: bool = False,
        profiles_changed: bool = False,
        known_profile_ids: Collection[str] = (),
        previous_profile_ids: Collection[str] | None = None,
    ) -> list[str]:
        """Reconcile a node's profile-sourced attributes and relationships with its assigned profiles.

        For each attribute and relationship that supports profiles, the highest-priority profile value
        is applied, or a previously profile-sourced value is reset when no assigned profile supplies
        one. Values the user has set directly are left untouched and take precedence over profiles.

        The profile that wins a field also plans the list of sources of the field when it gives sources to it: the
        given sources, then the profile. The profile of highest priority that gives sources to the node plans the list
        of the node. The caller stores the planned lists after the save.

        Args:
            node: The node to reconcile.
            check_sources: True when the sources that the profiles give can have changed. The lists that a profile
                of the node no longer gives are then cleared, which reads the stored lists of the node.
            profiles_changed: True when the write changes the profiles of the node. It checks the sources as
                `check_sources` does, and also clears the list of the node that holds a profile that the node lost.
            known_profile_ids: Profiles that the node can have lost before this write, such as the profile whose change
                starts a refresh. A stored list that holds one of them belongs to the profiles, also when it is deleted.
            previous_profile_ids: The profiles of the node before this write. With `profiles_changed`, the write
                changes the profiles only when the node now has other profiles.

        Returns:
            The names of the attributes and relationships that this method modified, and the reserved name of each
            other list of sources that it plans, such as `node_metadata__sources`. Fields the caller changed
            before calling this method are not reported unless applying profiles changed them further; an empty list
            means nothing was modified here. The changes stay on the node, so that saving it with these fields writes
            them and records them in its changelog.

        Raises:
            ValidationError: When a planned list writes on the global branch from another branch, and the default
                branch does not hold one of its given sources or its profile.

        """
        self._source_states.pop(node.get_id(), None)
        self._given_lists[node.get_id()] = {}
        profile_ids = await self._get_profile_ids(node=node)
        if previous_profile_ids is not None:
            profiles_changed = profiles_changed and set(profile_ids) != set(previous_profile_ids)
        check_sources = check_sources or profiles_changed
        attr_names_for_profiles = await self._get_attr_names_for_profiles(node=node)
        rel_names_for_profiles = await self._get_rel_names_for_profiles(node=node)
        detached_rels = [
            node_rel
            for node_rel in (node.get_relationship(name=name) for name in node.get_schema().relationship_names)
            if node_rel.detached_profile_ids
        ]
        if not (attr_names_for_profiles or rel_names_for_profiles or profile_ids or detached_rels or check_sources):
            return []

        # get profiles priorities, attribute values, and relationship peers on branch
        sorted_profile_data = await self.profile_data_reader.read(
            schema=node.get_schema(),
            profile_ids=profile_ids,
            attr_names=attr_names_for_profiles,
            rel_names=rel_names_for_profiles,
        )
        given = _GivenSources(
            schema=self._given_schema(schema=node.get_schema()),
            states=await self.profile_data_reader.read_given_sources(profile_ids=profile_ids),
        )
        plan = _SourcesPlan(profile_ids={*profile_ids, *known_profile_ids})

        # set attribute values/is_default/is_from_profile on nodes
        updated_field_names = self._apply_attributes(
            node=node,
            attr_names=attr_names_for_profiles,
            sorted_profile_data=sorted_profile_data,
            given=given,
            plan=plan,
        )
        updated_field_names += await self._apply_relationships(
            node=node,
            rel_names=rel_names_for_profiles,
            sorted_profile_data=sorted_profile_data,
            given=given,
            plan=plan,
            check_sources=check_sources,
        )
        for node_rel in detached_rels:
            plan.profile_ids.update(node_rel.detached_profile_ids)
            plan.cleared.add(_sources_holder(schema=node.get_schema(), field_name=node_rel.name))

        giver = next((data for data in sorted_profile_data if given.of(profile_id=data.uuid, field_name=None)), None)
        if giver is not None:
            plan.node_list = (*given.of(profile_id=giver.uuid, field_name=None), giver.uuid)
            # Without a stored list, a node that the user cleared looks like a node that never had one.
            plan.fills_node = check_sources or not node._existing
            self._given_lists[node.get_id()][NODE_SOURCES_HOLDER] = plan.node_list
        else:
            plan.clears_node = check_sources
        states = await self._source_states_to_write(node=node, plan=plan, reads_labels=profiles_changed)
        await self._check_shared_lists(node=node, states=states)
        self._source_states[node.get_id()] = states
        # A list change alone needs a save with a field name, so that the node gets a changelog for the list.
        schema_branch = self.db.schema.get_schema_branch(name=self.branch.name)
        for holder in states:
            name = (
                str(holder.attribute)
                if holder.is_attribute
                else stored_holder_field_name(holder=holder, schema=node.get_schema(), schema_branch=schema_branch)
            )
            if name and name not in updated_field_names:
                updated_field_names.append(name)
        return updated_field_names

    async def _check_shared_lists(self, node: Node, states: Mapping[HolderKey, StoredOwnerState]) -> None:
        # The default branch does not see a new branch-aware node, so only a branch-agnostic one can show its lists.
        if self.branch.is_default or (not node._existing and not node.get_branch_based_on_support_type().is_global):
            return
        shared = {
            holder: state.owner_ids
            for holder, state in states.items()
            if state.owner_ids and holder_write_branch(node=node, holder=holder).is_global
        }
        if not shared:
            return
        schema = node.get_schema()
        paths = {NODE_SOURCES_HOLDER: SOURCES_PATH} | {
            holder.sources(): f"{name}.sources"
            for name in (*schema.attribute_names, *schema.relationship_names)
            if (holder := HolderKey.for_field(schema=schema, field_name=name))
        }
        # A list on the global branch is visible on all branches, and the profile write checks its given sources there.
        await check_field_owner_kinds(
            lookup=OwnershipRepository(db=self.db, branch=registry.get_branch_from_registry(), at=None),
            owner_ids={paths[holder]: [ids[-1]] for holder, ids in shared.items()},
            rule=PROFILE_SOURCE_RULE.on_default_branch(),
        )

    def _apply_attributes(
        self,
        node: Node,
        attr_names: list[str],
        sorted_profile_data: list[ProfileData],
        given: _GivenSources,
        plan: _SourcesPlan,
    ) -> list[str]:
        updated_field_names: list[str] = []
        for attr_name in attr_names:
            has_profile_attr_data = False
            node_attr = node.get_attribute(attr_name)
            for profile_data in sorted_profile_data:
                profile_value = profile_data.attribute_values.get(attr_name)
                if profile_value is not None:
                    has_profile_attr_data = True
                    given_ids = given.of(profile_id=profile_data.uuid, field_name=attr_name)
                    holder = _sources_holder(schema=node.get_schema(), field_name=attr_name)
                    self._given_lists[node.get_id()][holder] = (*given_ids, profile_data.uuid)
                    is_changed = self._apply_profile_to_attribute(
                        node_attr=node_attr,
                        profile_value=profile_value,
                        profile_id=profile_data.uuid,
                        sets_source=not given_ids,
                    )
                    if given_ids:
                        plan.lists[holder] = (*given_ids, profile_data.uuid)
                    if is_changed:
                        updated_field_names.append(attr_name)
                    break
            if not has_profile_attr_data and node_attr.is_from_profile:
                self._remove_profile_from_attribute(node_attr=node_attr)
                updated_field_names.append(attr_name)

        return updated_field_names

    async def _apply_relationships(
        self,
        node: Node,
        rel_names: list[str],
        sorted_profile_data: list[ProfileData],
        given: _GivenSources,
        plan: _SourcesPlan,
        check_sources: bool,
    ) -> list[str]:
        updated_field_names: list[str] = []
        for rel_name in rel_names:
            has_profile_rel_data = False
            node_rel = node.get_relationship(name=rel_name)
            holder = _sources_holder(schema=node.get_schema(), field_name=rel_name)

            for profile_data in sorted_profile_data:
                profile_peers = profile_data.peers_of(relationship=node_rel.schema)
                if profile_peers:
                    has_profile_rel_data = True
                    # Read before the apply, because the links that the apply adds do not have the mark yet.
                    takes_peers = await self._takes_profile_peers(node_rel=node_rel)
                    is_changed = await self._apply_profile_to_relationship(
                        node=node, node_rel=node_rel, peer_ids=profile_peers, profile_id=profile_data.uuid
                    )
                    given_ids = given.of(profile_id=profile_data.uuid, field_name=rel_name)
                    if given_ids and takes_peers:
                        plan.lists[holder] = (*given_ids, profile_data.uuid)
                        self._given_lists[node.get_id()][holder] = plan.lists[holder]
                    elif check_sources or not takes_peers:
                        # Peers that the user set take the relationship over, so the list of the profile goes away.
                        plan.cleared.add(holder)
                    if is_changed:
                        updated_field_names.append(node_rel.name)
                    break

            if has_profile_rel_data:
                continue
            # Refresh the relationship manager to update the is_from_profile property
            await node_rel.refresh_update_details(db=self.db)
            if node_rel.is_from_profile:
                plan.profile_ids.update(
                    str(rel.source_id)
                    for rel in await node_rel.get_relationships(db=self.db)
                    if rel.is_from_profile and rel.source_id
                )
                plan.cleared.add(holder)
                await self._remove_profile_from_relationship(relationship_manager=node_rel)
                updated_field_names.append(node_rel.name)
        return updated_field_names

    async def check_sent_sources(self, node: Node, owner_states: Mapping[HolderKey, StoredOwnerState]) -> None:
        """Refuse sources that a user sends for the node or a field when they hold a profile that does not give them.

        A stored list that holds a profile belongs to this profile, so the list must be the one that the profile which
        sets the value, or which gives sources to the node, gives in this write. A list without a profile stays.

        Raises:
            ValidationError: When the list holds a profile and is not the list that this profile gives.

        """
        sent = {
            holder: set(state.owner_ids)
            for holder, state in owner_states.items()
            if holder.holds == HolderList.SOURCES
            and holder.vertex in {HolderVertex.NODE, HolderVertex.ATTRIBUTE, HolderVertex.FIELD_SET}
            and state.owner_ids
        }
        if not sent:
            return
        lists = self._given_lists.get(node.get_id(), {})
        profile_ids = await self._profiles_among(
            ids=set().union(*sent.values()), known={given[-1] for given in lists.values()}, reads_labels=True
        )
        for holder, ids in sent.items():
            if not ids & profile_ids or ids == set(lists.get(holder, ())):
                continue
            if holder.is_attribute:
                raise ValidationError(
                    {
                        f"{holder.attribute}.sources": (
                            f"The sources of {holder.attribute} hold a profile, so they must be the sources that the "
                            "profile which sets its value gives. Leave the profile out to set other sources"
                        )
                    }
                )
            if holder.vertex == HolderVertex.FIELD_SET:
                relationship = holder.field_name(schema=node.get_schema())
                raise ValidationError(
                    {
                        f"{relationship}.sources": (
                            f"The sources of {relationship} hold a profile, so they must be the sources that the "
                            "profile which sets its peers gives. Leave the profile out to set other sources"
                        )
                    }
                )
            raise ValidationError(
                {
                    SOURCES_PATH: (
                        "The sources of the node hold a profile, so they must be the sources that the profile gives "
                        "to the node. Leave the profile out to set other sources"
                    )
                }
            )

    def pop_source_states(self, node: Node) -> dict[HolderKey, StoredOwnerState]:
        """Return and forget the source lists that the last apply planned for the node and that the node does not store."""
        return self._source_states.pop(node.get_id(), {})

    async def store_sources(self, node: Node, user_id: str, at: Timestamp | None = None) -> bool:
        """Store the source lists that the last apply planned for the saved node, in its changelog also.

        Returns:
            False when the apply planned no list, so nothing is written.

        """
        states = self.pop_source_states(node=node)
        if not states:
            return False
        node_id = node.get_id()
        stored = self._stored.pop(node_id, None)
        await store_owner_states(
            db=self.db,
            branch=self.branch,
            node=node,
            owner_states=states,
            user_id=user_id,
            at=at,
            stored={node_id: stored} if stored is not None else None,
        )
        return True

    async def read_stored_sources(self, node_ids: list[str]) -> None:
        """Read the stored source lists of several nodes with one query, for the next apply of their profiles."""
        stored = await OwnershipRepository(db=self.db, branch=self.branch, at=None).read(
            node_ids=node_ids, attributes=True
        )
        self._stored.update({node_id: stored.get(node_id) for node_id in node_ids})

    def _given_schema(self, schema: MainSchemaTypes) -> MainSchemaTypes:
        # A profile of an object template gives sources to the fields of the kind of the nodes of the template.
        if not schema.is_template_schema:
            return schema
        return self.db.schema.get_schema_branch(name=self.branch.name).get(name=schema.name, duplicate=False)

    async def _source_states_to_write(
        self, node: Node, plan: _SourcesPlan, reads_labels: bool
    ) -> dict[HolderKey, StoredOwnerState]:
        """Return the planned lists that differ from the stored lists of the node.

        A cleared holder takes a planned list only when its stored list holds a profile. The node takes its list when
        its stored list holds a profile, or when it has no source and the plan fills it. Without `reads_labels`, a
        stored ID is a profile only when the node has or had it, so a profile that the node lost without a trace in
        this write is not found.
        """
        if plan.is_empty():
            return {}
        stored = await self._read_stored(node=node)

        def stored_ids(holder: HolderKey) -> set[str]:
            return set((stored.get(holder).owner_ids if stored else None) or ())

        states = {
            holder: StoredOwnerState(owner_ids=ids)
            for holder, ids in plan.lists.items()
            if set(ids) != stored_ids(holder)
        }
        node_ids = stored_ids(NODE_SOURCES_HOLDER)
        checked = {holder: ids for holder in plan.cleared if (ids := stored_ids(holder))}
        if plan.node_list is not None or plan.clears_node:
            checked[NODE_SOURCES_HOLDER] = node_ids
        profile_ids = await self._profiles_among(
            ids=set().union(*checked.values()), known=plan.profile_ids, reads_labels=reads_labels
        )
        for holder, ids in checked.items():
            if holder == NODE_SOURCES_HOLDER:
                continue
            if ids & profile_ids:
                states[holder] = StoredOwnerState(owner_ids=None)
        holds_profile = bool(node_ids & profile_ids)
        fills = (not node_ids and plan.fills_node) or holds_profile
        if plan.node_list is not None and fills and set(plan.node_list) != node_ids:
            states[NODE_SOURCES_HOLDER] = StoredOwnerState(owner_ids=plan.node_list)
        elif plan.clears_node and holds_profile:
            states[NODE_SOURCES_HOLDER] = StoredOwnerState(owner_ids=None)
        return states

    async def _read_stored(self, node: Node) -> StoredNodeOwnership | None:
        if not node._existing:
            return None
        node_id = node.get_id()
        if node_id not in self._stored:
            await self.read_stored_sources(node_ids=[node_id])
        return self._stored[node_id]

    async def _profiles_among(self, ids: set[str], known: set[str], reads_labels: bool) -> set[str]:
        """Return the IDs that are profiles: the known profiles, and with `reads_labels` each other profile."""
        found = ids & known
        unknown = ids - known
        if unknown and reads_labels:
            labels = await OwnershipRepository(db=self.db, branch=self.branch, at=None).read_labels(
                node_ids=sorted(unknown)
            )
            found |= {node_id for node_id, node_labels in labels.items() if InfrahubKind.PROFILE in node_labels}
        return found


@dataclass(frozen=True)
class _GivenSources:
    """The sources that the profiles of one node give, read from the target sets of the profiles."""

    schema: MainSchemaTypes
    """The schema of the kind that the profiles give sources to."""

    states: dict[str, StoredNodeOwnership]

    def of(self, profile_id: str, field_name: str | None) -> tuple[str, ...]:
        """Return the sources that a profile gives to the node, or to one of its fields."""
        stored = self.states.get(profile_id)
        if stored is None:
            return ()
        holder = (
            _sources_holder(schema=self.schema, field_name=field_name).given()
            if field_name is not None
            else NODE_TARGET_SOURCES_HOLDER
        )
        return stored.get(holder).owner_ids or ()


async def clear_profile_sources(
    db: InfrahubDatabase,
    branch: Branch,
    node: Node,
    field_name: str,
    profile_ids: set[str],
    user_id: str,
    changelog: NodeChangelog,
) -> None:
    """Clear the list of sources of a relationship of a saved node when it holds one of the profiles that set it.

    Args:
        changelog: The changelog of the write, which gets the change because this write does not save the node.

    """
    if not profile_ids:
        return
    holder = _sources_holder(schema=node.get_schema(), field_name=field_name)
    node_id = node.get_id()
    stored = await OwnershipRepository(db=db, branch=branch, at=None).read(node_ids=[node_id])
    previous_ids = stored[node_id].get(holder).owner_ids if node_id in stored else None
    if not set(previous_ids or ()) & profile_ids:
        return
    await store_owner_states(
        db=db,
        branch=branch,
        node=node,
        owner_states={holder: StoredOwnerState(owner_ids=None)},
        user_id=user_id,
        stored=stored,
    )
    change = owner_list_change(
        db=db, branch=branch, node=node, holder=holder, owner_ids=None, previous_owner_ids=previous_ids
    )
    if change:
        changelog.add_attribute(attribute=change)


def _sources_holder(schema: MainSchemaTypes, field_name: str) -> HolderKey:
    holder = HolderKey.for_field(schema=schema, field_name=field_name)
    if holder is None:
        raise ValueError(f"{field_name} is not an attribute or a relationship of {schema.kind}")
    return holder.sources()
