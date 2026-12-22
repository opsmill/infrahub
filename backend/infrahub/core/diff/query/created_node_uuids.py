from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import DiffAction
from infrahub.core.query import Query, QueryType

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence


@dataclass(frozen=True)
class DiffCreatedNodeUuidsQueryResult:
    uuid: str


class DiffCreatedNodeUuidsQuery(Query):
    """Get the UUID of each of the given nodes that the unmerged diff holds with the action added and with no other action.

    A node whose kind a migration changed on the diff branch has two diff nodes with one UUID, one removed and one
    added, and is left out because it existed before the diff branch.
    """

    name = "diff-created-node-uuids"
    type = QueryType.READ
    insert_return = False

    def __init__(self, diff_branch_name: str, tracking_id: str, node_ids: Sequence[str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params = {
            "diff_branch_name": diff_branch_name,
            "tracking_id": tracking_id,
            "node_ids": list(node_ids),
            "added_action": DiffAction.ADDED.value,
        }
        query = """
MATCH (diff_root:DiffRoot)
WHERE diff_root.diff_branch = $diff_branch_name
AND diff_root.tracking_id = $tracking_id
AND (diff_root.is_merged IS NULL OR diff_root.is_merged <> TRUE)
MATCH (diff_root)-[:DIFF_HAS_NODE]->(diff_node:DiffNode)
WHERE diff_node.uuid IN $node_ids
WITH diff_node.uuid AS uuid, collect(DISTINCT diff_node.action) AS actions
WHERE actions = [$added_action]
RETURN uuid
        """
        self.add_to_query(query=query)
        self.return_labels = ["uuid"]

    def get_data(self) -> Generator[DiffCreatedNodeUuidsQueryResult]:
        for result in self.get_results():
            yield DiffCreatedNodeUuidsQueryResult(uuid=result.get_as_type("uuid", str))
