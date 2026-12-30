from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.diff.model.path import BranchTrackingId, ConflictSelection, DataConflictPath
from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.replay.conflict_resolutions import SchemaConflictSelection, SchemaConflictSelections

if TYPE_CHECKING:
    from collections.abc import Generator

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


class SchemaConflictSelectionQuery(Query):
    """Read the paths and selected sides of the conflicts in the branch's current diff."""

    name = "schema-conflict-selection"
    type = QueryType.READ

    def __init__(self, *, branch_name: str, tracking_id: str) -> None:
        super().__init__()
        self.params = {"branch_name": branch_name, "tracking_id": tracking_id}
        self.add_to_query(
            query="""
            MATCH (root:DiffRoot {tracking_id: $tracking_id, diff_branch: $branch_name})-[:DIFF_HAS_NODE]->(node:DiffNode)
            WHERE root.is_merged IS NULL OR root.is_merged <> true
            MATCH (node)-[:DIFF_HAS_ATTRIBUTE|DIFF_HAS_RELATIONSHIP|DIFF_HAS_ELEMENT|DIFF_HAS_PROPERTY*0..3]->(owner)
                  -[:DIFF_HAS_CONFLICT]->(conflict:DiffConflict)
            """
        )
        self.return_labels = [
            "owner.path_identifier AS path",
            "conflict.selected_branch AS selected",
            "coalesce(conflict.resolvable, false) AS resolvable",
        ]

    def get_data(self) -> Generator[SchemaConflictSelection]:
        for row in self.get_results():
            path = DataConflictPath.parse(row.get_as_type(label="path", return_type=str))
            if path is not None:
                yield SchemaConflictSelection(
                    path=path,
                    selected=row.get_as_optional_type(label="selected", return_type=ConflictSelection),
                    resolvable=row.get_as_type(label="resolvable", return_type=bool),
                )


class SchemaConflictSelectionReader:
    """Identify changes to conflict selections on schema vertices of either branch."""

    def __init__(self, db: InfrahubDatabase) -> None:
        self.db = db

    async def read(self, *, branch: Branch) -> SchemaConflictSelections:
        query = SchemaConflictSelectionQuery(
            branch_name=branch.name, tracking_id=BranchTrackingId(name=branch.name).serialize()
        )
        await query.execute(db=self.db)
        return SchemaConflictSelections(selections=tuple(query.get_data()))
