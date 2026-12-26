"""The kind, the schema loads and the nodes of the benchmarks that merge or rebase a branch with schema changes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .staged_schema_generator import ADDED_ATTRIBUTE_DEFAULT_VALUE

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

SCHEMA_FILE_VERSION = "1.0"
NAMESPACE = "Testing"
TEXT_MAX_LENGTH = 1000


def benchmark_kind(
    name: str, schema_changes: int, *, text_attribute: str = "description", added_prefix: str = "added"
) -> dict[str, Any]:
    """Return a kind as a branch defines it after `schema_changes` schema changes.

    Each schema change adds an attribute with a default value, which runs a migration, and lowers the maximum length
    of the text attribute, which runs a validation.
    """
    text: dict[str, Any] = {"name": text_attribute, "kind": "Text", "optional": True}
    if schema_changes:
        text["max_length"] = TEXT_MAX_LENGTH - schema_changes
    return {
        "name": name,
        "namespace": NAMESPACE,
        "attributes": [
            {"name": "name", "kind": "Text", "unique": True},
            text,
            *(
                {
                    "name": f"{added_prefix}_{position}",
                    "kind": "Text",
                    "optional": True,
                    "default_value": ADDED_ATTRIBUTE_DEFAULT_VALUE,
                }
                for position in range(1, schema_changes + 1)
            ),
        ],
    }


async def load_kind(client: InfrahubClient, kind: dict[str, Any], branch_name: str) -> None:
    response = await client.schema.load(schemas=[{"version": SCHEMA_FILE_VERSION, "nodes": [kind]}], branch=branch_name)
    assert response.errors == {}, response.errors
    assert response.schema_updated


async def create_nodes(client: InfrahubClient, kind: str, branch_name: str, names: list[str]) -> None:
    await client.schema.get(kind=kind, branch=branch_name, refresh=True)
    batch = await client.create_batch()
    for name in names:
        node = await client.create(kind=kind, branch=branch_name, name=name, description=name)
        batch.add(task=node.save, node=node)
    async for _ in batch.execute():
        pass
