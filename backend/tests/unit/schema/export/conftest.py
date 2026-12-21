from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, NoReturn

import pytest
from infrahub_sdk.schema.generated.write import GenericSchemaWrite, NodeSchemaWrite

from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.schema.export.exporter import (
    SchemaExporter,
    copy_core_schema_baseline,
    normalize_element_for_comparison,
)
from infrahub.schema.export.models import SchemaExportDocument, SchemaExportMode
from tests.helpers.schema.export_variations import (
    VARIATION_SCHEMAS,
    VariationSchema,
    comparable_elements,
    merge_variation_schemas,
)

ROUND_TRIP_BRANCH_NAME = "main"

RoundTrip = Callable[[Mapping[str, Any], SchemaExportMode], SchemaExportDocument]


@pytest.fixture
def schema_exporter() -> SchemaExporter:
    return SchemaExporter(baseline_factory=copy_core_schema_baseline)


@pytest.fixture(scope="session")
def core_schema_kinds() -> frozenset[str]:
    baseline = copy_core_schema_baseline(ROUND_TRIP_BRANCH_NAME)
    return frozenset(baseline.nodes) | frozenset(baseline.generics)


@pytest.fixture(params=[pytest.param(variation, id=variation.name) for variation in VARIATION_SCHEMAS])
def variation_schema(request: pytest.FixtureRequest) -> VariationSchema:
    """Each test schema that gives the export one shape to handle."""
    return request.param


@pytest.fixture
def all_variation_schemas() -> dict[str, Any]:
    """One schema file that holds every variation schema."""
    return merge_variation_schemas(VARIATION_SCHEMAS)


class ProcessingFailsSchemaBranch(SchemaBranch):
    """A baseline whose processing raises the given error, as processing an exported document can."""

    def __init__(self, name: str, error: Exception) -> None:
        super().__init__(cache={}, name=name)
        self._error = error

    def process(self, validate_schema: bool = True, default_branch_schema: SchemaBranch | None = None) -> NoReturn:
        raise self._error


def load_on_new_baseline(schema: Mapping[str, Any]) -> SchemaBranch:
    schema_branch = copy_core_schema_baseline(ROUND_TRIP_BRANCH_NAME)
    schema_branch.load_schema(schema=SchemaRoot(**schema))
    schema_branch.process()
    return schema_branch


def user_defined_elements(schema_branch: SchemaBranch, core_kinds: frozenset[str]) -> dict[str, dict[str, Any]]:
    elements = {
        kind: normalize_element_for_comparison(
            schema_branch.get(name=kind, duplicate=False).model_dump(), write_model=NodeSchemaWrite
        )
        for kind in sorted(set(schema_branch.nodes) - core_kinds)
    }
    elements.update(
        {
            kind: normalize_element_for_comparison(
                schema_branch.get(name=kind, duplicate=False).model_dump(), write_model=GenericSchemaWrite
            )
            for kind in sorted(set(schema_branch.generics) - core_kinds)
        }
    )
    return elements


SELECTED_NAMESPACE = "Network"
OTHER_NAMESPACE = "Location"

TWO_NAMESPACE_SCHEMA: dict[str, Any] = {
    "version": "1.0",
    "generics": [
        {
            "name": "Endpoint",
            "namespace": SELECTED_NAMESPACE,
            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
        }
    ],
    "nodes": [
        {
            "name": "Device",
            "namespace": SELECTED_NAMESPACE,
            "inherit_from": [f"{SELECTED_NAMESPACE}Endpoint"],
            "attributes": [{"name": "serial", "kind": "Text", "optional": True}],
            "relationships": [
                {
                    "name": "site",
                    "peer": f"{OTHER_NAMESPACE}Site",
                    "identifier": "site__device",
                    "cardinality": "one",
                    "optional": True,
                }
            ],
        },
        {
            "name": "Site",
            "namespace": OTHER_NAMESPACE,
            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
            "relationships": [
                {
                    "name": "devices",
                    "peer": f"{SELECTED_NAMESPACE}Device",
                    "identifier": "site__device",
                    "cardinality": "many",
                }
            ],
        },
    ],
}
"""A schema whose `Network` node has a relationship to a node in the `Location` namespace."""

NamespaceFilterExports = Callable[[SchemaExportMode, list[str]], tuple[dict[str, Any], dict[str, Any]]]


@pytest.fixture
def export_with_and_without_filter(schema_exporter: SchemaExporter) -> NamespaceFilterExports:
    """Return a function that exports the two-namespace schema with the given filter, then without one."""
    source = load_on_new_baseline(TWO_NAMESPACE_SCHEMA)

    def export(mode: SchemaExportMode, namespaces: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
        filtered = schema_exporter.export(schema_branch=source, mode=mode, namespaces=namespaces)
        unfiltered = schema_exporter.export(schema_branch=source, mode=mode, namespaces=None)
        return filtered.model_dump(exclude_unset=True), unfiltered.model_dump(exclude_unset=True)

    return export


def elements_in_namespace(document: Mapping[str, Any], namespace: str) -> dict[str, list[dict[str, Any]]]:
    return {
        element_type: [element for element in document[element_type] if element["namespace"] == namespace]
        for element_type in ("nodes", "generics")
    }


def document_without_infrahub_version(document: SchemaExportDocument) -> dict[str, Any]:
    return document.model_dump(exclude_unset=True, exclude={"infrahub_version"})


@pytest.fixture
def schema_round_trip(schema_exporter: SchemaExporter, core_schema_kinds: frozenset[str]) -> RoundTrip:
    """Export a test schema, load the export on an empty schema, and assert that both give the same schema.

    The returned function also asserts that exporting the loaded schema gives the same document again, and
    returns the first document.
    """

    def round_trip(schema: Mapping[str, Any], mode: SchemaExportMode) -> SchemaExportDocument:
        source = load_on_new_baseline(schema)
        document = schema_exporter.export(schema_branch=source, mode=mode, namespaces=None)

        target = load_on_new_baseline(document_without_infrahub_version(document))
        assert comparable_elements(user_defined_elements(target, core_schema_kinds), mode) == comparable_elements(
            user_defined_elements(source, core_schema_kinds), mode
        )

        second_document = schema_exporter.export(schema_branch=target, mode=mode, namespaces=None)
        assert document_without_infrahub_version(second_document) == document_without_infrahub_version(document)
        return document

    return round_trip
