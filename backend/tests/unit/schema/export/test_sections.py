from typing import Any

import pytest

from infrahub.schema.export.exporter import SchemaExporter
from infrahub.schema.export.models import SchemaExportMode
from tests.helpers.schema.lag_interface import LAG_SCHEMA

from .conftest import RoundTrip, load_on_new_baseline

EXPORT_MODES = [pytest.param(mode, id=mode.value) for mode in SchemaExportMode]


def _exported_sections(schema_exporter: SchemaExporter, mode: SchemaExportMode) -> dict[str, Any]:
    document = schema_exporter.export(schema_branch=load_on_new_baseline(LAG_SCHEMA), mode=mode, namespaces=None)
    dumped = document.model_dump(mode="json", exclude_unset=True)
    return {
        f"{element['namespace']}{element['name']}": element.get("sections")
        for element in [*dumped.get("generics", []), *dumped.get("nodes", [])]
    }


@pytest.mark.parametrize("mode", EXPORT_MODES)
def test_export_leaves_out_the_details_section_and_the_inherited_sections(
    schema_exporter: SchemaExporter, mode: SchemaExportMode
) -> None:
    sections = _exported_sections(schema_exporter=schema_exporter, mode=mode)

    assert [section["name"] for section in sections["InfraLagInterface"]] == ["lacp", "layer2", "layer3"]
    assert sections["InfraLagInterfaceL2"] == []
    assert [section["name"] for section in sections["InfraLagInterfaceL3"]] == ["layer3"]


@pytest.mark.parametrize("mode", EXPORT_MODES)
def test_exported_sections_hold_no_state(schema_exporter: SchemaExporter, mode: SchemaExportMode) -> None:
    sections = _exported_sections(schema_exporter=schema_exporter, mode=mode)

    exported = [section for element in sections.values() for section in element or []]
    assert exported
    assert all("state" not in section for section in exported)


@pytest.mark.parametrize("mode", EXPORT_MODES)
def test_schema_with_sections_round_trips(schema_round_trip: RoundTrip, mode: SchemaExportMode) -> None:
    schema_round_trip(LAG_SCHEMA, mode)
