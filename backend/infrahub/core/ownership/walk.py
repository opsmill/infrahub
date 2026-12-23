"""Walk the parents or the children one level for each query, for a database without quantified path patterns."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType

from .constants import MAX_INHERITANCE_DEPTH

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


class NodeIdsReadQuery(Query):
    """Run a read that gives one `node_id` on each row."""

    type = QueryType.READ

    def __init__(self, name: str, query: str, params: dict[str, Any], **kwargs: Any) -> None:
        self.name = name
        super().__init__(**kwargs)
        self.params.update(params)
        self.add_to_query(query)
        self.return_labels = ["node_id"]

    def get_node_ids(self) -> list[str]:
        return list(dict.fromkeys(result.get_as_type("node_id", str) for result in self.get_results()))


async def walk_levels(db: InfrahubDatabase, start_ids: list[str], step: str, params: dict[str, Any]) -> list[str]:
    """Return the start nodes and each node that the step reaches from them, up to the inheritance depth limit.

    Args:
        step: The Cypher that gives as `node_id` the nodes one level away from the nodes of `$frontier_ids`.

    """
    visited = dict.fromkeys(start_ids)
    frontier = list(visited)
    for _ in range(MAX_INHERITANCE_DEPTH):
        if not frontier:
            break
        query = NodeIdsReadQuery(name="ownership_walk_level", query=step, params=params | {"frontier_ids": frontier})
        await query.execute(db=db)
        frontier = [node_id for node_id in query.get_node_ids() if node_id not in visited]
        visited.update(dict.fromkeys(frontier))
    return list(visited)
