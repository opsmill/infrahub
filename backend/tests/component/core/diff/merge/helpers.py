from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.database import InfrahubDatabase, InfrahubDatabaseMode

if TYPE_CHECKING:
    from neo4j import Record

    from infrahub.core.query import QueryType


class ParamsRecordingInfrahubDatabase(InfrahubDatabase):
    """Database that records the parameters of each query it executes, in order, keyed by query name."""

    def __init__(self, recorded_params: dict[str, list[dict[str, Any]]] | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        # shared by reference so the parameters recorded by derived session and transaction instances land here
        self.recorded_params: dict[str, list[dict[str, Any]]] = recorded_params if recorded_params is not None else {}

    @classmethod
    def from_db(cls, db: InfrahubDatabase) -> ParamsRecordingInfrahubDatabase:
        """Build a recording database on the driver of an existing one."""
        return cls(
            mode=InfrahubDatabaseMode.DRIVER,
            driver=db._driver,
            db_type=db.db_type,
            default_neo4j_runtime=db.default_neo4j_runtime,
            queries_names_to_config=db.queries_names_to_config,
        )

    def get_context(self) -> dict[str, Any]:
        ctx = super().get_context()
        ctx["recorded_params"] = self.recorded_params
        return ctx

    def params_for(self, name: str) -> list[dict[str, Any]]:
        return self.recorded_params.get(name, [])

    async def execute_query_with_metadata(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        name: str = "undefined",
        context: dict[str, str] | None = None,
        type: QueryType | None = None,
        timeout_seconds: float | None = None,
    ) -> tuple[list[Record], dict[str, Any]]:
        self.recorded_params.setdefault(name, []).append(dict(params or {}))
        return await super().execute_query_with_metadata(
            query=query, params=params, name=name, context=context, type=type, timeout_seconds=timeout_seconds
        )
