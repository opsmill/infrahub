from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.query import Query, QueryType

if TYPE_CHECKING:
    from infrahub.core.query.index_start import IndexStart


class UniquenessIndexStartQuery(Query):
    """Count the edges that a uniqueness check reads from each path it can start from."""

    name = "uniqueness_constraint_index_start"
    type = QueryType.READ

    def __init__(self, index_starts: list[IndexStart]) -> None:
        # One row comes back, and a read without a limit is sent a second time when a page holds one row.
        super().__init__(limit=1)
        self.index_starts = index_starts

        for index_start in self.index_starts:
            self.params.update(index_start.params)
            self.add_to_query(index_start.edge_count_subquery)
            self.return_labels.append(index_start.edges_variable)

    def get_edges(self) -> list[int]:
        """Return the number of edges of each start, in the order of the starts."""
        return [
            result.get_as_type(index_start.edges_variable, return_type=int)
            for result in self.get_results()
            for index_start in self.index_starts
        ]
