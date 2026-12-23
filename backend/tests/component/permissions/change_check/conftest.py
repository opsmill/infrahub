from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

from infrahub.core.manager import NodeManager
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.ownership.resolver import OwnershipResolver
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.permissions.change_check.models import ChangeSet, ItemChange, Refusal
from infrahub.workers.dependencies import build_change_check
from tests.helpers.dependency_override import override_dependency

if TYPE_CHECKING:
    from collections.abc import Generator

    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.constants import PermissionAction
    from infrahub.database import InfrahubDatabase
    from infrahub.permissions.manager import PermissionManager


@dataclass
class RecordedCall:
    change_set: ChangeSet
    in_transaction: bool
    active_node_ids: set[str]
    """The nodes of the change set that the database handle of the call reads as active."""

    owner_ids: dict[str, tuple[str, ...]]
    """The owners that apply to each created node, as the database handle of the call reads them."""


@dataclass
class RecordingChangeCheck(ChangeCheckCommunity):
    """Record each call of the change check, and refuse the items that a test chooses."""

    refused_fields: set[str] = field(default_factory=set)
    refused_node_actions: set[PermissionAction] = field(default_factory=set)
    """A create or a delete of a node is refused when its action is in this set."""

    calls: list[RecordedCall] = field(default_factory=list)

    @property
    def needs_previous_ownership(self) -> bool:
        return True

    @property
    def needs_nodes_of_deleted_profiles(self) -> bool:
        return True

    @property
    def change_sets(self) -> list[ChangeSet]:
        return [call.change_set for call in self.calls]

    async def check(
        self, db: InfrahubDatabase, branch: Branch, permissions: PermissionManager, change_set: ChangeSet
    ) -> list[Refusal]:
        node_ids = list(dict.fromkeys(item.node_id for item in change_set.items))
        active_nodes = await NodeManager.get_many(db=db, branch=branch, ids=node_ids)
        resolved = await OwnershipResolver(repository=OwnershipRepository(db=db, branch=branch, at=None)).resolve(
            node_ids=change_set.created_node_ids
        )
        self.calls.append(
            RecordedCall(
                change_set=change_set,
                in_transaction=db.is_transaction,
                active_node_ids=set(active_nodes),
                owner_ids={node_id: tuple(sorted(ownership.owner_ids)) for node_id, ownership in resolved.items()},
            )
        )
        return [
            Refusal(
                node_id=item.node_id,
                kind=item.kind,
                node_label=f"label of {item.node_id}",
                field=item.field,
                action=item.action,
                message=_refusal_message(item=item),
                data={"required_owner": "network-na"},
            )
            for item in change_set.items
            if self._refuses(item=item)
        ]

    def _refuses(self, item: ItemChange) -> bool:
        if item.field is None:
            return item.action in self.refused_node_actions
        return item.field in self.refused_fields


def _refusal_message(item: ItemChange) -> str:
    target = f"the field {item.field} of {item.kind}" if item.field else f"a node of {item.kind}"
    return f"Only the owners can {item.action.value} {target}"


@pytest.fixture
def recording_change_check(dependency_provider: Provider) -> Generator[RecordingChangeCheck]:
    """Replace the change check of the process with one that records its calls and refuses nothing by default."""
    change_check = RecordingChangeCheck()
    with override_dependency(build_change_check, lambda: change_check, dependency_provider=dependency_provider):
        yield change_check
