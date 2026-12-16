"""Generate a schema of many kinds, the nodes of its kinds and a change to stage on it."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.node import Node
from tests.helpers.schema_load import SCHEMA_FILE_VERSION

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.database import InfrahubDatabase

STAGED_BENCHMARK_GENERATED_KIND_COUNT = 1000
"""About ten times the number of kinds of the internal and core schema."""

STAGED_BENCHMARK_ATTRIBUTE_COUNT = 5
STAGED_BENCHMARK_RELATIONSHIP_COUNT = 2
STAGED_BENCHMARK_NODES_PER_KIND = 10

GENERATED_NAMESPACE = "Generated"
CHANGED_ATTRIBUTE_MAX_LENGTH = 200
ADDED_ATTRIBUTE_NAME = "added"
ADDED_ATTRIBUTE_DEFAULT_VALUE = "benchmark"
NODE_CREATION_CONCURRENCY = 5
DELETION_ROWS_PER_QUERY = 200_000
DELETION_ROWS_PER_TRANSACTION = 10_000


@dataclass(frozen=True)
class GeneratedSchema:
    """A schema of `kind_count` node kinds, each with text attributes and relationships to the kinds after it.

    The first attribute of each kind is mandatory. Each relationship is optional, has many peers and is defined on one
    side only.
    """

    kind_count: int = STAGED_BENCHMARK_GENERATED_KIND_COUNT
    attribute_count: int = STAGED_BENCHMARK_ATTRIBUTE_COUNT
    relationship_count: int = STAGED_BENCHMARK_RELATIONSHIP_COUNT
    namespace: str = GENERATED_NAMESPACE

    def __post_init__(self) -> None:
        """Refuse the counts with which two kinds would define a relationship to each other.

        Raises:
            ValueError: When the schema has no attribute, or too few kinds for its relationships.

        """
        if self.attribute_count < 1:
            raise ValueError("A generated kind needs at least one attribute")
        if self.kind_count <= 2 * self.relationship_count:
            raise ValueError("A generated schema needs more than twice as many kinds as relationships of a kind")

    @property
    def kinds(self) -> list[str]:
        return [self.kind(position) for position in range(self.kind_count)]

    @property
    def changed_kind(self) -> str:
        """The kind of which the staged change changes an attribute."""
        return self.kind(0)

    @property
    def extended_kind(self) -> str:
        """The kind to which the staged change adds an attribute."""
        return self.kind(1)

    @property
    def attribute_names(self) -> list[str]:
        return [f"attribute_{position:02d}" for position in range(1, self.attribute_count + 1)]

    def kind(self, position: int) -> str:
        return f"{self.namespace}{self._kind_name(position)}"

    def schema_file(self) -> dict[str, Any]:
        """Return the schema as the file that a schema load submits."""
        return {
            "version": SCHEMA_FILE_VERSION,
            "nodes": [self._definition(position) for position in range(self.kind_count)],
        }

    def staged_schema_file(self) -> dict[str, Any]:
        """Return the file of the schema with a maximum length on an attribute of one kind and a new attribute on another.

        The maximum length runs a validation on the nodes of the first kind, and the new attribute, which has a default
        value, a migration on the nodes of the second.
        """
        schema_file = deepcopy(self.schema_file())
        changed, extended = schema_file["nodes"][0], schema_file["nodes"][1]
        changed["attributes"][0]["max_length"] = CHANGED_ATTRIBUTE_MAX_LENGTH
        extended["attributes"].append(
            {
                "name": ADDED_ATTRIBUTE_NAME,
                "kind": "Text",
                "optional": True,
                "default_value": ADDED_ATTRIBUTE_DEFAULT_VALUE,
            }
        )
        return schema_file

    def node_values(self, name: str) -> dict[str, str]:
        """Return a value for each attribute of a node of a generated kind."""
        return {attribute: f"{name}-{attribute}" for attribute in self.attribute_names}

    def _kind_name(self, position: int) -> str:
        return f"Kind{position:04d}"

    def _definition(self, position: int) -> dict[str, Any]:
        peers = [(position + offset) % self.kind_count for offset in range(1, self.relationship_count + 1)]
        return {
            "name": self._kind_name(position),
            "namespace": self.namespace,
            "include_in_menu": False,
            "attributes": [
                {"name": name, "kind": "Text", "optional": index > 0} for index, name in enumerate(self.attribute_names)
            ],
            "relationships": [
                {
                    "name": f"peer_{offset}",
                    "peer": self.kind(peer),
                    "identifier": f"{self.namespace.lower()}_{position:04d}__{peer:04d}",
                    "cardinality": "many",
                    "optional": True,
                }
                for offset, peer in enumerate(peers, start=1)
            ],
        }


async def create_nodes(*, db: InfrahubDatabase, branch_name: str, kind: str, values: Sequence[dict[str, Any]]) -> None:
    """Create one node of the kind on the branch for each set of attribute values."""
    limit = asyncio.Semaphore(NODE_CREATION_CONCURRENCY)

    async def create_one(node_values: dict[str, Any]) -> None:
        # Each concurrent creation needs a session of its own.
        async with limit, db.start_session() as session:
            node = await Node.init(db=session, schema=kind, branch=branch_name)
            await node.new(db=session, **node_values)
            await node.save(db=session)

    await asyncio.gather(*(create_one(node_values) for node_values in values))


async def create_generated_nodes(
    *,
    db: InfrahubDatabase,
    branch_name: str,
    schema: GeneratedSchema,
    nodes_per_kind: int = STAGED_BENCHMARK_NODES_PER_KIND,
    name_prefix: str = "node",
) -> None:
    """Create `nodes_per_kind` nodes of each kind of the generated schema on the branch, with every attribute set."""
    for kind in schema.kinds:
        await create_nodes(
            db=db,
            branch_name=branch_name,
            kind=kind,
            values=[schema.node_values(f"{name_prefix}-{position}") for position in range(nodes_per_kind)],
        )


async def delete_graph(db: InfrahubDatabase) -> None:
    """Delete every edge, then every vertex of the database, a bounded number in each query and in each transaction.

    The graph of the generated schema has vertices with so many edges that one query that deletes the vertices with
    their edges exceeds the memory of the database or the time that the driver waits for an answer.
    """
    delete_edges = """
    MATCH ()-[e]->()
    WITH e
    LIMIT $rows_per_query
    CALL (e) {
        DELETE e
    } IN TRANSACTIONS OF $rows_per_transaction ROWS
    RETURN count(e) AS nbr_deleted
    """
    delete_vertices = """
    MATCH (n)
    WITH n
    LIMIT $rows_per_query
    CALL (n) {
        DELETE n
    } IN TRANSACTIONS OF $rows_per_transaction ROWS
    RETURN count(n) AS nbr_deleted
    """
    params = {"rows_per_query": DELETION_ROWS_PER_QUERY, "rows_per_transaction": DELETION_ROWS_PER_TRANSACTION}
    for query in (delete_edges, delete_vertices):
        nbr_deleted = DELETION_ROWS_PER_QUERY
        while nbr_deleted == DELETION_ROWS_PER_QUERY:
            [record] = await db.execute_query(query=query, params=params, name="benchmark_delete_graph")
            nbr_deleted = int(record["nbr_deleted"])
