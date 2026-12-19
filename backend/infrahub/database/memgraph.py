from __future__ import annotations

from infrahub.constants.database import EntityType, IndexType

from .index import IndexInfo, IndexItem, IndexManagerBase


class IndexNodeMemgraph(IndexItem):
    def get_add_query(self) -> str:
        properties_str = ", ".join(self.properties)
        return f"CREATE INDEX ON :{self.label}({properties_str})"

    def get_drop_query(self) -> str:
        properties_str = ", ".join(self.properties)
        return f"DROP INDEX ON :{self.label}({properties_str})"


class IndexManagerMemgraph(IndexManagerBase):
    def init(self, nodes: list[IndexItem], rels: list[IndexItem]) -> None:  # noqa: ARG002
        self.nodes = [IndexNodeMemgraph(**item.model_dump()) for item in nodes]
        # Memgraph 3.14.0 returns wrong results for some reads when an edge property index exists: it ignored the vertex
        # that a subquery imports with an index on `to`, and it kept an ended `IS_RESERVED` edge with indexes on
        # `from` and `branch`. So no edge index is created.
        self.rels = []
        self.initialized = True

    async def add(self) -> None:
        # Memgraph does not allow an index in a transaction, and a session keeps the database object free of an open one
        async with self.db.start_session() as session_db:
            for item in self.items:
                await session_db.execute_query(query=item.get_add_query(), params={}, name="index_add")

    async def drop(self) -> None:
        async with self.db.start_session() as session_db:
            for item in self.items:
                await session_db.execute_query(query=item.get_drop_query(), params={}, name="index_drop")

    async def list(self) -> list[IndexInfo]:
        query = "SHOW INDEX INFO"
        records = await self.db.execute_query(query=query, params={}, name="index_show")
        results = []
        for record in records:
            if not record["label"]:
                continue
            results.append(
                IndexInfo(
                    name="n/a",
                    label=record["label"],
                    properties=record["property"] if isinstance(record["property"], list) else [record["property"]],
                    type=IndexType.NOT_APPLICABLE,
                    entity_type=EntityType.RELATIONSHIP if record["index type"].startswith("edge") else EntityType.NODE,
                )
            )

        return results
