from __future__ import annotations

# ruff: noqa: ARG002
from .base import DatabaseDialect


class Neo4jDialect(DatabaseDialect):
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
