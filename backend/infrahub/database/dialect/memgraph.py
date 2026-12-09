from __future__ import annotations

# ruff: noqa: ARG002
from typing import TYPE_CHECKING

from infrahub.core.graph.constraints import ConstraintManagerMemgraph
from infrahub.database.memgraph import IndexManagerMemgraph

from .base import DatabaseDialect

if TYPE_CHECKING:
    from pydantic import BaseModel

    from infrahub.constants.database import Neo4jRuntime
    from infrahub.core.graph.constraints import ConstraintManagerBase
    from infrahub.database import InfrahubDatabase
    from infrahub.database.index import IndexManagerBase


class MemgraphDialect(DatabaseDialect):
    @property
    def supports_server_information(self) -> bool:
        return False

    async def configure(self, db: InfrahubDatabase) -> None:
        session = await db.session()
        await session.run(query="SET DATABASE SETTING 'log.level' TO 'INFO'")
        await session.run(query="SET DATABASE SETTING 'log.to_stderr' TO 'true'")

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
        return query, runtime

    def index_hint(self, variable: str, label: str, prop: str, *, seek: bool = False) -> str:
        return ""

    def transaction_clause(self, batch_size: str, *, in_transaction: bool = False) -> str:
        return ""

    def select_batched_query(self, batched: str, single: str, *, in_transaction: bool = False) -> str:
        return single

    def select_query(self, neo4j: str, memgraph: str) -> str:
        return memgraph

    def adapt_index_hints(self, query: str) -> str:
        return "\n".join(line for line in query.splitlines() if not line.strip().startswith("USING INDEX "))

    def bound_edge_match(self, pattern: str) -> str:
        return ""

    def relationship_type(self, expression: str) -> str:
        return ""

    def relationship_type_filter(self, variable: str, expression: str) -> str:
        return f"type({variable}) = {expression} AND"

    def create_property_edges(self, edge_types: list[str], property_updates: str) -> str:
        return "\n".join(
            f"FOREACH (_ IN CASE WHEN edge_type = '{edge_type}' THEN [1] ELSE [] END |\n"
            f"CREATE (field)-[new_e:{edge_type}]->(child)\n{property_updates}\n)"
            for edge_type in edge_types
        )

    def rollback_query(self, query: str, property_name: str, *, delete: bool) -> str:
        operation = (
            """UNWIND edges AS edge
DELETE edge
WITH endpoints
UNWIND endpoints AS endpoint
WITH DISTINCT endpoint
WHERE NOT exists((endpoint)--())
DELETE endpoint"""
            if delete
            else "UNWIND edges AS edge\nSET edge.to = NULL, edge.to_user_id = NULL"
        )
        return f"""
UNWIND $rollback_branches AS rollback_branch
MATCH (src)-[edge {{branch: rollback_branch.name}}]->(dst)
WHERE (rollback_branch.exact AND edge.{property_name} IN $ats)
   OR (NOT rollback_branch.exact AND edge.{property_name} >= $earliest_at)
WITH collect(DISTINCT edge) AS edges, collect(DISTINCT src) + collect(DISTINCT dst) AS endpoints
CALL (endpoints) {{
    UNWIND endpoints AS endpoint
    OPTIONAL MATCH (endpoint:Attribute|Relationship)-[:HAS_ATTRIBUTE|IS_RELATED]-(owner:Node)
    WHERE owner.updated_at IN $ats
    UNWIND [endpoint, owner] AS restore_vertex
    WITH DISTINCT restore_vertex
    WHERE restore_vertex.updated_at IN $ats
    SET restore_vertex.updated_at = restore_vertex.previous_updated_at,
        restore_vertex.updated_by = restore_vertex.previous_updated_by
    SET restore_vertex.previous_updated_at = NULL, restore_vertex.previous_updated_by = NULL
}}
WITH edges, endpoints
{operation}
"""

    def duplicate_node_creation(self, kind_labels: dict[str, list[str]]) -> str:
        branches = []
        for index, labels in enumerate(kind_labels.values()):
            escaped_labels = ":".join(f"`{label.replace('`', '``')}`" for label in sorted(set(labels)))
            branches.append(
                f"""
                WITH active_node, target
                WHERE active_node.kind = $duplicate_kind_{index}
                CREATE (new_node:Node:{escaped_labels} {{
                    uuid: active_node.uuid, kind: target.new_kind,
                    namespace: target.new_namespace, branch_support: target.new_branch_support
                }})
                RETURN new_node
                """
            )
        return "CALL (active_node, target) {\n" + "\nUNION ALL\n".join(branches) + "\n}"

    def create_typed_edge(self, start: str, end: str, expression: str, edge_types: list[str], updates: str) -> str:
        return "\n".join(
            f"FOREACH (_ IN CASE WHEN {expression} = '{edge_type}' THEN [1] ELSE [] END |\n"
            f"CREATE ({start})-[new_edge:{edge_type}]->({end})\n{updates}\n)"
            for edge_type in edge_types
        )

    def create_typed_edge_returning(
        self, start: str, end: str, source: str, edge_types: list[str], properties: str
    ) -> str:
        branches = [
            f"WITH {start}, {end}, {source} WHERE type({source}) = '{edge_type}'\n"
            f"CREATE ({start})-[new_edge:{edge_type} {properties}]->({end}) RETURN new_edge"
            for edge_type in edge_types
        ]
        return f"CALL ({start}, {end}, {source}) {{\n" + "\nUNION ALL\n".join(branches) + "\n}"

    def list_projection(self, items: str, expression: str) -> str:
        return f"extract(i in {items} | {expression})"

    def uuid_generation(self, node_label: str, node_attr: str, index: int) -> str:
        return f"""
            CALL uuid_generator.get() YIELD uuid AS uuid{index}
            SET {node_label}.{node_attr} = uuid{index}
            """

    def id_function_name(self) -> str:
        return "ID"

    def database_id(self, db_id: str | int) -> str | int:
        try:
            return int(db_id)
        except ValueError:
            return db_id

    def index_manager(self, db: InfrahubDatabase) -> IndexManagerBase:
        return IndexManagerMemgraph(db=db)

    def constraint_manager(
        self, db: InfrahubDatabase, schema: dict[str, dict[str, type[BaseModel]]]
    ) -> ConstraintManagerBase:
        return ConstraintManagerMemgraph.from_graph_schema(db=db, schema=schema)
