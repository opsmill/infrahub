from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.schema.generated.read import GenericSchemaRead, NodeSchemaRead

from infrahub.core.schema import SchemaRoot
from infrahub.schema.export.exporter import copy_core_schema_baseline
from infrahub.schema.read_schema import build_read_schema
from tests.helpers.schema.export_variations import MIGRATE_ENTRIES

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch


def _schema_with_elements_without_entries() -> dict[str, Any]:
    schema = MIGRATE_ENTRIES.payload()
    schema["generics"].append(
        {
            "name": "Fixture",
            "namespace": "Moved",
            "attributes": [{"name": "name", "kind": "Text"}],
            "relationships": [
                {
                    "name": "rack",
                    "peer": "MovedRack",
                    "identifier": "moved_fixture__rack",
                    "cardinality": "one",
                    "optional": True,
                }
            ],
        }
    )
    rack = next(node for node in schema["nodes"] if node["name"] == "Rack")
    rack["relationships"] = [
        {
            "name": "routers",
            "peer": "MovedRouter",
            "identifier": "moved_router__uplink",
            "cardinality": "many",
            "optional": True,
        }
    ]
    return schema


@pytest.fixture(scope="module")
def schema_branch() -> SchemaBranch:
    branch = copy_core_schema_baseline("main")
    branch.load_schema(schema=SchemaRoot(**_schema_with_elements_without_entries()))
    branch.process()
    return branch


@dataclass
class ReadMigrateCase:
    name: str
    kind: str
    read_model: type[NodeSchemaRead | GenericSchemaRead]
    field_name: str | None
    expected_entries: list[dict[str, str | None]] | None


READ_MIGRATE_CASES = [
    ReadMigrateCase(
        name="node_with_entries",
        kind="MovedRouter",
        read_model=NodeSchemaRead,
        field_name=None,
        expected_entries=[{"name": None, "namespace": "Former"}, {"name": "Gateway", "namespace": "Former"}],
    ),
    ReadMigrateCase(
        name="node_attribute_with_entries",
        kind="MovedRouter",
        read_model=NodeSchemaRead,
        field_name="hostname",
        expected_entries=[{"name": "fqdn"}],
    ),
    ReadMigrateCase(
        name="node_relationship_with_entries",
        kind="MovedRouter",
        read_model=NodeSchemaRead,
        field_name="uplink",
        expected_entries=[{"name": "site"}],
    ),
    ReadMigrateCase(
        name="generic_with_entries",
        kind="MovedEquipment",
        read_model=GenericSchemaRead,
        field_name=None,
        expected_entries=[{"name": "Hardware", "namespace": None}],
    ),
    ReadMigrateCase(
        name="generic_attribute_with_entries",
        kind="MovedEquipment",
        read_model=GenericSchemaRead,
        field_name="name",
        expected_entries=[{"name": "title"}],
    ),
    ReadMigrateCase(
        name="generic_relationship_with_entries",
        kind="MovedEquipment",
        read_model=GenericSchemaRead,
        field_name="rack",
        expected_entries=[{"name": "cabinet"}],
    ),
    ReadMigrateCase(
        name="node_without_entries",
        kind="MovedRack",
        read_model=NodeSchemaRead,
        field_name=None,
        expected_entries=None,
    ),
    ReadMigrateCase(
        name="node_attribute_without_entries",
        kind="MovedRack",
        read_model=NodeSchemaRead,
        field_name="name",
        expected_entries=None,
    ),
    ReadMigrateCase(
        name="node_relationship_without_entries",
        kind="MovedRack",
        read_model=NodeSchemaRead,
        field_name="routers",
        expected_entries=None,
    ),
    ReadMigrateCase(
        name="generic_without_entries",
        kind="MovedFixture",
        read_model=GenericSchemaRead,
        field_name=None,
        expected_entries=None,
    ),
    ReadMigrateCase(
        name="generic_attribute_without_entries",
        kind="MovedFixture",
        read_model=GenericSchemaRead,
        field_name="name",
        expected_entries=None,
    ),
    ReadMigrateCase(
        name="generic_relationship_without_entries",
        kind="MovedFixture",
        read_model=GenericSchemaRead,
        field_name="rack",
        expected_entries=None,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in READ_MIGRATE_CASES])
def test_read_schema_returns_migrate_entries_and_no_entries_as_a_property_without_value(
    schema_branch: SchemaBranch, case: ReadMigrateCase
) -> None:
    read = build_read_schema(model=case.read_model, schema=schema_branch.get(name=case.kind, duplicate=False))

    element = read.model_dump(mode="json")
    if case.field_name is not None:
        element = next(
            field for field in element["attributes"] + element["relationships"] if field["name"] == case.field_name
        )

    if case.expected_entries is None:
        assert ("migrate" in element, element.get("migrate")) == ("description" in element, element["description"])
    else:
        assert element["migrate"] == case.expected_entries
