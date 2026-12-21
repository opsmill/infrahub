"""Copies of the graph a schema store writes, so that a later store of the same schema writes the copy instead."""

from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from infrahub.core.query import QueryType
from infrahub.core.timestamp import Timestamp
from infrahub.database import DatabaseType
from tests.helpers.planner_statistics import refresh_planner_statistics

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator

    from infrahub.database import InfrahubDatabase

PropertyValue = str | int | float | bool

# A copy replaces the time of the store only, so a stored graph that holds any other time is not copied.
TIMESTAMP_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")

FIRST_VERTEX_OUTSIDE_ROOT_AND_BRANCHES_QUERY = """
MATCH (n)
WHERE NOT n:Root AND NOT n:Branch
RETURN elementId(n) AS key
LIMIT 1
"""

STORED_VERTICES_QUERY = """
MATCH (n)
WHERE NOT n:Root AND NOT n:Branch
RETURN elementId(n) AS key, labels(n) AS labels, properties(n) AS properties
"""

STORED_EDGES_QUERY = """
MATCH (source)-[r]->(target)
WHERE NOT ((source:Root OR source:Branch) AND (target:Root OR target:Branch))
RETURN
    elementId(source) AS source,
    source:Root OR source:Branch AS from_root_or_branch,
    elementId(target) AS target,
    target:Root AS to_root,
    target:Branch AS to_branch,
    type(r) AS type,
    properties(r) AS properties
"""

ROOT_QUERY = """
MATCH (root:Root)
RETURN elementId(root) AS key
"""

CREATE_VERTICES_QUERY = """
UNWIND $vertices AS vertex
CREATE (n:$(vertex.labels))
SET n = vertex.properties
RETURN vertex.key AS key, elementId(n) AS created
"""

CREATE_EDGES_QUERY = """
UNWIND $edges AS edge
MATCH (source) WHERE elementId(source) = edge.source
MATCH (target) WHERE elementId(target) = edge.target
CREATE (source)-[r:$(edge.type)]->(target)
SET r = edge.properties
"""


@dataclass(frozen=True)
class CopiedVertex:
    key: str
    labels: list[str]
    properties: dict[str, PropertyValue]


@dataclass(frozen=True)
class CopiedEdge:
    source: str
    target: str | None
    """The key of the copied vertex the edge ends on, or None for the root vertex."""
    type: str
    properties: dict[str, PropertyValue]


@dataclass(frozen=True)
class StoredSchemaCopy:
    stored_at: str
    vertices: list[CopiedVertex]
    edges: list[CopiedEdge]

    async def write(self, db: InfrahubDatabase) -> None:
        """Write the copied vertices and edges, with the current time in place of the time of the store."""
        at = Timestamp().to_string()
        created_rows = await db.execute_query(
            query=CREATE_VERTICES_QUERY,
            params={
                "vertices": [
                    {
                        "key": vertex.key,
                        "labels": vertex.labels,
                        "properties": self._at(properties=vertex.properties, at=at),
                    }
                    for vertex in self.vertices
                ]
            },
            name="write_stored_schema_copy_vertices",
            type=QueryType.WRITE,
        )
        created = {str(row["key"]): str(row["created"]) for row in created_rows}
        root_rows = await db.execute_query(query=ROOT_QUERY, name="read_root_vertex", type=QueryType.READ)
        root = str(root_rows[0]["key"])
        await db.execute_query(
            query=CREATE_EDGES_QUERY,
            params={
                "edges": [
                    {
                        "source": created[edge.source],
                        "target": root if edge.target is None else created[edge.target],
                        "type": edge.type,
                        "properties": self._at(properties=edge.properties, at=at),
                    }
                    for edge in self.edges
                ]
            },
            name="write_stored_schema_copy_edges",
            type=QueryType.WRITE,
        )
        await refresh_planner_statistics(db=db)

    def _at(self, properties: dict[str, PropertyValue], at: str) -> dict[str, PropertyValue]:
        return {name: at if value == self.stored_at else value for name, value in properties.items()}


@dataclass
class StoredSchemaCopies:
    """The graph each schema wrote when it was stored on a graph that held only the root and the branches.

    A schema whose graph cannot be copied exactly is kept as None, so that every later store of it runs.
    """

    copies: dict[str, StoredSchemaCopy | None] = field(default_factory=dict)
    written: int = 0

    async def store(
        self,
        *,
        db: InfrahubDatabase,
        schema_hash: str,
        store: Callable[[Timestamp], Awaitable[None]],
    ) -> None:
        """Store the schema, or write the copy of an earlier store of it."""
        if db.db_type != DatabaseType.NEO4J or not await _holds_only_root_and_branches(db=db):
            await store(Timestamp())
            return

        if schema_hash in self.copies:
            copy = self.copies[schema_hash]
            if copy is None:
                await store(Timestamp())
                return
            await copy.write(db=db)
            self.written += 1
            return

        at = Timestamp()
        await store(at)
        self.copies[schema_hash] = await _read_copy(db=db, stored_at=at.to_string())


@dataclass
class _ActiveCopies:
    copies: StoredSchemaCopies | None = None


_ACTIVE = _ActiveCopies()


@contextmanager
def keep_stored_schema_copies() -> Generator[StoredSchemaCopies]:
    """Keep copies of the stored schemas until the block exits."""
    previous = _ACTIVE.copies
    _ACTIVE.copies = StoredSchemaCopies()
    try:
        yield _ACTIVE.copies
    finally:
        _ACTIVE.copies = previous


def active_stored_schema_copies() -> StoredSchemaCopies | None:
    return _ACTIVE.copies


async def _holds_only_root_and_branches(db: InfrahubDatabase) -> bool:
    rows = await db.execute_query(
        query=FIRST_VERTEX_OUTSIDE_ROOT_AND_BRANCHES_QUERY,
        name="read_vertex_outside_root_and_branches",
        type=QueryType.READ,
    )
    return not rows


def _properties(raw: dict[str, object], stored_at: str) -> dict[str, PropertyValue] | None:
    """Return the properties, or None when one holds a value the copy cannot write back exactly."""
    properties: dict[str, PropertyValue] = {}
    for name, value in raw.items():
        if not isinstance(value, str | int | float | bool):
            return None
        if isinstance(value, str) and TIMESTAMP_PATTERN.match(value) and value != stored_at:
            return None
        properties[name] = value
    return properties


async def _read_copy(db: InfrahubDatabase, stored_at: str) -> StoredSchemaCopy | None:
    vertices: list[CopiedVertex] = []
    for row in await db.execute_query(
        query=STORED_VERTICES_QUERY, name="read_stored_schema_vertices", type=QueryType.READ
    ):
        properties = _properties(raw=dict(row["properties"]), stored_at=stored_at)
        if properties is None:
            return None
        vertices.append(
            CopiedVertex(key=str(row["key"]), labels=[str(label) for label in row["labels"]], properties=properties)
        )

    edges: list[CopiedEdge] = []
    for row in await db.execute_query(query=STORED_EDGES_QUERY, name="read_stored_schema_edges", type=QueryType.READ):
        properties = _properties(raw=dict(row["properties"]), stored_at=stored_at)
        if properties is None or row["from_root_or_branch"] or row["to_branch"]:
            return None
        target = None if row["to_root"] else str(row["target"])
        edges.append(CopiedEdge(source=str(row["source"]), target=target, type=str(row["type"]), properties=properties))

    return StoredSchemaCopy(stored_at=stored_at, vertices=vertices, edges=edges)
