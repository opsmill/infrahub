from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pydantic import BaseModel

    from infrahub.constants.database import Neo4jRuntime
    from infrahub.core.graph.constraints import ConstraintManagerBase
    from infrahub.database import InfrahubDatabase
    from infrahub.database.index import IndexManagerBase


class DatabaseDialect(ABC):
    @property
    @abstractmethod
    def supports_server_information(self) -> bool: ...

    @abstractmethod
    async def configure(self, db: InfrahubDatabase) -> None: ...

    @abstractmethod
    def prepare_query(
        self,
        query: str,
        runtime: Neo4jRuntime,
        query_runtime: Neo4jRuntime | None,
        *,
        profile_memory: bool,
        is_read: bool,
        in_transaction: bool,
    ) -> tuple[str, Neo4jRuntime]: ...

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

    @abstractmethod
    def list_projection(self, items: str, expression: str) -> str: ...

    @abstractmethod
    def uuid_generation(self, node_label: str, node_attr: str, index: int) -> str: ...

    @abstractmethod
    def id_function_name(self) -> str: ...

    @abstractmethod
    def database_id(self, db_id: str | int) -> str | int: ...

    @abstractmethod
    def index_manager(self, db: InfrahubDatabase) -> IndexManagerBase: ...

    @abstractmethod
    def constraint_manager(
        self, db: InfrahubDatabase, schema: dict[str, dict[str, type[BaseModel]]]
    ) -> ConstraintManagerBase: ...
