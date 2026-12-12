"""What a viewer may read of the failing nodes that validation records store."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from infrahub.core.constants import PermissionAction
from infrahub.core.constants.schema import DISPLAY_LABEL_ATTRIBUTE_NAME
from infrahub.exceptions import BranchNotFoundError, SchemaNotFoundError
from infrahub.permissions.types import define_object_permission_from_branch

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from infrahub.core.query.node import NodeStoredLabels
    from infrahub.core.schema_change.history_reader import StoredFailingNodes
    from infrahub.database import InfrahubDatabase
    from infrahub.permissions.manager import PermissionManager


class StoredLabelsReader(Protocol):
    async def get_stored_labels(
        self, db: InfrahubDatabase, ids: list[str], branch: str, label_names: list[str]
    ) -> dict[str, NodeStoredLabels]: ...


@dataclass(frozen=True)
class FailingNodeScope:
    """Where the failing nodes of a validation are read, and where the viewer needs the view permission on their kind."""

    branch: str
    """The branch whose data the validation read."""

    permission_branches: tuple[str, ...]
    """The branches on which the viewer needs the view permission for every node.

    A node that `branch` does not hold is read on them."""

    fallback_branches: tuple[str, ...] = ()
    """The branches on which a node that no other branch of the scope holds is read; the viewer then needs the view
    permission on the branch that holds it too."""


@dataclass(frozen=True)
class FailingNodeKey:
    """The failing nodes of one validation, read in one scope."""

    validation_id: str
    scope: FailingNodeScope


@dataclass(frozen=True)
class ViewableFailingNode:
    kind: str
    display_label: str | None


@dataclass(frozen=True)
class FailingNodeOfViewer:
    id: str
    kind: str
    display_label: str | None
    detail: str | None
    """What the validation reported for the node, or nothing when it reported nothing."""


@dataclass(frozen=True)
class FailingNodesOfViewer:
    """The failing nodes of one validation that a viewer may read, and the number of the others."""

    total: int
    """The number of distinct failing nodes, which can be higher than the number of stored nodes."""

    nodes: tuple[FailingNodeOfViewer, ...]
    """In the order in which the validation stored them."""

    hidden_count: int


@dataclass(frozen=True)
class ViewableFailingNodes:
    """The failing nodes on a kind that the viewer can view, by the ID of the node."""

    nodes: Mapping[str, ViewableFailingNode]

    def of_validation(self, stored: StoredFailingNodes) -> FailingNodesOfViewer:
        """Return the stored nodes that the viewer can view, and count every other stored node as hidden."""
        nodes = tuple(
            FailingNodeOfViewer(
                id=node_id,
                kind=self.nodes[node_id].kind,
                display_label=self.nodes[node_id].display_label,
                detail=detail or None,
            )
            for node_id, detail in zip(stored.node_ids, stored.details, strict=True)
            if node_id in self.nodes
        )
        return FailingNodesOfViewer(total=stored.total, nodes=nodes, hidden_count=len(stored.node_ids) - len(nodes))


def _read_order(scope: FailingNodeScope) -> list[str]:
    return list(dict.fromkeys([scope.branch, *scope.permission_branches, *scope.fallback_branches]))


def _next_branch_to_read(pending: Sequence[str], orders: Collection[Sequence[str]], read: Mapping[str, object]) -> str:
    """Return the first pending branch that comes after read branches only in every scope, else the first one.

    Two scopes can order the same branches differently: the branch then read first is read for nodes that a branch
    before it in one of the scopes may hold, which makes that read larger and does not change where a node is read.
    """
    for branch in pending:
        if all(earlier in read for order in orders if branch in order for earlier in order[: order.index(branch)]):
            return branch
    return pending[0]


def _held_before(node_id: str, branch: str, order: Sequence[str], read: Mapping[str, Mapping[str, object]]) -> bool:
    return any(node_id in read.get(earlier, {}) for earlier in order[: order.index(branch)])


class FailingNodeViewFilter:
    """Reads the current kind and display label of failing nodes, and keeps the nodes whose kind the viewer can view.

    A node that no branch of the scope holds is hidden, because no permission can be checked on it. The reads run in
    a read-only session that the filter opens, because the fields of one request resolve concurrently.
    """

    def __init__(
        self, db: InfrahubDatabase, node_manager: StoredLabelsReader, permission_manager: PermissionManager
    ) -> None:
        self.db = db
        self.node_manager = node_manager
        self.permission_manager = permission_manager

    async def filter(
        self, *, stored: Mapping[FailingNodeKey, StoredFailingNodes]
    ) -> dict[FailingNodeKey, FailingNodesOfViewer]:
        """Return what the viewer may read of the failing nodes of each validation in each scope.

        In each scope, a node is read on the branch of the scope first, then on each of its permission branches and
        then on each of its fallback branches until a branch holds it, so a node is only read on a branch where the
        permission is checked. Its kind is the one it has on the branch that holds it. The viewer can view a node
        with the view permission on its kind on every permission branch of the scope and on the branch that holds
        it. Each branch is read once for all the scopes.
        """
        node_ids_by_scope: dict[FailingNodeScope, list[str]] = {}
        for key, stored_nodes in stored.items():
            node_ids_by_scope.setdefault(key.scope, []).extend(stored_nodes.node_ids)
        node_ids_by_scope = {scope: list(dict.fromkeys(node_ids)) for scope, node_ids in node_ids_by_scope.items()}

        read = await self._read_stored_labels(node_ids_by_scope=node_ids_by_scope)
        viewable_kinds: dict[tuple[str, str, tuple[str, ...]], bool] = {}
        viewable_by_scope: dict[FailingNodeScope, ViewableFailingNodes] = {}
        for scope, node_ids in node_ids_by_scope.items():
            order = _read_order(scope=scope)
            nodes: dict[str, ViewableFailingNode] = {}
            for node_id in node_ids:
                read_branch = next((branch for branch in order if node_id in read.get(branch, {})), None)
                if read_branch is None:
                    continue
                stored_labels = read[read_branch][node_id]
                permission_branches = tuple(dict.fromkeys([*scope.permission_branches, read_branch]))
                kind_on_branches = (stored_labels.kind, read_branch, permission_branches)
                if kind_on_branches not in viewable_kinds:
                    viewable_kinds[kind_on_branches] = self._can_view(
                        kind=stored_labels.kind, schema_branch=read_branch, permission_branches=permission_branches
                    )
                if viewable_kinds[kind_on_branches]:
                    nodes[node_id] = ViewableFailingNode(
                        kind=stored_labels.kind, display_label=stored_labels.display_label
                    )
            viewable_by_scope[scope] = ViewableFailingNodes(nodes=nodes)
        return {
            key: viewable_by_scope[key.scope].of_validation(stored=stored_nodes) for key, stored_nodes in stored.items()
        }

    async def _read_stored_labels(
        self, node_ids_by_scope: Mapping[FailingNodeScope, Sequence[str]]
    ) -> dict[str, dict[str, NodeStoredLabels]]:
        """Return the stored labels of the nodes that each branch holds, by branch and then by node ID.

        Each branch is read at most once, for the nodes of each scope that no branch before it in the scope holds.
        """
        orders = {scope: _read_order(scope=scope) for scope, node_ids in node_ids_by_scope.items() if node_ids}
        pending = list(dict.fromkeys(branch for order in orders.values() for branch in order))
        read: dict[str, dict[str, NodeStoredLabels]] = {}
        if not pending:
            return read
        async with self.db.start_session(read_only=True) as db:
            while pending:
                read_branch = _next_branch_to_read(pending=pending, orders=orders.values(), read=read)
                pending.remove(read_branch)
                node_ids = list(
                    dict.fromkeys(
                        node_id
                        for scope, order in orders.items()
                        if read_branch in order
                        for node_id in node_ids_by_scope[scope]
                        if not _held_before(node_id=node_id, branch=read_branch, order=order, read=read)
                    )
                )
                read[read_branch] = {}
                if not node_ids:
                    continue
                try:
                    read[read_branch] = await self.node_manager.get_stored_labels(
                        db=db, ids=node_ids, branch=read_branch, label_names=[DISPLAY_LABEL_ATTRIBUTE_NAME]
                    )
                except BranchNotFoundError:
                    # A branch of a scope can be deleted after its validations ran, and then holds no node.
                    continue
        return read

    def _can_view(self, kind: str, schema_branch: str, permission_branches: Sequence[str]) -> bool:
        try:
            schema = self.db.schema.get(name=kind, branch=schema_branch, duplicate=False)
        except SchemaNotFoundError:
            # No permission can be checked on a kind that the schema does not hold, so its nodes stay hidden.
            return False
        return self.permission_manager.has_permissions(
            permissions=[
                define_object_permission_from_branch(
                    schema=schema, action=PermissionAction.VIEW, branch_name=permission_branch
                )
                for permission_branch in permission_branches
            ]
        )
