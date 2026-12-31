from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi import Response

from infrahub.api.schema import SchemaReadAPI, get_schema
from infrahub.core.branch import Branch
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.schema.export.exporter import copy_core_schema_baseline
from tests.constants import TestKind
from tests.helpers.schema import DEVICE_SCHEMA

if TYPE_CHECKING:
    from collections.abc import Generator

MAIN = Branch(name="main", is_default=True)


@pytest.fixture
def device_schema() -> Generator[SchemaBranch]:
    """Serve the device schema on the main branch from memory, and put the original registry content back."""
    original_schema = registry._schema
    schema_branch = copy_core_schema_baseline(MAIN.name)
    schema_branch.load_schema(schema=DEVICE_SCHEMA.duplicate())
    schema_branch.process()
    registry.schema = SchemaManager()
    registry.schema.set_schema_branch(name=MAIN.name, schema=schema_branch)
    yield schema_branch
    registry._schema = original_schema


def hash_by_kind(schema: SchemaReadAPI) -> dict[str, str | None]:
    return {
        schema_kind.kind: schema_kind.hash
        for schema_kind in (*schema.nodes, *schema.generics, *schema.profiles, *schema.templates)
    }


async def test_complete_schema_has_the_stored_hash_of_each_kind(device_schema: SchemaBranch) -> None:
    schemas = device_schema.get_all(duplicate=False)
    assert {TestKind.DEVICE, TestKind.INTERFACE, f"Profile{TestKind.DEVICE}", f"Template{TestKind.DEVICE}"} <= set(
        schemas
    )
    recognizable_hashes = {
        section: {kind: f"stored-{kind}" for kind in kinds} for section, kinds in device_schema.to_dict().items()
    }
    cache = {f"stored-{kind}": schema for kind, schema in schemas.items()}
    registry.schema.set_schema_branch(
        name=MAIN.name, schema=SchemaBranch(name=MAIN.name, cache=cache, data=recognizable_hashes)
    )

    schema = await get_schema(response=Response(), branch=MAIN, namespaces=None)

    assert isinstance(schema, SchemaReadAPI)
    assert hash_by_kind(schema) == {
        kind: f"stored-{kind}" for kind, stored in schemas.items() if stored.namespace != "Internal"
    }


async def test_client_that_holds_the_schema_receives_new_hashes_for_a_changed_generic_and_the_kinds_built_from_it(
    device_schema: SchemaBranch,
) -> None:
    held_response = Response()
    held_schema = await get_schema(response=held_response, branch=MAIN, namespaces=None)
    changed_schema = device_schema.duplicate()
    changed_schema.load_schema(
        schema=SchemaRoot(
            generics=[
                {
                    "name": "Interface",
                    "namespace": "Testing",
                    "attributes": [{"name": "mtu", "kind": "Number", "optional": True}],
                }
            ]
        )
    )
    changed_schema.process()
    registry.schema.set_schema_branch(name=MAIN.name, schema=changed_schema)

    schema = await get_schema(
        response=Response(), branch=MAIN, namespaces=None, if_none_match=[held_response.headers["ETag"]]
    )

    assert isinstance(held_schema, SchemaReadAPI)
    assert isinstance(schema, SchemaReadAPI)
    held_hashes = hash_by_kind(held_schema)
    assert {kind for kind, schema_hash in hash_by_kind(schema).items() if schema_hash != held_hashes[kind]} == {
        f"{prefix}{kind}"
        for prefix in ("", "Profile", "Template")
        for kind in (TestKind.INTERFACE, TestKind.PHYSICAL_INTERFACE, TestKind.VIRTUAL_INTERFACE)
    }
