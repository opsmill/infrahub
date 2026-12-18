from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from rich.console import Console

from infrahub.core.account import fetch_group_ids
from infrahub.core.manager import NodeManager
from infrahub.core.protocols import CoreAccountGroup, CoreAccountRole, CoreGenericAccount

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True, order=True)
class GainedRole:
    account: str
    role: str
    group: str
    """The parent group that gives the role."""


async def build_account_group_tree_report(db: InfrahubDatabase) -> list[GainedRole]:
    """Return each role that an account gets from a group above its own groups, and not from its own groups.

    The result is the same with the group tree setting on or off. The database is not changed.
    """
    account_names = {
        account.id: account.name.value for account in await NodeManager.query(db=db, schema=CoreGenericAccount)
    }
    group_names = {group.id: group.name.value for group in await NodeManager.query(db=db, schema=CoreAccountGroup)}
    role_names: dict[str, str] = {}
    role_ids_by_group: dict[str, set[str]] = defaultdict(set)
    for role in await NodeManager.query(db=db, schema=CoreAccountRole, prefetch_relationships=True):
        role_names[role.id] = role.name.value
        for relationship in await role.groups.get_relationships(db=db):
            if relationship.peer_id:
                role_ids_by_group[relationship.peer_id].add(role.id)

    own_groups = await fetch_group_ids(db=db, account_ids=list(account_names), group_tree=False)
    tree_groups = await fetch_group_ids(db=db, account_ids=list(account_names), group_tree=True)
    gained_roles: list[GainedRole] = []
    for account_id, group_ids in tree_groups.items():
        own_group_ids = own_groups.get(account_id, frozenset())
        own_role_ids = {role_id for group_id in own_group_ids for role_id in role_ids_by_group[group_id]}
        gained_roles.extend(
            GainedRole(account=account_names[account_id], role=role_names[role_id], group=group_names[group_id])
            for group_id in group_ids - own_group_ids
            for role_id in role_ids_by_group[group_id] - own_role_ids
        )
    return sorted(gained_roles)


async def account_group_tree_report(db: InfrahubDatabase) -> None:
    """Print the roles that accounts gain from parent groups when the group tree setting is on."""
    gained_roles = await build_account_group_tree_report(db=db)
    console = Console()
    for line in [
        f"Roles that accounts gain from parent groups with the account group tree setting on: {len(gained_roles)}",
        *(f"  {row.account}: role {row.role}, from group {row.group}" for row in gained_roles),
    ]:
        console.print(line, markup=False, highlight=False, soft_wrap=True)
