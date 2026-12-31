from __future__ import annotations

import hashlib
import json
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


def build_read_schema_entity_tag(
    schema_hash: str,
    profile_hashes: dict[str, str],
    template_hashes: dict[str, str],
    namespaces: list[str] | None,
    infrahub_version: str,
) -> str:
    """Build a weak tag from stored hashes, which ignore changes to list order alone."""
    # SchemaBranch.get_hash() covers only nodes and generics.
    inputs = (infrahub_version, schema_hash, profile_hashes, template_hashes, sorted(set(namespaces or [])))
    digest = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode())
    return f'W/"{digest.hexdigest()}"'
