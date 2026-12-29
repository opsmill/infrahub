from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.log import get_logger

from .constants import MAX_INHERITANCE_DEPTH
from .models import NODE_HOLDER, HolderVertex
from .resolution import resolve_field_ownership, resolve_node_ownership, resolve_target_ownership

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from .models import HolderKey, ResolvedOwnership, StoredNodeOwnership
    from .repository import OwnershipRepository

log = get_logger()

MAX_NODES_FOR_LINEAGE_WALK = 10
"""The most nodes that one read resolves with a walk to the parents for each node, in place of one read for each level."""


class OwnershipResolver:
    """Resolve the owners that apply to many nodes with their parents and their profiles."""

    def __init__(self, repository: OwnershipRepository, liveness: bool = False) -> None:
        """Give `liveness` True to tell also which owners are active nodes, which costs one lookup for each owner."""
        self.repository = repository
        self.liveness = liveness

    async def resolve(self, node_ids: Iterable[str]) -> dict[str, ResolvedOwnership]:
        """Return the owners that apply to each node that is active at the read time of the repository.

        A node with more parents above it than the depth limit, and no state below the limit, gets no inherited owner
        and a warning in the log.
        """
        requested = list(dict.fromkeys(node_ids))
        stored = await self._read_with_parents(node_ids=requested)
        resolved: dict[str, ResolvedOwnership] = {}
        for node_id in (node_id for node_id in requested if node_id in stored):
            lineage = _lineage(node_id=node_id, stored=stored)
            resolved[node_id] = resolve_node_ownership(lineage=lineage, profiles=stored)
            if resolved[node_id].origin is None and len(lineage) > MAX_INHERITANCE_DEPTH and lineage[-1].parent_id:
                log.warning(
                    "The owner walk stopped at the depth limit with parents left",
                    node_id=node_id,
                    depth_limit=MAX_INHERITANCE_DEPTH,
                )
        return resolved

    async def resolve_holders(
        self, holders: Iterable[tuple[str, HolderKey]]
    ) -> dict[tuple[str, HolderKey], ResolvedOwnership]:
        """Return the owners that apply to each holder, for the nodes that are active at the read time.

        A holder is the node itself, one of its fields, or a list that a profile or an object template gives, which
        resolves to what the profile or the template stores.

        Args:
            holders: The ID of a node with one of its holders.

        """
        requested = list(dict.fromkeys(holders))
        stored = await self._read_with_parents(
            node_ids=list(dict.fromkeys(node_id for node_id, _ in requested)),
            fields=any(holder.vertex in {HolderVertex.ATTRIBUTE, HolderVertex.FIELD_SET} for _, holder in requested),
        )
        nodes: dict[str, ResolvedOwnership] = {}
        resolved: dict[tuple[str, HolderKey], ResolvedOwnership] = {}
        for node_id, holder in requested:
            if node_id not in stored:
                continue
            if holder.vertex == HolderVertex.TARGET_SET:
                resolved[node_id, holder] = resolve_target_ownership(node=stored[node_id], holder=holder.receiving())
                continue
            if node_id not in nodes:
                nodes[node_id] = resolve_node_ownership(
                    lineage=_lineage(node_id=node_id, stored=stored), profiles=stored
                )
            resolved[node_id, holder] = (
                nodes[node_id]
                if holder.vertex == HolderVertex.NODE
                else resolve_field_ownership(
                    node=stored[node_id], holder=holder, profiles=stored, node_ownership=nodes[node_id]
                )
            )
        return resolved

    async def _read_with_parents(self, node_ids: list[str], fields: bool = False) -> dict[str, StoredNodeOwnership]:
        """Read the nodes with the parents and the profiles that can give them owners.

        A few nodes take one read, with a walk to the parents in the query. More nodes take one read for each level
        of parents.

        Args:
            node_ids: The nodes to read.
            fields: True to read the states of the attributes of the nodes, and their profiles in all cases.

        """
        # The nodes of a page share their parents, and the walk of the query reads the parents again for each node.
        walks = len(node_ids) <= MAX_NODES_FOR_LINEAGE_WALK
        stored = await self.repository.read(node_ids=node_ids, attributes=fields, lineage=walks, liveness=self.liveness)
        seen = set(node_ids) | set(stored)
        # A parent or a profile that the first read did not return is read here, one level for each read.
        for _ in range(MAX_INHERITANCE_DEPTH + 1):
            missing = _needed(node_ids=node_ids, stored=stored, fields=fields) - seen
            if not missing:
                break
            seen.update(missing)
            stored.update(await self.repository.read(node_ids=sorted(missing), liveness=self.liveness))
        return stored


def _needed(node_ids: list[str], stored: Mapping[str, StoredNodeOwnership], fields: bool) -> set[str]:
    """Return the parents and the profiles that the resolution of the nodes reads, from what is stored so far."""
    needed: set[str] = set()
    for node_id in node_ids:
        node = stored.get(node_id)
        for depth in range(MAX_INHERITANCE_DEPTH + 1):
            if node is None:
                break
            own = node.get(NODE_HOLDER)
            # A profile can give owners to a field of a node that has its own owners.
            if own.own_owner_ids is None or (fields and depth == 0):
                needed.update(profile_id for profile_id, _ in node.profiles)
            if own.owner_ids is not None or node.parent_id is None or depth == MAX_INHERITANCE_DEPTH:
                break
            needed.add(node.parent_id)
            node = stored.get(node.parent_id)
    return needed


def _lineage(node_id: str, stored: Mapping[str, StoredNodeOwnership]) -> list[StoredNodeOwnership]:
    lineage = [stored[node_id]]
    for _ in range(MAX_INHERITANCE_DEPTH):
        parent_id = lineage[-1].parent_id
        if parent_id is None or parent_id not in stored:
            break
        lineage.append(stored[parent_id])
    return lineage
