"""The internal and core schema as a branch stores it after processing, kept as a file to compare later processing with.

Run `uv run python -m tests.unit.core.schema.processed_schema_fixture` to write the file again.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from infrahub import config
from infrahub.core.schema import MainSchemaTypes, SchemaRoot, core_models, internal_schema
from infrahub.core.schema.generic_schema import GenericSchema
from infrahub.core.schema.node_schema import NodeSchema
from infrahub.core.schema.schema_branch import SchemaBranch

PROCESSED_SCHEMA_FIXTURE = Path(__file__).parent / "fixtures" / "processed_internal_and_core_schema.json"
REGENERATE_COMMAND = "uv run python -m tests.unit.core.schema.processed_schema_fixture"

type StoredSchema = dict[str, list[dict[str, Any]]]


def process_internal_and_core_schema() -> SchemaBranch:
    """Load the internal and core schema files without IDs, which processing does not read, and process them."""
    schema = SchemaBranch(cache={}, name="main")
    for schema_file in (internal_schema, core_models):
        schema.load_schema(schema=SchemaRoot(**schema_file))
    schema.process()
    return schema


def stored_schema(schema: SchemaBranch) -> StoredSchema:
    """Return the generics and the nodes of a schema, which are what a branch stores, without their default values."""
    return {
        "generics": [
            _stored_kind(schema.get(name=kind, duplicate=False))
            for kind in sorted(schema.generic_names_without_templates)
        ],
        "nodes": [_stored_kind(schema.get(name=kind, duplicate=False)) for kind in sorted(schema.node_names)],
    }


def _stored_kind(kind_schema: MainSchemaTypes) -> dict[str, Any]:
    stored = kind_schema.model_dump(mode="json", exclude_defaults=True, exclude={"sections"})
    if sections := [section.model_dump(mode="json", exclude_defaults=True) for section in kind_schema.local_sections]:
        stored["sections"] = sections
    return stored


def schema_from_stored(stored: StoredSchema) -> SchemaBranch:
    """Return a schema that holds the stored generics and nodes, before any processing, as a read from the database builds it."""
    schema = SchemaBranch(cache={}, name="main")
    for generic in stored["generics"]:
        loaded_generic = GenericSchema(**generic)
        schema.set(name=loaded_generic.kind, schema=loaded_generic)
    for node in stored["nodes"]:
        loaded_node = NodeSchema(**node)
        schema.set(name=loaded_node.kind, schema=loaded_node)
    return schema


def read_processed_schema_fixture() -> StoredSchema:
    return json.loads(PROCESSED_SCHEMA_FIXTURE.read_text(encoding="utf-8"))


def write_processed_schema_fixture() -> None:
    """Write the file with one kind per line, so that a diff names the kinds whose processing changed."""
    stored = stored_schema(process_internal_and_core_schema())
    sections = [
        f'"{section}": [\n' + ",\n".join(json.dumps(kind, sort_keys=True) for kind in kinds) + "\n]"
        for section, kinds in sorted(stored.items())
    ]
    PROCESSED_SCHEMA_FIXTURE.parent.mkdir(exist_ok=True)
    PROCESSED_SCHEMA_FIXTURE.write_text("{\n" + ",\n".join(sections) + "\n}\n", encoding="utf-8")


if __name__ == "__main__":
    config.SETTINGS.initialize_and_exit()
    write_processed_schema_fixture()
