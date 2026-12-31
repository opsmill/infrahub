from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from infrahub.core.schema import MainSchemaTypes, SchemaRoot, core_models, internal_schema
from infrahub.core.schema.schema_branch import SchemaBranch
from tests.constants import TestKind
from tests.helpers.schema import DEVICE_SCHEMA, LOCATION_SCHEMA

DEVICE_ID = "device-id"
ENABLED_ID = "interface-enabled-id"
"""ID of the `enabled` attribute of the interface generic."""

INTERFACE = {"name": "Interface", "namespace": "Testing"}


@dataclass(frozen=True, kw_only=True)
class SchemaChangeCase:
    name: str
    schema: dict[str, Any]
    kind: str
    """The changed kind, or a kind that receives the change from its generic."""

    expected_attributes: list[str]
    removed_kinds: set[str] = field(default_factory=set)


SCHEMA_CHANGE_CASES: list[SchemaChangeCase] = [
    SchemaChangeCase(
        name="dropdown_without_colors_added_to_a_generic",
        schema={
            "generics": [
                INTERFACE
                | {
                    "attributes": [
                        {
                            "name": "speed",
                            "kind": "Dropdown",
                            "optional": True,
                            "choices": [{"name": "fast"}, {"name": "slow"}],
                        }
                    ]
                }
            ]
        },
        kind=TestKind.VIRTUAL_INTERFACE,
        expected_attributes=["name", "enabled", "speed"],
    ),
    SchemaChangeCase(
        name="attribute_of_a_generic_renamed",
        schema={"generics": [INTERFACE | {"attributes": [{"id": ENABLED_ID, "name": "active", "kind": "Boolean"}]}]},
        kind=TestKind.VIRTUAL_INTERFACE,
        expected_attributes=["name", "active"],
    ),
    SchemaChangeCase(
        name="attribute_of_a_generic_removed",
        schema={"generics": [INTERFACE | {"attributes": [{"name": "enabled", "kind": "Boolean", "state": "absent"}]}]},
        kind=TestKind.INTERFACE,
        expected_attributes=["name"],
    ),
    SchemaChangeCase(
        name="kind_renamed",
        schema={
            "nodes": [{"id": DEVICE_ID, "name": "Appliance", "namespace": "Testing", "generate_template": True}],
        },
        kind="TestingAppliance",
        expected_attributes=["name", "manufacturer", "height", "weight", "airflow", "part_number"],
        removed_kinds={TestKind.DEVICE, f"Profile{TestKind.DEVICE}", f"Template{TestKind.DEVICE}"},
    ),
    SchemaChangeCase(
        name="template_of_a_kind_removed",
        schema={"nodes": [{"name": "Device", "namespace": "Testing", "generate_template": False}]},
        kind=TestKind.DEVICE,
        expected_attributes=["name", "manufacturer", "height", "weight", "airflow", "part_number"],
        removed_kinds={
            f"Template{kind}"
            for kind in (TestKind.DEVICE, TestKind.PHYSICAL_INTERFACE, TestKind.VIRTUAL_INTERFACE, TestKind.SFP)
        },
    ),
    SchemaChangeCase(
        name="kind_with_a_uniqueness_constraint_and_display_labels_added",
        schema={
            "nodes": [
                {
                    "name": "Shelf",
                    "namespace": "Testing",
                    "attributes": [{"name": "code", "kind": "Text"}],
                    "uniqueness_constraints": [["code__value"]],
                    "display_labels": ["code__value"],
                }
            ]
        },
        kind="TestingShelf",
        expected_attributes=["code"],
    ),
    SchemaChangeCase(
        name="kind_added_to_a_hierarchy",
        schema={
            "nodes": [
                {
                    "name": "Room",
                    "namespace": "Testing",
                    "inherit_from": [TestKind.LOCATION],
                    "parent": TestKind.SITE,
                    "generate_template": True,
                    "attributes": [
                        {"name": "floor", "kind": "Number", "default_value": 1, "optional": False},
                        {"name": "door", "kind": "Text", "optional": False, "deprecation": "Use floor"},
                        {"name": "size", "kind": "Text", "state": "absent"},
                        {
                            "name": "usage",
                            "kind": "Dropdown",
                            "choices": [{"name": "office"}, {"name": "storage"}, {"name": "lab", "state": "absent"}],
                        },
                    ],
                    "relationships": [
                        {"name": "device", "peer": TestKind.DEVICE, "cardinality": "one"},
                        {"name": "spares", "peer": TestKind.SFP, "cardinality": "many", "state": "absent"},
                    ],
                }
            ],
            "extensions": {
                "nodes": [{"kind": TestKind.SITE, "attributes": [{"name": "note", "kind": "Text", "optional": True}]}]
            },
        },
        kind="TestingRoom",
        expected_attributes=["floor", "door", "usage", "name", "shortname", "description", "code"],
    ),
]


@pytest.fixture
def cache() -> dict[str, MainSchemaTypes]:
    return {}


@pytest.fixture
def main_schema(cache: dict[str, MainSchemaTypes]) -> SchemaBranch:
    devices = DEVICE_SCHEMA.duplicate()
    next(node for node in devices.nodes if node.kind == TestKind.DEVICE).id = DEVICE_ID
    next(generic for generic in devices.generics if generic.kind == TestKind.INTERFACE).get_attribute(
        name="enabled"
    ).id = ENABLED_ID
    schema_branch = SchemaBranch(cache=cache, name="main")
    for schema in (SchemaRoot(**internal_schema), SchemaRoot(**core_models), devices, LOCATION_SCHEMA.duplicate()):
        schema_branch.load_schema(schema=schema)
        schema_branch.process()
    return schema_branch


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in SCHEMA_CHANGE_CASES])
def test_a_schema_change_on_a_branch_leaves_the_content_of_each_stored_hash_unchanged(
    cache: dict[str, MainSchemaTypes], main_schema: SchemaBranch, case: SchemaChangeCase
) -> None:
    schema_branch = main_schema.duplicate(name="change")

    schema_branch.load_schema(schema=SchemaRoot(**case.schema))
    schema_branch.process()

    assert schema_branch.get(name=case.kind, duplicate=False).attribute_names == case.expected_attributes
    assert set(main_schema.all_names) - set(schema_branch.all_names) == case.removed_kinds
    assert {stored_hash: schema.get_hash() for stored_hash, schema in cache.items()} == {
        stored_hash: stored_hash for stored_hash in cache
    }
