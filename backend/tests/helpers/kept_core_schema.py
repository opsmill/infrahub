"""Keep the core schema that a test worker stored, so that its later tests do not store it again.

Storing the core schema takes 15 seconds or more. The first test of a worker that needs it stored writes it as
before, and its vertices then stay in the graph. While no test uses them, they belong to a root vertex of their
own, so a query that starts from the root of the graph does not find them.

A query that reads every vertex, or every vertex with a label, still finds the kept vertices. A module that tests
such a query has to run without them.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

from infrahub.core import registry
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.timestamp import Timestamp
from infrahub.core.utils import delete_all_nodes
from infrahub.database import DatabaseType
from tests.helpers.schema_cache import copy_processed_core_schema_branch

if TYPE_CHECKING:
    from collections.abc import Generator

    from neo4j import Record

    from infrahub.core.branch import Branch
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

QUERY_NAME = "kept_core_schema"
DELETE_BATCH_SIZE = 5000


@dataclass(frozen=True)
class VertexState:
    labels: frozenset[str]
    properties: dict[str, Any]


@dataclass(frozen=True)
class GraphState:
    """What the kept vertices and the edges between them look like when no test uses them."""

    vertices: dict[str, VertexState]
    edges: list[tuple[Any, ...]]


@dataclass(frozen=True)
class StoredSchema:
    """The kinds of the kept schema, with the IDs that the database gave them."""

    kinds: dict[str, MainSchemaTypes]
    stored_at: str
    root_edges: int
    graph: GraphState


def _kind_names(schema: SchemaBranch) -> list[str]:
    return schema.node_names + schema.generic_names_without_templates


class KeptCoreSchema:
    def __init__(self) -> None:
        self.enabled = False
        self._stored: StoredSchema | None = None
        self._in_use = False
        self._core_hashes: dict[str, str] = {}

    @property
    def is_stored(self) -> bool:
        return self._stored is not None

    async def provide(
        self,
        *,
        manager: SchemaManager,
        schema: SchemaBranch,
        db: InfrahubDatabase,
        branch: Branch | str,
        at: Timestamp | None,
    ) -> list[str] | None:
        """Make the kept core schema part of the graph and give its IDs to the core kinds of `schema`.

        Returns:
            The kinds of `schema` that differ from the kept schema and still have to be stored, or None when the
            kept schema cannot be used and the caller has to store all of `schema`.

        """
        if not self.enabled or self._in_use or db.is_transaction or db.db_type is not DatabaseType.NEO4J:
            return None
        if schema.name != registry.default_branch:
            return None

        if not self._core_hashes:
            core_schema = copy_processed_core_schema_branch(branch_name=schema.name)
            self._core_hashes = {
                kind: core_schema.get(name=kind, duplicate=False).get_hash() for kind in _kind_names(core_schema)
            }
        kinds = _kind_names(schema)
        if not self._core_hashes.keys() <= set(kinds):
            return None
        different_kinds = [
            kind for kind in kinds if schema.get(name=kind, duplicate=False).get_hash() != self._core_hashes.get(kind)
        ]

        if self._stored is None:
            self._stored = await self._store(db=db, branch=branch, branch_name=schema.name, at=at)
        elif not await self._attach(stored=self._stored, db=db):
            self._stored = None
        if self._stored is None:
            return None

        self._in_use = True
        for kind, stored_kind in self._stored.kinds.items():
            if kind not in different_kinds:
                schema.set(name=kind, schema=stored_kind.duplicate())
                manager.set(name=kind, schema=stored_kind.duplicate(), branch=schema.name)
        return different_kinds

    async def empty_database(self, *, db: InfrahubDatabase) -> None:
        """Delete everything except the kept schema, and undo what the last test changed in it."""
        if self._stored is None:
            await delete_all_nodes(db=db)
            return

        await self._delete_vertices(db=db, condition="WHERE NOT n:KeptCoreSchema")
        if not self._in_use:
            return
        if not await self._restore(stored=self._stored, db=db):
            await self.discard(db=db)
        # Only a finished restore ends the use, so that a failed one is tried again.
        self._in_use = False

    async def discard(self, *, db: InfrahubDatabase) -> None:
        self._stored = None
        self._in_use = False
        await delete_all_nodes(db=db)

    async def _store(
        self, *, db: InfrahubDatabase, branch: Branch | str, branch_name: str, at: Timestamp | None
    ) -> StoredSchema | None:
        others = await self._query(
            db=db, query="MATCH (n) WHERE NOT n:Root AND NOT n:Branch AND NOT n:NoOwner RETURN count(n) AS total"
        )
        if others[0]["total"]:
            return None

        core_schema = copy_processed_core_schema_branch(branch_name=branch_name)
        # A manager of its own, because storing a schema replaces the kinds that the manager holds for the branch.
        manager = SchemaManager()
        manager.set_schema_branch(name=branch_name, schema=core_schema)
        # Before the time of the test's own write, which has to find the core kinds and is told apart by its time.
        stored_at = Timestamp(at).subtract(microseconds=1)
        self.enabled = False
        try:
            await manager.load_schema_to_db(schema=core_schema, db=db, branch=branch, at=stored_at)
        finally:
            self.enabled = True
        await self._query(
            db=db, query="MATCH (n) WHERE NOT n:Root AND NOT n:Branch AND NOT n:NoOwner SET n:KeptCoreSchema"
        )
        root_edges = await self._query(
            db=db,
            query="""
            CREATE (kept_root:KeptRoot:KeptCoreSchema)
            WITH kept_root
            MATCH (n:KeptCoreSchema)-[e:IS_PART_OF]->(:Root)
            CREATE (n)-[kept:IS_PART_OF]->(kept_root)
            SET kept = properties(e)
            RETURN count(kept) AS total
            """,
        )
        return StoredSchema(
            kinds={kind: core_schema.get(name=kind, duplicate=False) for kind in _kind_names(core_schema)},
            stored_at=stored_at.to_string(),
            root_edges=root_edges[0]["total"],
            graph=await self._read_graph(db=db),
        )

    async def _attach(self, *, stored: StoredSchema, db: InfrahubDatabase) -> bool:
        attached = await self._query(
            db=db,
            query="""
            MATCH (root:Root)
            MATCH (n:KeptCoreSchema)-[kept:IS_PART_OF]->(:KeptRoot)
            CREATE (n)-[e:IS_PART_OF]->(root)
            SET e = properties(kept)
            RETURN count(e) AS total
            """,
        )
        return attached[0]["total"] == stored.root_edges

    async def _restore(self, *, stored: StoredSchema, db: InfrahubDatabase) -> bool:
        await self._query(
            db=db,
            query="MATCH (:KeptCoreSchema)-[e]->(:KeptCoreSchema) WHERE e.from <> $stored_at DELETE e",
            params={"stored_at": stored.stored_at},
        )
        await self._query(
            db=db,
            query="""
            MATCH (:KeptCoreSchema)-[e]->(:KeptCoreSchema)
            WHERE e.to IS NOT NULL
            REMOVE e.to, e.to_user_id
            """,
        )
        graph = await self._read_graph(db=db)
        changed = [
            {"id": vertex_id, "properties": state.properties}
            for vertex_id, state in stored.graph.vertices.items()
            if graph.vertices.get(vertex_id) != state
        ]
        if changed:
            await self._query(
                db=db,
                query="UNWIND $changed AS vertex MATCH (n) WHERE elementId(n) = vertex.id SET n = vertex.properties",
                params={"changed": changed},
            )
            graph = await self._read_graph(db=db)
        return graph == stored.graph

    async def _read_graph(self, *, db: InfrahubDatabase) -> GraphState:
        vertices = await self._query(
            db=db,
            query="MATCH (n:KeptCoreSchema) RETURN elementId(n) AS id, labels(n) AS labels, properties(n) AS properties",
        )
        edges = await self._query(
            db=db,
            query="""
            MATCH (:KeptCoreSchema)-[e]->(:KeptCoreSchema)
            RETURN type(e) AS type, e.branch AS branch, e.branch_level AS branch_level, e.status AS status,
                e.from AS from, e.to AS to, e.from_user_id AS from_user_id, count(e) AS total
            ORDER BY type, branch, branch_level, status, from, to, from_user_id
            """,
        )
        return GraphState(
            vertices={
                row["id"]: VertexState(labels=frozenset(row["labels"]), properties=dict(row["properties"]))
                for row in vertices
            },
            edges=[tuple(row.values()) for row in edges],
        )

    async def _delete_vertices(self, *, db: InfrahubDatabase, condition: str) -> None:
        if db.is_transaction:
            await self._query(db=db, query=f"MATCH (n) {condition} DETACH DELETE n")
            return
        await self._query(
            db=db,
            query=f"MATCH (n) {condition} CALL (n) {{ DETACH DELETE n }} IN TRANSACTIONS OF $batch_size ROWS",
            params={"batch_size": DELETE_BATCH_SIZE},
        )

    async def _query(self, *, db: InfrahubDatabase, query: str, params: dict[str, Any] | None = None) -> list[Record]:
        return await db.execute_query(query=query, params=params, name=QUERY_NAME)


KEPT_CORE_SCHEMA = KeptCoreSchema()


@contextmanager
def core_schema_kept_between_tests() -> Generator[None]:
    """Use the kept core schema for each full write of a schema that contains the core schema."""
    write_schema = SchemaManager.load_schema_to_db

    async def write_what_is_not_kept(
        self: SchemaManager,
        schema: SchemaBranch,
        db: InfrahubDatabase,
        branch: Branch | str | None = None,
        limit: list[str] | None = None,
        user_id: str = SYSTEM_USER_ID,
        at: Timestamp | None = None,
    ) -> None:
        different_kinds = None
        if limit is None and branch is not None and user_id == SYSTEM_USER_ID:
            different_kinds = await KEPT_CORE_SCHEMA.provide(manager=self, schema=schema, db=db, branch=branch, at=at)
        if different_kinds is None:
            await write_schema(self, schema=schema, db=db, branch=branch, limit=limit, user_id=user_id, at=at)
        elif different_kinds:
            await write_schema(self, schema=schema, db=db, branch=branch, limit=different_kinds, user_id=user_id, at=at)

    KEPT_CORE_SCHEMA.enabled = True
    try:
        with patch.object(SchemaManager, "load_schema_to_db", write_what_is_not_kept):
            yield
    finally:
        KEPT_CORE_SCHEMA.enabled = False
