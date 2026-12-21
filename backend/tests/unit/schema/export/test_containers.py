from typing import Any

import pytest

from infrahub.schema.export.exporter import SchemaExporter
from infrahub.schema.export.models import SchemaExportMode
from tests.helpers.schema.lag_interface import LAG_SCHEMA

from .conftest import RoundTrip, load_on_new_baseline

EXPORT_MODES = [pytest.param(mode, id=mode.value) for mode in SchemaExportMode]


def _exported_containers(schema_exporter: SchemaExporter, mode: SchemaExportMode) -> dict[str, Any]:
    document = schema_exporter.export(schema_branch=load_on_new_baseline(LAG_SCHEMA), mode=mode, namespaces=None)
    dumped = document.model_dump(mode="json", exclude_unset=True)
    return {
        f"{element['namespace']}{element['name']}": element.get("containers")
        for element in [*dumped.get("generics", []), *dumped.get("nodes", [])]
    }


@pytest.mark.parametrize("mode", EXPORT_MODES)
def test_export_writes_only_the_containers_each_node_or_generic_declares(
    schema_exporter: SchemaExporter, mode: SchemaExportMode
) -> None:
    containers = _exported_containers(schema_exporter=schema_exporter, mode=mode)

    assert [container["name"] for container in containers["InfraLagInterface"]] == ["lacp", "layer2", "layer3"]
    assert containers["InfraLagInterfaceL2"] == []
    assert [container["name"] for container in containers["InfraLagInterfaceL3"]] == ["layer3"]


@pytest.mark.parametrize("mode", EXPORT_MODES)
def test_exported_containers_hold_no_state(schema_exporter: SchemaExporter, mode: SchemaExportMode) -> None:
    containers = _exported_containers(schema_exporter=schema_exporter, mode=mode)

    exported = [container for element in containers.values() for container in element or []]
    assert exported
    assert all("state" not in container for container in exported)


@pytest.mark.parametrize("mode", EXPORT_MODES)
def test_schema_with_containers_round_trips(schema_round_trip: RoundTrip, mode: SchemaExportMode) -> None:
    schema_round_trip(LAG_SCHEMA, mode)
