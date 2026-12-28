from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.query.index_start import IndexStart, build_index_start

from ..model import NodeUniquenessQueryRequestValued, QueryAttributePathValued
from .index_start import UniquenessIndexStartQuery
from .validation import UniquenessValidationQuery

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase

    from ..model import QueryRelationshipPathValued

# Reading this many edges takes about as long as the query that counts them.
MAX_EDGES_OF_A_CHEAP_START = 50

# A start reads about the same per edge whether it is a value or a peer, so with less difference than this, the check
# keeps the first path, and with it its query text and its cached plan.
MIN_EDGES_RATIO_TO_CHANGE_START = 2


class UniquenessValidationQueryBuilder:
    """Build the uniqueness checks of one operation, each started from a value or a peer that few nodes share.

    A check reads every node that shares the value or the peer of its first path, then compares the other paths.
    The order of the paths therefore changes what the check reads, never which nodes it returns.

    An operation that checks many nodes of one kind, such as creating the components of a template, counts edges only
    until it finds that the first path of the constraint is cheap.
    """

    def __init__(self, db: InfrahubDatabase) -> None:
        self.db = db
        self._constraints_with_cheap_start: set[tuple[str, ...]] = set()

    async def build(
        self,
        branch: Branch,
        query_request: NodeUniquenessQueryRequestValued,
        node_ids_to_exclude: list[str] | None = None,
        at: Timestamp | str | None = None,
    ) -> UniquenessValidationQuery:
        paths = query_request.unique_valued_paths
        start = await self._select_start(
            node_schema=self.db.schema.get(name=query_request.kind, branch=branch, duplicate=False), paths=paths
        )
        return await UniquenessValidationQuery.init(
            db=self.db,
            branch=branch,
            at=at,
            query_request=NodeUniquenessQueryRequestValued(
                kind=query_request.kind, unique_valued_paths=[paths[start], *paths[:start], *paths[start + 1 :]]
            ),
            node_ids_to_exclude=node_ids_to_exclude,
        )

    async def _select_start(
        self, node_schema: MainSchemaTypes, paths: list[QueryAttributePathValued | QueryRelationshipPathValued]
    ) -> int:
        """Return the position of the path to start from."""
        if len(paths) == 1:
            return 0

        index_starts = [
            index_start
            for position, path in enumerate(paths)
            if (index_start := self._build_index_start(node_schema=node_schema, path=path, position=position))
        ]
        if not index_starts:
            return 0

        positions = [index_start.position for index_start in index_starts]
        constraint = (node_schema.kind, *(paths[position].field_name for position in positions))
        if len(positions) == 1 or constraint in self._constraints_with_cheap_start:
            return positions[0]

        query = UniquenessIndexStartQuery(index_starts=index_starts)
        await query.execute(db=self.db)
        (first_edges, first), *others = zip(query.get_edges(), positions, strict=True)
        if first_edges <= MAX_EDGES_OF_A_CHEAP_START:
            self._constraints_with_cheap_start.add(constraint)
            return first

        fewest_edges, fewest = min(others)
        return fewest if fewest_edges * MIN_EDGES_RATIO_TO_CHANGE_START <= first_edges else first

    def _build_index_start(
        self,
        node_schema: MainSchemaTypes,
        path: QueryAttributePathValued | QueryRelationshipPathValued,
        position: int,
    ) -> IndexStart | None:
        """Return the index start of a path, or None when it is a relationship without a peer or a large attribute."""
        if isinstance(path, QueryAttributePathValued):
            return build_index_start(
                field=node_schema.get_attribute(name=path.attribute_name),
                filter_name="value",
                filter_value=path.value,
                partial_match=False,
                position=position,
            )
        if path.peer_id is None:
            return None
        return build_index_start(
            field=path.relationship_schema,
            filter_name="id",
            filter_value=path.peer_id,
            partial_match=False,
            position=position,
        )
