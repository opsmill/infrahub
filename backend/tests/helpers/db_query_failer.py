from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self

from neo4j.exceptions import ClientError, DatabaseError

from infrahub.database import InfrahubDatabase, InfrahubDatabaseMode

if TYPE_CHECKING:
    from neo4j import AsyncResult, Record

    from infrahub.core.query import QueryType


class InjectedQueryError(Exception):
    """Raised in place of a query the failing database was told to fail."""


class FailingQueryInfrahubDatabase(InfrahubDatabase):
    """Database that raises instead of running the queries with the given names."""

    def __init__(self, failing_query_names: frozenset[str] = frozenset(), **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.failing_query_names = failing_query_names

    @classmethod
    def from_db(cls, db: InfrahubDatabase, failing_query_names: set[str], **kwargs: Any) -> Self:
        """Build a failing database on the driver of an existing one; `kwargs` go to the constructor of the class."""
        return cls(
            mode=InfrahubDatabaseMode.DRIVER,
            driver=db._driver,
            db_type=db.db_type,
            default_neo4j_runtime=db.default_neo4j_runtime,
            queries_names_to_config=db.queries_names_to_config,
            failing_query_names=frozenset(failing_query_names),
            **kwargs,
        )

    def get_context(self) -> dict[str, Any]:
        ctx = super().get_context()
        ctx["failing_query_names"] = self.failing_query_names
        return ctx

    async def execute_query_with_metadata(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        name: str = "undefined",
        context: dict[str, str] | None = None,
        type: QueryType | None = None,
        timeout_seconds: float | None = None,
    ) -> tuple[list[Record], dict[str, Any]]:
        if name in self.failing_query_names:
            raise InjectedQueryError(f"Query '{name}' failed on purpose")
        return await super().execute_query_with_metadata(
            query=query, params=params, name=name, context=context, type=type, timeout_seconds=timeout_seconds
        )


class StoppingQueryInfrahubDatabase(FailingQueryInfrahubDatabase):
    """Database that runs a number of queries, then raises instead of running each later one, as when its worker stops."""

    def __init__(self, nbr_queries_before_the_stop: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.nbr_queries_left = nbr_queries_before_the_stop

    @classmethod
    def after_queries(cls, db: InfrahubDatabase, nbr_queries: int) -> StoppingQueryInfrahubDatabase:
        """Build a stopping database on the driver of an existing one."""
        return cls.from_db(db=db, failing_query_names=set(), nbr_queries_before_the_stop=nbr_queries)

    def get_context(self) -> dict[str, Any]:
        ctx = super().get_context()
        ctx["nbr_queries_before_the_stop"] = self.nbr_queries_left
        return ctx

    async def execute_query_with_metadata(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        name: str = "undefined",
        context: dict[str, str] | None = None,
        type: QueryType | None = None,
        timeout_seconds: float | None = None,
    ) -> tuple[list[Record], dict[str, Any]]:
        if self.nbr_queries_left == 0:
            raise InjectedQueryError(f"The database stopped before query '{name}'")
        self.nbr_queries_left -= 1
        return await super().execute_query_with_metadata(
            query=query, params=params, name=name, context=context, type=type, timeout_seconds=timeout_seconds
        )


class DatabaseErrorQueryInfrahubDatabase(FailingQueryInfrahubDatabase):
    """Database that raises an error of the Neo4j driver, with the given message, instead of running the queries with the given names."""

    def __init__(self, error_message: str = "", **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.error_message = error_message

    @classmethod
    def with_message(
        cls, db: InfrahubDatabase, failing_query_names: set[str], error_message: str
    ) -> DatabaseErrorQueryInfrahubDatabase:
        """Build a failing database on the driver of an existing one."""
        return cls.from_db(db=db, failing_query_names=failing_query_names, error_message=error_message)

    def get_context(self) -> dict[str, Any]:
        ctx = super().get_context()
        ctx["error_message"] = self.error_message
        return ctx

    async def execute_query_with_metadata(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        name: str = "undefined",
        context: dict[str, str] | None = None,
        type: QueryType | None = None,
        timeout_seconds: float | None = None,
    ) -> tuple[list[Record], dict[str, Any]]:
        if name in self.failing_query_names:
            raise DatabaseError(self.error_message)
        return await InfrahubDatabase.execute_query_with_metadata(
            self, query=query, params=params, name=name, context=context, type=type, timeout_seconds=timeout_seconds
        )


class TimingOutQueryInfrahubDatabase(FailingQueryInfrahubDatabase):
    """Simulate a server timeout only when the selected query has the telemetry's 60-second budget."""

    async def execute_query_with_metadata(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        name: str = "undefined",
        context: dict[str, str] | None = None,
        type: QueryType | None = None,
        timeout_seconds: float | None = None,
    ) -> tuple[list[Record], dict[str, Any]]:
        return await InfrahubDatabase.execute_query_with_metadata(
            self, query=query, params=params, name=name, context=context, type=type, timeout_seconds=timeout_seconds
        )

    async def run_query(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        name: str | None = "undefined",
        timeout_seconds: float | None = None,
    ) -> AsyncResult:
        if name in self.failing_query_names and timeout_seconds == 60:
            error = ClientError("Query exceeded its execution time budget")
            error._neo4j_code = "Neo.ClientError.Transaction.TransactionTimedOut"
            raise error
        return await super().run_query(query=query, params=params, name=name, timeout_seconds=timeout_seconds)
