from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sdk.schema.generated.read import BaseNodeSchemaRead

if TYPE_CHECKING:
    from infrahub.core.schema import MainSchemaTypes


def build_read_schema[TApiSchema: BaseNodeSchemaRead](
    model: type[TApiSchema], schema: MainSchemaTypes, schema_hash: str | None = None
) -> TApiSchema:
    """Project an internal schema onto the read model published for its kind.

    The hash of `schema` is calculated only when `schema_hash` does not give it.
    """
    data = schema.model_dump()
    data["relationships"] = [
        relationship.model_dump() for relationship in schema.relationships if not relationship.internal_peer
    ]
    data["hash"] = schema_hash or schema.get_hash()
    return model(**data)
