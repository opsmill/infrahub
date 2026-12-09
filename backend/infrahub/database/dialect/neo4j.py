from __future__ import annotations

# ruff: noqa: ARG002
from typing import TYPE_CHECKING

from infrahub.constants.database import Neo4jRuntime
from infrahub.core.graph.constraints import ConstraintManagerNeo4j
from infrahub.database.neo4j import IndexManagerNeo4j

from .base import DatabaseDialect

if TYPE_CHECKING:
    from pydantic import BaseModel

    from infrahub.core.graph.constraints import ConstraintManagerBase
    from infrahub.database import InfrahubDatabase
    from infrahub.database.index import IndexManagerBase


class Neo4jDialect(DatabaseDialect):
    @property
    def supports_server_information(self) -> bool:
        return True

    async def configure(self, db: InfrahubDatabase) -> None:
        return None

    def prepare_query(
        self,
        query: str,
        runtime: Neo4jRuntime,
        query_runtime: Neo4jRuntime | None,
        *,
        profile_memory: bool,
        is_read: bool,
        in_transaction: bool,
    ) -> tuple[str, Neo4jRuntime]:
        if query_runtime and query_runtime not in {Neo4jRuntime.DEFAULT, Neo4jRuntime.UNDEFINED}:
            runtime = query_runtime
        if (
            is_read
            and runtime not in {Neo4jRuntime.DEFAULT, Neo4jRuntime.UNDEFINED}
            and not (in_transaction and runtime == Neo4jRuntime.PARALLEL)
        ):
            query = f"CYPHER runtime = {runtime.value}\n" + query
        else:
            runtime = Neo4jRuntime.DEFAULT
        if profile_memory:
            query = "PROFILE\n" + query
        return query, runtime

    def index_hint(self, variable: str, label: str, prop: str, *, seek: bool = False) -> str:
        return f"USING INDEX{' SEEK' if seek else ''} {variable}:{label}({prop})"

    def transaction_clause(self, batch_size: str, *, in_transaction: bool = False) -> str:
        return "" if in_transaction else f"IN TRANSACTIONS OF {batch_size} ROWS"

    def select_batched_query(self, batched: str, single: str, *, in_transaction: bool = False) -> str:
        return single if in_transaction else batched

    def select_query(self, neo4j: str, memgraph: str) -> str:
        return neo4j

    def adapt_index_hints(self, query: str) -> str:
        return query

    def bound_edge_match(self, pattern: str) -> str:
        return f"MATCH {pattern}"

    def relationship_type(self, expression: str) -> str:
        return f":$({expression})"

    def relationship_type_filter(self, variable: str, expression: str) -> str:
        return ""

    def create_property_edges(self, edge_types: list[str], property_updates: str) -> str:
        return "CREATE (field)-[new_e:$(edge_type)]->(child)\n" + property_updates

    def rollback_query(self, query: str, property_name: str, *, delete: bool) -> str:
        return query

    def duplicate_node_creation(self, kind_labels: dict[str, list[str]]) -> str:
        return """
        CREATE (new_node:Node:$(target.new_labels) {
            uuid: active_node.uuid, kind: target.new_kind,
            namespace: target.new_namespace, branch_support: target.new_branch_support
        })
        """

    def create_typed_edge(self, start: str, end: str, expression: str, edge_types: list[str], updates: str) -> str:
        return f"CREATE ({start})-[new_edge:$({expression})]->({end})\n{updates}"

    def create_typed_edge_returning(
        self, start: str, end: str, source: str, edge_types: list[str], properties: str
    ) -> str:
        return f"CREATE ({start})-[new_edge:$(type({source})) {properties}]->({end})"

    def list_projection(self, items: str, expression: str) -> str:
        return f"[i IN {items} | {expression}]"

    def uuid_generation(self, node_label: str, node_attr: str, index: int) -> str:
        return f"SET {node_label}.{node_attr} = randomUUID()"

    def id_function_name(self) -> str:
        return "elementId"

    def database_id(self, db_id: str | int) -> str | int:
        return db_id

    def index_manager(self, db: InfrahubDatabase) -> IndexManagerBase:
        return IndexManagerNeo4j(db=db)

    def constraint_manager(
        self, db: InfrahubDatabase, schema: dict[str, dict[str, type[BaseModel]]]
    ) -> ConstraintManagerBase:
        return ConstraintManagerNeo4j.from_graph_schema(db=db, schema=schema)
