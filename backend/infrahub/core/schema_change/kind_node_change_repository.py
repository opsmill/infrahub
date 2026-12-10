from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import RelationshipStatus
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.protocols import RenamedKindNodeChangeReader

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase

_CHANGED_NODE_EDGES: Mapping[DatabaseEdgeType, Sequence[RelationshipStatus]] = {
    DatabaseEdgeType.IS_PART_OF: (RelationshipStatus.ACTIVE, RelationshipStatus.DELETED),
    DatabaseEdgeType.HAS_ATTRIBUTE: (RelationshipStatus.ACTIVE,),
    DatabaseEdgeType.IS_RELATED: (RelationshipStatus.ACTIVE, RelationshipStatus.DELETED),
}
"""The edges of a node vertex that count, with their statuses; a removed attribute does not count, because only a schema
change removes one and the merge replays that change on the node's new vertex."""

_ADDED_ATTRIBUTE_EDGES: Mapping[DatabaseEdgeType, Sequence[RelationshipStatus]] = {
    DatabaseEdgeType.HAS_ATTRIBUTE: (RelationshipStatus.ACTIVE,),
}

_NODE_EDGE_PATTERNS: Mapping[DatabaseEdgeType, str] = {
    DatabaseEdgeType.IS_PART_OF: "(n)-[e:IS_PART_OF]->()",
    DatabaseEdgeType.HAS_ATTRIBUTE: "(n)-[e:HAS_ATTRIBUTE]->()",
    DatabaseEdgeType.IS_RELATED: "(n)-[e:IS_RELATED]-()",
}
"""The pattern from a node vertex `n` along each edge type that can count; an `IS_RELATED` edge of a node points either way."""


@dataclass(frozen=True)
class KindNodeChanges:
    """The nodes of one kind that one branch changed."""

    kind: str
    node_ids: tuple[str, ...]
    """The first nodes, in the order of their IDs."""

    total: int


class KindNodeChangesQuery(Query):
    """Return, by kind, the nodes that were on the default branch at `branched_from` and that one branch then changed.

    A node counts when its vertex of that kind has an edge that `changed_on` wrote, after `changed_after` when it is
    given, whose type is a key of `edge_statuses` and whose status is one of that key's statuses. An active edge that
    has an end does not count, because the same side removed the attribute or the peer that the edge added.

    Each edge type is read through its index on `from` when `changed_after` is given, and through its index on `branch`
    otherwise, so the read follows the edges that changed and not the nodes of the kinds.
    """

    name = "schema-change-kind-node-changes"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(
        self,
        *,
        kinds: Sequence[str],
        default_branch: str,
        branched_from: Timestamp,
        changed_on: str,
        changed_after: Timestamp | None,
        edge_statuses: Mapping[DatabaseEdgeType, Sequence[RelationshipStatus]],
        max_listed: int,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params = {
            "kinds": list(kinds),
            "default_branch": default_branch,
            "branched_from": branched_from.to_string(),
            "changed_on": changed_on,
            "changed_after": changed_after.to_string() if changed_after is not None else None,
            "edge_statuses": {
                edge_type.value: [status.value for status in statuses] for edge_type, statuses in edge_statuses.items()
            },
            "active": RelationshipStatus.ACTIVE.value,
            "max_listed": max_listed,
        }
        # The `branch` index keeps nearly every edge of the default branch, which is the side that gives `changed_after`.
        if changed_after is not None:
            seek_property, seek_filter = "from", "e.from > $changed_after AND e.branch = $changed_on"
        else:
            seek_property, seek_filter = "branch", "e.branch = $changed_on"
        edge_reads = [
            f"""
            MATCH {_NODE_EDGE_PATTERNS[edge_type]}
            USING INDEX SEEK e:{edge_type.value}({seek_property})
            WHERE {seek_filter} AND e.status IN $edge_statuses.{edge_type.value}
            AND (e.to IS NULL OR e.status <> $active)
            RETURN DISTINCT n
            """
            for edge_type in edge_statuses
        ]
        query = """
        CALL () {
            %(edge_reads)s
        }
        WITH DISTINCT n
        WHERE n:Node AND n.kind IN $kinds
        AND EXISTS {
            MATCH (n)-[e:IS_PART_OF]->()
            WHERE e.branch = $default_branch AND e.status = $active AND e.from <= $branched_from
            AND (e.to IS NULL OR e.to > $branched_from)
        }
        WITH n.kind AS kind, n.uuid AS node_id
        ORDER BY kind, node_id
        WITH kind, count(*) AS total, collect(node_id)[..$max_listed] AS listed_ids
        RETURN kind, listed_ids, total
        ORDER BY kind
        """ % {"edge_reads": "UNION ALL".join(edge_reads)}
        self.add_to_query(query)
        self.return_labels = ["kind", "listed_ids", "total"]

    def get_data(self) -> Generator[KindNodeChanges]:
        for result in self.get_results():
            yield KindNodeChanges(
                kind=result.get_as_type(label="kind", return_type=str),
                node_ids=tuple(result.get_as_list_of_type(label="listed_ids", return_type=str)),
                total=result.get_as_type(label="total", return_type=int),
            )


class KindNodeChangeRepository(RenamedKindNodeChangeReader):
    """Reads the nodes of some kinds that one side of a merge changed after the branch was created."""

    def __init__(self, db: InfrahubDatabase, default_branch: str) -> None:
        self.db = db
        self.default_branch = default_branch

    async def get_nodes_changed_on_default_branch(
        self, *, kinds: Sequence[str], branched_from: Timestamp, max_listed: int
    ) -> list[KindNodeChanges]:
        """Return the nodes that the default branch deleted, gave an attribute or gave a peer, after `branched_from`.

        A peer that the default branch removed is not read: the removal sets the end of the active edge, and the read
        selects edges by their start and skips an active edge that has an end.
        """
        return await self._read(
            kinds=kinds,
            branched_from=branched_from,
            changed_on=self.default_branch,
            changed_after=branched_from,
            edge_statuses=_CHANGED_NODE_EDGES,
            max_listed=max_listed,
        )

    async def get_nodes_given_an_attribute_on_branch(
        self, *, kinds: Sequence[str], branch: str, branched_from: Timestamp, max_listed: int
    ) -> list[KindNodeChanges]:
        """Return the nodes from before `branched_from` to which the branch added an attribute."""
        return await self._read(
            kinds=kinds,
            branched_from=branched_from,
            changed_on=branch,
            changed_after=None,
            edge_statuses=_ADDED_ATTRIBUTE_EDGES,
            max_listed=max_listed,
        )

    async def _read(
        self,
        *,
        kinds: Sequence[str],
        branched_from: Timestamp,
        changed_on: str,
        changed_after: Timestamp | None,
        edge_statuses: Mapping[DatabaseEdgeType, Sequence[RelationshipStatus]],
        max_listed: int,
    ) -> list[KindNodeChanges]:
        if not kinds:
            return []
        query = KindNodeChangesQuery(
            kinds=kinds,
            default_branch=self.default_branch,
            branched_from=branched_from,
            changed_on=changed_on,
            changed_after=changed_after,
            edge_statuses=edge_statuses,
            max_listed=max_listed,
        )
        await query.execute(db=self.db)
        return list(query.get_data())
