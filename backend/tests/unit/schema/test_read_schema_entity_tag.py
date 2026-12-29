from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from infrahub.core.schema import SchemaRoot
from infrahub.schema.export.exporter import copy_core_schema_baseline
from infrahub.schema.read_schema import build_read_schema_entity_tag

VERSION = "1.12.0"
DEVICE_SCHEMA: dict[str, Any] = {
    "version": "1.0",
    "nodes": [
        {
            "name": "Device",
            "namespace": "Testing",
            "order_by": ["name__value", "site__value"],
            "attributes": [
                {"name": "name", "kind": "Text", "unique": True},
                {"name": "site", "kind": "Text", "label": "Site"},
            ],
            "relationships": [
                {"name": "tags", "peer": "BuiltinTag", "cardinality": "many", "optional": True},
                {"name": "backup", "peer": "TestingDevice", "cardinality": "one", "optional": True},
            ],
        }
    ],
}


def tag_of(schema: dict[str, Any], version: str = VERSION, namespaces: list[str] | None = None) -> str:
    schema_branch = copy_core_schema_baseline("main")
    schema_branch.load_schema(schema=SchemaRoot(**deepcopy(schema)))
    schema_branch.process()
    return build_read_schema_entity_tag(
        schema_hash=schema_branch.get_hash(),
        schemas=schema_branch.get_schemas_for_namespaces(namespaces=namespaces),
        infrahub_version=version,
    )


def test_same_schema_has_the_same_tag() -> None:
    assert tag_of(DEVICE_SCHEMA) == tag_of(DEVICE_SCHEMA)


def test_tag_does_not_depend_on_the_order_in_which_a_server_read_the_schema() -> None:
    schema_branch = copy_core_schema_baseline("main")
    schema_branch.load_schema(schema=SchemaRoot(**deepcopy(DEVICE_SCHEMA)))
    schema_branch.process()
    schemas = schema_branch.get_schemas_for_namespaces()
    schemas_in_another_order = [schema.duplicate() for schema in reversed(schemas)]
    for schema in schemas_in_another_order:
        schema.attributes.reverse()
        schema.relationships.reverse()

    tag = build_read_schema_entity_tag(schema_hash="hash", schemas=schemas, infrahub_version=VERSION)
    tag_in_another_order = build_read_schema_entity_tag(
        schema_hash="hash", schemas=schemas_in_another_order, infrahub_version=VERSION
    )

    assert tag_in_another_order == tag


def test_tag_changes_when_an_attribute_changes() -> None:
    changed_schema = deepcopy(DEVICE_SCHEMA)
    changed_schema["nodes"][0]["attributes"][1]["label"] = "Location"

    assert tag_of(changed_schema) != tag_of(DEVICE_SCHEMA)


def test_tag_changes_when_a_relationship_changes() -> None:
    changed_schema = deepcopy(DEVICE_SCHEMA)
    changed_schema["nodes"][0]["relationships"][0]["label"] = "Labels"

    assert tag_of(changed_schema) != tag_of(DEVICE_SCHEMA)


@pytest.mark.parametrize("field", ["order_by", "human_friendly_id"])
def test_tag_changes_when_only_the_order_of_a_list_changes(field: str) -> None:
    schema = deepcopy(DEVICE_SCHEMA)
    schema["nodes"][0][field] = ["name__value", "site__value"]
    reordered_schema = deepcopy(DEVICE_SCHEMA)
    reordered_schema["nodes"][0][field] = ["site__value", "name__value"]

    assert tag_of(reordered_schema) != tag_of(schema)


def test_tag_changes_with_an_upgrade_of_infrahub() -> None:
    assert tag_of(DEVICE_SCHEMA, version="1.12.1") != tag_of(DEVICE_SCHEMA, version="1.12.0")


def test_tag_of_one_namespace_differs_from_the_tag_of_the_complete_schema() -> None:
    assert tag_of(DEVICE_SCHEMA, namespaces=["Testing"]) != tag_of(DEVICE_SCHEMA)
