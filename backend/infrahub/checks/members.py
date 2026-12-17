from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub_sdk.protocols import CoreGroup

from infrahub.git.utils import fetch_nodes_for_parameters

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.node import InfrahubNode


class TargetGroupNotFoundError(Exception):
    """The target group of a check definition does not exist on the branch."""


@dataclass(frozen=True, kw_only=True)
class GroupMember:
    """A member of a target group, as the group's ``members`` relationship returns it."""

    member_id: str
    kind: str
    display_label: str


class CheckMemberLoader:
    """Loads the members of check definition target groups on one branch."""

    def __init__(self, *, client: InfrahubClient, branch: str) -> None:
        self.client = client
        self.branch = branch

    async def load_group_members(self, *, group_ids: Collection[str]) -> dict[str, list[GroupMember]]:
        """Return the members of each group, read from the groups' ``members`` relationship in one request.

        A group that does not exist on the branch is absent from the result.
        """
        if not group_ids:
            return {}
        groups = await self.client.filters(
            kind=CoreGroup,
            ids=list(group_ids),
            branch=self.branch,
            include=["members"],
            exclude=["name", "label", "description", "group_type", "parent"],
            populate_store=False,
        )
        return {
            group.id: [
                GroupMember(member_id=peer.id, kind=peer.typename, display_label=peer.display_label or "")
                for peer in group.members.peers
                if peer.id and peer.typename
            ]
            for group in groups
        }

    async def load_target_group_members(self, *, group_id: str) -> list[GroupMember]:
        """Return the members of one target group.

        Raises:
            TargetGroupNotFoundError: when the group does not exist on the branch.

        """
        members_by_group = await self.load_group_members(group_ids=[group_id])
        if group_id not in members_by_group:
            raise TargetGroupNotFoundError(f"The target group {group_id} does not exist on branch {self.branch}")
        return members_by_group[group_id]

    async def load_member_nodes(self, *, members: Sequence[GroupMember], parameters: Any) -> dict[str, InfrahubNode]:
        """Return the member nodes by ID, with the attribute values that the definition's parameters read."""
        ids_per_kind: dict[str, set[str]] = defaultdict(set)
        for member in members:
            ids_per_kind[member.kind].add(member.member_id)
        nodes = await fetch_nodes_for_parameters(
            client=self.client, branch=self.branch, ids_per_kind=ids_per_kind, parameters=parameters
        )
        return {node.id: node for node in nodes}
