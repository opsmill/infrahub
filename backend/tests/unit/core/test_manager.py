from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import MetadataOptions
from infrahub.core.manager import NodeManager
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.query.node import NodeToProcess
from infrahub.core.schema import AttributeSchema
from tests.helpers.schema import CAR, TAG, TICKET

if TYPE_CHECKING:
    from infrahub.core.schema import NodeSchema

TICKET_WITH_SEQUENCE = deepcopy(TICKET)
TICKET_WITH_SEQUENCE.attributes.append(AttributeSchema(name="sequence", kind="NumberPool", optional=True))


@dataclass(frozen=True)
class PoolTrackedNamesCase:
    name: str
    schemas: list[NodeSchema]
    fields: dict | None
    expected: frozenset[str]


POOL_TRACKED_NAMES_CASES = [
    PoolTrackedNamesCase(
        name="every_number_and_number_pool_attribute_when_no_fields_are_requested",
        schemas=[TICKET_WITH_SEQUENCE],
        fields=None,
        expected=frozenset({"ticket_id", "sequence"}),
    ),
    PoolTrackedNamesCase(
        name="only_the_requested_ones",
        schemas=[TICKET_WITH_SEQUENCE],
        fields={"title": None, "sequence": None},
        expected=frozenset({"sequence"}),
    ),
    PoolTrackedNamesCase(
        name="none_when_the_requested_fields_hold_no_number",
        schemas=[TICKET],
        fields={"title": None},
        expected=frozenset(),
    ),
    PoolTrackedNamesCase(
        name="none_for_a_schema_without_a_number",
        schemas=[TAG],
        fields=None,
        expected=frozenset(),
    ),
    PoolTrackedNamesCase(
        name="the_union_across_the_schemas_of_the_loaded_nodes",
        schemas=[TAG, TICKET],
        fields=None,
        expected=frozenset({"ticket_id"}),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in POOL_TRACKED_NAMES_CASES])
def test_the_tracking_pool_read_is_limited_to_the_attributes_a_pool_can_track(case: PoolTrackedNamesCase) -> None:
    assert NodeManager._pool_tracked_attribute_names(schemas=case.schemas, fields=case.fields) == case.expected


def _node_to_process(schema: NodeSchema | None) -> NodeToProcess:
    return NodeToProcess(schema=schema, labels=["Node"], node_id="db-id", node_uuid="node-uuid", branch="main")


@dataclass(frozen=True)
class ValueOnlySelectionCase:
    name: str
    fields: dict | None
    schemas: list[NodeSchema | None]
    expected: bool


VALUE_ONLY_SELECTION_CASES = [
    ValueOnlySelectionCase(
        name="values_and_defaults_of_attributes",
        fields={"name": {"value": None, "is_default": None}, "description": {"value": None}},
        schemas=[TAG],
        expected=True,
    ),
    ValueOnlySelectionCase(
        name="id_typename_and_flags_of_an_attribute",
        fields={"name": {"id": None, "__typename": None, "is_from_profile": None, "is_protected": None}},
        schemas=[TAG],
        expected=True,
    ),
    ValueOnlySelectionCase(
        name="node_id_and_typename_next_to_an_attribute",
        fields={"id": None, "__typename": None, "name": {"value": None}},
        schemas=[TAG],
        expected=True,
    ),
    ValueOnlySelectionCase(
        name="attributes_shared_by_every_schema",
        fields={"name": {"value": None}},
        schemas=[TAG, CAR],
        expected=True,
    ),
    ValueOnlySelectionCase(
        name="not_when_no_field_is_requested",
        fields=None,
        schemas=[TAG],
        expected=False,
    ),
    ValueOnlySelectionCase(
        name="not_when_only_the_node_id_and_typename_are_requested",
        fields={"id": None, "__typename": None},
        schemas=[TAG],
        expected=False,
    ),
    ValueOnlySelectionCase(
        name="not_when_an_attribute_selects_no_subfield",
        fields={"name": {}},
        schemas=[TAG],
        expected=False,
    ),
    ValueOnlySelectionCase(
        name="not_when_a_field_is_a_node_level_scalar",
        fields={"name": {"value": None}, "display_label": None},
        schemas=[TAG],
        expected=False,
    ),
    ValueOnlySelectionCase(
        name="not_when_an_attribute_selects_its_source",
        fields={"name": {"value": None, "source": {"id": None}}},
        schemas=[TAG],
        expected=False,
    ),
    ValueOnlySelectionCase(
        name="not_when_an_attribute_selects_its_update_time",
        fields={"name": {"value": None, "updated_at": None}},
        schemas=[TAG],
        expected=False,
    ),
    ValueOnlySelectionCase(
        name="not_when_a_relationship_is_requested",
        fields={"name": {"value": None}, "owner": {"node": {"id": None}}},
        schemas=[CAR],
        expected=False,
    ),
    ValueOnlySelectionCase(
        name="not_when_one_schema_lacks_a_requested_attribute",
        fields={"color": {"value": None}},
        schemas=[CAR, TAG],
        expected=False,
    ),
    ValueOnlySelectionCase(
        name="not_when_a_node_has_no_schema",
        fields={"name": {"value": None}},
        schemas=[TAG, None],
        expected=False,
    ),
    ValueOnlySelectionCase(
        name="not_when_there_is_no_node",
        fields={"name": {"value": None}},
        schemas=[],
        expected=False,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in VALUE_ONLY_SELECTION_CASES])
def test_a_grouped_read_serves_only_attribute_values_and_flags(case: ValueOnlySelectionCase) -> None:
    nodes = [_node_to_process(schema=schema) for schema in case.schemas]

    assert NodeManager._is_value_only_selection(fields=case.fields, nodes=nodes) is case.expected


@dataclass(frozen=True)
class NoMetadataCase:
    name: str
    include_metadata: MetadataQueryOptions | MetadataOptions
    expected: bool


NO_METADATA_CASES = [
    NoMetadataCase(name="no_option", include_metadata=MetadataOptions.NONE, expected=True),
    NoMetadataCase(name="no_option_at_any_level", include_metadata=MetadataQueryOptions(), expected=True),
    NoMetadataCase(name="not_with_an_option", include_metadata=MetadataOptions.SOURCE, expected=False),
    NoMetadataCase(
        name="not_with_an_option_on_the_node",
        include_metadata=MetadataQueryOptions(node_level=MetadataOptions.CREATED_AT),
        expected=False,
    ),
    NoMetadataCase(
        name="not_with_an_option_on_the_attributes",
        include_metadata=MetadataQueryOptions(attribute_level=MetadataOptions.OWNER),
        expected=False,
    ),
    NoMetadataCase(
        name="not_with_an_option_on_the_relationships",
        include_metadata=MetadataQueryOptions(relationship_level=MetadataOptions.UPDATED_BY),
        expected=False,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in NO_METADATA_CASES])
def test_a_grouped_read_requires_that_no_metadata_is_requested(case: NoMetadataCase) -> None:
    assert NodeManager._requests_no_metadata(include_metadata=case.include_metadata) is case.expected
