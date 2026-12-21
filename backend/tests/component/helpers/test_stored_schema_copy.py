from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core import registry
from infrahub.core.initialization import create_default_branch, create_global_branch, create_root_node
from infrahub.core.query import QueryType
from infrahub.core.utils import delete_all_nodes
from tests.helpers.schema_load import store_default_branch_schema
from tests.helpers.stored_schema_copy import keep_stored_schema_copies

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

TIMESTAMP_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
STORE_TIME = "<time of the store>"

PropertiesKey = frozenset[tuple[str, str]]
VertexKey = tuple[tuple[str, ...], PropertiesKey]
EdgeKey = tuple[str, VertexKey, VertexKey, PropertiesKey]

VERTICES_QUERY = """
MATCH (n)
RETURN elementId(n) AS id, labels(n) AS labels, properties(n) AS properties
"""

EDGES_QUERY = """
MATCH (a)-[r]->(b)
RETURN elementId(a) AS source, elementId(b) AS target, type(r) AS type, properties(r) AS properties
"""


@dataclass(frozen=True)
class GraphContent:
    """The vertices and edges of the graph by content, with the times of the schema store replaced by one marker."""

    vertices: Counter[VertexKey]
    edges: Counter[EdgeKey]
    times: set[str]


def _key(labels: list[str], properties: dict[str, object], times: set[str]) -> VertexKey:
    if "Root" in labels or "Branch" in labels:
        return (tuple(sorted(labels)), frozenset({("name", str(properties.get("name")))}))
    return (tuple(sorted(labels)), _normalized(properties=properties, times=times))


def _normalized(properties: dict[str, object], times: set[str]) -> PropertiesKey:
    return frozenset(
        (
            name,
            STORE_TIME if isinstance(value, str) and TIMESTAMP_PATTERN.match(value) and value in times else repr(value),
        )
        for name, value in properties.items()
    )


async def _graph_content(db: InfrahubDatabase) -> GraphContent:
    vertex_rows = await db.execute_query(query=VERTICES_QUERY, type=QueryType.READ)
    edge_rows = await db.execute_query(query=EDGES_QUERY, type=QueryType.READ)
    times = {
        str(value)
        for row in vertex_rows
        if "Root" not in row["labels"] and "Branch" not in row["labels"]
        for value in dict(row["properties"]).values()
        if isinstance(value, str) and TIMESTAMP_PATTERN.match(value)
    }
    keys = {
        str(row["id"]): _key(labels=list(row["labels"]), properties=dict(row["properties"]), times=times)
        for row in vertex_rows
    }
    return GraphContent(
        vertices=Counter(keys.values()),
        edges=Counter(
            (
                str(row["type"]),
                keys[str(row["source"])],
                keys[str(row["target"])],
                _normalized(properties=dict(row["properties"]), times=times),
            )
            for row in edge_rows
        ),
        times=times,
    )


async def _vertex_labels(db: InfrahubDatabase) -> Counter[tuple[str, ...]]:
    rows = await db.execute_query(query=VERTICES_QUERY, type=QueryType.READ)
    return Counter(tuple(sorted(row["labels"])) for row in rows)


async def _recreate_root_and_branches(db: InfrahubDatabase, registered: SchemaBranch) -> Branch:
    await delete_all_nodes(db=db)
    await create_root_node(db=db)
    default_branch = await create_default_branch(db=db)
    await create_global_branch(db=db)
    registry.schema.set_schema_branch(name=default_branch.name, schema=registered.duplicate())
    return default_branch


class TestStoredSchemaCopy:
    async def test_copy_writes_the_graph_of_the_first_store_at_the_time_of_the_copy(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
    ) -> None:
        registered = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
        with keep_stored_schema_copies() as copies:
            await store_default_branch_schema(db=db, default_branch=default_branch)
            stored = await _graph_content(db=db)
            stored_hash = registry.schema.get_schema_branch(name=default_branch.name).get_hash()

            default_branch = await _recreate_root_and_branches(db=db, registered=registered)
            await store_default_branch_schema(db=db, default_branch=default_branch)
            copied = await _graph_content(db=db)

        assert copies.written == 1
        assert len(stored.times) == 1
        assert len(copied.times) == 1
        assert copied.times.pop() > stored.times.pop()
        assert copied.vertices == stored.vertices
        assert copied.edges == stored.edges
        assert registry.schema.get_schema_branch(name=default_branch.name).get_hash() == stored_hash
        read_back = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
        assert read_back.get_hash() == stored_hash

    async def test_store_runs_when_the_graph_holds_more_than_the_root_and_the_branches(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
    ) -> None:
        registered = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
        with keep_stored_schema_copies() as copies:
            await store_default_branch_schema(db=db, default_branch=default_branch)
            stored_labels = await _vertex_labels(db=db)

            default_branch = await _recreate_root_and_branches(db=db, registered=registered)
            await db.execute_query(query="CREATE (:Unrelated {name: 'unrelated'})", type=QueryType.WRITE)
            await store_default_branch_schema(db=db, default_branch=default_branch)
            labels = await _vertex_labels(db=db)

        assert copies.written == 0
        assert labels == stored_labels + Counter({("Unrelated",): 1})
