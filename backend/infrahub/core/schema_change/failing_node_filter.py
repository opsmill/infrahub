"""What a viewer may read of the failing nodes that validation records store."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.constants import PermissionAction
from infrahub.core.constants.schema import DISPLAY_LABEL_ATTRIBUTE_NAME
from infrahub.exceptions import BranchNotFoundError, SchemaNotFoundError
from infrahub.permissions.types import define_object_permission_from_branch

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.manager import NodeManager
    from infrahub.core.query.node import NodeStoredLabels
    from infrahub.core.schema_change.history_reader import StoredFailingNodes
    from infrahub.database import InfrahubDatabase
    from infrahub.permissions.manager import PermissionManager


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


class FailingNodeViewFilter:
    """Reads the current kind and display label of failing nodes, and keeps the nodes whose kind the viewer can view.

    A node that no branch of the scope holds is hidden, because no permission can be checked on it. The reads run in
    a read-only session that the filter opens, because the fields of one request resolve concurrently.
    """

    def __init__(
        self, db: InfrahubDatabase, node_manager: type[NodeManager], permission_manager: PermissionManager
    ) -> None:
        self.db = db
        self.node_manager = node_manager
        self.permission_manager = permission_manager

    async def filter(
        self, *, stored: Mapping[str, StoredFailingNodes], scope: FailingNodeScope
    ) -> dict[str, FailingNodesOfViewer]:
        """Return what the viewer may read of the failing nodes of each validation, by the ID of the validation.

        A node is read on the branch of the scope first, then on each of its permission branches and then on each
        of its fallback branches until a branch holds it, so a node is only read on a branch where the permission is
        checked. Its kind is the one it has on the branch that holds it. The viewer can view a node with the view
        permission on its kind on every permission branch of the scope and on the branch that holds it.
        """
        viewable = await self._viewable(
            node_ids=list(dict.fromkeys(node_id for nodes in stored.values() for node_id in nodes.node_ids)),
            scope=scope,
        )
        return {validation_id: viewable.of_validation(stored=nodes) for validation_id, nodes in stored.items()}

    async def _viewable(self, node_ids: Sequence[str], scope: FailingNodeScope) -> ViewableFailingNodes:
        found = await self._read_stored_labels(
            node_ids=node_ids,
            branches=list(dict.fromkeys([scope.branch, *scope.permission_branches, *scope.fallback_branches])),
        )
        viewable_kinds: dict[tuple[str, str], bool] = {}
        nodes: dict[str, ViewableFailingNode] = {}
        for node_id, (stored, read_branch) in found.items():
            kind_on_branch = (stored.kind, read_branch)
            if kind_on_branch not in viewable_kinds:
                viewable_kinds[kind_on_branch] = self._can_view(
                    kind=stored.kind,
                    schema_branch=read_branch,
                    permission_branches=list(dict.fromkeys([*scope.permission_branches, read_branch])),
                )
            if viewable_kinds[kind_on_branch]:
                nodes[node_id] = ViewableFailingNode(kind=stored.kind, display_label=stored.display_label)
        return ViewableFailingNodes(nodes=nodes)

    async def _read_stored_labels(
        self, node_ids: Sequence[str], branches: Sequence[str]
    ) -> dict[str, tuple[NodeStoredLabels, str]]:
        """Return the stored labels of each node that a branch holds, with the first branch that holds it."""
        found: dict[str, tuple[NodeStoredLabels, str]] = {}
        remaining = list(dict.fromkeys(node_ids))
        if not remaining:
            return found
        async with self.db.start_session(read_only=True) as db:
            for read_branch in branches:
                if not remaining:
                    break
                try:
                    stored_labels = await self.node_manager.get_stored_labels(
                        db=db, ids=remaining, branch=read_branch, label_names=[DISPLAY_LABEL_ATTRIBUTE_NAME]
                    )
                except BranchNotFoundError:
                    # A branch of the scope can be deleted after its validations ran, and then holds no node.
                    continue
                found.update({node_id: (stored, read_branch) for node_id, stored in stored_labels.items()})
                remaining = [node_id for node_id in remaining if node_id not in stored_labels]
        return found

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
