from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

import pytest

from infrahub.constants.database import DatabaseType
from infrahub.core.constants import MetadataOptions
from infrahub.core.grouped_attribute_read import GroupedAttributeReadPolicy
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.query.node import NodeToProcess
from tests.helpers.schema import CAR, TAG

if TYPE_CHECKING:
    from infrahub.core.schema import NodeSchema

VALUE_SELECTION: dict = {"name": {"value": None}}


@dataclass(frozen=True)
class DatabaseCase:
    name: str
    database_type: DatabaseType
    expected: bool
    include_metadata: ClassVar[MetadataQueryOptions | MetadataOptions] = MetadataOptions.NONE
    fields: ClassVar[dict | None] = VALUE_SELECTION
    schemas: ClassVar[tuple[NodeSchema | None, ...]] = (TAG,)


@dataclass(frozen=True)
class MetadataCase:
    name: str
    include_metadata: MetadataQueryOptions | MetadataOptions
    expected: bool
    database_type: ClassVar[DatabaseType] = DatabaseType.NEO4J
    fields: ClassVar[dict | None] = VALUE_SELECTION
    schemas: ClassVar[tuple[NodeSchema | None, ...]] = (TAG,)


@dataclass(frozen=True)
class SelectionCase:
    name: str
    fields: dict | None
    schemas: tuple[NodeSchema | None, ...]
    expected: bool
    database_type: ClassVar[DatabaseType] = DatabaseType.NEO4J
    include_metadata: ClassVar[MetadataQueryOptions | MetadataOptions] = MetadataOptions.NONE


DATABASE_CASES = [
    DatabaseCase(name="on_neo4j", database_type=DatabaseType.NEO4J, expected=True),
    DatabaseCase(name="not_on_memgraph", database_type=DatabaseType.MEMGRAPH, expected=False),
]

METADATA_CASES = [
    MetadataCase(name="no_metadata_option", include_metadata=MetadataOptions.NONE, expected=True),
    MetadataCase(name="no_metadata_option_at_any_level", include_metadata=MetadataQueryOptions(), expected=True),
    MetadataCase(name="not_with_a_metadata_option", include_metadata=MetadataOptions.SOURCE, expected=False),
    MetadataCase(
        name="not_with_a_metadata_option_on_the_node",
        include_metadata=MetadataQueryOptions(node_level=MetadataOptions.CREATED_AT),
        expected=False,
    ),
    MetadataCase(
        name="not_with_a_metadata_option_on_the_attributes",
        include_metadata=MetadataQueryOptions(attribute_level=MetadataOptions.OWNER),
        expected=False,
    ),
    MetadataCase(
        name="not_with_a_metadata_option_on_the_relationships",
        include_metadata=MetadataQueryOptions(relationship_level=MetadataOptions.UPDATED_BY),
        expected=False,
    ),
]

SELECTION_CASES = [
    SelectionCase(
        name="values_and_defaults_of_attributes",
        fields={"name": {"value": None, "is_default": None}, "description": {"value": None}},
        schemas=(TAG,),
        expected=True,
    ),
    SelectionCase(
        name="id_typename_and_flags_of_an_attribute",
        fields={"name": {"id": None, "__typename": None, "is_from_profile": None, "is_protected": None}},
        schemas=(TAG,),
        expected=True,
    ),
    SelectionCase(
        name="node_id_and_typename_next_to_an_attribute",
        fields={"id": None, "__typename": None, "name": {"value": None}},
        schemas=(TAG,),
        expected=True,
    ),
    SelectionCase(
        name="attributes_shared_by_every_schema",
        fields=VALUE_SELECTION,
        schemas=(TAG, CAR),
        expected=True,
    ),
    SelectionCase(
        name="labels_next_to_an_attribute",
        fields={"name": {"value": None}, "display_label": None, "hfid": None, "human_friendly_id": None},
        schemas=(TAG,),
        expected=True,
    ),
    SelectionCase(
        name="labels_without_an_attribute",
        fields={"id": None, "display_label": None, "hfid": None, "human_friendly_id": None},
        schemas=(TAG, CAR),
        expected=True,
    ),
    SelectionCase(
        name="a_relationship_next_to_an_attribute",
        fields={"name": {"value": None}, "owner": {"node": {"id": None}}},
        schemas=(CAR,),
        expected=True,
    ),
    SelectionCase(
        name="not_when_no_field_is_requested",
        fields=None,
        schemas=(TAG,),
        expected=False,
    ),
    SelectionCase(
        name="not_when_only_the_node_id_and_typename_are_requested",
        fields={"id": None, "__typename": None},
        schemas=(TAG,),
        expected=False,
    ),
    SelectionCase(
        name="not_when_an_attribute_selects_no_subfield",
        fields={"name": {}},
        schemas=(TAG,),
        expected=False,
    ),
    SelectionCase(
        name="not_when_an_attribute_next_to_a_label_selects_its_source",
        fields={"name": {"value": None, "source": {"id": None}}, "display_label": None},
        schemas=(TAG,),
        expected=False,
    ),
    SelectionCase(
        name="not_when_an_attribute_selects_its_source",
        fields={"name": {"value": None, "source": {"id": None}}},
        schemas=(TAG,),
        expected=False,
    ),
    SelectionCase(
        name="not_when_an_attribute_selects_its_update_time",
        fields={"name": {"value": None, "updated_at": None}},
        schemas=(TAG,),
        expected=False,
    ),
    SelectionCase(
        name="not_when_one_schema_lacks_a_requested_relationship",
        fields={"name": {"value": None}, "owner": {"node": {"id": None}}},
        schemas=(CAR, TAG),
        expected=False,
    ),
    SelectionCase(
        name="not_when_one_schema_lacks_a_requested_attribute",
        fields={"color": {"value": None}},
        schemas=(CAR, TAG),
        expected=False,
    ),
    SelectionCase(
        name="not_when_a_node_has_no_schema",
        fields=VALUE_SELECTION,
        schemas=(TAG, None),
        expected=False,
    ),
    SelectionCase(
        name="not_when_there_is_no_node",
        fields=VALUE_SELECTION,
        schemas=(),
        expected=False,
    ),
]


GroupedReadCase = DatabaseCase | MetadataCase | SelectionCase
GROUPED_READ_CASES: list[GroupedReadCase] = [*DATABASE_CASES, *METADATA_CASES, *SELECTION_CASES]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in GROUPED_READ_CASES])
def test_a_grouped_read_applies_to_attribute_values_read_from_neo4j_without_metadata(case: GroupedReadCase) -> None:
    policy = GroupedAttributeReadPolicy(database_type=case.database_type)
    nodes = [
        NodeToProcess(schema=schema, labels=["Node"], node_id="db-id", node_uuid="node-uuid", branch="main")
        for schema in case.schemas
    ]

    applies = policy.applies(fields=case.fields, nodes=nodes, include_metadata=case.include_metadata)

    assert applies is case.expected
