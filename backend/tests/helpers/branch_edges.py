from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.query.branch import REBASE_PREVIOUS_FROM_PROPERTY

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

EDGES_OF_BRANCH_QUERY = """
MATCH (s)-[r]->(d)
WHERE r.branch = $branch_name
RETURN elementId(r) AS edge_id, type(r) AS edge_type, properties(r) AS properties,
    labels(s) AS start_labels, properties(s) AS start_properties,
    labels(d) AS end_labels, properties(d) AS end_properties
"""


@dataclass(frozen=True)
class StoredVertex:
    labels: frozenset[str]
    properties: dict[str, Any]


@dataclass(frozen=True)
class StoredEdge:
    edge_type: str
    properties: dict[str, Any]
    start: StoredVertex
    end: StoredVertex


def has_end_time(edge: StoredEdge) -> bool:
    return "to" in edge.properties


def holds_previous_start_time(edge: StoredEdge) -> bool:
    """Return whether the edge holds the start time that it had before the move of a rebase."""
    return REBASE_PREVIOUS_FROM_PROPERTY in edge.properties


async def read_edges(db: InfrahubDatabase, branch_name: str) -> dict[str, StoredEdge]:
    """Return each edge of a branch with its two vertices, by the ID that the database gives the edge."""
    results = await db.execute_query(
        query=EDGES_OF_BRANCH_QUERY, params={"branch_name": branch_name}, name="test_edges_of_branch"
    )
    return {
        result["edge_id"]: StoredEdge(
            edge_type=result["edge_type"],
            properties=dict(result["properties"]),
            start=StoredVertex(labels=frozenset(result["start_labels"]), properties=dict(result["start_properties"])),
            end=StoredVertex(labels=frozenset(result["end_labels"]), properties=dict(result["end_properties"])),
        )
        for result in results
    }
