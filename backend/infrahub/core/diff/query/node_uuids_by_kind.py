from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType

from .filters import EnrichedDiffQueryFilters, IncExclFilterOptions

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence


@dataclass(frozen=True)
class DiffNodeUuidsByKindQueryResult:
    uuid: str


class DiffNodeUuidsByKindQuery(Query):
    """Get the UUID of each node of the given kinds in the diff, whatever its action, once for each UUID."""

    name = "diff-node-uuids-by-kind"
    type = QueryType.READ
    insert_return = False

    def __init__(self, diff_branch_name: str, tracking_id: str, kinds: Sequence[str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        kind_filter, kind_params = EnrichedDiffQueryFilters(kind=IncExclFilterOptions(includes=list(kinds))).generate()
        self.params = {"diff_branch_name": diff_branch_name, "tracking_id": tracking_id, **kind_params}
        query = """
MATCH (diff_root:DiffRoot)
WHERE diff_root.diff_branch = $diff_branch_name
AND diff_root.tracking_id = $tracking_id
MATCH (diff_root)-[:DIFF_HAS_NODE]->(diff_node:DiffNode)
WHERE %(kind_filter)s
RETURN DISTINCT diff_node.uuid AS uuid
ORDER BY uuid
        """ % {"kind_filter": kind_filter}
        self.add_to_query(query=query)
        self.return_labels = ["uuid"]

    def get_data(self) -> Generator[DiffNodeUuidsByKindQueryResult]:
        for result in self.get_results():
            yield DiffNodeUuidsByKindQueryResult(uuid=result.get_as_type("uuid", str))
