from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from infrahub.core.schema import ProfileSchema, SchemaRoot, TemplateSchema
from infrahub.core.schema.schema_branch import SchemaBranch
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


def tag_of_branch(schema_branch: SchemaBranch, version: str = VERSION, namespaces: list[str] | None = None) -> str:
    return build_read_schema_entity_tag(
        schema_hash=schema_branch.get_hash(),
        profile_hashes=schema_branch.profiles,
        template_hashes=schema_branch.templates,
        namespaces=namespaces,
        infrahub_version=version,
    )


def tag_of(schema: dict[str, Any], version: str = VERSION, namespaces: list[str] | None = None) -> str:
    schema_branch = copy_core_schema_baseline("main")
    schema_branch.load_schema(schema=SchemaRoot(**deepcopy(schema)))
    schema_branch.process()
    return tag_of_branch(schema_branch, version=version, namespaces=namespaces)


def test_same_schema_has_the_same_tag() -> None:
    assert tag_of(DEVICE_SCHEMA) == tag_of(DEVICE_SCHEMA)


def test_tag_does_not_depend_on_the_order_in_which_a_server_read_the_schema() -> None:
    schema_branch = copy_core_schema_baseline("main")
    schema_branch.load_schema(schema=SchemaRoot(**deepcopy(DEVICE_SCHEMA)))
    schema_branch.process()
    other_branch = SchemaBranch(cache={}, name="main")
    for schema in reversed(schema_branch.get_all(include_internal=True).values()):
        schema.attributes.reverse()
        schema.relationships.reverse()
        other_branch.set(name=schema.kind, schema=schema)

    assert tag_of_branch(other_branch) == tag_of_branch(schema_branch)


@pytest.mark.parametrize("model", [ProfileSchema, TemplateSchema])
def test_tag_changes_when_only_a_profile_or_template_changes(model: type[ProfileSchema | TemplateSchema]) -> None:
    branch = SchemaBranch(cache={}, name="main")
    schema = model(name="Device", namespace="Testing", label="Device")
    branch.set(name=schema.kind, schema=schema)
    original_hash = branch.get_hash()
    original_tag = tag_of_branch(branch)

    updated = schema.duplicate()
    updated.label = "Router"
    branch.set(name=updated.kind, schema=updated)

    assert branch.get_hash() == original_hash
    assert tag_of_branch(branch) != original_tag


def test_tag_changes_when_an_attribute_changes() -> None:
    changed_schema = deepcopy(DEVICE_SCHEMA)
    changed_schema["nodes"][0]["attributes"][1]["label"] = "Location"

    assert tag_of(changed_schema) != tag_of(DEVICE_SCHEMA)


def test_tag_changes_when_a_relationship_changes() -> None:
    changed_schema = deepcopy(DEVICE_SCHEMA)
    changed_schema["nodes"][0]["relationships"][0]["label"] = "Labels"

    assert tag_of(changed_schema) != tag_of(DEVICE_SCHEMA)


def test_reordering_order_by_alone_leaves_the_tag_unchanged() -> None:
    reordered_schema = deepcopy(DEVICE_SCHEMA)
    reordered_schema["nodes"][0]["order_by"].reverse()

    assert tag_of(reordered_schema) == tag_of(DEVICE_SCHEMA)


def test_tag_changes_when_reordering_the_human_friendly_id_changes_the_unique_constraint() -> None:
    schema = deepcopy(DEVICE_SCHEMA)
    schema["nodes"][0]["human_friendly_id"] = ["name__value", "site__value"]
    reordered_schema = deepcopy(schema)
    reordered_schema["nodes"][0]["human_friendly_id"].reverse()

    assert tag_of(reordered_schema) != tag_of(schema)


def test_tag_changes_with_an_upgrade_of_infrahub() -> None:
    assert tag_of(DEVICE_SCHEMA, version="1.12.1") != tag_of(DEVICE_SCHEMA, version="1.12.0")


def test_tag_of_one_namespace_differs_from_the_tag_of_the_complete_schema() -> None:
    assert tag_of(DEVICE_SCHEMA, namespaces=["Testing"]) != tag_of(DEVICE_SCHEMA)


def test_repeated_and_reordered_namespace_filters_have_the_same_tag() -> None:
    assert tag_of(DEVICE_SCHEMA, namespaces=["Testing", "Builtin", "Testing"]) == tag_of(
        DEVICE_SCHEMA, namespaces=["Builtin", "Testing"]
    )
