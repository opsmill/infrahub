from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from infrahub.core.changelog.models import AttributeChangelog
from infrahub.core.constants import InfrahubKind
from infrahub.core.timestamp import Timestamp

from .fields import (
    ATTRIBUTE_OWNER_PROPERTIES,
    OWNERS_CHANGELOG_KIND,
    attribute_owners_change,
    is_owners_field_name,
    owner_list_value,
    stored_holder_field_name,
)
from .models import INHERIT, NODE_HOLDER, HolderList, StoredOwnerState
from .repository import OwnershipRepository

if TYPE_CHECKING:
    from collections.abc import Mapping

    from infrahub.core.branch import Branch
    from infrahub.core.changelog.models import NodeChangelog
    from infrahub.core.node import Node
    from infrahub.database import InfrahubDatabase

    from .models import HolderKey, StoredNodeOwnership


@dataclass(frozen=True)
class OwnerStatesWrite:
    """The owner states that a create stores on the new node right after its save, and the account that writes them."""

    owner_states: Mapping[HolderKey, StoredOwnerState]
    user_id: str
    copied: bool = False
    """The states are the stored lists of another node, so they need no check against the profiles of the new node."""


class OwnershipWriter:
    """Store the owner state that a mutation gives to a holder of a saved node."""

    def __init__(self, repository: OwnershipRepository) -> None:
        """Give a repository on the transaction of the mutation, because the writer opens none."""
        self.repository = repository

    async def apply(
        self,
        node: Node,
        holder: HolderKey,
        state: StoredOwnerState,
        at: Timestamp,
        user_id: str,
        stored: Mapping[str, StoredNodeOwnership] | None = None,
        profile_ids: frozenset[str] = frozenset(),
    ) -> bool:
        """Store the state, and record the update in the audit metadata and in the changelog of the node.

        The changelog gets the old and the new owner IDs when the node was saved before the call.

        Args:
            node: The saved node that has the holder.
            holder: The holder to write.
            state: The state to store.
            at: The time of the write.
            user_id: The author of the write.
            stored: The states that the node stores, with the states of its attributes for the holder of an
                attribute. Without it, the call reads them.
            profile_ids: The profiles among the sources of the state, for the holder of the sources of an attribute.

        Returns:
            False when the holder already stores this state. Nothing is written then.

        """
        if state.owner_ids is not None:
            state = replace(state, owner_ids=tuple(dict.fromkeys(state.owner_ids)))
        node_id = node.get_id()
        if stored is None:
            stored = await self.repository.read(node_ids=[node_id], attributes=holder.is_attribute)
        previous = stored[node_id].get(holder) if node_id in stored else INHERIT
        if node_id in stored and _same_state(previous, state):
            return False
        write_branch = holder_write_branch(node=node, holder=holder)
        await self.repository.write(
            node_id=node_id,
            holder=holder,
            state=state,
            write_branch=write_branch,
            at=at,
            user_id=user_id,
        )
        await self.repository.record_node_update(node_id=node_id, write_branch=write_branch, at=at, user_id=user_id)
        await self._add_to_changelog(node=node, holder=holder, state=state, previous=previous)
        if holder.is_attribute:
            # The deprecated `owner` and `source` of a mutation response read the attribute in memory, not the database.
            attribute = node.get_attribute(name=str(holder.attribute))
            own_ids = state.own_owner_ids or ()
            single_id = own_ids[0] if len(own_ids) == 1 else None
            if holder.holds == HolderList.SOURCES:
                attribute.source = single_id
                # The read marks the value as set by a profile while a source of the attribute is a profile.
                attribute.is_from_profile = any(source_id in profile_ids for source_id in own_ids)
            else:
                attribute.owner = single_id
        return True

    async def copy_from_template(
        self,
        node: Node,
        template_id: str,
        owner_ids: tuple[str, ...],
        at: Timestamp,
        user_id: str,
        holder: HolderKey = NODE_HOLDER,
    ) -> None:
        """Give a holder of a new node a copy of the owners that its object template gives, with the template as origin.

        The holder must store no owner state, so that the copy costs no read. The save of the node already recorded
        the audit metadata.
        """
        state = StoredOwnerState(owner_ids=owner_ids, template_id=template_id)
        await self.repository.write(
            node_id=node.get_id(),
            holder=holder,
            state=state,
            write_branch=holder_write_branch(node=node, holder=holder),
            at=at,
            user_id=user_id,
        )
        await self._add_to_changelog(node=node, holder=holder, state=state, previous=INHERIT)

    async def _add_to_changelog(
        self, node: Node, holder: HolderKey, state: StoredOwnerState, previous: StoredOwnerState
    ) -> None:
        if not node.has_changelog:
            return
        if holder.is_attribute:
            attribute = node.get_attribute(name=str(holder.attribute))
            changelog = node.node_changelog.attributes.get(attribute.name) or AttributeChangelog(
                name=attribute.name, kind=attribute.schema.kind, value=attribute.value, value_previous=attribute.value
            )
            prop_name, value, value_previous = attribute_owners_change(
                owner_ids=state.owner_ids,
                previous_owner_ids=previous.owner_ids,
                is_source=holder.holds == HolderList.SOURCES,
            )
            changelog.add_property(name=prop_name, value_current=value, value_previous=value_previous)
            await node.add_changelog_attribute(db=self.repository.db, attribute=changelog)
            return
        change = owner_list_change(
            db=self.repository.db,
            branch=self.repository.branch,
            node=node,
            holder=holder,
            owner_ids=state.owner_ids,
            previous_owner_ids=previous.owner_ids,
        )
        if change:
            await node.add_changelog_attribute(db=self.repository.db, attribute=change)


def owner_list_change(
    db: InfrahubDatabase,
    branch: Branch,
    node: Node,
    holder: HolderKey,
    owner_ids: tuple[str, ...] | None,
    previous_owner_ids: tuple[str, ...] | None,
) -> AttributeChangelog | None:
    """Return the changelog entry of a list of the node or of a relationship, or None for a holder without a field name."""
    name = stored_holder_field_name(
        holder=holder, schema=node.get_schema(), schema_branch=db.schema.get_schema_branch(name=branch.name)
    )
    if name is None:
        return None
    return AttributeChangelog(
        name=name,
        kind=OWNERS_CHANGELOG_KIND,
        value=owner_list_value(owner_ids=owner_ids),
        value_previous=owner_list_value(owner_ids=previous_owner_ids),
    )


async def store_owner_states(
    db: InfrahubDatabase,
    branch: Branch,
    node: Node,
    owner_states: Mapping[HolderKey, StoredOwnerState],
    user_id: str,
    at: Timestamp | None = None,
    stored: Mapping[str, StoredNodeOwnership] | None = None,
) -> list[HolderKey]:
    """Store owner states on a saved node. Give the transaction and the time of the save.

    Args:
        stored: The states that the node stores, with the states of its attributes. Without it, the call reads them.

    Returns:
        The holders whose stored state changed, also when only the template mark changed.

    """
    if not owner_states:
        return []
    repository = OwnershipRepository(db=db, branch=branch, at=at)
    writer = OwnershipWriter(repository=repository)
    at = Timestamp(at)
    if stored is None:
        stored = await repository.read(
            node_ids=[node.get_id()], attributes=any(holder.is_attribute for holder in owner_states)
        )
    source_ids = [
        source_id
        for holder, state in owner_states.items()
        if holder.is_attribute and holder.holds == HolderList.SOURCES
        for source_id in state.own_owner_ids or ()
    ]
    labels = await repository.read_labels(node_ids=list(dict.fromkeys(source_ids)))
    profile_ids = frozenset(node_id for node_id, node_labels in labels.items() if InfrahubKind.PROFILE in node_labels)
    changed: list[HolderKey] = []
    for holder, state in owner_states.items():
        if await writer.apply(
            node=node,
            holder=holder,
            state=state,
            at=at,
            user_id=user_id,
            stored=stored,
            profile_ids=profile_ids,
        ):
            changed.append(holder)
    return changed


async def copy_owner_changes(db: InfrahubDatabase, changelog: NodeChangelog, node: Node) -> None:
    """Add the owner and source changes of an earlier changelog of the node to the changelog of its last save.

    A step that saves the node again after the write of its owners replaces the changelog that the event of the
    mutation reads. A node without a changelog gets nothing.
    """
    if not node.has_changelog:
        return
    for name, change in changelog.attributes.items():
        if change.kind == OWNERS_CHANGELOG_KIND and is_owners_field_name(field_name=name):
            await node.add_changelog_attribute(db=db, attribute=change)
            continue
        properties = {key: value for key, value in change.properties.items() if key in ATTRIBUTE_OWNER_PROPERTIES}
        if not properties:
            continue
        attribute = node.get_attribute(name=name)
        copy = node.node_changelog.attributes.get(name) or AttributeChangelog(
            name=name, kind=attribute.schema.kind, value=attribute.value, value_previous=change.value_previous
        )
        copy.properties.update(properties)
        await node.add_changelog_attribute(db=db, attribute=copy)


def holder_write_branch(node: Node, holder: HolderKey) -> Branch:
    # The owner edges and the source edges of an attribute follow the branch support of the attribute.
    if holder.is_attribute:
        return node.get_attribute(name=str(holder.attribute)).get_branch_based_on_support_type()
    return node.get_branch_based_on_support_type()


def _same_state(left: StoredOwnerState, right: StoredOwnerState) -> bool:
    # A write of the owners that a holder got from its template still closes the "from template" mark.
    if left.template_id != right.template_id:
        return False
    if left.owner_ids is None or right.owner_ids is None:
        return left.owner_ids is right.owner_ids
    return set(left.owner_ids) == set(right.owner_ids)
