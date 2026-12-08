from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import DiffAction
from infrahub.core.query import Query, QueryType

if TYPE_CHECKING:
    from collections.abc import Generator


@dataclass(frozen=True)
class DiffAddedNodeUuidsQueryResult:
    uuid: str


class DiffAddedNodeUuidsQuery(Query):
    """Get the UUID of each node whose vertex the unmerged diff holds with the action added.

    A node that the diff branch created has one diff node, added. A node whose kind a migration changed on the diff
    branch has two diff nodes with one UUID, one removed and one added. A node with any other action is left out.
    """

    name = "diff-added-node-uuids"
    type = QueryType.READ
    insert_return = False

    def __init__(self, diff_branch_name: str, tracking_id: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params = {
            "diff_branch_name": diff_branch_name,
            "tracking_id": tracking_id,
            "added_action": DiffAction.ADDED.value,
            "removed_action": DiffAction.REMOVED.value,
        }
        query = """
MATCH (diff_root:DiffRoot)
WHERE diff_root.diff_branch = $diff_branch_name
AND diff_root.tracking_id = $tracking_id
AND (diff_root.is_merged IS NULL OR diff_root.is_merged <> TRUE)
MATCH (diff_root)-[:DIFF_HAS_NODE]->(diff_node:DiffNode)
WITH diff_node.uuid AS uuid, collect(DISTINCT diff_node.action) AS actions
WHERE $added_action IN actions
AND all(action IN actions WHERE action IN [$added_action, $removed_action])
RETURN uuid
ORDER BY uuid
        """
        self.add_to_query(query=query)
        self.return_labels = ["uuid"]

    def get_data(self) -> Generator[DiffAddedNodeUuidsQueryResult]:
        for result in self.get_results():
            yield DiffAddedNodeUuidsQueryResult(uuid=result.get_as_type("uuid", str))
