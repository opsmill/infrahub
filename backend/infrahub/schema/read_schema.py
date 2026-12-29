from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from infrahub_sdk.schema.generated.read import BaseNodeSchemaRead

if TYPE_CHECKING:
    from collections.abc import Iterable

    from infrahub.core.schema import MainSchemaTypes


def build_read_schema[TApiSchema: BaseNodeSchemaRead](model: type[TApiSchema], schema: MainSchemaTypes) -> TApiSchema:
    """Project an internal schema onto the read model published for its kind."""
    data = schema.model_dump()
    data["relationships"] = [
        relationship.model_dump() for relationship in schema.relationships if not relationship.internal_peer
    ]
    data["hash"] = schema.get_hash()
    return model(**data)


def build_read_schema_entity_tag(schema_hash: str, schemas: Iterable[MainSchemaTypes], infrahub_version: str) -> str:
    """Return a weak entity tag that changes with everything a response with these schemas is built from.

    The order of the schemas, their attributes and their relationships does not change the tag, because it can differ
    between the processes that serve the same schema.
    """
    # The content is included because the schema hash stays the same when only the order of a list such as order_by changes.
    digest = hashlib.sha256(f"{infrahub_version}:{schema_hash}".encode())
    for schema in sorted(schemas, key=lambda schema: schema.kind):
        digest.update(schema.model_dump_json(exclude={"attributes", "relationships"}).encode())
        for element in sorted([*schema.attributes, *schema.relationships], key=lambda element: element.name):
            digest.update(element.model_dump_json().encode())
    return f'W/"{digest.hexdigest()}"'
