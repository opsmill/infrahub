from __future__ import annotations

from typing import TYPE_CHECKING

from .models import NODE_HOLDER, OwnerOrigin, ResolvedOwnership, given_holder

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from .models import HolderKey, StoredNodeOwnership


def sort_profiles(profiles: Sequence[tuple[str, int | None]]) -> list[str]:
    """Return the profile IDs in the order of their priority: the lowest number first, then no priority, then by ID."""
    return [profile_id for profile_id, _ in sorted(profiles, key=lambda item: (item[1] is None, item[1] or 0, item[0]))]


def resolve_node_ownership(
    lineage: Sequence[StoredNodeOwnership], profiles: Mapping[str, StoredNodeOwnership]
) -> ResolvedOwnership:
    """Return the owners that apply to a node, from the first level of the lineage that has owners or "no owner".

    Each level looks at its own state, then at its profiles by priority, then at its copy from an object template.

    Args:
        lineage: The node, then each parent above it, the nearest parent first.
        profiles: The stored states of the profiles of the lineage, by profile ID. A profile that is left out gives
            nothing.

    """
    state = lineage[0].get(NODE_HOLDER).state
    for position, node in enumerate(lineage):
        if found := _own_levels(node=node, profiles=profiles):
            origin, origin_node_id, owner_ids = found
            if position:
                origin, origin_node_id = OwnerOrigin.PARENT, node.node_id
            return ResolvedOwnership(state=state, owner_ids=owner_ids, origin=origin, origin_node_id=origin_node_id)
    return ResolvedOwnership(state=state, owner_ids=(), origin=None, origin_node_id=None)


def _own_levels(
    node: StoredNodeOwnership, profiles: Mapping[str, StoredNodeOwnership], holder: HolderKey = NODE_HOLDER
) -> tuple[OwnerOrigin, str, tuple[str, ...]] | None:
    own = node.get(holder)
    if (own_owner_ids := own.own_owner_ids) is not None:
        return OwnerOrigin.SELF, node.node_id, own_owner_ids
    for profile_id in sort_profiles(profiles=node.profiles):
        given = profiles[profile_id].get(given_holder(holder)) if profile_id in profiles else None
        if given is not None and given.owner_ids is not None:
            return OwnerOrigin.PROFILE, profile_id, given.owner_ids
    if (copy := own.template_copy) is not None:
        template_id, copied_owner_ids = copy
        return OwnerOrigin.TEMPLATE, template_id, copied_owner_ids
    return None
