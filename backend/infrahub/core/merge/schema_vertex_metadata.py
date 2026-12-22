from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.constants import SCHEMA_VERTEX_METADATA_COPY_BATCH_SIZE

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


class SchemaVertexMetadataCopyQuery(Query):
    """Copy `updated_at` and `updated_by` into `previous_updated_at` and `previous_updated_by` on every schema vertex.

    A schema vertex is a vertex of a kind of the internal schema, on any branch, or an attribute or relationship
    vertex of one. The query writes no edge and reads no timestamp, and a second run gives the same result.

    Outside a transaction it writes `batch_size` schema vertices, each with its attribute and relationship vertices,
    in one transaction, so a run that stops part way keeps the vertices already copied.
    """

    name = "schema-vertex-metadata-copy"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(self, batch_size: int, in_transaction: bool, **kwargs: Any) -> None:
        """Build the query.

        Args:
            batch_size: How many schema vertices one transaction writes; not read when `in_transaction` is set.
            in_transaction: Whether the query runs in the transaction of its caller, where it cannot commit batches.

        """
        super().__init__(**kwargs)
        if not in_transaction:
            self.params["batch_size"] = batch_size
        query = """
        MATCH (schema_vertex:%(schema_labels)s)
        CALL (schema_vertex) {
            SET schema_vertex.previous_updated_at = schema_vertex.updated_at,
                schema_vertex.previous_updated_by = schema_vertex.updated_by
            WITH schema_vertex
            MATCH (schema_vertex)-[:HAS_ATTRIBUTE|IS_RELATED]-(field:Attribute|Relationship)
            SET field.previous_updated_at = field.updated_at,
                field.previous_updated_by = field.updated_by
        }%(batches)s
        """ % {
            "schema_labels": "|".join(INTERNAL_SCHEMA_NODE_KINDS),
            "batches": "" if in_transaction else " IN TRANSACTIONS OF $batch_size ROWS",
        }
        self.add_to_query(query)


class SchemaVertexMetadataRepository:
    """Writes the metadata of the schema vertices that a rollback restores."""

    def __init__(self, db: InfrahubDatabase) -> None:
        self.db = db

    async def copy_previous_metadata(self) -> None:
        """Keep the current `updated_at` and `updated_by` of every schema vertex as the values that a rollback restores.

        A schema save stamps a schema vertex without keeping its previous values, so the copy runs before the first
        save of an operation that can be rolled back.
        """
        query = SchemaVertexMetadataCopyQuery(
            batch_size=SCHEMA_VERTEX_METADATA_COPY_BATCH_SIZE, in_transaction=self.db.is_transaction
        )
        await query.execute(db=self.db)
