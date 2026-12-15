from __future__ import annotations

from abc import ABC, abstractmethod


class DatabaseDialect(ABC):
    def adapt_transactions(self, query: str, batch_size: str, *, in_transaction: bool = False) -> str:
        clause = f"IN TRANSACTIONS OF {batch_size} ROWS"
        return query.replace(clause, self.transaction_clause(batch_size=batch_size, in_transaction=in_transaction))

    @abstractmethod
    def index_hint(self, variable: str, label: str, prop: str, *, seek: bool = False) -> str: ...

    @abstractmethod
    def transaction_clause(self, batch_size: str, *, in_transaction: bool = False) -> str: ...

    @abstractmethod
    def select_batched_query(self, batched: str, single: str, *, in_transaction: bool = False) -> str: ...

    @abstractmethod
    def select_query(self, neo4j: str, memgraph: str) -> str: ...

    @abstractmethod
    def adapt_index_hints(self, query: str) -> str: ...

    @abstractmethod
    def bound_edge_match(self, pattern: str) -> str: ...

    @abstractmethod
    def relationship_type(self, expression: str) -> str: ...

    @abstractmethod
    def relationship_type_filter(self, variable: str, expression: str) -> str: ...

    @abstractmethod
    def create_property_edges(self, edge_types: list[str], property_updates: str) -> str: ...

    @abstractmethod
    def rollback_query(self, query: str, property_name: str, *, delete: bool) -> str: ...

    @abstractmethod
    def duplicate_node_creation(self, kind_labels: dict[str, list[str]]) -> str: ...

    @abstractmethod
    def create_typed_edge(self, start: str, end: str, expression: str, edge_types: list[str], updates: str) -> str: ...

    @abstractmethod
    def create_typed_edge_returning(
        self, start: str, end: str, source: str, edge_types: list[str], properties: str
    ) -> str: ...
