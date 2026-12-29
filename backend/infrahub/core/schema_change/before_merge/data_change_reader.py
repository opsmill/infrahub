from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.constants import BranchSupportType
from infrahub.core.schema_change.staging.data_change_checker import ChangedEdgeQuery

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


class BranchAwareDataChangedQuery(ChangedEdgeQuery):
    """Return whether an edge of the branches named that started or ended after a time has a branch-aware end.

    A merge moves branch-aware data only, which the diff of a branch reads with the same condition.
    """

    name = "schema-change-branch-aware-data-changed"

    def __init__(self, *, branch_names: Sequence[str], since: Timestamp, edge_limit: int, **kwargs: Any) -> None:
        super().__init__(
            branch_names=branch_names,
            since=since,
            edge_limit=edge_limit,
            edge_condition="start_vertex.branch_support = $branch_aware OR end_vertex.branch_support = $branch_aware",
            **kwargs,
        )
        self.params["branch_aware"] = BranchSupportType.AWARE.value


class BeforeMergeDataChangeReader:
    """Tells whether a branch or the default branch changed data that a merge reads, after a time."""

    def __init__(self, db: InfrahubDatabase, default_branch_name: str, edge_limit: int) -> None:
        """Build the reader.

        Args:
            edge_limit: How many edges that changed after the time, of every branch, one read covers at most.

        """
        self.db = db
        self.default_branch_name = default_branch_name
        self.edge_limit = edge_limit

    async def read(self, *, branch: str, since: Timestamp) -> bool | None:
        """Return whether the branch or the default branch changed branch-aware data after `since`.

        Branch-agnostic and branch-local data, and the changes of another branch, are not read. Return `None` when
        no edge read is such a change and more edges, of every branch, changed after `since` than the limit.

        Raises:
            QueryError: When the query returned no row.

        """
        query = BranchAwareDataChangedQuery(
            branch_names=[branch, self.default_branch_name], since=since, edge_limit=self.edge_limit
        )
        await query.execute(db=self.db)
        check = query.get_data()
        if check.changed:
            return True
        if check.limit_reached:
            return None
        return False
