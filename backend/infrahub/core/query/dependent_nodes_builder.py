from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.query.dependent_nodes import DependentNodesQuery, DependentNodesStartQuery

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.constants import RelationshipDirection
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


class DependentNodesQueryBuilder:
    """Build the lookup of the nodes related to a set of peers, started from the end that reads fewer edges.

    The count that picks the start runs here, before the text of the lookup is built.
    """

    def __init__(self, db: InfrahubDatabase) -> None:
        self.db = db

    async def build(
        self,
        branch: Branch,
        node_kind: str,
        relationship_identifier: str,
        relationship_direction: RelationshipDirection,
        peer_uuids: list[str],
        default_branch_name: str,
        at: Timestamp | str | None = None,
    ) -> DependentNodesQuery:
        start_query = DependentNodesStartQuery(
            node_kind=node_kind,
            relationship_identifier=relationship_identifier,
            relationship_direction=relationship_direction,
            peer_uuids=peer_uuids,
        )
        await start_query.execute(db=self.db)
        return await DependentNodesQuery.init(
            db=self.db,
            branch=branch,
            at=at,
            node_kind=node_kind,
            relationship_identifier=relationship_identifier,
            relationship_direction=relationship_direction,
            peer_uuids=peer_uuids,
            default_branch_name=default_branch_name,
            start_from_peers=start_query.get_counts().start_from_peers,
        )
